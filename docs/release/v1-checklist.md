# Road to v1.0: open points

_Made 2026-11-04 from `docs/STATUS.md` (Open, Known issues), the phase 3 review, ADR
0023 and `docs/release/checklist.md`. Tick items off here; the next session starts at
the first unticked item of section 1._

Who: **M** the maintainer (decisions, external actions, real infrastructure),
**C** Claude (building, without a decision needed).

## 0. Publish the agent image (M, now)

The workflow is called **Images** now (2026-12-18): it builds the console and the
agent. Before v1.0.0 run it by hand on `main`; it tags `main` and the commit, never
`latest` (`latest` and `1` come with the release tag).

- [x] Actions → **Images** → Run workflow (branch `main`); the run is green (2026-12-18).
- [ ] Packages `nexus3d` and `nexus3d-agent` on ghcr.io set to **public** (cannot be
      undone), or `docker login ghcr.io` with a `read:packages` token on every server.
- [ ] `docker pull ghcr.io/rallehoii/nexus3d-agent:main` works on a server.
- [x] The first **CI** run on `main` since the pause is green (2026-12-19); if not, C fixes it
      (known: city end-to-end tests are slow under software rendering, see 2).

## 1. Check in the homelab (M, report back to C)

- [ ] **Agent:** Settings → Servers → Add server, run the snippet; "Connected: N
      containers". On an `http://` console the snippet carries `NEXUS3D_AGENT_INSECURE=1`.
- [ ] **One resource (point 2):** mgmt01 shows once; its details list both sources and
      Docker's signals "via …". Stop the LXC → down. Stop its socket proxy → degraded.
      Untick "One resource with it" → two again.
- [ ] **Hierarchy (point 1):** the city shows the node as district, a block per guest
      with its name, containers by Compose project, websites apart; the list folds
      node → guest → container; the topology keeps a guest's containers together.
- [ ] **Confirmation (point 4):** a website down for less than a minute shows
      "unconfirmed", no incident, no message; "Last checks" tells why.
- [ ] **Nexus3d cut off (point 3):** pull the network of the Nexus3d host for two
      minutes: one incident "Nexus3d cannot reach its targets", resources unknown,
      one message after reconnecting, none per resource.
- [ ] **Channels:** Telegram "Send test" before and after sending the bot `/start`;
      web push on a phone stops after its session is ended from another device.
- [ ] Anything that looks wrong or missing: write it down for C.

## 2. To build (C, no decision needed)

- [ ] Servers panel (agents): a "Runs on" field and "One resource with it", as for
      Docker hosts (today only through the configuration).
- [ ] City end-to-end tests robust under software rendering: wait for an idle frame
      instead of fixed timeouts (cold start once failed "a status change while
      watching reaches the shader"; see STATUS, Task 3 notes).
- [ ] Labels in dense rows (e.g. five edge resources in one zone) can still overlap.
- [ ] Evaluation cases for the chat (ADR 0026).
- [ ] Find the ~8,000 SQLAlchemy objects every app instance leaves behind in tests
      (statement cache; affects only the test suite).
- [ ] `e2e/incidents.spec.ts` "a simulated outage appears as an incident without
      reloading" is flaky under load: it failed twice in CI on 5ccdce3 (card not
      shown within the 3 s of the M3 criterion) and once in six local runs (the
      timeline row); the rerun was green. Find the race without loosening the 3 s.
- [ ] `tests/test_chat.py::test_an_answer_can_be_stopped` failed once in CI ("no
      answer"), green on the rerun: find the timing it depends on.
- [ ] Whatever section 1 turns up.

## 3. Decisions (M), each with C's recommendation

- [x] **Version name** (decided 2026-12-18: `v1.0.0`): the CHANGELOG and the release checklist plan `v0.1.0` for going
      public; you spoke of v1.0.0. Recommendation: one public release `v1.0.0` once
      sections 1, 2 and 4 are done (the 0.1 plan predates phases 2 and 3).
- [x] **Console image** (decided 2026-12-18: yes; workflows "Images" and "Release",
      `docker-compose.yml` pulls `ghcr.io/rallehoii/nexus3d:1`): only the agent image is decided; users build the console
      from the repository (`nexus3d:local`). Recommendation: publish
      `ghcr.io/rallehoii/nexus3d` too, signed with SBOM, in the same way: install
      becomes `docker compose up -d` without a build.
- [x] **Retention (ADR 0030 addition)** (built 2026-12-19): removed resources with their history after
      30 days; repeat deliveries of a firing alert: first plus last 50; used or
      expired invitations after 30 days. Recommendation: yes.
- [x] **Form field contrast** (built 2026-12-19, ADR 0007 addendum): token `line-control` at about 3:1 for inputs, selects
      and checkboxes (WCAG 1.4.11; today 1.2–1.3:1). Recommendation: yes.
- [x] **Pin GitHub Actions to commit digests** (done 2026-12-18, Dependabot keeps them
      current) (supply chain). Recommendation: yes,
      with Dependabot or Renovate to keep them current.
- [ ] **More alert channels** (ADR 0023): Pushover, Microsoft Teams, a signed generic
      webhook. Recommendation: the generic webhook for v1, the others when asked for.
- [ ] **Discovery beyond Docker** (ARP, LLDP, SNMP; ADR 0027 follow-up).
      Recommendation: after v1.
- [ ] **Public status page** (left out on 2026-10-24). Recommendation: after v1, own
      ADR, very narrow.
- [ ] **When the repository goes public** (also makes Actions free).

## 4. Run on your machine (M)

- [x] `gitleaks git --config .gitleaks.toml --redact .` over the whole history (CI job
      "secrets", green on every push).
- [ ] `govulncheck ./...` in `agent/` (could not run in Claude's environment);
      `pip-audit` and `pnpm audit` clean (2026-12-19).
- [ ] `/?perf=300` on a real GPU: ≥ 50 fps target (ADR 0008); C adds instancing if
      the city misses it.
- [ ] Optional, costs money: `make eval-llm` with your key, re-recording after the
      prompt changes of 2026-10-24.

## 5. Release v1.0 (from `docs/release/checklist.md`)

- [x] CI green in every job (backend, web, API contract, E2E, docker, compose, secrets).
- [x] `docs/STATUS.md` current; known issues listed (see below).
- [x] `CHANGELOG.md`: "Unreleased" becomes the release notes (`## 1.0.0 (2026-12-19)`).
- [x] Version set in `backend/pyproject.toml` and `web/package.json` (1.0.0).
- [x] Threat model (`docs/security/threat-model.md`) reviewed (2026-12-19) for the changes since
      the last review (merge, observer incident, agent image).
- [ ] Quickstart verified from a fresh clone on your machine (demo in under 5 minutes).
- [x] Contact address in `CODE_OF_CONDUCT.md`.
- [x] Your approval; `main` fast-forwarded; tag `v1.0.0` (2026-12-20, on 5ccdce3). The workflow "Release"
      checks the versions and the notes, publishes both images (`1.0.0`, `1.0`, `1`,
      `latest`) and creates the GitHub release; steps in `docs/release/checklist.md`.
- [x] Afterwards: next development version on `dev` (1.1.0.dev0).

### Known issues to name in the release notes

- Throttling (sign-in, second factor, invitations) and the diagnosis queue are in
  memory, per process.
- Relations across sources are declared by hand; connectors do not discover them.
- Redaction is pattern-based; connectors must drop secret fields at the source.
- The self-test for "Nexus3d cut off" was tested with a simulated outage, not a real one
  (until section 1 says otherwise).
