"""Shared domain vocabulary.

Pure types with no dependencies on other Nexus3d packages, so that every module,
including connectors, can use the same terms.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

AttributeValue = str | int | float | bool
"""Allowed value types for descriptive resource attributes."""


class ResourceType(StrEnum):
    HOST = "host"
    VM = "vm"
    CONTAINER = "container"
    SERVICE = "service"
    WEBSITE = "website"
    DATABASE = "database"
    PROXY = "proxy"
    NETWORK = "network"
    DNS_RECORD = "dns_record"
    CERTIFICATE = "certificate"
    DEVICE = "device"
    """Router, switch, NAS, access point, printer: declared by hand (ADR 0016)."""


class Status(StrEnum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    DOWN = "down"
    UNKNOWN = "unknown"
    NONE = "none"
    """Has no status by nature and no check of its own (a network): neither healthy nor
    unknown; not counted, never alerted on."""
    MISCONFIGURED = "misconfigured"
    """Its check is not run: the egress rules refuse its target (ADR 0035). Not counted,
    never alerted on, no incident; until the target is changed or allowed."""


class RelationType(StrEnum):
    """Typed edge ``from -> to``.

    For every type except ``member_of``, ``from`` depends on ``to``: a failure of
    ``to`` can affect ``from``.
    """

    DEPENDS_ON = "depends_on"
    """Generic dependency."""
    RUNS_ON = "runs_on"
    """``from`` (workload) is hosted on ``to`` (host or VM)."""
    ROUTES_TO = "routes_to"
    """``from`` (proxy, DNS record, website) forwards traffic to ``to``."""
    CONNECTS_TO = "connects_to"
    """``from`` opens connections to ``to`` (e.g. an app to its database)."""
    MEMBER_OF = "member_of"
    """``from`` belongs to the group ``to`` (e.g. a network). Informational."""


class RelationOrigin(StrEnum):
    DISCOVERED = "discovered"
    """Reported by a connector."""
    DECLARED = "declared"
    """Declared by the user in configuration."""


class Capability(StrEnum):
    SYNC_RESOURCES = "sync_resources"
    GET_STATUS = "get_status"
    DISCOVER_RELATIONS = "discover_relations"
    QUERY_METRICS = "query_metrics"
    QUERY_LOGS = "query_logs"


class SyncErrorCode(StrEnum):
    """Why a source sync failed. Deliberately coarse: raw error messages can contain
    credentials, hostnames or response bodies and are only written to server logs."""

    UNREACHABLE = "unreachable"
    TIMEOUT = "timeout"
    AUTH = "auth"
    UNSUPPORTED = "unsupported"
    INVALID_DATA = "invalid_data"
    INTERNAL = "internal"
    TLS = "tls"
    """The certificate was refused or the TLS handshake failed (not "unreachable")."""


class IncidentState(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"


class MemberRole(StrEnum):
    SUSPECTED_ORIGIN = "suspected_origin"
    """Most upstream failing resource of the incident, by topology alone.
    A heuristic, not a diagnosis."""
    AFFECTED = "affected"


SIMULATION_SIGNAL = "simulation"
"""The status signal of a rehearsal (ADR 0028): laid over a resource by the console,
never reported by a source."""


class EventKind(StrEnum):
    STATUS_CHANGED = "status_changed"
    INCIDENT_OPENED = "incident_opened"
    INCIDENT_UPDATED = "incident_updated"
    INCIDENT_RESOLVED = "incident_resolved"
    INCIDENT_REOPENED = "incident_reopened"
    """A failure back within minutes of its incident's end continues it (ADR 0029)."""
    SYNC_FAILED = "sync_failed"
    SYNC_RECOVERED = "sync_recovered"
    SIMULATION_STARTED = "simulation_started"
    SIMULATION_STOPPED = "simulation_stopped"


def propagates(relation: RelationType) -> bool:
    """Whether a failure of a relation's ``to`` end can affect its ``from`` end."""
    return relation is not RelationType.MEMBER_OF


