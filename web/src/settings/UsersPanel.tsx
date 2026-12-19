import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  api,
  type Group,
  type GroupInput,
  type Invitation,
  type InvitationCreated,
  type Role,
  type User,
} from "../api/client";
import { useZones } from "../api/queries";
import { reload } from "../api/refresh";
import { ROLE_LABEL, useSession } from "../auth/session";
import { localTime, timeAgo } from "../ui/time";
import { Panel } from "./kit";
import { errorText, inputClass } from "./save";

const ROLES: Role[] = ["viewer", "operator", "admin"];
const ROLE_HINT: Record<Role, string> = {
  viewer: "looks at its zones",
  operator: "also changes the inventory of its zones, investigates",
  admin: "everything, including settings and accounts",
};
const small = "mono-label rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg disabled:opacity-40";
const primary = "rounded-md bg-ember px-3 py-1.5 text-sm font-medium text-bg disabled:opacity-60";

function useAdminData() {
  const users = useQuery({ queryKey: ["users"], queryFn: ({ signal }) => api.users(signal) });
  const groups = useQuery({ queryKey: ["groups"], queryFn: ({ signal }) => api.groups(signal) });
  const invitations = useQuery({ queryKey: ["invitations"], queryFn: ({ signal }) => api.invitations(signal) });
  return { users, groups, invitations };
}

function useChange<T>(action: (value: T) => Promise<unknown>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: action,
    onSettled: () => {
      reload(client, ["users", "groups", "invitations", "audit"]);
    },
  });
}

function Problem({ error }: { error: unknown }) {
  return error ? (
    <p role="alert" className="text-sm text-down">
      {errorText(error)}
    </p>
  ) : null;
}

function RoleSelect({ value, onChange, label }: { value: Role; onChange: (role: Role) => void; label: string }) {
  return (
    <select
      aria-label={label}
      value={value}
      onChange={(e) => { onChange(e.target.value as Role); }}
      className="rounded-md border border-line-control bg-bg px-2 py-1 text-sm"
    >
      {ROLES.map((r) => (
        <option key={r} value={r}>
          {ROLE_LABEL[r]}
        </option>
      ))}
    </select>
  );
}

function GroupPicker({ groups, chosen, onChange, label }: {
  groups: readonly Group[];
  chosen: readonly string[];
  onChange: (ids: string[]) => void;
  label: string;
}) {
  if (groups.length === 0) return <p className="text-sm text-faint">No groups yet: create one below.</p>;
  return (
    <fieldset aria-label={label} className="flex flex-wrap gap-2">
      {groups.map((g) => (
        <label key={g.id} className="flex items-center gap-1.5 rounded-full border border-line px-2 py-0.5 text-sm has-checked:border-ember">
          <input
            type="checkbox"
            checked={chosen.includes(g.id)}
            onChange={(e) => {
              onChange(e.target.checked ? [...chosen, g.id] : chosen.filter((id) => id !== g.id));
            }}
            className="accent-[var(--ember)]"
          />
          {g.name}
        </label>
      ))}
    </fieldset>
  );
}

function area(user: User, groups: readonly Group[]): string {
  if (user.role === "admin") return "everything";
  const mine = groups.filter((g) => user.group_ids.includes(g.id));
  if (mine.length === 0) return "nothing yet (no group)";
  if (mine.some((g) => g.all_zones)) return "all zones";
  return [...new Set(mine.flatMap((g) => g.zones))].join(", ") || "nothing yet";
}

