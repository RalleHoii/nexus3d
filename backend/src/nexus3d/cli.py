"""Command line: ``nexus3d`` (serve), ``nexus3d export``, ``nexus3d import`` and
``nexus3d reset-2fa``.

Export and import work on the database directly, with the same validation as the
console (ADR 0016). A running server picks up an import at its next start or the
next settings change in the console. In a container, use stdin and stdout:

    docker compose exec nexus3d nexus3d export > nexus3d-config.yaml
    docker compose exec -T nexus3d nexus3d import - < nexus3d-config.yaml

``reset-2fa`` is the way back in for an administrator who lost every second factor
(ADR 0021): whoever can run commands on the host may do it.
"""

import argparse
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from nexus3d.audit.log import record
from nexus3d.auth import service
from nexus3d.auth.mfa import reset_second_factors
from nexus3d.backup import (
    BackupError,
    NewerDatabaseError,
    backup_pinned,
    before_upgrade,
    copy_and_prune,
    database_file,
    effective_backup,
    failure_reason,
    restore,
)
from nexus3d.db import (
    SessionFactory,
    create_db_engine,
    create_session_factory,
    run_migrations,
    transaction,
)
from nexus3d.domain import AuditAction, AuditOutcome
from nexus3d.domain.clock import SystemClock
from nexus3d.preferences import store
from nexus3d.preferences.portable import (
    ImportPlan,
    InvalidDocumentError,
    Mode,
    export_text,
    plan_import,
    read_document,
)
from nexus3d.preferences.store import Preferences
from nexus3d.settings import Settings, get_settings
from nexus3d.wiring import pinned

ACTOR = "cli"


def _factory(settings: Settings) -> SessionFactory:
    copy = before_upgrade(settings.database_url, settings.backup_dir, SystemClock().now())
    if copy is not None:
        print(f"copied the database to {copy} before changing its schema", file=sys.stderr)
    engine = create_db_engine(settings.database_url)
    run_migrations(engine)
    return create_session_factory(engine)


def _database_exists(settings: Settings) -> bool:
    url = make_url(settings.database_url)
    return not url.database or url.database == ":memory:" or Path(url.database).exists()


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 2


def export(settings: Settings, output: Path | None) -> int:
    factory = _factory(settings)
    with factory() as session:
        text = export_text(
            store.load(session), skip={s.name for s in pinned(settings).file_sources}
        )
    try:
        if output is None:
            sys.stdout.write(text)
        else:
            output.write_text(text, encoding="utf-8")
    except OSError as exc:
        return _fail(f"cannot write {output}: {exc.strerror or exc}")
    with transaction(factory) as session:
        record(
            session,
            at=SystemClock().now(),
            actor=ACTOR,
            action=AuditAction.SETTINGS_EXPORTED,
            outcome=AuditOutcome.SUCCESS,
            detail="configuration exported",
        )
    return 0


def _read(path: Path) -> str:
    if str(path) == "-":
        return sys.stdin.read()
    return path.read_text(encoding="utf-8")


def _show(plan: ImportPlan) -> None:
    for label, names in (
        ("add", plan.added),
        ("change", plan.changed),
        ("remove", plan.removed),
        ("keep", plan.unchanged),
    ):
        for name in names:
            print(f"{label:>6}  source {name}")
    for line in plan.settings:
        print(f"   set  {line}")
    for note in plan.notes:
        print(f"  note  {note}")


def import_(settings: Settings, path: Path, *, replace: bool, dry_run: bool) -> int:
    try:
        document = read_document(_read(path))
    except OSError as exc:
        return _fail(f"cannot read {path}: {exc.strerror or exc}")
    except UnicodeError:
        return _fail(f"{path} is not UTF-8 text")
    except InvalidDocumentError as exc:
        for error in exc.errors:
            print(f"error: {error}", file=sys.stderr)
        return 2
    fixed = pinned(settings)
    mode: Mode = "replace" if replace else "merge"

    def plan_for(current: Preferences) -> ImportPlan:
        return plan_import(
            current,
            document,
            mode,
            reserved={"demo"} | {s.name for s in fixed.file_sources},
            pinned_demo=fixed.demo,
            pinned_assistant=fixed.assistant,
            pinned_proxy=fixed.proxy,
            pinned_backup=fixed.backup,
            pinned_ai=fixed.ai,
        )

    try:
        if dry_run and not _database_exists(settings):
            _show(plan_for(Preferences()))  # a dry run never creates the database
            print("dry run: nothing changed (no database yet)")
            return 0
        factory = _factory(settings)
        with store.WRITES, transaction(factory) as session:
            plan = plan_for(store.load(session))
            _show(plan)
            if dry_run:
                print("dry run: nothing changed")
                session.rollback()
                return 0
            now = SystemClock().now()
            store.save(session, plan.preferences, now)
            if plan.drop_key and store.has_api_key(session):
                store.set_api_key(session, None, now, None)
            record(
                session,
                at=now,
                actor=ACTOR,
                action=AuditAction.SETTINGS_CHANGED,
                outcome=AuditOutcome.SUCCESS,
                detail=f"configuration imported ({mode}): {plan.summary()}"[:500],
            )
    except InvalidDocumentError as exc:
        for error in exc.errors:
            print(f"error: {error}", file=sys.stderr)
        return 2
    print("imported; a running server applies it at its next start or settings change")
    return 0


