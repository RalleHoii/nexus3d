"""Checking a proposal like clicks (ADR 0024): each operation is applied to a copy of
the settings, validated in full and checked against the user's area; what fails is
refused with the reason. Discovered resources are never changed: relations start only
at resources declared by hand, and only those can be moved."""

import ipaddress
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from nexus3d.config import HttpCheck, ManualResource, ManualSourceConfig, TcpCheck, ZoneConfig
from nexus3d.domain import ResourceType
from nexus3d.preferences.store import Preferences
from nexus3d.proposals.ask import OPERATIONS, RELATION_TYPES

FIELDS: dict[str, set[str]] = {
    "add_zone": {"name", "parent", "description"},
    "add_resource": {
        "name",
        "type",
        "zone",
        "address",
        "tags",
        "runs_on",
        "depends_on",
        "connects_to",
        "member_of",
    },
    "add_relation": {"from", "type", "to"},
    "move_resource": {"name", "zone"},
}
ALL_FIELDS = set().union(*FIELDS.values()) | {"op"}
_HOST_PORT = re.compile(r"^\[?([A-Za-z0-9.:-]+?)\]?:(\d{1,5})$")


@dataclass(frozen=True, slots=True)
class Existing:
    """A resource the user can see."""

    ref: str
    name: str
    reference: str
    """``<source>/<external id>``, how a hand resource refers to it."""
    hand: tuple[str, str] | None
    """(source, name) when it is declared by hand in the console's inventory."""


@dataclass(slots=True)
class Checked:
    op: dict[str, Any]
    """The operation as the model sent it (only known fields)."""
    accepted: bool
    label: str
    reason: str | None = None
    notes: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Added:
    """What applying added or changed, so it can be undone."""

    zones: list[str] = field(default_factory=list)
    resources: list[tuple[str, str]] = field(default_factory=list)
    relations: list[tuple[str, str, str, str]] = field(default_factory=list)
    moves: list[tuple[str, str, str | None, str | None]] = field(default_factory=list)
    created_source: str | None = None


@dataclass(slots=True)
class Outcome:
    checked: list[Checked]
    preferences: Preferences
    added: Added


class Refused(ValueError):
    """An operation that cannot be applied, and why (plain words for the preview)."""


def _text(value: Any, limit: int = 200) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise Refused("a field has the wrong kind of value")
    value = value.strip()
    return value[:limit] if value else None


