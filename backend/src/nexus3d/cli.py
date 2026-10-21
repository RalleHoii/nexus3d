"""Command line: ``nexus3d`` (serve), ``nexus3d export`` and ``nexus3d import``.

Export and import work on the database directly, with the same validation as the
console (ADR 0016). A running server picks up an import at its next start or the
next settings change in the console.
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from nexus3d.audit.log import record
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
    InvalidDocumentError,
    Mode,
    export_text,
    plan_import,
    read_document,
)
from nexus3d.settings import Settings, get_settings
from nexus3d.wiring import pinned

ACTOR = "cli"


def _factory(settings: Settings) -> SessionFactory:
    engine = create_db_engine(settings.database_url)
    run_migrations(engine)
    return create_session_factory(engine)


def export(settings: Settings, output: Path | None) -> int:
    factory = _factory(settings)
    with transaction(factory) as session:
        text = export_text(store.load(session))
        record(
            session,
            at=SystemClock().now(),
            actor=ACTOR,
            action=AuditAction.SETTINGS_CHANGED,
            outcome=AuditOutcome.SUCCESS,
            detail="configuration exported",
        )
    if output is None:
        sys.stdout.write(text)
    else:
        output.write_text(text, encoding="utf-8")
    return 0


def import_(settings: Settings, path: Path, *, replace: bool, dry_run: bool) -> int:
    factory = _factory(settings)
    fixed = pinned(settings)
    reserved = {"demo"} | {s.name for s in fixed.file_sources}
    try:
        document = read_document(path.read_text(encoding="utf-8"))
    except InvalidDocumentError as exc:
        for error in exc.errors:
            print(f"error: {error}", file=sys.stderr)
        return 2
    mode: Mode = "replace" if replace else "merge"
    with store.WRITES, transaction(factory) as session:
        try:
            plan = plan_import(
                store.load(session),
                document,
                mode,
                reserved=reserved,
                pinned_demo=fixed.demo,
                pinned_assistant=fixed.assistant,
                pinned_proxy=fixed.proxy,
            )
        except InvalidDocumentError as exc:
            for error in exc.errors:
                print(f"error: {error}", file=sys.stderr)
            return 2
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
        if dry_run:
            print("dry run: nothing changed")
            session.rollback()
            return 0
        now = SystemClock().now()
        store.save(session, plan.preferences, now)
        if plan.drop_key and store.api_key(session):
            store.set_api_key(session, None, now)
        record(
            session,
            at=now,
            actor=ACTOR,
            action=AuditAction.SETTINGS_CHANGED,
            outcome=AuditOutcome.SUCCESS,
            detail=f"configuration imported ({mode}): {plan.summary()}"[:500],
        )
    print("imported; a running server applies it at its next start")
    return 0


def main(argv: Sequence[str] | None = None, *, serve: object = None) -> int:
    parser = argparse.ArgumentParser(prog="nexus3d", description="Nexus3d operations console")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("serve", help="run the server (default)")
    ex = commands.add_parser("export", help="write the configuration as YAML, without secrets")
    ex.add_argument("-o", "--output", type=Path, help="file to write (default: stdout)")
    im = commands.add_parser("import", help="import a configuration exported before")
    im.add_argument("file", type=Path)
    im.add_argument("--replace", action="store_true", help="remove sources not in the file")
    im.add_argument("--dry-run", action="store_true", help="show the changes only")
    args = parser.parse_args(argv)
    settings = get_settings()
    if args.command == "export":
        return export(settings, args.output)
    if args.command == "import":
        return import_(settings, args.file, replace=args.replace, dry_run=args.dry_run)
    if callable(serve):
        serve()
    return 0