function UserRow({ user, groups, me }: { user: User; groups: readonly Group[]; me: boolean }) {
  const [open, setOpen] = useState(false);
  const [confirm, setConfirm] = useState<"delete" | "reset" | null>(null);
  const update = useChange((change: Parameters<typeof api.updateUser>[1]) => api.updateUser(user.id, change));
  const remove = useChange(() => api.deleteUser(user.id));
  const reset = useChange(() => api.resetSecondFactors(user.id));
  const sessions = useChange(() => api.endUserSessions(user.id));
  const error = update.error ?? remove.error ?? reset.error ?? sessions.error;
  return (
    <li className="space-y-2 p-3 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <span className="min-w-0 flex-1">
          <span className="text-fg">{user.username}</span>
          {me ? <span className="mono-label ml-2 text-faint">you</span> : null}
          {user.disabled ? <span className="mono-label ml-2 text-down">disabled</span> : null}
          <span className="block text-faint">
            sees {area(user, groups)} ·{" "}
            {user.last_login_at ? (
              <time dateTime={user.last_login_at} title={localTime(user.last_login_at)}>
                signed in {timeAgo(user.last_login_at)}
              </time>
            ) : (
              "never signed in"
            )}
            {` · ${String(user.sessions)} ${user.sessions === 1 ? "session" : "sessions"}`}
            {user.second_factor ? " · 2FA on" : " · no 2FA"}
          </span>
        </span>
        <RoleSelect
          label={`Role of ${user.username}`}
          value={user.role}
          onChange={(role) => { update.mutate({ role }); }}
        />
        <button type="button" className={small} aria-expanded={open} onClick={() => { setOpen(!open); }}>
          {open ? "Done" : "More…"}
        </button>
      </div>
      {open && (
        <div className="space-y-3 rounded-md border border-line bg-bg p-3">
          {user.role !== "admin" ? (
            <div>
              <p className="mono-label mb-1.5 text-faint">Groups (what it sees)</p>
              <GroupPicker
                label={`Groups of ${user.username}`}
                groups={groups}
                chosen={user.group_ids}
                onChange={(ids) => { update.mutate({ group_ids: ids }); }}
              />
            </div>
          ) : (
            <p className="text-faint">Administrators see everything; groups do not apply.</p>
          )}
          <div className="flex flex-wrap gap-2">
            {!me && (
              <button type="button" className={small} onClick={() => { update.mutate({ disabled: !user.disabled }); }}>
                {user.disabled ? "Enable" : "Disable"}
              </button>
            )}
            {!me && user.sessions > 0 && (
              <button type="button" className={small} onClick={() => { sessions.mutate(undefined); }}>
                End its sessions
              </button>
            )}
            {user.second_factor && !me && (
              confirm === "reset" ? (
                <button type="button" className={`${small} text-down`} onClick={() => { reset.mutate(undefined); setConfirm(null); }}>
                  Really reset 2FA of {user.username}?
                </button>
              ) : (
                <button type="button" className={small} onClick={() => { setConfirm("reset"); }}>
                  Reset 2FA…
                </button>
              )
            )}
            {!me && (
              confirm === "delete" ? (
                <button type="button" className={`${small} text-down`} onClick={() => { remove.mutate(undefined); }}>
                  Really delete {user.username}?
                </button>
              ) : (
                <button type="button" className={small} onClick={() => { setConfirm("delete"); }}>
                  Delete…
                </button>
              )
            )}
          </div>
        </div>
      )}
      <Problem error={error} />
    </li>
  );
}

