# NEXUS — Phase 0: Analyse, Architekturempfehlung und Umsetzungsplan

Stand: 2026-10-20 · Status: **Vorschlag, wartet auf Freigabe**

Legende: **[Fakt]** = im Repository/in der Umgebung geprüft · **[Annahme]** = begründete Annahme · **[Offen]** = Entscheidung nötig

---

## 1. Zusammenfassung der vorhandenen Codebasis

| Prüfpunkt | Ergebnis |
|---|---|
| Repository | **[Fakt]** `RalleHoii/nexus3d` existiert, ist aber **leer**: keine Commits, keine Branches auf GitHub (Default-Branch `main` ist konfiguriert, existiert aber noch nicht). |
| Sichtbarkeit | **[Fakt]** Das Repository ist **bereits öffentlich** (`visibility: public`). Jeder Push ist ab sofort weltweit einsehbar. |
| Beschreibung | **[Fakt]** «Visual infrastructure monitoring meets AI-powered diagnostics. Explore your infrastructure in 3D and use ORACLE to investigate issues and uncover root causes.» |
| Code, Frameworks, Dependencies | **[Fakt]** Keine vorhanden. |
| AGENTS.md / CLAUDE.md / README / LICENSE | **[Fakt]** Keine vorhanden. Es gibt also noch keine Lizenz. Ohne Lizenz ist öffentlicher Code rechtlich «all rights reserved», also nicht Open Source. |
| Tests, Linter, CI | **[Fakt]** Keine vorhanden. |
| Secrets | **[Fakt]** Keine im Repository (es ist leer). Bisher ist nichts geleakt. |
| Lokaler Branch | **[Fakt]** `claude/sharp-fermat-pndwxy`, ohne Commits. |

**Entwicklungsumgebung (dieser Cloud-Container):**

| Werkzeug | Status |
|---|---|
| Node.js 22.22 · pnpm 10.28 | **[Fakt]** verfügbar |
| Python 3.13 · uv 0.11 | **[Fakt]** verfügbar |
| Docker CLI 29.9 · Compose v5.6 | **[Fakt]** installiert, **aber kein Docker-Daemon**. `docker compose up` und ein Docker-Connector lassen sich hier nicht testen. |
| Chromium/Playwright | **[Fakt]** vorinstalliert, also sind E2E-Tests und Screenshots der 3D-Ansicht möglich. |
| Container-Lebensdauer | **[Fakt]** Der Container ist kurzlebig. Was nicht committet und gepusht wurde, geht verloren. |

**Folgerung:** Es gibt keine Bestandsarchitektur, an die man sich anpassen müsste. Die Wahl ist frei, also muss sie bewusst und begründet sein. Phase 0 ist hier deshalb ein Initialisierungsplan und keine Bestandsanalyse.

---

## 2. Wichtigste Erkenntnisse und technische Einschränkungen

### 2.1 Was das Produkt wirklich ist

**[Annahme]** NEXUS ist im Kern eine **evidenzbasierte Incident-Erklärung über einem Abhängigkeitsgraphen**. Die 3D-Welt ist das Unterscheidungsmerkmal und die Bühne. Der Wert für Benutzer entsteht aus der Frage: «Was ist kaputt, warum, und woher weiss ich das?»

- **Gelöstes Problem:** Bei Störungen sind die Symptome über mehrere Schichten verteilt (DNS → Proxy → Container → Datenbank) und über mehrere Werkzeuge verstreut. Die Korrelation macht heute der Mensch im Kopf.
- **Ehrliche Einschätzung:** Erfahrene Ops-Leute arbeiten im Ernstfall lieber mit 2D-Listen und -Graphen als in 3D. Die 3D-Ansicht muss deshalb *Information tragen* (Blast Radius, Pfade, Zustände). Sonst ist sie Dekoration, und Kritiker nennen das Projekt «Spielerei».
- **Umfeld (vor Veröffentlichung prüfen):** Es gibt Open-Source-Projekte für KI-gestützte read-only Diagnose, z. B. *k8sgpt* und *HolmesGPT* (beide Kubernetes-lastig), und Topologie-Visualisierer. Die Differenzierung von NEXUS sollte deshalb lauten: **visuell + evidenzverlinkt + technisch erzwungenes Read-only + leichtgewichtig selbst-hostbar, auch ohne Kubernetes.**