class Role(StrEnum):
    """What an account may do (ADR 0020); each role includes the ones before it."""

    VIEWER = "viewer"
    OPERATOR = "operator"
    ADMIN = "admin"

    @property
    def rank(self) -> int:
        return list(Role).index(self)

    def includes(self, other: "Role") -> bool:
        return self.rank >= other.rank


class AuditAction(StrEnum):
    SETUP_COMPLETED = "setup_completed"
    LOGIN = "login"
    LOGOUT = "logout"
    ACCOUNT_CHANGED = "account_changed"
    """Created, invited, role, groups, disabled, deleted, password, sessions."""
    GROUP_CHANGED = "group_changed"
    SECOND_FACTOR = "second_factor"
    """Set up, used, removed or reset: TOTP, recovery codes, passkeys."""
    SIMULATION_CHANGED = "simulation_changed"
    DIAGNOSIS_STARTED = "diagnosis_started"
    DIAGNOSIS_FINISHED = "diagnosis_finished"
    DIAGNOSIS_CANCELLED = "diagnosis_cancelled"
    TOOL_CALL = "tool_call"
    SETTINGS_CHANGED = "settings_changed"
    SETTINGS_EXPORTED = "settings_exported"
    ALERTS_CHANGED = "alerts_changed"
    """Alert channels and rules created, changed, tested or deleted (ADR 0023)."""
    ALERT_ACKNOWLEDGED = "alert_acknowledged"
    SILENCE_CHANGED = "silence_changed"
    """A zone or resource muted, or the silence ended early."""
    PROPOSAL = "proposal"
    """An inventory proposal asked for, applied or undone (ADR 0024)."""
    AGENT_CHANGED = "agent_changed"
    """A server added, given a join token, enrolled, revoked or removed (ADR 0025)."""
    CHAT = "chat"
    """A question to the assistant answered or failed, with its cost (ADR 0026)."""
    RETENTION = "retention"
    """Old investigations, audit entries or history removed as kept (ADR 0030)."""


class AuditOutcome(StrEnum):
    SUCCESS = "success"
    DENIED = "denied"
    """Refused by a rule: bad credentials, invalid arguments, out of scope, budget."""
    FAILED = "failed"
    """Allowed, but failed while running."""


class ToolOutcome(StrEnum):
    SUCCESS = "success"
    DENIED = "denied"
    """Refused before running: unknown tool, invalid arguments, out of scope, budget."""
    FAILED = "failed"
    """Allowed, but failed: unsupported by the source, timeout, error."""


class RunState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Verdict(StrEnum):
    IDENTIFIED = "identified"
    """One cause explains all failures and is corroborated by independent evidence."""
    PROBABLE = "probable"
    """A most likely cause, but not fully corroborated or not explaining everything."""
    INCONCLUSIVE = "inconclusive"
    """No cause can be named from the available evidence (or nothing is wrong)."""


class Confidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class TargetKind(StrEnum):
    RESOURCE = "resource"
    INCIDENT = "incident"


class FindingKind(StrEnum):
    FACT = "fact"
    """Observed; must cite evidence."""
    HYPOTHESIS = "hypothesis"
    """Inferred; may cite evidence that supports it."""


@dataclass(frozen=True, slots=True)
class Load:
    """What a resource uses right now, as its source measured it (ADR 0018: only where
    a source reports it, never made up)."""

    at: datetime
    cpu: float | None = None
    """CPU cores in use (1.0: one core fully busy)."""
    cpus: int | None = None
    """Cores it may use, as its source tells: a Docker container's host (Docker's stats
    carry no limit of its own), a Proxmox guest's own vCPUs, a node's cores."""
    memory: int | None = None
    """Bytes in use."""
    memory_limit: int | None = None
    """The limit its source reports: a container's own, or its host's memory without
    one (as ``docker stats`` shows it)."""


@dataclass(frozen=True, slots=True)
class CheckRecord:
    """One check as it ran: for the details ("last checks"), kept in memory only."""

    at: datetime
    signal: str
    status: Status
    detail: str | None
    milliseconds: int
    retried: bool
