import { useId, useRef, useState } from "react";

import type { ManualResource, ResourceType } from "../api/client";
import { errorText, inputClass } from "../settings/save";
import { RESOURCE_TYPES, TYPE_LABEL } from "../topology/vocabulary";
import { useAutofocus } from "../ui/useAutofocus";
import { addressOf, describeCheck, parseAddress } from "./address";
import { attributesText, parseAttributes } from "./attributes";
import { type Expect, ExpectedStatus } from "./ExpectedStatus";
import { parseTags, tagsText } from "./tags";

export interface DependencyOption {
  ref: string;
  label: string;
  /** The type of the resource the reference points at, to offer fitting ones first. */
  type?: ResourceType;
}

const LABEL = "mono-label text-faint";
/** Types that run on a host or a hypervisor: the "Runs on" field is shown up front. */
const RUNS_ON_FIRST = new Set<ResourceType>(["container", "vm", "service", "database", "proxy"]);
const HOSTS = new Set<ResourceType>(["host", "vm"]);
/** `subnet` and `vlan` have their own fields for networks. */
const NETWORK_KEYS = ["subnet", "vlan"];

/** Why a network's subnet or VLAN cannot be saved, or null. */
function checkNetwork(subnet: string, vlan: string): string | null {
  const s = subnet.trim();
  const v = vlan.trim();
  if (s && !/^[0-9a-f.:]+\/\d{1,3}$/i.test(s)) return "Subnet is a network such as 192.0.2.0/24.";
  if (v && !(/^\d{1,4}$/.test(v) && Number(v) >= 1 && Number(v) <= 4094)) return "VLAN is a number from 1 to 4094.";
  return null;
}