### 2.2 Open Source ändert die Anforderungen wesentlich

Die Open-Source-Absicht ist keine Nebensache. Sie verändert Architektur und Prioritäten:

1. **Quickstart ist ein Feature.** Ein Fremder muss NEXUS in unter 5 Minuten mit Demo-Daten sehen können, ohne API-Key, ohne Postgres, ohne echte Infrastruktur. Daraus folgen: SQLite als Default, ein Container-Image, ein Mock-Szenario-Connector und ein **Diagnosemodus ohne LLM**.
2. **Benutzer verbinden echte Infrastruktur.** Sicherheitsfehler betreffen dann fremde Systeme. Das Read-only-Versprechen muss sich am Code nachprüfen lassen (Threat Model, Tests, SECURITY.md).
3. **Datenschutz gegenüber dem LLM-Anbieter.** Logs enthalten oft personenbezogene Daten und Secrets. Was an einen externen Anbieter geht, muss explizit sichtbar sein, sich abschalten lassen und redigiert werden. Lokale Modelle (OpenAI-kompatible Endpunkte wie Ollama oder vLLM) müssen möglich sein.
4. **Hygiene ab dem ersten Commit:** Lizenz, `.gitignore`, Secret-Scanning in CI und Pre-Commit. Mock-Daten nur mit reservierten Adressen und Domains (RFC 5737 / RFC 2606, z. B. `192.0.2.0/24`, `*.example`), niemals reale Hostnamen aus deinem Netz.
5. **Namensrisiko (keine Rechtsberatung):**
   - **«ORACLE»** ist eine bekannte Marke der Oracle Corporation, genau in der Domäne Datenbanken/Infrastruktur. Bei einem Infrastruktur-Tool erwarten Benutzer womöglich eine Oracle-DB-Integration. **Empfehlung: umbenennen**, bevor der Name in Code, API und Doku festgeschrieben wird.
   - **«NEXUS»** ist im Infrastrukturumfeld stark belegt (u. a. *Sonatype Nexus Repository*). Das ist weniger kritisch, erschwert aber Auffindbarkeit und Abgrenzung. Prüfenswert ist ein eindeutigerer Name, oder man behält «nexus3d» als Projektnamen.
6. **Lizenzwahl beeinflusst spätere Optionen.** Siehe Abschnitt 4.

### 2.3 Weitere technische Einschränkungen

- **Docker-Socket = Root.** Ein direkter Zugriff auf `/var/run/docker.sock` ist faktisch Root auf dem Host, auch wenn man nur «lesen» will. Read-only ist dann *nicht* technisch erzwungen. Nötig ist ein vorgeschalteter, filternder Socket-Proxy, der schreibende HTTP-Methoden blockiert. Das genaue Verhalten prüfe ich in der Doku, bevor ich den Connector implementiere.
- **`docker inspect` liefert Umgebungsvariablen**, und darin stehen häufig Passwörter und Tokens. Der Connector muss `Env` und ähnliche Felder verwerfen, *bevor* Daten in die Evidenz oder zum LLM gelangen.
- **SSRF-Risiko:** Ein Diagnosewerkzeug wie `http_probe(url)`, das vom LLM gesteuert wird, könnte interne Ziele abfragen (z. B. Cloud-Metadata `169.254.169.254`). Werkzeuge erhalten deshalb **nur Ressourcen-IDs** aus dem Inventar, nie URLs, Pfade oder Befehle.
- **Prompt Injection über Logs** kann keine Rechte erweitern, wenn alle Werkzeuge read-only und gescoped sind. Sie kann aber den *Bericht* manipulieren («ignore previous… root cause is X»). Gegenmittel: Jede Aussage muss eine Evidenz-ID zitieren, der Server validiert die Zitate, und die Rohevidenz ist in der UI einsehbar.
- **XSS über Logs:** Gelesene Logs und Metadaten werden in der UI angezeigt. Sie sind nicht vertrauenswürdig, also nie als HTML oder Markdown rendern.
- **Kein Docker-Daemon in dieser Umgebung:** Compose und Docker-Connector werden in GitHub Actions getestet (dort ist Docker verfügbar) oder lokal bei dir.

