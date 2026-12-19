import type { components } from "./schema";

type Schemas = components["schemas"];
export type Health = Schemas["Health"];
export type Source = Schemas["SourceView"];
export type Resource = Schemas["ResourceView"];
export type ResourceDetail = Schemas["ResourceDetailView"];
export type Relation = Schemas["RelationView"];
export type Signal = Schemas["SignalView"];
export type Topology = Schemas["TopologyView"];
export type Status = Schemas["Status"];
export type ResourceType = Schemas["ResourceType"];
export type RelationType = Schemas["RelationType"];
export type Incident = Schemas["IncidentView"];
export type IncidentDetail = Schemas["IncidentDetailView"];
export type TimelineEvent = Schemas["EventView"];
export type EventPage = Schemas["EventPage"];
export type Simulation = Schemas["SimulationView"];
export type SessionInfo = Schemas["SessionView"];
export type AuditEvent = Schemas["AuditEventView"];
export type AuditPage = Schemas["AuditPage"];
export type Run = Schemas["RunView"];
export type RunDetail = Schemas["RunDetailView"];
export type Evidence = Schemas["EvidenceView"];
export type Report = Schemas["Report"];
export type TargetKind = Schemas["TargetKind"];
export type AssistantInfo = Schemas["AssistantInfo"];
export type AssistantTest = Schemas["AssistantTest"];
export type Appearance = Schemas["Appearance"];
export type ThemeName = NonNullable<Appearance["theme_default"]>;
export type ConsoleSettings = Schemas["SettingsView"];
export type ProbeSource = Schemas["ProbeSourceConfig"];
export type DockerSource = Schemas["DockerSourceConfig"];
export type ProxmoxSource = Schemas["ProxmoxSourceConfig"];
export type ManualSource = Schemas["ManualSourceConfig"];
export type ManualResource = Schemas["ManualResource"];
export type AgentSource = Schemas["AgentSourceConfig"];
export type SourceConfig = ProbeSource | DockerSource | AgentSource | ManualSource | ProxmoxSource;
export type AssistantUpdate = Schemas["AssistantUpdate"];
export type ImportPreview = Schemas["ImportPreview"];
export type ImportMode = Schemas["ImportRequest"]["mode"];
export type Endpoint = Schemas["EndpointConfig"];
export type ManualResult = Schemas["ManualResult"];
export type DeletedManual = Schemas["DeletedManualResource"];
export type RestoredManual = Schemas["RestoredManual"];
export type WebsiteResult = Schemas["WebsiteResult"];
export type DeletedWebsite = Schemas["DeletedWebsite"];
export type ManualResults = Schemas["ManualResults"];
export type RelationChange = Schemas["RelationChange"];
export type RelationResult = Schemas["RelationResult"];
export type BatchItem = Schemas["Item"];
export type BatchRequest = Schemas["BatchRequest"];
export type BatchResult = Schemas["BatchResult"];
export type BatchUndo = Schemas["BatchUndo"];
export type Zone = Schemas["ZoneView"];
export type ZoneConfig = Schemas["ZoneConfig"];
export type ZoneChange = Schemas["ZoneChange"];
export type DeletedZone = Schemas["DeletedZone"];
export type Role = Schemas["Role"];
export type Account = Schemas["AccountView"];
export type SecondFactors = Schemas["SecondFactors"];
export type TotpSetup = Schemas["TotpSetup"];
export type RecoveryCodes = Schemas["RecoveryCodes"];
export type AccountSession = Schemas["SessionInfo"];
export type User = Schemas["UserView"];
export type UserUpdate = Schemas["UserUpdate"];
export type Group = Schemas["GroupView"];
export type GroupInput = Schemas["GroupInput"];
export type Invitation = Schemas["InvitationView"];
export type InvitationCreated = Schemas["InvitationCreated"];
export type InvitationInput = Schemas["InvitationInput"];
export type InvitationInfo = Schemas["InvitationInfo"];
export type Alert = Schemas["AlertView"];
export type AlertChannel = Schemas["ChannelView"];
export type AlertChannelInput = Schemas["ChannelInput"];
export type AlertRule = Schemas["RuleView"];
export type AlertRuleInput = Schemas["RuleInput"];
export type AlertScope = Schemas["Scope"];
export type Silence = Schemas["SilenceView"];
export type SilenceInput = Schemas["SilenceInput"];
export type ChannelTest = Schemas["TestResult"];
export type Proposal = Schemas["ProposalView"];
export type Server = Schemas["ServerView"];
export type BackupStatus = Schemas["BackupStatus"];
export type UpdateStatus = Schemas["UpdateView"];
export type BackupUpdate = Schemas["BackupUpdate"];
export type Chat = Schemas["ChatView"];
export type ChatSummary = Schemas["ChatSummary"];
export type ChatMessage = Schemas["MessageView"];
export type ServerJoin = Schemas["JoinView"];
export type AgentAddress = Schemas["AgentAddress"];
export type ServerInput = Schemas["ServerInput"];
export type DiscoveryInput = Schemas["DiscoveryInput"];
export type WhatIf = Schemas["WhatIfView"];
export type Load = Schemas["LoadView"];
export type History = Schemas["HistoryView"];
export type Rehearsal = Schemas["RehearsalView"];
export type Scenario = Schemas["ScenarioConfig"];
export type ProposalOperation = Schemas["OperationView"];
/** WebAuthn options and answers travel as JSON (base64url for binary fields). */
export type WebAuthnJson = Record<string, unknown>;

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    /** The server's explanation (problem+json), shown as plain text. */
    readonly detail: string | null = null,
  ) {
    super(message);
  }
}

