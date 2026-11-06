"""Runtime configuration, read from environment variables prefixed with ``NEXUS3D_``."""

from functools import lru_cache
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from nexus3d.domain.addresses import console_address
from nexus3d.llm.openai_compatible import ZDR_HOSTS, validate_base_url


class Settings(BaseSettings):
    # Empty variables count as unset (e.g. `${VAR:-}` in a compose file).
    model_config = SettingsConfigDict(
        env_prefix="NEXUS3D_", env_file=".env", extra="ignore", env_ignore_empty=True
    )

    # Loopback by default: a topology console must never be exposed unintentionally.
    host: str = "127.0.0.1"
    port: int = 8000

    database_url: str = "sqlite:///data/nexus3d.db"

    secret_key: SecretStr | None = None
    """Encrypts secrets at rest (ADR 0022): base64 of 32 random bytes. Default: the
    key file ``secret.key`` next to the database, created at the first start."""
    secret_key_file: Path | None = None
    """A file holding the secret key (e.g. a Docker secret) instead of the variable."""
    secret_key_old: SecretStr | None = None
    """Previous keys (comma separated) during a rotation: secrets are sealed again with
    the current key at start."""

    metrics_token: SecretStr | None = None
    egress_lan: bool | None = None
    """Fixes Settings → Security → private networks (checks, channels, AI)."""
    egress_loopback: bool | None = None
    """Fixes Settings → Security → this machine (never Nexus3d's own port)."""
    api_docs: bool = False
    """Describe the API at ``/api/docs`` and ``/api/v1/openapi.json``, for signed-in
    administrators only. Off: no description is served at all."""
    """Bearer token for ``/api/v1/metrics`` (Prometheus); without it there are none."""
    backup_interval_hours: float = Field(default=24, ge=0)
    """Copy the SQLite database this often (0: never); see ``nexus3d.backup``."""
    backup_keep: int = Field(default=7, ge=1, le=365)
    """Copies kept; older ones are deleted."""
    backup_dir: Path | None = None
    """Where copies go; default ``backups/`` next to the database."""
    retention_investigations_days: int = Field(default=90, ge=0)
    """Investigations with their evidence and tool calls are kept this long (0: for
    ever, ADR 0030)."""
    retention_audit_days: int = Field(default=365, ge=0)
    """The audit log is kept this long (0: for ever)."""

    web_dir: Path | None = None
    """Built web console (``web/dist``) to serve at ``/``; the container image sets it."""
    config: Path | None = None
    """Source configuration file (``nexus.yaml``): the probes and Docker hosts to read."""
    demo: bool = True
    """Load the fictional demo scenario through the mock connector."""
    ai_enabled: bool = True
    """False: no AI anywhere in the console (ADR 0026). Set, it fixes the console's
    switch."""
    demo_scenario: str = "demo"
    simulation: bool = True
    """Offer fault simulation for the demo source (never affects real sources)."""
    sync_interval_seconds: int = Field(default=30, ge=5)
    self_test_target: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9.-]{1,253}:[0-9]{1,5}$|^\[[0-9A-Fa-f:]+\]:[0-9]{1,5}$"
    )
    """``host:port`` the self-test also tries when most checks fail at once, to tell
    whether Nexus3d itself is cut off (ADR 0029 addendum); e.g. the router's web port."""

    @field_validator("self_test_target")
    @classmethod
    def _port(cls, value: str | None) -> str | None:
        if value is not None and not 0 < int(value.rpartition(":")[2]) < 65536:
            raise ValueError("the port must be between 1 and 65535")
        return value

    @property
    def self_test_address(self) -> tuple[str, int] | None:
        if self.self_test_target is None:
            return None
        host, _, port = self.self_test_target.rpartition(":")
        return host.strip("[]"), int(port)

    forwarded_allow_ips: str | None = None
    """Reverse proxies whose ``X-Forwarded-For``/``-Proto`` headers are trusted (comma
    separated, or ``*`` when the port is reachable only through the proxy). Needed behind
    a proxy so sign-in throttling sees client addresses, not the proxy's."""
    allowed_origins: list[str] = []
    """Extra origins (e.g. ``https://nexus.example``) allowed to make changes, for reverse
    proxies that rewrite the Host header. Same-origin requests are always allowed."""
    diagnosis_max_tool_calls: int = Field(default=20, ge=1, le=20)
    """Tool calls per diagnosis run (hard limit 20)."""
    diagnosis_max_seconds: float = Field(default=90, gt=0, le=90)
    """Run time per diagnosis (hard limit 90 s)."""
    require_2fa_admins: bool = False
    """Administrators must set up a second factor (ADR 0021); fixed, not changeable in
    the console."""
    webauthn_rp_id: str | None = None
    """Host name passkeys are bound to; default: the host the console is served from."""
    alert_webhook_hosts: list[str] = []
    """Hosts (``name`` or ``name:port``) of Slack-compatible servers on the operator's
    own network (Mattermost, Rocket.Chat) that alert channels may send to, also over
    plain HTTP (ADR 0023). Discord, Slack and Telegram need nothing here."""
    forward_auth_header: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{1,64}$")
    """The header a sign-in portal sends the user name in (e.g. ``Remote-User``);
    trusted only together with ``forward_auth_secret`` (ADR 0033)."""
    forward_auth_secret: SecretStr | None = None
    """Sent by the proxy as ``X-Nexus3d-Proxy-Secret`` with every request it forwards;
    at least 32 characters."""
    oidc_issuer: str | None = None
    """Single sign-on with OpenID Connect (ADR 0033): the provider's issuer URL (https).
    Needs ``oidc_client_id``, ``oidc_client_secret`` and ``public_url``."""
    oidc_client_id: str | None = Field(default=None, max_length=200)
    oidc_client_secret: SecretStr | None = None
    oidc_name: str = Field(default="single sign-on", min_length=1, max_length=40)
    """Shown on the sign-in button: "Sign in with <name>"."""
    update_check: bool | None = None
    """Ask GitHub once a day for a newer release (ADR 0032). Set, it fixes the console's
    switch; unset, administrators choose (default off)."""
    public_url: str | None = None
    """The console's address as people open it (``https://nexus.example``): alert
    messages then link to the incident. Set by the operator only; nothing from the
    infrastructure becomes part of a link."""
    agent_url: str | None = None
    """The address servers reach the console at (``https://nexus3d.tailnet.ts.net``),
    shown in the agent's command; set, it fixes Settings → Servers. Unset, the address
    the page is open at."""
    alert_interval_seconds: float = Field(default=15, ge=0.2, le=300)
    """How often alerts are evaluated besides after every sync."""
    cookie_secure: bool = False
    """Mark the session cookie Secure. Enable when served over HTTPS (recommended)."""
    setup_token: str | None = Field(default=None, min_length=16)
    """Preset the one-time setup token (automation, tests). Otherwise one is generated
    and printed to the log while no account exists."""

    # --- AI assistant for investigations (ADR 0005, ADR 0012). Off by default. ---
    llm_provider: Literal["none", "anthropic", "openai-compatible"] = "none"
    """Who writes the investigation report. ``none``: the rule-based report only and
    nothing leaves the host."""
    llm_model: str | None = None
    """Model name. Default for ``anthropic``: claude-opus-5-5. Required for
    ``openai-compatible``."""
    llm_api_key: SecretStr | None = None
    llm_base_url: str | None = None
    """``openai-compatible`` only, e.g. ``http://127.0.0.1:11434/v1`` for Ollama."""
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] | None = "high"
    """``anthropic`` only: reasoning effort."""
    llm_require_zdr: bool = False
    """OpenRouter only: route requests only to endpoints without data retention."""
    llm_refusal_fallback: bool = True
    """``anthropic`` only: retry a request declined by a safety classifier on
    Anthropic's recommended fallback model (supported models only)."""
    llm_max_turns: int = Field(default=8, ge=1, le=8)
    """Model responses per investigation (hard limit 8)."""
    llm_max_seconds: float = Field(default=180, gt=0, le=240)
    """Time for the AI stage of one investigation (hard limit 240 s)."""
    llm_max_output_tokens: int = Field(default=16000, ge=1024, le=32000)

    @model_validator(mode="after")
    def _check_forward_auth(self) -> Self:
        if (self.forward_auth_header is None) != (self.forward_auth_secret is None):
            raise ValueError(
                "NEXUS3D_FORWARD_AUTH_HEADER and NEXUS3D_FORWARD_AUTH_SECRET go together"
            )
        secret = self.forward_auth_secret.get_secret_value() if self.forward_auth_secret else ""
        if self.forward_auth_secret is not None and (
            len(secret) < 32 or any(ord(c) <= 0x20 or ord(c) >= 0x7F for c in secret)
        ):
            raise ValueError(
                "NEXUS3D_FORWARD_AUTH_SECRET needs at least 32 printable ASCII characters"
            )
        if (self.forward_auth_header or "").lower() in {
            "cookie", "authorization", "host", "x-nexus3d-proxy-secret", "x-csrf-token",
        }:  # fmt: skip
            raise ValueError("NEXUS3D_FORWARD_AUTH_HEADER cannot be that header")
        return self

    @model_validator(mode="after")
    def _check_oidc(self) -> Self:
        given = [self.oidc_issuer, self.oidc_client_id, self.oidc_client_secret]
        if any(v is not None for v in given) and not all(v is not None for v in given):
            raise ValueError(
                "NEXUS3D_OIDC_ISSUER, NEXUS3D_OIDC_CLIENT_ID and NEXUS3D_OIDC_CLIENT_SECRET "
                "go together"
            )
        if self.oidc_issuer is None:
            return self
        parts = urlsplit(self.oidc_issuer)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
            or any(ord(c) <= 0x20 or ord(c) >= 0x7F for c in self.oidc_issuer)
        ):
            raise ValueError("NEXUS3D_OIDC_ISSUER must be an https address without ? or #")
        if not self.public_url:
            raise ValueError("single sign-on needs NEXUS3D_PUBLIC_URL (for the return address)")
        if any(ord(c) < 0x20 or ord(c) == 0x7F for c in self.oidc_name):
            raise ValueError("NEXUS3D_OIDC_NAME takes plain text")
        return self

    @model_validator(mode="after")
    def _check_public_url(self) -> Self:
        if self.public_url is not None:
            try:
                self.public_url = console_address(self.public_url, path=True)
            except ValueError as exc:
                raise ValueError(f"NEXUS3D_PUBLIC_URL {exc}") from None
        if self.agent_url is not None:
            try:
                self.agent_url = console_address(self.agent_url)
            except ValueError as exc:
                raise ValueError(f"NEXUS3D_AGENT_URL {exc}") from None
        return self

    @model_validator(mode="after")
    def _check_llm(self) -> Self:
        if self.llm_provider == "anthropic" and self.llm_api_key is None:
            raise ValueError("NEXUS3D_LLM_API_KEY is required for the anthropic provider")
        if self.llm_provider == "openai-compatible":
            if not self.llm_base_url or not self.llm_model:
                raise ValueError(
                    "NEXUS3D_LLM_BASE_URL and NEXUS3D_LLM_MODEL are required for the "
                    "openai-compatible provider"
                )
            validate_base_url(self.llm_base_url)
        if self.llm_require_zdr and (
            self.llm_provider != "openai-compatible"
            or urlsplit(self.llm_base_url or "").hostname not in ZDR_HOSTS
        ):
            raise ValueError("NEXUS3D_LLM_REQUIRE_ZDR works only with OpenRouter")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