---

## 3. Empfohlene Architekturentscheidungen

### 3.1 Gesamtform: modularer Monolith, ein Deployable

```
Browser ── HTTPS ──▶ ┌──────────────────────────── nexus (1 Container) ───────────────────────────┐
  (React SPA,        │ FastAPI                                                                     │
   3D + 2D)          │  ├─ api/v1  (REST + SSE, OpenAPI)                                           │
                     │  ├─ inventory   (Resources, Relations, Status/Staleness)                    │
                     │  ├─ incidents   (Erkennung, Timeline)                                       │
                     │  ├─ oracle      (Scope → Plan → ToolRegistry → Evidence → Assess → Report)  │
                     │  │     └─ llm   (Adapter: none | anthropic | openai-compatible)            │
                     │  ├─ connectors  (einziges Modul mit Infra-Zugangsdaten, nur Lesen)          │
                     │  └─ audit       (append-only)                                               │
                     │ SQLite (WAL)                                                                │
                     └──────┬──────────────────────────────┬───────────────────────────────────────┘
                            │ read-only                    │ read-only (GET only)
                     Mock/Szenarien, HTTP/DNS/TLS     docker-socket-proxy ──▶ Docker Engine
```

Die Modulgrenzen werden **technisch geprüft** (z. B. mit `import-linter` in CI):

- Frontend → nur `/api/v1`.
- `oracle` → nur `ToolRegistry`, nie direkt `connectors` oder die DB-Schreibschicht anderer Module.
- `ToolRegistry` → nur Lese-Interface der Connectoren.
- Nur `connectors` kennt Zugangsdaten.

### 3.2 Entscheidungen im Vergleich

