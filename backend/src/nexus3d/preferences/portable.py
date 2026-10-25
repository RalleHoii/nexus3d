"""Export and import of the console's configuration (ADR 0016).

One format for everything: the export is a ``nexus.yaml`` with ``version`` and
``settings``. It never contains secrets: the AI provider's key, accounts and sessions
stay where they are and are entered again after an import. An imported document is
untrusted input: it is parsed with limits (``config.parse_document``), validated like
every other source, previewed as a diff, and applied as a whole or not at all.
"""

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any, Literal

import yaml
from pydantic import ValidationError

from nexus3d.config import (
    ExportedAssistant,
    ExportedBackup,
    ExportedSettings,
    NexusConfig,
    every,
    parse_document,
)
from nexus3d.preferences.store import AssistantPreference, Preferences

FORMAT_VERSION = 1
HEADER = """\
# Nexus3d configuration (format version 1).
# No secrets are exported. After importing, enter again: the AI provider's API key and
# the Proxmox token secrets.
# Also usable as nexus.yaml; there, only `sources` apply.
"""

Mode = Literal["merge", "replace"]


class InvalidDocumentError(ValueError):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


def export_text(preferences: Preferences, *, skip: Collection[str] = ()) -> str:
    """The export; sources named in ``skip`` (shadowed by ``nexus.yaml``, so not in
    effect) are left out, or the server would refuse its own backup."""
    settings: dict[str, Any] = {"behind_proxy": preferences.behind_proxy}
    if not preferences.ai_enabled:
        settings["ai_enabled"] = False  # only then: an older server refuses the field
    if preferences.theme_default is not None:
        settings["theme_default"] = preferences.theme_default
    if preferences.assistant_notes:
        settings["assistant_notes"] = preferences.assistant_notes
    if preferences.demo is not None:
        settings["demo"] = preferences.demo
    a = preferences.assistant
    settings["assistant"] = ExportedAssistant(
        provider=a.provider,
        model=a.model,
        base_url=a.base_url,
        effort=a.effort,
        preset=a.preset,
        require_zdr=a.require_zdr,
    ).model_dump(mode="json", exclude_none=True)
    # Left out unless needed: an older server refuses unknown fields. The preset is only
    # a label; after an import the console guesses it from the address (ADR 0019).
    settings["assistant"].pop("preset", None)
    if not a.require_zdr:
        del settings["assistant"]["require_zdr"]
    b = preferences.backup
    if (b.interval_hours, b.keep) != (ExportedBackup().interval_hours, ExportedBackup().keep):
        # Only when changed: an older server refuses unknown fields.
        settings["backup"] = {"interval_hours": b.interval_hours, "keep": b.keep}
    document: dict[str, Any] = {"version": FORMAT_VERSION, "settings": settings}
    if preferences.zones:
        document["zones"] = [
            z.model_dump(mode="json", exclude_none=True) for z in preferences.zones
        ]
    if preferences.scenarios:
        # Only when there are some: an older server refuses unknown fields.
        document["scenarios"] = [
            s.model_dump(mode="json", exclude_none=True) for s in preferences.scenarios
        ]
    document |= {
        "sources": [
            s.model_dump(mode="json", exclude_defaults=True)
            for s in preferences.sources
            if s.name not in skip
        ],
    }
    left_out = sorted(s.name for s in preferences.sources if s.name in skip)
    note = f"# Left out, declared in nexus.yaml: {', '.join(left_out)}\n" if left_out else ""
    return HEADER + note + yaml.safe_dump(document, sort_keys=False, allow_unicode=True)


def _messages(exc: ValidationError, limit: int = 10) -> list[str]:
    out = []
    for e in exc.errors()[:limit]:
        where = ".".join(str(part) for part in e["loc"])
        out.append(f"{where}: {e['msg']}" if where else str(e["msg"]))
    return out


def read_document(text: str) -> NexusConfig:
    """Parse and validate an import. Raises ``InvalidDocumentError``."""
    try:
        data = parse_document(text)
    except ValueError as exc:
        raise InvalidDocumentError([str(exc)]) from None
    if not isinstance(data, dict):
        raise InvalidDocumentError(["the document must be a mapping with `sources`"])
    try:
        return NexusConfig.model_validate(data)
    except ValidationError as exc:
        raise InvalidDocumentError(_messages(exc)) from None


@dataclass
class ImportPlan:
    preferences: Preferences
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    settings: list[str] = field(default_factory=list)
    """Readable changes of settings, e.g. ``demo: on → off``."""
    notes: list[str] = field(default_factory=list)
    drop_key: bool = False
    """The stored API key belongs to another provider or address: remove it."""

    def summary(self) -> str:
        parts = [f"+{len(self.added)} ~{len(self.changed)} -{len(self.removed)} sources"]
        if self.settings:
            parts.append("settings: " + ", ".join(self.settings))
        return "; ".join(parts)


def _on(value: bool | None) -> str:
    return "default" if value is None else "on" if value else "off"