const NAME_RULE = "^[a-z0-9][a-z0-9-]{0,62}$";

/** The validator's words without its regular expressions. */
function readable(msg: string): string {
  if (!msg.startsWith("String should match pattern")) return msg;
  return msg.includes(`'${NAME_RULE}'`)
    ? "Use only lowercase letters, digits and dashes, starting with a letter or digit"
    : "Contains characters that are not allowed here";
}

async function problemDetail(response: Response): Promise<string | null> {
  if (!response.headers.get("content-type")?.includes("problem+json")) return null;
  try {
    const body = (await response.json()) as {
      detail?: string;
      errors?: { msg?: string; loc?: (string | number)[] }[];
    };
    const first = body.errors?.[0];
    if (!first?.msg) return body.detail ?? null;
    // e.g. ["body", "sources", 0, "probe", "endpoints", 1, "url"] -> "sources #1 › endpoints #2 › url"
    const where = (first.loc ?? [])
      .filter((part) => part !== "body" && part !== "probe" && part !== "docker")
      .map((part) => (typeof part === "number" ? `#${String(part + 1)}` : part))
      .join(" ")
      .replace(/ (?!#)/g, " › ");
    const message = readable(first.msg);
    return where ? `${message} (${where})` : message;
  } catch {
    return null;
  }
}

// CSRF token of the current session; sent with every state-changing request.
let csrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

async function request<T>(
  method: "GET" | "POST" | "PUT" | "DELETE",
  path: string,
  signal?: AbortSignal,
  body?: unknown,
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (method !== "GET" && csrfToken) headers["X-CSRF-Token"] = csrfToken;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {
    method,
    signal,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    throw new ApiError(
      response.status,
      `${method} ${path} failed: HTTP ${String(response.status)}`,
      await problemDetail(response),
    );
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  return request<T>("GET", path, signal);
}

/** null when the backend has simulation switched off (HTTP 404). */
async function getSimulation(signal?: AbortSignal): Promise<Simulation | null> {
  try {
    return await getJson<Simulation>("/api/v1/simulation", signal);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

/**
 * `/api/v1/inventory/{kind}/{source}/{name}`. The name is one encoded segment even with
 * slashes in it (websites): split into segments, "." and ".." parts would be resolved
 * by the browser and reach another resource.
 */
const managed = (kind: "manual" | "websites", source: string, name: string) =>
  `/api/v1/inventory/${kind}/${encodeURIComponent(source)}/${encodeURIComponent(name)}`;

const id = (value: string) => encodeURIComponent(value);

const fault = (name: string) => `/api/v1/simulation/faults/${encodeURIComponent(name)}`;

export const api = {
  health: (signal?: AbortSignal) => getJson<Health>("/api/v1/health", signal),
  sources: (signal?: AbortSignal) => getJson<Source[]>("/api/v1/sources", signal),
  topology: (signal?: AbortSignal) => getJson<Topology>("/api/v1/topology", signal),
  resource: (id: string, signal?: AbortSignal) =>
    getJson<ResourceDetail>(`/api/v1/resources/${encodeURIComponent(id)}`, signal),
  resourceChecks: (id: string, signal?: AbortSignal) =>
    getJson<Schemas["CheckView"][]>(`/api/v1/resources/${encodeURIComponent(id)}/checks`, signal),
  openIncidents: (signal?: AbortSignal) =>
    getJson<Incident[]>("/api/v1/incidents?state=open", signal),
  resolvedIncidents: (signal?: AbortSignal) =>
    getJson<Incident[]>("/api/v1/incidents?state=resolved&limit=30", signal),
  incident: (id: string, signal?: AbortSignal) =>
    getJson<IncidentDetail>(`/api/v1/incidents/${encodeURIComponent(id)}`, signal),
  events: (signal?: AbortSignal) => getJson<EventPage>("/api/v1/events?limit=100", signal),
  /** The page before `cursor` (a page's `next_cursor`). */
  olderEvents: (cursor: string, signal?: AbortSignal) =>
    getJson<EventPage>(`/api/v1/events?limit=100&cursor=${encodeURIComponent(cursor)}`, signal),
  simulation: getSimulation,
  activateFault: (name: string) => request<Simulation>("PUT", fault(name)),
  load: (signal?: AbortSignal) => getJson<{ items: Load[] }>("/api/v1/load", signal),
  history: (resourceId: string, signal?: AbortSignal) =>
    getJson<History>(`/api/v1/resources/${id(resourceId)}/history`, signal),
  // --- what if, rehearsals and scenarios (ADR 0028) ---
  whatIf: (resourceId: string) => request<WhatIf>("POST", `/api/v1/whatif/${id(resourceId)}`),
  rehearsal: (signal?: AbortSignal) => getJson<Rehearsal>("/api/v1/rehearsal", signal),
  rehearseFailure: (resourceId: string, minutes = 10) =>
    request<Rehearsal>("POST", `/api/v1/rehearsal/resource/${id(resourceId)}`, undefined, { minutes }),
  startScenario: (name: string) => request<Rehearsal>("POST", `/api/v1/rehearsal/scenarios/${id(name)}`),
  stopRehearsal: () => request<Rehearsal>("POST", "/api/v1/rehearsal/stop"),
  scenarios: (signal?: AbortSignal) => getJson<Scenario[]>("/api/v1/scenarios", signal),
  setScenarios: (scenarios: Scenario[]) => request<Scenario[]>("PUT", "/api/v1/scenarios", undefined, { scenarios }),
  deactivateFault: (name: string) => request<Simulation>("DELETE", fault(name)),
  clearFaults: () => request<Simulation>("DELETE", "/api/v1/simulation/faults"),
  session: (signal?: AbortSignal) => getJson<SessionInfo>("/api/v1/auth/session", signal),
  login: (username: string, password: string) =>
    request<SessionInfo>("POST", "/api/v1/auth/login", undefined, { username, password }),
  /** `token` null: create the first account while setup is open without one. */
  setup: (token: string | null, username: string, password: string) =>
    request<SessionInfo>("POST", "/api/v1/auth/setup", undefined, {
      ...(token ? { token } : {}),
      username,
      password,
    }),
  logout: () => request<SessionInfo>("POST", "/api/v1/auth/logout"),
  startDiagnosis: (targetKind: TargetKind, targetId: string, useAssistant: boolean) =>
    request<Run>("POST", "/api/v1/diagnoses", undefined, {
      target_kind: targetKind,
      target_id: targetId,
      use_assistant: useAssistant,
    }),
  assistant: (signal?: AbortSignal) =>
    getJson<AssistantInfo>("/api/v1/diagnoses/assistant", signal),
  diagnosis: (id: string, signal?: AbortSignal) =>
    getJson<RunDetail>(`/api/v1/diagnoses/${encodeURIComponent(id)}`, signal),
  diagnosesFor: (targetId: string, signal?: AbortSignal) =>
    getJson<Run[]>(`/api/v1/diagnoses?limit=5&target_id=${encodeURIComponent(targetId)}`, signal),
  cancelDiagnosis: (id: string) =>
    request<Run>("POST", `/api/v1/diagnoses/${encodeURIComponent(id)}/cancel`),
  settings: (signal?: AbortSignal) => getJson<ConsoleSettings>("/api/v1/settings", signal),
  setDemo: (enabled: boolean) =>
    request<ConsoleSettings>("PUT", "/api/v1/settings/demo", undefined, { enabled }),
  /** `revision` of the settings the list is based on: refused (409) if they changed since. */
  setSourceToken: (name: string, secret: string | null) =>
    request<ConsoleSettings>("PUT", `/api/v1/settings/sources/${id(name)}/token`, undefined, { secret }),
  setSources: (sources: SourceConfig[], revision: string) =>
    request<ConsoleSettings>("PUT", "/api/v1/settings/sources", undefined, { sources, revision }),
  setAssistant: (update: AssistantUpdate) =>
    request<ConsoleSettings>("PUT", "/api/v1/settings/assistant", undefined, update),
  setProxy: (behindProxy: boolean) =>
    request<ConsoleSettings>("PUT", "/api/v1/settings/proxy", undefined, {
      behind_proxy: behindProxy,
    }),
  /** The configuration as YAML (no secrets). */
  exportSettings: async (): Promise<string> => {
    const response = await fetch("/api/v1/settings/export", { headers: { Accept: "application/yaml" } });
    if (!response.ok) throw new ApiError(response.status, "export failed", await problemDetail(response));
    return response.text();
  },
  previewImport: (content: string, mode: ImportMode) =>
    request<ImportPreview>("POST", "/api/v1/settings/import/preview", undefined, { content, mode }),
  importSettings: (content: string, mode: ImportMode) =>
    request<ConsoleSettings>("POST", "/api/v1/settings/import", undefined, { content, mode }),
  setOnboarding: (done: boolean) =>
    request<ConsoleSettings>("PUT", "/api/v1/settings/onboarding", undefined, { done }),
  /** Resources declared by hand; `source` defaults to the console's inventory. */
  addManual: (resource: ManualResource, source?: string) =>
    request<ManualResult>("POST", "/api/v1/inventory/manual", undefined, {
      resource,
      ...(source ? { source } : {}),
    }),
  updateManual: (source: string, name: string, resource: ManualResource) =>
    request<ManualResult>("PUT", managed("manual", source, name), undefined, resource),
  deleteManual: (source: string, name: string) =>
    request<DeletedManual>("DELETE", managed("manual", source, name)),
  restoreManual: (deleted: DeletedManual) =>
    request<RestoredManual>("POST", "/api/v1/inventory/manual/restore", undefined, deleted),
  addWebsite: (url: string, name?: string, expectStatus: Endpoint["expect_status"] = []) =>
    request<WebsiteResult>("POST", "/api/v1/inventory/websites", undefined, {
      url,
      ...(name ? { name } : {}),
      ...(expectStatus.length ? { expect_status: expectStatus } : {}),
    }),
  updateWebsite: (source: string, name: string, endpoint: Endpoint) =>
    request<WebsiteResult>("PUT", managed("websites", source, name), undefined, endpoint),
  deleteWebsite: (source: string, name: string) =>
    request<DeletedWebsite>("DELETE", managed("websites", source, name)),
  restoreWebsite: (deleted: DeletedWebsite) =>
    request<WebsiteResult>("POST", "/api/v1/inventory/websites/restore", undefined, deleted),
  /** Several resources as one change (templates): all of them or none. */
  addManualMany: (resources: ManualResource[], source?: string) =>
    request<ManualResults>("POST", "/api/v1/inventory/manual/many", undefined, {
      resources,
      ...(source ? { source } : {}),
    }),
  addRelation: (change: RelationChange) =>
    request<RelationResult>("POST", "/api/v1/inventory/relations", undefined, change),
  removeRelation: (change: Omit<RelationChange, "position">) =>
    request<RelationResult>("DELETE", `/api/v1/inventory/relations?${new URLSearchParams(change).toString()}`),
  batch: (body: BatchRequest) => request<BatchResult>("POST", "/api/v1/inventory/batch", undefined, body),
  undoBatch: (undo: BatchUndo) =>
    request<BatchResult>("POST", "/api/v1/inventory/batch/undo", undefined, undo),
  zones: (signal?: AbortSignal) => getJson<Zone[]>("/api/v1/zones", signal),
  addZone: (zone: ZoneConfig) => request<ZoneConfig>("POST", "/api/v1/zones", undefined, zone),
  /** Zone names travel in the body and the query, never in the path. */
  updateZone: (name: string, zone: ZoneConfig) =>
    request<ZoneChange>("PUT", "/api/v1/zones", undefined, { name, zone }),
  deleteZone: (name: string, moveTo?: string) =>
    request<DeletedZone>(
      "DELETE",
      `/api/v1/zones?${new URLSearchParams({ name, ...(moveTo ? { move_to: moveTo } : {}) }).toString()}`,
    ),
  audit: (cursor: string | null, signal?: AbortSignal) =>
    getJson<AuditPage>(
      `/api/v1/audit?limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`,
      signal,
    ),
  // --- second sign-in step (ADR 0021) ---
  finishWithCode: (code: string) =>
    request<SessionInfo>("POST", "/api/v1/auth/mfa", undefined, { code }),
  finishWithRecoveryCode: (recoveryCode: string) =>
    request<SessionInfo>("POST", "/api/v1/auth/mfa", undefined, { recovery_code: recoveryCode }),
  passkeySignInOptions: () => request<WebAuthnJson>("POST", "/api/v1/auth/mfa/passkey/options"),
  finishWithPasskey: (credential: WebAuthnJson) =>
    request<SessionInfo>("POST", "/api/v1/auth/mfa/passkey", undefined, { credential }),
  // --- invitations, from the invited person's side (ADR 0020) ---
  /** A POST, so the token does not end up in access logs. */
  invitation: (token: string, signal?: AbortSignal) =>
    request<InvitationInfo>("POST", "/api/v1/auth/invitation", signal, { token }),
  acceptInvitation: (token: string, username: string, password: string) =>
    request<SessionInfo>("POST", "/api/v1/auth/invitation/accept", undefined, { token, username, password }),
  // --- one's own account ---
  account: (signal?: AbortSignal) => getJson<Account>("/api/v1/account", signal),
  unlinkSingleSignOn: () => request<undefined>("POST", "/api/v1/account/sso/unlink"),
  changePassword: (current: string, next: string) =>
    request<undefined>("PUT", "/api/v1/account/password", undefined, { current, new: next }),
  mySessions: (signal?: AbortSignal) => getJson<AccountSession[]>("/api/v1/account/sessions", signal),
  endMySession: (sessionId: string) => request<undefined>("DELETE", `/api/v1/account/sessions/${id(sessionId)}`),
  secondFactors: (signal?: AbortSignal) => getJson<SecondFactors>("/api/v1/account/second-factors", signal),
  setupTotp: () => request<TotpSetup>("POST", "/api/v1/account/totp/setup"),
  enableTotp: (code: string) => request<RecoveryCodes>("POST", "/api/v1/account/totp/enable", undefined, { code }),
  disableTotp: (password: string, code: string) =>
    request<undefined>("POST", "/api/v1/account/totp/disable", undefined, { password, code }),
  renewRecoveryCodes: (password: string) =>
    request<RecoveryCodes>("POST", "/api/v1/account/recovery-codes", undefined, { password }),
  passkeyOptions: () => request<WebAuthnJson>("POST", "/api/v1/account/passkeys/options"),
  addPasskey: (name: string, credential: WebAuthnJson) =>
    request<SecondFactors>("POST", "/api/v1/account/passkeys", undefined, { name, credential }),
  removePasskey: (passkeyId: string, password: string) =>
    request<undefined>("DELETE", `/api/v1/account/passkeys/${id(passkeyId)}`, undefined, { password }),
  // --- accounts, groups, invitations (administrators) ---
  users: (signal?: AbortSignal) => getJson<User[]>("/api/v1/users", signal),
  updateUser: (userId: string, update: UserUpdate) =>
    request<User>("PUT", `/api/v1/users/${id(userId)}`, undefined, update),
  deleteUser: (userId: string) => request<undefined>("DELETE", `/api/v1/users/${id(userId)}`),
  endUserSessions: (userId: string) => request<undefined>("DELETE", `/api/v1/users/${id(userId)}/sessions`),
  resetSecondFactors: (userId: string) =>
    request<undefined>("DELETE", `/api/v1/users/${id(userId)}/second-factors`),
  groups: (signal?: AbortSignal) => getJson<Group[]>("/api/v1/groups", signal),
  addGroup: (group: GroupInput) => request<Group>("POST", "/api/v1/groups", undefined, group),
  updateGroup: (groupId: string, group: GroupInput) =>
    request<Group>("PUT", `/api/v1/groups/${id(groupId)}`, undefined, group),
  deleteGroup: (groupId: string) => request<undefined>("DELETE", `/api/v1/groups/${id(groupId)}`),
  invitations: (signal?: AbortSignal) => getJson<Invitation[]>("/api/v1/invitations", signal),
  invite: (invitation: InvitationInput) =>
    request<InvitationCreated>("POST", "/api/v1/invitations", undefined, invitation),
  revokeInvitation: (invitationId: string) =>
    request<undefined>("DELETE", `/api/v1/invitations/${id(invitationId)}`),
  setEgress: (egress: { lan: boolean; loopback: boolean; networks: string[] }) =>
    request<ConsoleSettings>("PUT", "/api/v1/settings/egress", undefined, egress),
  setSecurity: (requireAdmins: boolean) =>
    request<ConsoleSettings>("PUT", "/api/v1/settings/security", undefined, {
      require_2fa_admins: requireAdmins,
    }),
  // --- alerts (ADR 0023) ---
  alerts: (state: "open" | "resolved" | "all" = "open", signal?: AbortSignal) =>
    getJson<Alert[]>(`/api/v1/alerts?state=${state}&limit=100`, signal),
  acknowledgeAlert: (alertId: string) => request<Alert>("POST", `/api/v1/alerts/${id(alertId)}/acknowledge`),
  silences: (signal?: AbortSignal) => getJson<Silence[]>("/api/v1/alerts/silences", signal),
  addSilence: (silence: SilenceInput) => request<Silence>("POST", "/api/v1/alerts/silences", undefined, silence),
  endSilence: (silenceId: string) => request<undefined>("DELETE", `/api/v1/alerts/silences/${id(silenceId)}`),
  alertChannels: (signal?: AbortSignal) => getJson<AlertChannel[]>("/api/v1/alerts/channels", signal),
  addAlertChannel: (channel: AlertChannelInput) =>
    request<AlertChannel>("POST", "/api/v1/alerts/channels", undefined, channel),
  updateAlertChannel: (channelId: string, channel: AlertChannelInput) =>
    request<AlertChannel>("PUT", `/api/v1/alerts/channels/${id(channelId)}`, undefined, channel),
  deleteAlertChannel: (channelId: string) =>
    request<undefined>("DELETE", `/api/v1/alerts/channels/${id(channelId)}`),
  testAlertChannel: (channelId: string) =>
    request<ChannelTest>("POST", `/api/v1/alerts/channels/${id(channelId)}/test`),
  alertRules: (signal?: AbortSignal) => getJson<AlertRule[]>("/api/v1/alerts/rules", signal),
  addAlertRule: (rule: AlertRuleInput) => request<AlertRule>("POST", "/api/v1/alerts/rules", undefined, rule),
  updateAlertRule: (ruleId: string, rule: AlertRuleInput) =>
    request<AlertRule>("PUT", `/api/v1/alerts/rules/${id(ruleId)}`, undefined, rule),
  deleteAlertRule: (ruleId: string) => request<undefined>("DELETE", `/api/v1/alerts/rules/${id(ruleId)}`),
  // --- database copies ---
  backups: (signal?: AbortSignal) => getJson<BackupStatus>("/api/v1/backups", signal),
  updates: (signal?: AbortSignal) => getJson<UpdateStatus>("/api/v1/updates", signal),
  push: (signal?: AbortSignal) => getJson<Schemas["PushInfo"]>("/api/v1/push", signal),
  subscribePush: (subscription: Schemas["Subscription"]) =>
    request<undefined>("POST", "/api/v1/push/subscriptions", undefined, subscription),
  unsubscribePush: (endpoint: string) =>
    request<undefined>("POST", "/api/v1/push/unsubscribe", undefined, { endpoint }),
  testPush: () => request<Schemas["PushTestResult"]>("POST", "/api/v1/push/test"),
  setUpdates: (enabled: boolean) => request<UpdateStatus>("PUT", "/api/v1/updates", undefined, { enabled }),
  setBackups: (update: BackupUpdate) => request<BackupStatus>("PUT", "/api/v1/backups/settings", undefined, update),
  copyDatabase: () => request<BackupStatus>("POST", "/api/v1/backups"),
  testAssistant: () => request<AssistantTest>("POST", "/api/v1/settings/assistant/test"),
  appearance: (signal?: AbortSignal) => getJson<Appearance>("/api/v1/appearance", signal),
  setMyTheme: (theme: ThemeName | null) =>
    request<undefined>("PUT", "/api/v1/account/theme", undefined, { theme }),
  setAppearance: (themeDefault: ThemeName | null) =>
    request<ConsoleSettings>("PUT", "/api/v1/settings/appearance", undefined, { theme_default: themeDefault }),
  setAi: (enabled: boolean) => request<ConsoleSettings>("PUT", "/api/v1/settings/ai", undefined, { enabled }),
  setAssistantNotes: (notes: string | null) =>
    request<ConsoleSettings>("PUT", "/api/v1/settings/ai/notes", undefined, { notes }),
  chats: (signal?: AbortSignal) => getJson<ChatSummary[]>("/api/v1/chats", signal),
  chat: (chat: string, signal?: AbortSignal) => getJson<Chat>(`/api/v1/chats/${id(chat)}`, signal),
  /** A new conversation (`chat` null) or the next question in one. */
  ask: (chat: string | null, question: string) =>
    chat === null
      ? request<Chat>("POST", "/api/v1/chats", undefined, { question })
      : request<Chat>("POST", `/api/v1/chats/${id(chat)}/messages`, undefined, { question }),
  deleteChat: (chat: string) => request<undefined>("DELETE", `/api/v1/chats/${id(chat)}`),
  /** Stop the answer in progress. */
  stopAnswer: (chat: string) => request<Chat>("POST", `/api/v1/chats/${id(chat)}/stop`),
  chatEvidence: (chat: string, evidence: string, signal?: AbortSignal) =>
    getJson<Evidence>(`/api/v1/chats/${id(chat)}/evidence/${id(evidence)}`, signal),
  // --- servers with an agent (ADR 0025) ---
  servers: (signal?: AbortSignal) => getJson<Server[]>("/api/v1/agents", signal),
  /** Where servers in another network reach the console (ADR 0036). */
  agentAddress: (signal?: AbortSignal) => getJson<AgentAddress>("/api/v1/agents/address", signal),
  setAgentAddress: (url: string | null) =>
    request<AgentAddress>("PUT", "/api/v1/agents/address", undefined, { url }),
  addServer: (server: ServerInput) => request<ServerJoin>("POST", "/api/v1/agents", undefined, server),
  newJoinToken: (name: string) => request<ServerJoin>("POST", `/api/v1/agents/${id(name)}/token`),
  revokeServer: (name: string) => request<Server>("POST", `/api/v1/agents/${id(name)}/revoke`),
  removeServer: (name: string) => request<undefined>("DELETE", `/api/v1/agents/${id(name)}`),
  setDiscovery: (name: string, body: DiscoveryInput) =>
    request<Server>("PUT", `/api/v1/agents/${id(name)}/discovery`, undefined, body),
  /** Hide a device the agents found, under every server that sees it (ADR 0027). */
  excludeDevice: (resourceId: string) =>
    request<undefined>("POST", "/api/v1/agents/exclude", undefined, { resource_id: resourceId }),
  // --- proposals from a description (ADR 0024) ---
  propose: (description: string) => request<Proposal>("POST", "/api/v1/proposals", undefined, { description }),
  proposal: (proposalId: string) => getJson<Proposal>(`/api/v1/proposals/${id(proposalId)}`),
  applyProposal: (proposalId: string) =>
    request<Proposal>("POST", `/api/v1/proposals/${id(proposalId)}/apply`),
  undoProposal: (proposalId: string) =>
    request<Proposal>("POST", `/api/v1/proposals/${id(proposalId)}/undo`),
};