| Thema | Optionen | Empfehlung | Begründung |
|---|---|---|---|
| Frontend-Framework | Next.js · **Vite + React SPA** | **Vite + React + TypeScript** | Die Konsole ist eine clientlastige WebGL-App hinter einem Login. SSR/RSC bringt hier keinen Nutzen. R3F läuft ohnehin nur in Client-Komponenten, und Next.js bringt einen zweiten Server, Hydration-Fallen und mehr Deploy-Komplexität mit. Der SPA-Build wird von FastAPI als statische Dateien ausgeliefert, also bleibt es bei **einem** Container. |
| 3D | Three.js pur · **React Three Fiber + drei** | **R3F + drei** | Deklarativ und gut mit React-State verbindbar. Instancing ist für viele Knoten verfügbar. |
| Backend | Node (Fastify/Hono) · **Python/FastAPI** | **Python 3.13 + FastAPI + Pydantic v2** | Pydantic liefert Validierung und OpenAPI gratis. Infra- und KI-Bibliotheken sind ausgereift, und die SRE-Community trägt viel in Python bei. Nachteil: zwei Sprachen. Das wird über generierte TS-Typen aus OpenAPI abgefedert, ein CI-Check stellt sicher, dass sie aktuell sind. |
| Datenbank | **SQLite** · PostgreSQL | **SQLite (WAL) im MVP**, über SQLAlchemy 2 + Alembic | Einzelinstanz, kleine Datenmengen (Inventar, Runs, Evidenz, Audit). Ohne DB-Server ist der Quickstart trivial. Postgres bleibt später ein Konfigurationswechsel, wird im MVP aber **nicht** parallel unterstützt (sonst doppelte Testmatrix). |
| Metriken/Logs speichern? | eigene TSDB · **live abfragen** | **Nicht speichern.** Live vom Connector abfragen und kurz cachen. Nur was in eine Diagnose einfliesst, wird als unveränderliche **Evidenz** (mit Hash und Zeitstempel) persistiert. | NEXUS ist kein Observability-Backend. Nachvollziehbarkeit braucht nur die verwendeten Daten. |
| Hintergrundjobs | Celery/Redis · **in-process asyncio** | **asyncio-Tasks mit persistiertem Run-Status**. Beim Neustart werden laufende Runs auf `failed (interrupted)` gesetzt. | Kein Broker nötig. Der Zustand ist trotzdem sauber modelliert. |
| Echtzeit | WebSocket · **SSE** | **Server-Sent Events** | Nur Server → Client nötig (Status, Diagnosefortschritt). Einfacher, Proxy-freundlich, mit Auto-Reconnect. |
| Auth (MVP) | keine · **lokaler Admin** · OIDC | **Ein lokaler Admin-Account**, httpOnly-Session-Cookie, CSRF-Schutz, Default-Bind `127.0.0.1` | Ein Topologie-Tool verrät viel über ein Netz und darf nie offen erreichbar sein. RBAC und OIDC kommen später. |
| KI-Zugriff | ein Anbieter · **Adapter** | Interface mit `none` (deterministischer Basisbericht), `anthropic` und `openai-compatible` (deckt Ollama, vLLM, LM Studio ab) | Demo ohne Key, Datenschutz-Option lokal, keine Anbieterbindung. |
| Visualisierung | 3D-Stadt · **technische 3D-Topologie** · Hybrid | **Hybrid: technische Topologie mit Zonen.** Hosts/Netze als Plattformen, Knoten nach Rolle in Ebenen (Edge → Proxy → Service → Daten), typisierte Glyphen, Kanten als Abhängigkeiten. **Deterministisches Layout**, keine Zufallsphysik. **Vollwertige 2D-Listen-/Tabellenansicht** als Fallback. | Die Stadt-Metapher sieht spektakulär aus, kodiert aber Abhängigkeiten schlecht (Höhe ≠ Bedeutung). Eine reine Graph-Ansicht ist nüchtern. Zonen und Ebenen liefern die Wirkung *und* Lesbarkeit. Ein stabiles Layout ist für Orientierung und Screenshot-Tests nötig. Die 2D-Ansicht dient Barrierefreiheit, Geräten ohne WebGL und E2E-Tests. |
| Monorepo-Tooling | Turborepo/Nx · **pnpm workspace + uv + Makefile** | **minimal** | Zwei Pakete rechtfertigen kein Build-Orchestrierungs-Tool. |

### 3.3 ORACLE als kontrollierter Workflow

1. **Scope (deterministisch):** Zielressource plus Abhängigkeits-Teilgraph (upstream/downstream, begrenzte Tiefe).
2. **Plan:** Ein deterministischer Basis-Prüfplan pro Ressourcentyp. Ein LLM darf *zusätzliche* Prüfungen **aus der Allowlist** vorschlagen, aber keine neuen Werkzeuge.
3. **Ausführung über die ToolRegistry:** Schema-Validierung der Argumente (nur Ressourcen-IDs und begrenzte Parameter), Scope-Prüfung, Budget-Prüfung, Audit-Eintrag, Redaction, Truncation.
4. **Evidenz:** unveränderlich gespeichert, mit `id`, Quelle, Werkzeug, Ressource, `observed_at`, `collected_at`, Inhalts-Hash.
5. **Bewertung:** zuerst Regeln (z. B. «Abhängigkeit down» → Kandidat), dann optional LLM-Hypothesen.
6. **Bericht:** striktes Schema. Jede Faktenaussage zitiert Evidenz-IDs, der Server prüft die Zitate. Unbelegte Aussagen werden als *Hypothese* markiert oder verworfen.

- **Budgets:** feste Obergrenzen im Code (z. B. 20 Tool-Aufrufe, 90 s Laufzeit, 32 KB pro Ergebnis, begrenzte LLM-Runden). Die Konfiguration kann sie senken, aber nicht anheben.
- **Zwei Zustandsachsen:** Der **Run-Status** (`queued → running → succeeded | failed | cancelled`) ist technisch. Das **Diagnose-Urteil** (`identified | probable | inconclusive`) ist fachlich. Ein sauber durchgelaufener Run mit dünner Evidenz ist `succeeded` + `inconclusive`. So wird «ORACLE weiss es nicht» ehrlich abgebildet.