def plan_import(
    current: Preferences,
    document: NexusConfig,
    mode: Mode,
    *,
    reserved: set[str],
    pinned_demo: bool = False,
    pinned_assistant: bool = False,
    pinned_proxy: bool = False,
    pinned_backup: bool = False,
    pinned_ai: bool = False,
) -> ImportPlan:
    """The settings after the import, and what changes. Raises ``InvalidDocumentError``."""
    if clash := sorted(reserved & {s.name for s in document.sources}):
        raise InvalidDocumentError(
            [f"source names already used by the server (demo or nexus.yaml): {', '.join(clash)}"]
        )
    before = {s.name: s for s in current.sources}
    incoming = {s.name: s for s in document.sources}
    if mode == "replace":
        sources = list(document.sources)
    else:
        sources = [incoming.get(s.name, s) for s in current.sources]
        sources += [s for s in document.sources if s.name not in before]
    plan = ImportPlan(preferences=current)
    for name, source in incoming.items():
        if name not in before:
            plan.added.append(name)
        elif before[name] != source:
            plan.changed.append(name)
        else:
            plan.unchanged.append(name)
    if mode == "replace":
        plan.removed = [name for name in before if name not in incoming]

    exported = document.settings or ExportedSettings()
    update: dict[str, Any] = {"sources": sources, "onboarding_done": True}
    replace = mode == "replace"

    zones_before = {z.name: z for z in current.zones}
    zones_in = {z.name: z for z in document.zones}
    if replace:
        update["zones"] = list(document.zones)
    else:
        update["zones"] = [zones_in.get(z.name, z) for z in current.zones] + [
            z for z in document.zones if z.name not in zones_before
        ]
    new = [n for n in zones_in if n not in zones_before]
    changed = [n for n, z in zones_in.items() if n in zones_before and zones_before[n] != z]
    gone = [n for n in zones_before if n not in zones_in] if replace else []
    if new or changed or gone:
        plan.settings.append(f"zones: +{len(new)} ~{len(changed)} -{len(gone)}")

    before_s = {s.name: s for s in current.scenarios}
    in_s = {s.name: s for s in document.scenarios}
    if replace:
        update["scenarios"] = list(document.scenarios)
    else:
        update["scenarios"] = [in_s.get(s.name, s) for s in current.scenarios] + [
            s for s in document.scenarios if s.name not in before_s
        ]
    new_s = [n for n in in_s if n not in before_s]
    changed_s = [n for n, s in in_s.items() if n in before_s and before_s[n] != s]
    gone_s = [n for n in before_s if n not in in_s] if replace else []
    if new_s or changed_s or gone_s:
        plan.settings.append(f"scenarios: +{len(new_s)} ~{len(changed_s)} -{len(gone_s)}")

    demo = exported.demo if exported.demo is not None or replace else current.demo
    if demo != current.demo:
        if pinned_demo:
            plan.notes.append("demo: fixed by the server, not changed")
        else:
            update["demo"] = demo
            plan.settings.append(f"demo: {_on(current.demo)} → {_on(demo)}")

    proxy = (
        exported.behind_proxy
        if exported.behind_proxy is not None
        else (False if replace else current.behind_proxy)
    )
    if proxy != current.behind_proxy:
        if pinned_proxy:
            plan.notes.append("reverse proxy: fixed by the server, not changed")
        else:
            update["behind_proxy"] = proxy
            plan.settings.append(
                f"reverse proxy trusted: {_on(current.behind_proxy)} → {_on(proxy)}"
            )

    ai = (
        exported.ai_enabled
        if exported.ai_enabled is not None
        else (True if replace else current.ai_enabled)
    )
    if ai != current.ai_enabled:
        if pinned_ai:
            plan.notes.append("AI in the console: fixed by the server, not changed")
        else:
            update["ai_enabled"] = ai
            plan.settings.append(f"AI in the console: {_on(current.ai_enabled)} → {_on(ai)}")

    theme = (
        exported.theme_default
        if exported.theme_default is not None or replace
        else (current.theme_default)
    )
    if theme != current.theme_default:
        update["theme_default"] = theme
        plan.settings.append(
            f"theme: {current.theme_default or 'automatic'} → {theme or 'automatic'}"
        )

    notes = (
        exported.assistant_notes
        if exported.assistant_notes is not None or replace
        else current.assistant_notes
    )
    if notes != current.assistant_notes:
        update["assistant_notes"] = notes
        plan.settings.append(f"instructions for the assistant: {'set' if notes else 'removed'}")

    if exported.assistant is not None or replace:
        e = exported.assistant or ExportedAssistant()
        try:
            assistant = AssistantPreference(
                provider=e.provider,
                model=e.model,
                base_url=e.base_url,
                effort=e.effort,
                preset=e.preset,
                require_zdr=e.require_zdr,
            )
        except ValidationError as exc:
            raise InvalidDocumentError(
                [f"settings.assistant.{m}" for m in _messages(exc)]
            ) from None
        if assistant != current.assistant:
            if pinned_assistant:
                plan.notes.append("AI assistant: fixed by the server, not changed")
            else:
                update["assistant"] = assistant
                plan.settings.append(
                    f"AI assistant: {current.assistant.provider} → {assistant.provider}"
                )
                old = (current.assistant.provider, current.assistant.base_url)
                plan.drop_key = old != (assistant.provider, assistant.base_url)
        if assistant.provider != "none" and not pinned_assistant:
            plan.notes.append("enter the AI provider's API key again (it is never exported)")

    if exported.backup is not None or replace:
        wanted = exported.backup or ExportedBackup()
        if (wanted.interval_hours, wanted.keep) != (
            current.backup.interval_hours,
            current.backup.keep,
        ):
            if pinned_backup:
                plan.notes.append("database copies: fixed by the server, not changed")
            else:
                # The folder stays: it belongs to this machine.
                update["backup"] = current.backup.model_copy(
                    update={"interval_hours": wanted.interval_hours, "keep": wanted.keep}
                )
                plan.settings.append(
                    f"database copies: {every(current.backup.interval_hours)}, keep "
                    f"{current.backup.keep} → {every(wanted.interval_hours)}, keep {wanted.keep}"
                )

    try:
        plan.preferences = Preferences.model_validate({**current.model_dump(), **update})
    except ValidationError as exc:
        raise InvalidDocumentError(_messages(exc)) from None
    return plan