def _list(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise Refused("a list field has the wrong kind of value")
    return [v.strip() for v in value if v.strip()][:50]


def _in_description(address: str, description: str) -> bool:
    """The address as written by the person: the URL (with or without a trailing
    slash), or host:port, appears in the description as a whole word, ignoring the
    case of ASCII letters only (``http://192.0.2.1`` is not in ``http://192.0.2.10``).
    Only ASCII addresses count: a look-alike letter (a dotless i, U+0131) would name
    another host."""
    candidate = address.strip().rstrip("/")
    if not candidate or not candidate.isascii():
        return False
    pattern = r"(?<![\w.:/@-])" + re.escape(candidate) + r"/?(?![\w:/@%?#-]|\.\w)"
    return re.search(pattern, description, re.IGNORECASE | re.ASCII) is not None


def address_check(address: str) -> HttpCheck | TcpCheck:
    """A check from an address: a URL is checked over HTTP, host:port over TCP."""
    if address.lower().startswith(("http://", "https://")):
        return HttpCheck(kind="http", url=address)
    match = _HOST_PORT.match(address)
    if not match:
        raise ValueError("not a URL or host:port")
    host, port = match.group(1), int(match.group(2))
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if ":" in host:
            raise ValueError("not a URL or host:port") from None
    return TcpCheck(kind="tcp", host=host, port=port)


RELATION_WORDS = (
    ("runs_on", "runs on"),
    ("depends_on", "needs"),
    ("connects_to", "connected to"),
    ("member_of", "member of"),
)


def _check_address(check: HttpCheck | TcpCheck) -> str:
    return check.url if isinstance(check, HttpCheck) else f"{check.host}:{check.port}"


def _label(op: dict[str, Any], names: Mapping[str, str]) -> str:
    """The operation in words, existing resources by their name (not their ref)."""

    def word(key: str, default: str = "", *, ref: bool = False) -> str:
        value = op.get(key)
        if not isinstance(value, str) or not value:
            return default
        return (names.get(value.lower(), value) if ref else value)[:80]

    kind = op.get("op")
    if kind == "add_zone":
        parent = word("parent")
        return f"New zone {word('name')}" + (f" inside {parent}" if parent else "")
    if kind == "add_resource":
        zone = word("zone")
        return f"New {word('type', 'resource')} {word('name')}" + (f" in {zone}" if zone else "")
    if kind == "add_relation":
        verb = word("type", "depends_on").replace("_", " ")
        return f"{word('from', ref=True)} {verb} {word('to', ref=True)}"
    if kind == "move_resource":
        return f"Move {word('name', ref=True)} to {word('zone', 'no zone')}"
    return "Unknown operation"


class _Work:
    def __init__(
        self,
        preferences: Preferences,
        description: str,
        existing: Sequence[Existing],
        writable: Sequence[str],
        new_source: str,
        guard: Callable[[Preferences, Preferences], str | None],
        taken_zones: Collection[str],
    ) -> None:
        self.p = preferences
        self.taken_zones = set(taken_zones)
        self.detail = ""
        """More for the label once an operation went through (what it writes)."""
        self.description = description
        self.by_ref = {e.ref.lower(): e for e in existing}
        self.writable = set(writable)
        target = next((s for s in preferences.sources if s.name in self.writable), None)
        self.target = target.name if target else new_source
        self.guard = guard
        self.added = Added()
        self.proposed: set[str] = set()

    # --- the console's inventory ---

    def _source(self, p: Preferences, name: str) -> ManualSourceConfig | None:
        found = next((s for s in p.sources if s.name == name), None)
        return found if isinstance(found, ManualSourceConfig) else None

    def _with(self, p: Preferences, source: ManualSourceConfig) -> Preferences:
        sources = [source if s.name == source.name else s for s in p.sources]
        if all(s.name != source.name for s in p.sources):
            sources.append(source)
        return p.model_copy(update={"sources": sources})

    def name(self, word: str) -> str:
        """A ref as the name the user knows."""
        found = self.by_ref.get(word.lower())
        return (found.name if found else word)[:80]

    def shown(self, word: str) -> str:
        """A ref as the name the user knows, quoted, for reasons in the preview."""
        return repr(self.name(word))

    def _hand(self, word: str) -> tuple[str, str] | None:
        """A resource declared by hand: an existing one (by ref or name) or one this
        proposal adds."""
        found = self.by_ref.get(word.lower())
        if found is not None:
            return found.hand
        if word in self.proposed:
            return (self.target, word)
        for e in self.by_ref.values():
            if e.hand and e.name == word:
                return e.hand
        return None

    def _reference(self, word: str, source: str) -> str:
        """How a hand resource in ``source`` refers to ``word`` (a ref or a name)."""
        found = self.by_ref.get(word.lower())
        if found is not None:
            if found.hand and found.hand[0] == source:
                return found.hand[1]
            return found.reference
        if word in self.proposed:
            return word if source == self.target else f"{self.target}/{word}"
        named = [e for e in self.by_ref.values() if e.name == word]
        if len(named) == 1:
            return self._reference(named[0].ref, source)
        raise Refused(f"no resource {word[:80]!r}" if not named else f"{word[:80]!r} is ambiguous")

    # --- operations ---

    def add_zone(self, op: dict[str, Any], notes: list[str]) -> Preferences:
        name = _text(op.get("name"), 100)
        if not name:
            raise Refused("a zone needs a name")
        if name in {z.name for z in self.p.zones} | self.taken_zones:
            raise Refused(f"zone {name[:80]!r} exists already")
        zone = ZoneConfig(
            name=name,
            parent=_text(op.get("parent"), 100),
            description=_text(op.get("description"), 200),
        )
        self.added.zones.append(name)
        return self.p.model_copy(update={"zones": [*self.p.zones, zone]})

    def add_resource(self, op: dict[str, Any], notes: list[str]) -> Preferences:
        name = _text(op.get("name"), 200)
        if not name:
            raise Refused("a resource needs a name")
        kind = _text(op.get("type"), 40) or "device"
        if kind not in {t.value for t in ResourceType}:
            raise Refused(f"unknown type {kind[:40]!r}")
        source = self._source(self.p, self.target) or ManualSourceConfig(
            kind="manual", name=self.target
        )
        if name in {r.name for r in source.resources}:
            raise Refused(f"{name[:80]!r} exists already")
        check = None
        if address := _text(op.get("address"), 300):
            if not _in_description(address, self.description):
                notes.append(f"Address {address!r} is not in your description: left out.")
            else:
                try:
                    check = address_check(address)
                except (ValueError, ValidationError):
                    notes.append(f"Address {address!r} is not a URL or host:port: left out.")
        self.proposed.add(name)
        runs_on = _text(op.get("runs_on"))
        resource = ManualResource(
            name=name,
            type=ResourceType(kind),
            zone=_text(op.get("zone"), 100),
            check=check,
            tags=_list(op.get("tags"))[:10],
            runs_on=self._reference(runs_on, self.target) if runs_on else None,
            depends_on=[self._reference(r, self.target) for r in _list(op.get("depends_on"))],
            connects_to=[self._reference(r, self.target) for r in _list(op.get("connects_to"))],
            member_of=[self._reference(r, self.target) for r in _list(op.get("member_of"))],
        )
        parts = [f"checked at {_check_address(check)}"] if check else []
        for key, verb in RELATION_WORDS:
            words = _list(op.get(key)) if key != "runs_on" else ([runs_on] if runs_on else [])
            if words:
                parts.append(f"{verb} {', '.join(self.name(w) for w in words)}")
        if resource.tags:
            parts.append(f"tags {', '.join(resource.tags)}")
        self.detail = "".join(f" · {part}" for part in parts)
        if self._source(self.p, self.target) is None:
            self.added.created_source = self.target
        self.added.resources.append((self.target, name))
        return self._with(
            self.p, source.model_copy(update={"resources": [*source.resources, resource]})
        )

    def add_relation(self, op: dict[str, Any], notes: list[str]) -> Preferences:
        start, kind, end = _text(op.get("from")), _text(op.get("type"), 20), _text(op.get("to"))
        if not start or not end:
            raise Refused("a relation needs both ends")
        if kind not in RELATION_TYPES:
            raise Refused(f"unknown relation {(kind or '')[:20]!r}")
        hand = self._hand(start)
        if hand is None:
            raise Refused(
                f"{self.shown(start)} is not declared by hand: relations start only there"
            )
        source = self._source(self.p, hand[0])
        resource = (
            next((r for r in source.resources if r.name == hand[1]), None) if source else None
        )
        if source is None or resource is None:
            raise Refused(
                f"{self.shown(start)} is not declared by hand: relations start only there"
            )
        ref = self._reference(end, hand[0])
        if ref in (hand[1], f"{hand[0]}/{hand[1]}"):
            raise Refused("a resource cannot depend on itself")
        if kind == "runs_on":
            if resource.runs_on and resource.runs_on != ref:
                raise Refused(f"{self.shown(start)} already runs on another resource")
            if resource.runs_on == ref:
                raise Refused("this relation exists already")
            changed = resource.model_copy(update={"runs_on": ref})
        else:
            values = list(getattr(resource, kind))
            if ref in values:
                raise Refused("this relation exists already")
            changed = resource.model_copy(update={kind: [*values, ref]})
        self.added.relations.append((hand[0], hand[1], kind, ref))
        resources = [changed if r.name == hand[1] else r for r in source.resources]
        return self._with(self.p, source.model_copy(update={"resources": resources}))

    def move_resource(self, op: dict[str, Any], notes: list[str]) -> Preferences:
        name = _text(op.get("name"))
        if not name:
            raise Refused("which resource?")
        hand = self._hand(name)
        if hand is None:
            raise Refused(
                f"{self.shown(name)} is not declared by hand: discovered resources are not changed"
            )
        source = self._source(self.p, hand[0])
        resource = (
            next((r for r in source.resources if r.name == hand[1]), None) if source else None
        )
        if source is None or resource is None:
            raise Refused(f"{self.shown(name)} is not declared by hand")
        zone = _text(op.get("zone"), 100)
        self.added.moves.append((hand[0], hand[1], resource.zone, zone))
        resources = [
            resource.model_copy(update={"zone": zone}) if r.name == hand[1] else r
            for r in source.resources
        ]
        return self._with(self.p, source.model_copy(update={"resources": resources}))


def check(
    operations: Sequence[Any],
    *,
    description: str,
    preferences: Preferences,
    existing: Sequence[Existing],
    writable: Sequence[str],
    new_source: str,
    guard: Callable[[Preferences, Preferences], str | None] = lambda _a, _b: None,
    taken_zones: Collection[str] = (),
) -> Outcome:
    """Every operation in order: accepted (applied to the copy) or refused, why.
    ``writable``: the console's own sources declared by hand; ``new_source``: the name
    for one if there is none; ``guard``: the user's area (a reason, or None);
    ``taken_zones``: zone names a new zone may not have (in use, for a scoped user)."""
    work = _Work(preferences, description, existing, writable, new_source, guard, taken_zones)
    names = {e.ref.lower(): e.name for e in existing}
    checked: list[Checked] = []
    for raw in operations:
        op: dict[str, Any] = (
            {k: v for k, v in raw.items() if k in ALL_FIELDS} if isinstance(raw, Mapping) else {}
        )
        notes: list[str] = []
        label = _label(op, names)
        try:
            if not isinstance(raw, Mapping) or op.get("op") not in OPERATIONS:
                raise Refused("not one of the known operations")
            if unknown := sorted(set(raw) - ALL_FIELDS):
                raise Refused(f"unknown field {unknown[0][:40]!r}")
            kind = str(op["op"])
            stray = [
                k for k in ALL_FIELDS - FIELDS[kind] - {"op"} if op.get(k) not in (None, [], "")
            ]
            if stray:
                raise Refused(f"{sorted(stray)[0]!r} does not belong to {kind}")
            before = work.p
            snapshot = (
                list(work.added.zones),
                list(work.added.resources),
                list(work.added.relations),
                list(work.added.moves),
                work.added.created_source,
                set(work.proposed),
            )
            try:
                candidate = getattr(work, kind)(op, notes)
                candidate = Preferences.model_validate_json(candidate.model_dump_json())
                if reason := guard(preferences, candidate):
                    raise Refused(reason)
            except (Refused, ValidationError, ValueError) as exc:
                work.p, work.detail = before, ""
                (
                    work.added.zones,
                    work.added.resources,
                    work.added.relations,
                    work.added.moves,
                    work.added.created_source,
                    work.proposed,
                ) = snapshot
                raise Refused(_reason(exc)) from None
            work.p = candidate
            label, work.detail = label + work.detail, ""
            checked.append(Checked(op=op, accepted=True, label=label, notes=notes))
        except Refused as exc:
            checked.append(
                Checked(op=op, accepted=False, label=label, reason=str(exc), notes=notes)
            )
    return Outcome(checked=checked, preferences=work.p, added=work.added)


def _reason(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        errors = exc.errors()
        if errors:
            where = ".".join(str(p) for p in errors[0]["loc"] if not isinstance(p, int))
            return f"{errors[0]['msg']} ({where})" if where else str(errors[0]["msg"])
        return "not valid"
    return str(exc)