def reset_2fa(settings: Settings, username: str) -> int:
    """Remove a user's TOTP, recovery codes and passkeys and end its sessions."""
    if not _database_exists(settings):
        return _fail("no database yet")
    factory = _factory(settings)
    with transaction(factory) as session:
        user = service.find_user(session, username)
        if user is None:
            return _fail(f"no user named {username!r}")
        reset_second_factors(session, user)
        ended = service.end_sessions(session, user.id)
        record(
            session,
            at=SystemClock().now(),
            actor=ACTOR,
            action=AuditAction.SECOND_FACTOR,
            outcome=AuditOutcome.SUCCESS,
            detail=f"second factors of {user.username} reset, {ended} sessions ended",
        )
        name = user.username
    print(f"second factors of {name} removed; sign in with the password and set them up again")
    return 0


def backup_now(settings: Settings) -> int:
    """One copy now, whatever the schedule; old copies pruned."""
    database = database_file(settings.database_url)
    if database is None or not database.exists():
        return _fail("no SQLite database file to copy")
    # Where and how many as the console has them (or the operator fixed them).
    # Read only, never migrated: a copy is what one makes before an upgrade.
    engine = create_db_engine(settings.database_url)
    try:
        with create_session_factory(engine)() as session:
            preference = store.load(session).backup
    except SQLAlchemyError:
        print("warning: the console's settings cannot be read; default copies", file=sys.stderr)
        preference = Preferences().backup
    finally:
        engine.dispose()  # no connection stays open: a restore may follow at once
    plan = effective_backup(settings, preference, preference.directory, backup_pinned(settings))
    if plan is None:
        return _fail("no SQLite database file to copy")
    directory, _, keep = plan
    try:
        path = copy_and_prune(database, directory, keep, SystemClock())
    except (BackupError, OSError, sqlite3.Error) as exc:
        return _fail(f"the copy failed: {failure_reason(exc)}")
    print(f"copied to {path}")
    return 0


def restore_copy(settings: Settings, copy: Path) -> int:
    """Put a copy in place of the database. Stop the console first."""
    database = database_file(settings.database_url)
    if database is None:
        return _fail("restoring needs a SQLite database")
    if not copy.is_file():
        return _fail(f"{copy} does not exist")
    try:
        kept = restore(copy, database, SystemClock().now())
    except BackupError as exc:
        return _fail(str(exc))
    print(f"restored {copy.name}; the database before is kept as {kept.name}")
    return 0


def main(argv: Sequence[str] | None = None, *, serve: object = None) -> int:
    parser = argparse.ArgumentParser(prog="nexus3d", description="Nexus3d operations console")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("serve", help="run the server (default)")
    ex = commands.add_parser("export", help="write the configuration as YAML, without secrets")
    ex.add_argument("-o", "--output", type=Path, help="file to write (default: stdout)")
    im = commands.add_parser("import", help="import a configuration exported before")
    im.add_argument("file", type=Path, help="the file, or - for stdin")
    im.add_argument("--replace", action="store_true", help="remove sources not in the file")
    im.add_argument("--dry-run", action="store_true", help="show the changes only")
    reset = commands.add_parser(
        "reset-2fa", help="remove a user's second factors (lost phone and recovery codes)"
    )
    reset.add_argument("username")
    commands.add_parser("backup", help="copy the database now (also done automatically)")
    restore_ = commands.add_parser(
        "restore", help="put a copy in place of the database (stop the console first)"
    )
    restore_.add_argument("file", type=Path, help="a copy from the backups directory")
    args = parser.parse_args(argv)
    settings = get_settings()
    try:
        return _run(args, settings, serve)
    except (NewerDatabaseError, BackupError) as exc:
        return _fail(str(exc))


def _run(args: argparse.Namespace, settings: Settings, serve: object) -> int:
    if args.command == "export":
        return export(settings, args.output)
    if args.command == "import":
        return import_(settings, args.file, replace=args.replace, dry_run=args.dry_run)
    if args.command == "reset-2fa":
        return reset_2fa(settings, args.username)
    if args.command == "backup":
        return backup_now(settings)
    if args.command == "restore":
        return restore_copy(settings, args.file)
    if callable(serve):
        serve()
    return 0
