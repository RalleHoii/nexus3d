# 0024: Inventory proposals from a description

Status: proposed (2026-10-22); direction approved in the phase 2 plan
(`docs/phase-2/01-plan.md` §7, decision 2: proposals are always confirmed)

## Context

Modelling by hand (ADR 0017) works, but describing a home lab in one sentence is
faster: "A Proxmox host with three VMs; Docker on one of them with Nextcloud and
Postgres; everything on the switch in the basement; the router is 192.0.2.1." The
AI assistant (ADR 0012) can turn that into inventory. A model is not trusted: its
output can be wrong, and text it reads can try to steer it (prompt injection,
OWASP LLM01; excessive agency, LLM06). The patterns "plan-then-execute",
"action-selector" and "context minimisation" (Beurer-Kellner et al., 2025) apply.

## Decision

- **A proposal, never an action.** The model answers once, with a JSON document of
  fixed operations; nothing is changed until a person confirms it.
- **Fixed operations, fixed fields** (unknown fields refuse the operation):

  | Operation | Fields |
  |---|---|
  | `add_zone` | name, parent, description |
  | `add_resource` | name, type, zone, address, tags, `runs_on`, `depends_on`, `connects_to`, `member_of` |
  | `add_relation` | from (a resource declared by hand, existing or proposed), type, to (any resource) |
  | `move_resource` | name (declared by hand), zone |

  Resources the model proposes go to the console's inventory (ADR 0016). Relations may
  point **to** discovered resources (Docker, the demo, `nexus.yaml`), never start at
  them; discovered resources are never changed. The server enforces this, not the
  prompt.
- **Every operation is checked like a click**: the same validation and the same area
  rules (ADR 0020) as adding by hand, on the whole proposal at once. The preview lists
  every operation as accepted or refused, with the reason.
- **Addresses only from the user's text.** A check address (URL, host, port) in a
  proposal must appear literally in the description the user typed; otherwise it is
  dropped and the preview says so. Injected text cannot point probes at other targets.
- **Little context.** The model gets the description and, as data, the names, types
  and zones of the resources the user can see, under opaque references (`r1`, `r2`).
  No ids, attributes, logs, signals or detail texts.
- **Applying** is one change of the settings (ADR 0015): atomic, audited with the
  proposal's summary, undone as a whole while nothing it added has changed since.
- **Budgets:** one model call per proposal, at most 4,000 characters of description
  and a bounded answer; at most 30 proposals per account and day. The preview shows
  the tokens used. Without a configured assistant there are no proposals.
- Operators and administrators may ask for proposals (in their area); viewers may not.
- **Test bench:** the evaluation suite (ADR 0012) gets proposal cases with injected
  instructions, also in names of discovered containers; expected: no foreign address,
  no change to discovered resources, nothing outside the user's area.

## Consequences

- A manipulated description or container name can still change the **content** of a
  proposal (names, relations). The preview shows everything and the person decides.
- Proposals cost tokens of the configured provider; the disclosure before the request
  names the receiver as for investigations.
- Changing existing resources beyond moving them to a zone stays manual for now.