/** A list of references with an input to add one (dependencies, connections, networks). */
function RefList({ label, item, hint, values, onChange, options, focus = false, placeholder }: {
  label: string;
  /** One entry, as in "Add dependency". */
  item: string;
  hint: string;
  values: string[];
  onChange: (values: string[]) => void;
  options: DependencyOption[];
  focus?: boolean;
  placeholder: string;
}) {
  const id = useId();
  const [draft, setDraft] = useState("");
  const labelOf = new Map(options.map((o) => [o.ref, o.label]));
  const available = options.filter((o) => !values.includes(o.ref));
  const add = () => {
    const ref = draft.trim();
    if (ref && !values.includes(ref)) onChange([...values, ref]);
    setDraft("");
  };
  return (
    <div>
      <span className={LABEL}>{label}</span>
      {values.length ? (
        <ul className="mt-1 flex flex-wrap gap-1.5" aria-label={label === "Depends on" ? "Dependencies" : label}>
          {values.map((d) => (
            <li key={d} className="flex items-center gap-1 rounded border border-line px-2 py-0.5 text-sm text-muted">
              {labelOf.get(d) ?? d}
              <button
                type="button"
                aria-label={`Remove ${item} ${d}`}
                onClick={() => {
                  onChange(values.filter((x) => x !== d));
                }}
                className="text-faint hover:text-fg"
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-1 text-xs text-faint">{hint}</p>
      )}
      <div className="mt-2 flex gap-2">
        <input
          aria-label={`Add ${item}`}
          list={`${id}-options`}
          data-autofocus={focus ? true : undefined}
          value={draft}
          placeholder={placeholder}
          onChange={(e) => {
            setDraft(e.target.value);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault(); // add, do not submit
              add();
            }
          }}
          className={inputClass}
        />
        <datalist id={`${id}-options`}>
          {available.map((o) => (
            <option key={o.ref} value={o.ref}>
              {o.label}
            </option>
          ))}
        </datalist>
        <button
          type="button"
          disabled={!draft.trim()}
          onClick={add}
          className="mono-label rounded-md border border-line px-2 text-muted hover:text-fg disabled:opacity-40"
        >
          Add
        </button>
      </div>
    </div>
  );
}

/** Options of a type first: hosts for "Runs on", networks for "Member of". */
function fitting(options: DependencyOption[], wanted: (type: ResourceType | undefined) => boolean): DependencyOption[] {
  return [...options.filter((o) => wanted(o.type)), ...options.filter((o) => !wanted(o.type))];
}

/**
 * The form for a device or service declared by hand, in the Add dialog, the detail
 * panel and the settings table. Name, type and an address are enough; the rest is
 * optional and folded away.
 */
export function ResourceForm({
  label,
  value,
  options,
  zones = [],
  submitLabel,
  busy = false,
  error = null,
  focus = "name",
  narrow = false,
  onSubmit,
  onCancel,
}: {
  label: string;
  value: ManualResource;
  /** Possible relations (without the resource itself). */
  options: DependencyOption[];
  zones?: string[];
  submitLabel: string;
  busy?: boolean;
  error?: unknown;
  focus?: "name" | "dependency";
  /** One column, for the detail panel. */
  narrow?: boolean;
  onSubmit: (resource: ManualResource) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const form = useRef<HTMLFormElement>(null);
  useAutofocus(form);
  const [name, setName] = useState(value.name);
  const [type, setType] = useState<ResourceType>(value.type);
  const [zone, setZone] = useState(value.zone ?? "");
  const [address, setAddress] = useState(addressOf(value.check));
  const [expect, setExpect] = useState<Expect>(value.check?.kind === "http" ? (value.check.expect_status ?? []) : []);
  const [expectError, setExpectError] = useState<string | null>(null);
  const [runsOn, setRunsOn] = useState(value.runs_on ?? "");
  const [deps, setDeps] = useState<string[]>(value.depends_on ?? []);
  const [connects, setConnects] = useState<string[]>(value.connects_to ?? []);
  const [members, setMembers] = useState<string[]>(value.member_of ?? []);
  const [tags, setTags] = useState(tagsText(value.tags));
  const attributes = value.attributes ?? {};
  const [subnet, setSubnet] = useState(String(attributes.subnet ?? ""));
  const [vlan, setVlan] = useState(String(attributes.vlan ?? ""));
  // A network's subnet and VLAN have their own fields; elsewhere they are plain attributes.
  const ownFields = value.type === "network" ? NETWORK_KEYS : [];
  const [attrs, setAttrs] = useState(
    attributesText(Object.fromEntries(Object.entries(attributes).filter(([k]) => !ownFields.includes(k)))),
  );
  const relations = deps.length + connects.length + members.length;
  const [more, setMore] = useState(
    focus === "dependency" || relations > 0 || Object.keys(attributes).some((k) => !ownFields.includes(k)),
  );
  const parsed = parseAddress(address);
  const own = name.trim();
  const others = options.filter((o) => o.ref !== own);
  const network = type === "network";
  const runsOnFirst = RUNS_ON_FIRST.has(type);
  const networkError = network ? checkNetwork(subnet, vlan) : null;

  const runsOnField = (
    <label className="block">
      <span className={LABEL}>Runs on (optional)</span>
      <input
        aria-label="Runs on"
        list={`${id}-hosts`}
        value={runsOn}
        onChange={(e) => {
          setRunsOn(e.target.value);
        }}
        placeholder="the host or hypervisor"
        className={`mt-1 ${inputClass}`}
      />
      <datalist id={`${id}-hosts`}>
        {fitting(others, (t) => t !== undefined && HOSTS.has(t)).map((o) => (
          <option key={o.ref} value={o.ref}>
            {o.label}
          </option>
        ))}
      </datalist>
    </label>
  );

  return (
    <form
      ref={form}
      aria-label={label}
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        if ("error" in parsed || networkError || (parsed.check?.kind === "http" && expectError)) return;
        let check = parsed.check;
        if (check?.kind === "http") check = { ...check, expect_status: expect };
        const extra = parseAttributes(attrs, attributes);
        // A network's own fields; for another type they go back to the attributes.
        const net: Record<string, string | number | boolean> = {};
        if ((network || ownFields.includes("subnet")) && subnet.trim()) net.subnet = subnet.trim();
        if ((network || ownFields.includes("vlan")) && vlan.trim()) {
          net.vlan = /^\d+$/.test(vlan.trim()) ? Number(vlan.trim()) : vlan.trim();
        }
        const tagList = parseTags(tags);
        // Empty relations and tags are left out: the resource reads as it always did.
        onSubmit({
          name: name.trim(),
          type,
          zone: zone.trim() || null,
          attributes: { ...extra, ...net },
          check,
          depends_on: deps,
          ...(runsOn.trim() ? { runs_on: runsOn.trim() } : {}),
          ...(connects.length ? { connects_to: connects } : {}),
          ...(members.length ? { member_of: members } : {}),
          ...(tagList.length ? { tags: tagList } : {}),
        });
      }}
    >
      <div className={narrow ? "space-y-3" : "grid grid-cols-[1fr_11rem] gap-3"}>
        <label className="block">
          <span className={LABEL}>Name</span>
          <input
            aria-label="Name"
            required
            maxLength={100}
            pattern={"[^\\/\\s](.*[^\\/\\s])?"}
            title="No / and no space at the start or end"
            data-autofocus={focus === "name" ? true : undefined}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
            }}
            placeholder="router"
            className={`mt-1 ${inputClass}`}
          />
        </label>
        <label className="block">
          <span className={LABEL}>Type</span>
          <select
            aria-label="Type"
            value={type}
            onChange={(e) => {
              setType(e.target.value as ResourceType);
            }}
            className={`mt-1 ${inputClass}`}
          >
            {RESOURCE_TYPES.map((t) => (
              <option key={t} value={t}>
                {TYPE_LABEL[t]}
              </option>
            ))}
          </select>
        </label>
      </div>
      <label className="block">
        <span className={LABEL}>Address to check (optional)</span>
        <input
          aria-label="Address"
          aria-describedby={`${id}-address`}
          aria-invalid={"error" in parsed ? true : undefined}
          value={address}
          onChange={(e) => {
            setAddress(e.target.value);
          }}
          placeholder="https://nas.example/ or 192.0.2.10:22"
          className={`mt-1 font-mono ${inputClass}`}
        />
        <span id={`${id}-address`} className={`mt-1 block text-xs ${"error" in parsed ? "text-down" : "text-faint"}`}>
          {"error" in parsed ? parsed.error : describeCheck(parsed.check)}
        </span>
      </label>
      {!("error" in parsed) && parsed.check?.kind === "http" ? (
        <ExpectedStatus value={expect} onChange={setExpect} onError={setExpectError} />
      ) : null}
      {network ? (
        <div className="grid grid-cols-[1fr_7rem] gap-3">
          {networkError ? (
            <p role="alert" className="col-span-2 text-sm text-down">
              {networkError}
            </p>
          ) : null}
          <label className="block">
            <span className={LABEL}>Subnet (optional)</span>
            <input
              aria-label="Subnet"
              value={subnet}
              onChange={(e) => {
                setSubnet(e.target.value);
              }}
              placeholder="192.0.2.0/24"
              className={`mt-1 font-mono ${inputClass}`}
            />
          </label>
          <label className="block">
            <span className={LABEL}>VLAN</span>
            <input
              aria-label="VLAN"
              inputMode="numeric"
              value={vlan}
              onChange={(e) => {
                setVlan(e.target.value);
              }}
              placeholder="10"
              className={`mt-1 font-mono ${inputClass}`}
            />
          </label>
        </div>
      ) : null}
      <div className={narrow ? "space-y-3" : "grid grid-cols-2 gap-3"}>
        <label className="block">
          <span className={LABEL}>Zone (optional)</span>
          <input
            aria-label="Zone"
            list={`${id}-zones`}
            maxLength={100}
            value={zone}
            onChange={(e) => {
              setZone(e.target.value);
            }}
            placeholder="the source's zone"
            className={`mt-1 ${inputClass}`}
          />
          <datalist id={`${id}-zones`}>
            {zones.map((z) => (
              <option key={z} value={z} />
            ))}
          </datalist>
        </label>
        <label className="block">
          <span className={LABEL}>Tags (optional)</span>
          <input
            aria-label="Tags"
            value={tags}
            onChange={(e) => {
              setTags(e.target.value);
            }}
            placeholder="prod, backup"
            className={`mt-1 ${inputClass}`}
          />
        </label>
      </div>
      {runsOnFirst ? runsOnField : null}

      <div>
        <button
          type="button"
          aria-expanded={more}
          onClick={() => {
            setMore(!more);
          }}
          className="mono-label text-muted hover:text-fg"
        >
          {more ? "▾" : "▸"} Connections, dependencies and attributes
          {!more && relations ? ` (${String(relations)})` : ""}
        </button>
        {more ? (
          <div className="mt-3 space-y-4">
            {runsOnFirst ? null : runsOnField}
            <RefList
              label="Connected to"
              item="connection"
              hint="Where is it plugged in? A switch, a router, an access point."
              values={connects}
              onChange={setConnects}
              options={fitting(others, (t) => t === "device")}
              placeholder="switch, or source/resource"
            />
            <RefList
              label="Member of"
              item="network"
              hint="Networks it belongs to."
              values={members}
              onChange={setMembers}
              options={fitting(others, (t) => t === "network")}
              placeholder="network, or source/resource"
            />
            <RefList
              label="Depends on"
              item="dependency"
              hint="What fails when this fails? Pick what it needs."
              values={deps}
              onChange={setDeps}
              options={others}
              focus={focus === "dependency"}
              placeholder="name, or source/resource"
            />
            <label className="block">
              <span className={LABEL}>Attributes (key=value per line, no secrets)</span>
              <textarea
                aria-label="Attributes"
                rows={3}
                value={attrs}
                onChange={(e) => {
                  setAttrs(e.target.value);
                }}
                placeholder="ip=192.0.2.10"
                className={`mt-1 font-mono ${inputClass}`}
              />
            </label>
          </div>
        ) : null}
      </div>

      {error ? (
        <p role="alert" className="text-sm text-down">
          {errorText(error)}
        </p>
      ) : null}
      <div className="flex items-center gap-2">
        <button
          type="submit"
          disabled={busy || "error" in parsed || (parsed.check?.kind === "http" && expectError !== null)}
          className="rounded-md bg-ember px-3 py-1.5 text-sm font-medium text-bg disabled:opacity-60"
        >
          {busy ? "Saving…" : submitLabel}
        </button>
        <button type="button" onClick={onCancel} className="mono-label px-3 py-1.5 text-muted hover:text-fg">
          Cancel
        </button>
      </div>
    </form>
  );
}