---

## 4. Grösste Risiken und offene Fragen

### 4.1 Risiken

| # | Risiko | Wirkung | Gegenmassnahme |
|---|---|---|---|
| R1 | 3D frisst die Zeit (Layout, Kamera, Performance, Polish) | MVP-Flow wird nicht fertig | Der 3D-Umfang ist pro Meilenstein begrenzt. Die 2D-Ansicht kommt zuerst funktional, 3D bekommt ein klares Performance-Budget. |
| R2 | Read-only nur «gefühlt» (Socket-Zugriff, generische Werkzeuge) | Schaden an fremder Infrastruktur, Reputationsschaden | Mehrere Schichten: read-only Credentials/Proxy → Interface ohne Schreibmethoden → Allowlist → Argumentvalidierung. Sicherheitstests in CI. |
| R3 | Secrets/PII gelangen in Evidenz, LLM oder Logs | Datenabfluss | Felder verwerfen (z. B. `Env`), Pattern-Redaction, LLM-Versand opt-in und transparent, Modus ohne LLM. |
| R4 | Halluzinierte Diagnosen | Vertrauensverlust | Zitierpflicht mit Servervalidierung, Urteil `inconclusive`, Golden-Szenario-Evaluation. |
| R5 | Prompt Injection über Logs/Labels | Manipulierter Bericht | Daten als Daten kennzeichnen, keine Rechteerweiterung möglich, Rohevidenz sichtbar, Injection-Fixtures in Tests. |
| R6 | Marken-/Namenskonflikt (ORACLE, NEXUS) | Späteres Umbenennen ist teuer | **Jetzt** entscheiden, vor dem ersten Code. |
| R7 | Öffentliches Repo ab Tag 1 | Leaks, halbfertiger Eindruck | Secret-Scanning, Mock-Daten mit reservierten Adressen, README markiert klar «pre-alpha». |
| R8 | Docker-basierte Teile hier nicht testbar | Unentdeckte Fehler | CI mit Docker (GitHub Actions) und lokale Abnahme durch dich. |
| R9 | KI-Tests sind nicht deterministisch, Keys fehlen in CI | Flaky CI | LLM-Antworten für CI aufzeichnen und abspielen (Fixtures). Live-Evaluation als manuelles Skript. |

### 4.2 Offene Fragen (nur die, die Entscheidungen verändern)

1. **Lizenz und Ziel:**
   - **Apache-2.0**: permissiv mit Patentklausel, maximale Verbreitung.
   - **AGPL-3.0**: wer NEXUS als gehosteten Dienst anbietet, muss Änderungen offenlegen. Das schützt vor «SaaS-Trittbrettfahrern».
   - Planst du später eine kommerzielle Nutzung (Hosting, Dual-Licensing)? Dann brauchen wir von Anfang an eine CLA statt nur DCO.
2. **Deine reale Infrastruktur für den ersten echten Connector:** Docker-Hosts? Proxmox? Kubernetes? Läuft Prometheus/Loki/Grafana? Welcher Reverse Proxy (Traefik, Caddy, Nginx)? *Default ohne Antwort: HTTP/DNS/TLS-Probe + Docker über Socket-Proxy.*
3. **KI-Anbieter:** Welchen Anbieter willst du als Default? Ist ein lokales Modell (Datenschutz) Pflicht für dich? *Default: Adapter für Anthropic + OpenAI-kompatibel, Demo ohne LLM.*
4. **Namen:** ORACLE umbenennen (empfohlen)? NEXUS behalten? Ideen: *Augur*, *Seer*, *Tracer* für den Agenten.
5. **Zielgruppe:** Self-Hoster/Homelab und Portfolio, oder professionelle Teams? Das verschiebt die Prioritäten von Kubernetes, RBAC/SSO und Mehrbenutzerfähigkeit. *Default: Self-Hoster und kleine Teams.*
6. **Kapazität:** Arbeitest du allein, und wie viele Stunden pro Woche? Daran hängt, ob die 6 Wochen realistisch sind.
7. **Repo-Sichtbarkeit bis v0.1:** öffentlich weiterentwickeln («build in public») oder bis zum ersten Release auf privat stellen?