function GroupForm({ initial, zones, onDone }: { initial: Group | null; zones: string[]; onDone: () => void }) {
  const [name, setName] = useState(initial?.name ?? "");
  const [all, setAll] = useState(initial?.all_zones ?? false);
  const [chosen, setChosen] = useState<string[]>(initial?.zones ?? []);
  const save = useChange((group: GroupInput) => (initial ? api.updateGroup(initial.id, group) : api.addGroup(group)));
  const known = [...new Set([...zones, ...chosen])].sort();
  return (
    <form
      aria-label={initial ? `Edit group ${initial.name}` : "New group"}
      className="space-y-3 rounded-md border border-line bg-bg p-3"
      onSubmit={(event) => {
        event.preventDefault();
        save.mutate({ name: name.trim(), all_zones: all, zones: all ? [] : chosen }, { onSuccess: onDone });
      }}
    >
      <label className="block">
        <span className="mono-label text-faint">Name</span>
        <input required maxLength={64} value={name} onChange={(e) => { setName(e.target.value); }} className={`mt-1 ${inputClass}`} />
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={all} onChange={(e) => { setAll(e.target.checked); }} className="accent-[var(--ember)]" />
        All zones, also resources without a zone
      </label>
      {!all && (
        <fieldset aria-label="Zones of the group" className="flex flex-wrap gap-2">
          {known.length === 0 ? <p className="text-sm text-faint">No zones yet.</p> : null}
          {known.map((z) => (
            <label key={z} className="flex items-center gap-1.5 rounded-full border border-line px-2 py-0.5 text-sm has-checked:border-ember">
              <input
                type="checkbox"
                checked={chosen.includes(z)}
                onChange={(e) => { setChosen(e.target.checked ? [...chosen, z] : chosen.filter((x) => x !== z)); }}
                className="accent-[var(--ember)]"
              />
              {z}
            </label>
          ))}
        </fieldset>
      )}
      <p className="text-xs text-faint">A zone includes the zones inside it.</p>
      <Problem error={save.error} />
      <div className="flex gap-2">
        <button type="submit" disabled={save.isPending} className={primary}>
          {initial ? "Save group" : "Create group"}
        </button>
        <button type="button" className={small} onClick={onDone}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function Groups({ groups }: { groups: readonly Group[] }) {
  const zones = (useZones().data ?? []).map((z) => z.name);
  const [editing, setEditing] = useState<string | null>(null);
  const remove = useChange((id: string) => api.deleteGroup(id));
  return (
    <section aria-label="Groups" className="space-y-3">
      <div className="flex items-baseline justify-between">
        <h3 className="text-sm font-medium text-fg">Groups</h3>
        {editing === null ? (
          <button type="button" className={small} onClick={() => { setEditing(""); }}>
            New group
          </button>
        ) : null}
      </div>
      <p className="text-sm text-muted">A group gives its members a set of zones to see (and, as operators, to change).</p>
      {editing === "" ? <GroupForm initial={null} zones={zones} onDone={() => { setEditing(null); }} /> : null}
      <ul className="divide-y divide-line rounded-md border border-line">
        {groups.length === 0 ? <li className="p-3 text-sm text-faint">No groups yet.</li> : null}
        {groups.map((g) =>
          editing === g.id ? (
            <li key={g.id} className="p-2">
              <GroupForm initial={g} zones={zones} onDone={() => { setEditing(null); }} />
            </li>
          ) : (
            <li key={g.id} className="flex items-center gap-3 p-3 text-sm">
              <span className="min-w-0 flex-1">
                <span className="text-fg">{g.name}</span>
                <span className="block text-faint">
                  {g.all_zones ? "all zones" : g.zones.join(", ") || "no zones"} ·{" "}
                  {g.members.length === 0 ? "no members" : g.members.join(", ")}
                </span>
              </span>
              <button type="button" className={small} onClick={() => { setEditing(g.id); }}>
                Edit
              </button>
              <button type="button" aria-label={`Delete group ${g.name}`} className={small} onClick={() => { remove.mutate(g.id); }}>
                Delete
              </button>
            </li>
          ),
        )}
      </ul>
      <Problem error={remove.error} />
    </section>
  );
}

function inviteLink(token: string): string {
  return `${window.location.origin}/?invite=${encodeURIComponent(token)}`;
}

function Invitations({ invitations, groups }: { invitations: readonly Invitation[]; groups: readonly Group[] }) {
  const [role, setRole] = useState<Role>("viewer");
  const [chosen, setChosen] = useState<string[]>([]);
  const [note, setNote] = useState("");
  const [created, setCreated] = useState<InvitationCreated | null>(null);
  const create = useChange(() => api.invite({ role, group_ids: chosen, note: note.trim() || null }));
  const revoke = useChange((id: string) => api.revokeInvitation(id));
  const [now] = useState(() => Date.now());
  const open = invitations.filter((i) => !i.used_at && Date.parse(i.expires_at) > now);
  const names = new Map(groups.map((g) => [g.id, g.name]));
  return (
    <section aria-label="Invitations" className="space-y-3">
      <h3 className="text-sm font-medium text-fg">Invite someone</h3>
      <p className="text-sm text-muted">
        A one-time link, valid for 72 hours. The invited person chooses a username and a
        password. Send it over a channel you trust.
      </p>
      <form
        aria-label="New invitation"
        className="space-y-3 rounded-md border border-line bg-bg p-3"
        onSubmit={(event) => {
          event.preventDefault();
          create.mutate(undefined, {
            onSuccess: (result) => {
              setCreated(result as InvitationCreated);
              setNote("");
            },
          });
        }}
      >
        <div className="flex flex-wrap items-center gap-3">
          <RoleSelect label="Role of the invited person" value={role} onChange={setRole} />
          <span className="text-xs text-faint">{ROLE_HINT[role]}</span>
        </div>
        {role !== "admin" && <GroupPicker label="Groups of the invited person" groups={groups} chosen={chosen} onChange={setChosen} />}
        <label className="block">
          <span className="mono-label text-faint">For whom (optional)</span>
          <input maxLength={100} value={note} onChange={(e) => { setNote(e.target.value); }} className={`mt-1 ${inputClass}`} />
        </label>
        <Problem error={create.error} />
        <button type="submit" disabled={create.isPending} className={primary}>
          Create invitation link
        </button>
      </form>
      {created ? (
        <div role="status" className="space-y-2 rounded-md border border-ember/50 bg-ember/10 p-3 text-sm">
          <p className="text-fg">Copy the link now; it is shown only once.</p>
          <p aria-label="Invitation link" className="break-all font-mono text-xs">{inviteLink(created.token)}</p>
          <div className="flex gap-2">
            <button type="button" className={small} onClick={() => { void navigator.clipboard.writeText(inviteLink(created.token)).catch(() => null); }}>
              Copy link
            </button>
            <button type="button" className={small} onClick={() => { setCreated(null); }}>
              Done
            </button>
          </div>
        </div>
      ) : null}
      {open.length > 0 && (
        <ul aria-label="Open invitations" className="divide-y divide-line rounded-md border border-line">
          {open.map((i) => (
            <li key={i.id} className="flex items-center gap-3 p-3 text-sm">
              <span className="min-w-0 flex-1">
                <span className="text-fg">{i.note ?? "Invitation"}</span>
                <span className="block text-faint">
                  {ROLE_LABEL[i.role]}
                  {i.group_ids.length > 0 ? ` · ${i.group_ids.map((g) => names.get(g) ?? "deleted group").join(", ")}` : ""} · by{" "}
                  {i.created_by} · expires <time dateTime={i.expires_at} title={localTime(i.expires_at)}>{localTime(i.expires_at)}</time>
                </span>
              </span>
              <button type="button" className={small} onClick={() => { revoke.mutate(i.id); }}>
                Revoke
              </button>
            </li>
          ))}
        </ul>
      )}
      <Problem error={revoke.error} />
    </section>
  );
}

/** Accounts, groups scoped to zones and invitations (ADR 0020); administrators only. */
export function UsersPanel() {
  const { users, groups, invitations } = useAdminData();
  const me = useSession().data?.username;
  const groupList = groups.data ?? [];
  return (
    <Panel
      title="Users"
      intro="Who can sign in, with which role, and which zones they see. Everything is checked on the server."
    >
      <div className="space-y-8">
        <section aria-label="Accounts" className="space-y-3">
          <h3 className="text-sm font-medium text-fg">Accounts</h3>
          {users.isError ? <p className="text-sm text-down">Could not load the accounts.</p> : null}
          <ul className="divide-y divide-line rounded-md border border-line">
            {(users.data ?? []).map((u) => (
              <UserRow key={u.id} user={u} groups={groupList} me={u.username === me} />
            ))}
          </ul>
        </section>
        <Groups groups={groupList} />
        <Invitations invitations={invitations.data ?? []} groups={groupList} />
      </div>
    </Panel>
  );
}