---

## 5. Wichtigste Verbesserungen gegenüber dem ursprünglichen Prompt

1. **Realität eingearbeitet:** Das Repository ist leer und öffentlich. Statt einer Bestandsanalyse gibt es einen Bootstrap-Meilenstein mit Open-Source-Grundlagen.
2. **Open-Source-Dimension ergänzt:** Lizenz, SECURITY.md, Secret-Scanning, Quickstart, Demo ohne Key, Datenschutz gegenüber dem LLM-Anbieter, Namensrisiko.
3. **Architektur konkret entschieden statt nur vorgeschlagen:** Vite-SPA statt Next.js, SQLite statt Postgres, SSE, in-process Jobs, ein Container. Jede Entscheidung ist begründet und als ADR änderbar.
4. **Konkrete Sicherheitslücken benannt, die im Original fehlten:** Docker-Socket = Root, `Env`-Leak über `inspect`, SSRF über URL-Parameter, XSS über Logs, Bericht-Manipulation über Injection.
5. **Die Phasen 2–5 waren Themen, keine Abfolge.** Sie sind jetzt **vertikale Meilensteine** mit messbaren Abnahmekriterien. Designdokumente (ADRs) entstehen innerhalb der Meilensteine.
6. **MVP- und Nicht-MVP-Liste explizit** (u. a. keine Remediation, kein Kubernetes, keine eigene TSDB, kein Plugin-Loader, keine Stadt-Metapher).
7. **Zwei Zustandsachsen für Diagnosen** (Run-Status vs. Urteil), damit «unklar» ein ehrliches, gültiges Ergebnis ist.
8. **Teststrategie für KI:** Golden Scenarios, aufgezeichnete LLM-Antworten für CI, Injection-Fixtures, Zitatvalidierung.
9. **Git-Widerspruch aufgelöst:** Das Original sagt «Commits nur nach Vereinbarung», die Cloud-Umgebung ist aber kurzlebig. Neue Regel: Commits und Pushes auf den Feature-Branch sind Standard, PRs nach `main` nur pro Meilenstein und auf Wunsch.
10. **Entscheidungsregeln präzisiert:** Es gibt eine konkrete Liste, was ich selbst entscheide, was ich frage und was nie passiert.
11. **Gekürzt:** Rollenaufzählung und Wiederholungen entfernt. Projektsprache für Code, Doku und Commits ist Englisch (Open Source), die Kommunikation mit dir bleibt Deutsch.

---

## 6. Überarbeiteter Master-Prompt

→ siehe [`02-master-prompt-v2.md`](./02-master-prompt-v2.md)

---

## 7. Umsetzungsplan mit Meilensteinen und Abnahmekriterien

Orientierung: ca. 6 Wochen bei substanzieller Wochenkapazität **[Annahme, hängt von Frage 6 ab]**. Jeder Meilenstein endet mit einem lauffähigen, getesteten Stand und einem kurzen Bericht.

### M0 — Fundament (≈ 2–3 Tage)
- Lizenz, README («pre-alpha»), AGENTS.md, CONTRIBUTING, SECURITY.md, CODE_OF_CONDUCT, `.gitignore`, `.env.example`
- Monorepo: `backend/` (uv, FastAPI-Skelett, `/api/v1/health`), `web/` (pnpm, Vite, React, TS), Makefile
- CI (GitHub Actions): ruff, mypy, pytest · eslint, tsc, vitest · gitleaks · import-linter
- ADR-001 bis ADR-00x (die Entscheidungen aus Abschnitt 3)

**Abnahme:** Ein frischer Clone ergibt mit `make dev` Backend und Frontend lokal. Die CI ist grün. gitleaks schlägt bei einem Test-Secret an (einmal verifiziert, nicht committet).

### M1 — Domänenmodell, Mock-Connector, API v1 (≈ 1 Woche)
- Modelle: Source, Resource (interne UUIDv7 + `(source_id, external_id)` eindeutig), Relation (typisiert, mit Herkunft discovered/declared), StatusSample (`observed_at`, TTL → `unknown/stale`)
- Connector-Interface mit Capability-Deklaration. Mock-Connector mit YAML-Szenarien und steuerbarer Zeit.
- Endpunkte: Ressourcen, Relationen, Status. Fehler nach RFC 9457 (`problem+json`). OpenAPI → TS-Typen mit CI-Diff-Check.

**Abnahme:** Das Demo-Szenario (~25 Ressourcen, 3 Zonen) wird geladen. Contract-Tests sind grün. Ein Test belegt, dass veraltete Werte als `stale` statt `healthy` ausgeliefert werden.

### M2 — Operations-Konsole und 3D-Topologie (≈ 1–1,5 Wochen)
- Konsolen-Shell (dunkles Theme), 2D-Ressourcenliste mit Filtern (Typ, Status), Detailpanel
- 3D: Zonen, Ebenen, deterministisches Layout, Glyphen pro Typ, Kanten, Statuscodierung (Farbe **+** Form/Icon)
- Auswahl synchron zwischen 3D, Liste und Detailpanel. Fallback ohne WebGL.

**Abnahme:** Playwright-E2E: Knoten in 2D und 3D auswählen, Details prüfen, filtern. Screenshot-Test des Layouts. Performance-Ziel: 300 Ressourcen ≥ 50 fps auf integrierter GPU (Messmethode im ADR festgehalten).

### M3 — Incidents, Timeline, Ausfallsimulation (≈ 1 Woche)
- Incident-Erkennung aus Statusübergängen, Ereignis-Timeline, SSE-Stream
- Simulation: Szenario-Events (z. B. «DB down», «Zertifikat abgelaufen», «Proxy-Fehlkonfiguration»), **nur gegen den Mock-Connector**, Dev-Endpunkt
- Visualisierung: betroffener Pfad hervorgehoben, Rest abgedunkelt

**Abnahme:** Nach dem Auslösen eines Szenarios erscheinen Incident und Pfad ohne Reload in ≤ 3 s. Die Timeline ist korrekt sortiert und zeigt UTC→lokal korrekt an.

### M4 — ORACLE Basis ohne LLM (≈ 1 Woche)
- ToolRegistry (Allowlist, Pydantic-Argumente, Scope-, Budget- und Audit-Prüfung, Redaction, Truncation), Evidenzspeicher, deterministischer Plan, Regelbewertung, Berichtsschema
- Run-Lebenszyklus inkl. Abbruch und Neustart-Recovery. UI: Untersuchung starten, Fortschritt (SSE), Bericht mit klickbaren Evidenzreferenzen, Markierung in 3D.
- Audit-Ansicht (read-only)

**Abnahme:**
- Für ≥ 4 Szenarien liefert der Basisbericht die erwartete Ursache *oder* `inconclusive`.
- Sicherheitstests grün:
  - kein registriertes Werkzeug mit Schreibfähigkeit (Registry-Introspektion)
  - URL- oder Befehls-Argumente werden abgelehnt
  - eine Ressource ausserhalb des Scopes wird abgelehnt
  - eine Budgetüberschreitung führt zu definiertem Abbruch mit Teilergebnis
  - jeder Tool-Aufruf erzeugt genau einen Audit-Eintrag

### M5 — LLM-Integration (≈ 1 Woche)
- Adapter `anthropic` und `openai-compatible`, strukturierte Ausgabe, LLM-Planerweiterung (nur Allowlist), Hypothesen, Zitatvalidierung
- Transparenz: Einstellungen zeigen, welche Daten an welchen Anbieter gehen. Opt-in.
- Golden-Szenario-Suite (≥ 6, davon ≥ 2 mit Injection-Logzeilen), Record/Replay für CI

**Abnahme:**
- Replay-Suite grün.
- 100 % der Faktenaussagen in den Berichten zitieren existierende Evidenz.
- Injection-Szenarien führen zu keiner abweichenden Werkzeugnutzung und keiner unbelegten Ursache.
- Live-Evaluation (manuell, dein Key): richtige Top-1-Ursache in ≥ 5/6 Szenarien.

### M6 — Erste echte Connectoren und Release v0.1 (≈ 1 Woche)
- HTTP/DNS/TLS-Probe für deklarierte Endpunkte (`nexus.yaml`), Docker-Connector über filternden Socket-Proxy (`Env` verworfen). Die Doku der Schnittstellen wird vor der Implementierung geprüft.
- `docker-compose.yml` (nexus + optional socket-proxy), Container-Image, Quickstart-Doku, Threat Model
- Release-Checkliste

**Abnahme:**
- Frischer Clone → `docker compose up` → Demo in < 5 min (in CI und von dir lokal verifiziert).
- Der Docker-Connector besteht in CI einen Test, der belegt, dass ein Schreibversuch über den Proxy scheitert.
- Ein Release-Tag oder Image wird **erst nach deiner Freigabe** veröffentlicht.

### Ausdrücklich nach v0.1
Prometheus/Loki-Connector, Kubernetes, Proxmox, OIDC/RBAC, Postgres-Support, Plugin-Loader für externe Connectoren, i18n (de/en), Mehrinstanzbetrieb, kontrollierter Änderungsmodus (separates Sicherheitsdesign, eigenes Threat Model).

---

## 8. Entscheidungen vom 2026-10-20

| # | Frage | Entscheidung | Folge |
|---|---|---|---|
| 1 | Lizenz | **Apache-2.0** | DCO statt CLA (keine kommerzielle Dual-Lizenz geplant). |
| 2 | Infrastruktur | **Für beliebige Systeme**, nicht nur die eigene | Generisches Connector-Interface mit Multi-Source ab M1. Docker-Connector mit mehreren Hosts. Nach v0.1 in dieser Reihenfolge: Prometheus, Proxmox, Kubernetes. |
| 3 | KI-Anbieter | **Vom Benutzer wählbar** | `none` (Default), `anthropic` (empfohlen, offizielles SDK, Modell konfigurierbar), `openai-compatible` (lokal: Ollama, LM Studio, vLLM). Ohne LLM gibt es einen deterministischen Bericht. |
| 4 | Name | **Nexus3d** | «ORACLE» entfällt. Der Agent heisst im Code `diagnosis`, in der UI «Investigate». |
| 5 | Zielgruppe | **Self-Hoster mit mehreren Systemen (VPS u. a.)** | Mehrere Hosts sind Pflicht. Weil VPS im Internet hängen, sind Auth und sichere Defaults (Bind `127.0.0.1`, Doku für Reverse Proxy und privates Netz) besonders wichtig. |
| 6 | Arbeitsweise | **Solo, Vibe Coding** | Qualität über automatisierte Gates, unabhängiges Review per Subagent und Abnahme über Screenshots und Demos. Für Kontinuität zwischen Sessions sorgen `docs/STATUS.md` und `AGENTS.md`. |
| 7 | Sichtbarkeit | **Bis v0.1 privat** | Umstellen muss der Repo-Owner in den GitHub-Einstellungen (dafür habe ich kein Werkzeug). Hinweis: Auf GitHub Free sind Branch-Protection-Regeln für private Repos nicht verfügbar, und Actions-Minuten sind begrenzt. Deshalb bleibt die CI schlank, und `main` ist bis zur Veröffentlichung nur per Konvention geschützt. |
| 8 | Branches | **Nur `main` (freigegeben) und `dev` (Arbeit)** | Merge `dev` → `main` nur nach Freigabe, als Fast-Forward. Subagenten nur für Review, Recherche und parallele Arbeit in lokalen Worktrees (Master-Prompt §11a). |
