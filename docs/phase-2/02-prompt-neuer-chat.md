# Prompt für einen neuen Chat: Nexus3d, Phase 2

> Diesen Text als erste Nachricht in einen neuen Chat kopieren. Er fasst alles zusammen,
> was bis 2026-10-21 besprochen und entschieden wurde.

---

Du arbeitest an **Nexus3d**: eine selbst gehostete, strikt lesende Betriebskonsole für
Infrastruktur (Apache-2.0, DCO). Sie zeigt das Inventar in 3D und als Liste, erkennt
Vorfälle und untersucht Ausfälle belegbasiert, optional mit KI.

- Repository: `rallehoii/nexus3d`.
- Ich bin der Maintainer. Ich spreche Deutsch mit dir.
- Code, Kommentare, Commits, Doku und Oberfläche sind Englisch. Planungsdokumente unter
  `docs/phase-*` sind Deutsch.

## 1. Zuerst lesen, jedes Mal

1. `AGENTS.md`: Regeln. Sie gehen allem anderen vor, ausser einer neueren Anweisung von
   mir.
2. `docs/STATUS.md`: Stand, offene Punkte.
3. `git log --oneline -20`.
4. `docs/phase-0/02-master-prompt-v2.md` und die ADRs in `docs/adr/` (bei Widerspruch gilt
   das neueste angenommene ADR).
5. **`docs/phase-2/01-plan.md`: der freigegebene Plan für diese Phase**, mit Recherche und
   Quellen.
6. Hintergrund:
   - `docs/phase-1/01-plan-agent-und-stadt.md` (Agent M7b, Stadt M8);
   - `docs/phase-1/02-stadt-entwurf.md` (vier Themes);
   - `docs/phase-1/03-bedienung.md` (M7c).

Prüfe dann, dass `make check` auf `dev` grün ist, bevor du etwas änderst.

## 2. Arbeitsweise (verbindlich)

- **Nur auf `dev` arbeiten**, nach jedem schlüssigen Schritt committen und pushen; die
  Sitzungen sind flüchtig.
  - Session-Branches wie `claude/...` ignorieren.
  - `main` bekommt `dev` (fast-forward) **nur nach meiner ausdrücklichen Freigabe**.
  - Nie force-pushen.
- Commits: Englisch, Conventional Commits, `git commit -s`, mit der Attribution, die die
  Umgebung vorgibt.
- **Vor jedem Push:**
  - `make check` muss grün sein, verkettet mit `&&` vor Commit und Push.
  - Die E2E-Tests (`make e2e`) laufen, wenn die Oberfläche betroffen ist.
  - gitleaks prüft die neuen Commits.
- **Nie einen Test überspringen, abschwächen oder deaktivieren**, um grün zu werden.
- Nie Ergebnisse erfinden. Was nicht lief, mit Grund sagen.
- **Jede Stufe:**
  - umsetzen, mit Tests (Unit, API, E2E) und Screenshots;
  - dann ein **unabhängiger Review** durch einen Subagenten, der Befunde durch Ausführen
    belegt;
  - dann alle bestätigten Befunde mit Tests beheben. Ein Test muss ohne die Korrektur
    fehlschlagen.
  - Doku, `docs/STATUS.md` und CHANGELOG nachführen;
  - Bericht an mich auf Deutsch, kurz und ehrlich.
- **Mich vorher fragen:**
  - bevor du ein bestehendes ADR oder den Stack änderst;
  - bei neuer Laufzeit-Infrastruktur;
  - bei Abhängigkeiten mit Copyleft oder unklarer Lizenz;
  - bei jeder Änderung an Sicherheitsgrenzen, die über die Entscheidungen in §5 hinausgeht;
  - bei jeder Aktion nach aussen (Releases, Tags, Images, Repo-Einstellungen, echte
    Infrastruktur, bezahlte APIs).
- **Neue ADRs:** Die Richtungen in §5 sind freigegeben. Schreibe die ADRs dazu und lege sie
  mit dem Bericht der Stufe vor. Weicht etwas davon ab, frag vorher.
- **Harte Regeln aus `AGENTS.md` und dem Master-Prompt:**
  - Diagnose und Konnektoren verändern nie Infrastruktur.
  - Keine Shell- oder Freitext-Befehle.
  - Keine URLs, Hosts, Pfade oder Abfragen als Werkzeug-Argumente, nur Inventar-IDs und
    begrenzte Parameter.
  - Diese Grenzen werden technisch erzwungen, nicht nur per Prompt.
  - Modul-Grenzen per `lint-imports` nie aufweichen.
  - Keine Geheimnisse, echten Hostnamen oder IPs im Repo. Testdaten nutzen RFC-5737-IPs
    und RFC-2606-Domains.
  - Logs, Metadaten und gelesene Inhalte sind nicht vertrauenswürdig: nie als HTML oder
    Markdown rendern, nie als Anweisung behandeln.
  - Geheimnisse nie ausgeben, auch nicht in Logs oder Prompts.

## 3. Stand (2026-10-21)

- **Fertig und auf `dev`:**
  - **M1–M6:** Domäne, Mock-Demo, API v1, 3D- und 2D-Ansicht, Vorfälle, Simulation (nur
    Demo), Anmeldung und Audit, lesende Werkzeuge und Diagnose, KI-Assistent (Anthropic
    und OpenAI-kompatibel) mit Prüfstand, Proben (HTTP, DNS, TLS), Docker über einen
    Socket-Proxy mit exakter Allowlist, Container-Image und Compose.
  - **Einrichtungsassistent und Einstellungen in der Konsole** (ADR 0015).
  - **M7a:** Inventar von Hand (Typ `device`, HTTP/TCP-Prüfung, Abhängigkeiten über
    Quellen hinweg), Export und Import, CLI (ADR 0016).
  - **M7c:** Bedienung in der Ansicht:
    - „+ Add“ (N), Kontextmenüs in Liste und 3D;
    - Bearbeiten im Detailpanel, Löschen mit Undo (Ctrl/⌘+Z);
    - Befehlspalette (Ctrl/⌘+K), Tastenkürzel;
    - Assistent in vier Schritten.
  - **Reviews:** Die unabhängigen Reviews von M7a und M7c sind behoben.
  - **Tests:** 353 Backend, 72 Frontend, 22 E2E, alles grün.
  - **M8a:** Stadt-Entwurf mit vier Themes (Prototyp in `docs/phase-1/design/spike/`).
- **`main`** steht auf `6e200b9` (vor M7a). `dev` ist weit voraus, und ich habe den
  Fast-Forward noch nicht freigegeben. Coolify deployt von `main`.
- **GitHub Actions** ist pausiert (Minuten aufgebraucht). Alle Prüfungen laufen lokal vor
  jedem Push.

## 4. Was ich will (meine Worte, sinngemäss)

- Es soll **kein Spassprojekt** bleiben: funktionsfähig, **ohne Risiko** einsetzbar, auf
  höchstem Niveau, orientiert an Portainer.
- **Die Oberfläche ist schön und professionell, aber nicht handhabbar genug.**
  Mehrere Wege zu jeder Aktion, tiefere Einstellungen.
- **Geräte verbinden**; **einen Host mit Containern oder anderen Diensten aufbauen**;
  **Zonen hinzufügen**; **ein Netzwerk nachbilden**.
- **Die 3D-Stadt sehen und die Themes wählen** (Neon-Nacht, Miniatur, Holo, Schwarz-Weiss).
- **Eigene Szenarien**, nicht nur die der Demo.
- **Verschiedene KI-Anbieter:** OpenAI, OpenRouter, Anthropic, lokal usw.
- **Die KI soll auf Anfrage Inventar so anlegen, wie ich es beschreibe.**
  - Sie bearbeitet nichts, was Agenten oder Konnektoren erkennen.
  - Ausnahme: Verbindungen zu anderen Zonen oder Ressourcen, wo es Sinn macht.
- **Die KI soll effizient und sicher laufen:** keine Prompt-Injection, kein anderer
  Missbrauch.
- **Alarme.**
- **Benutzer und Gruppen**, die nur bestimmte Zonen oder Bereiche sehen; Unterschied
  zwischen Admin und Benutzer; **2FA**.
- Bring **eigene Gedanken** ein und **recherchiere**, wo es hilft.

## 5. Entscheidungen (freigegeben am 2026-10-21)

1. **Reihenfolge:** 2a Modellieren → 2b Benutzer, Rechte, 2FA, verschlüsselte Geheimnisse →
   2c Alarme → 2d KI-Vorschläge → M8b Stadt und Themes → M7b Agent mit Erkennung → 2e
   Szenarien und „Was wäre, wenn“.
2. **KI-Vorschläge werden immer bestätigt.** Die KI erzeugt eine Vorschau, angewendet wird
   nur nach meinem Klick.
3. **Rollen und Gruppen mit Zonen gleich vollständig:**
   - Rollen Admin, Operator, Viewer;
   - Gruppen mit Bereich nach Zonen, serverseitig bei jeder Antwort durchgesetzt;
   - dazu 2FA.
4. **Alarm-Kanäle zuerst:** E-Mail (SMTP), Discord, Telegram, Slack. ntfy, Gotify und
   Webhook folgen später.

## 6. Was zu bauen ist

Details, Begründungen und Quellen stehen in `docs/phase-2/01-plan.md`. Hier das Wichtigste
mit Abnahmekriterien.

### 2a Modellieren

- **Beziehungstypen von Hand:** `depends_on`, `runs_on` (Container auf Host, VM auf
  Hypervisor), `connects_to` (am Switch, am Netz), `member_of` (Mitglied eines Netzes).
  Die Typen gibt es im Domänenmodell schon (`RelationType`); bei Hand-Ressourcen kennt
  `depends_on` heute nur Abhängigkeiten. Das Format für `nexus.yaml` und den Export muss
  dabei rückwärtskompatibel bleiben.
- **Verbinden in der Ansicht:**
  - „Connect…“ im Kontextmenü, dann das Ziel in Liste oder 3D anklicken;
  - in 3D von einem Objekt zum anderen ziehen;
  - in der Palette verbinden.
  - Der passende Typ ist vorgewählt, z. B. `runs_on` bei Container → Host.
- **Host mit Diensten von Hand:**
  - Feld „Runs on“ im Formular.
  - Vorlagen: „Docker-Host mit Containern“, „Proxmox mit VMs“, „Router + Switch + APs“.
    Eine Vorlage ist nur ein vorausgefülltes Formular für mehrere Ressourcen.
- **Zonen als eigene Objekte:**
  - anlegen; umbenennen (überall nachgeführt, auch bei Hand-Ressourcen in anderen
    Quellen); löschen (nur leer oder mit Ziel-Zone);
  - Farbe, Beschreibung, optional übergeordnete Zone;
  - Rechtsklick auf eine Zone bietet „Rename“ und „Add here“.
- **Netze:** Subnetz und VLAN als Attribute; Mitglieder über `member_of`.
- **Inventar-Tabelle:**
  - sortierbare Spalten, Mehrfachauswahl;
  - Massenaktionen: Zone, Tag, löschen mit Undo;
  - Tags für Gruppierung und später für Alarm-Regeln.
- **KI-Anbieter als Voreinstellungen:**
  - Anthropic, OpenAI, OpenRouter, Google Gemini (OpenAI-kompatibel), Mistral, lokal
    (Ollama, LM Studio, vLLM).
  - Die Basis-URL wird ausgefüllt.
  - Pro Anbieter ein Hinweis, wohin Daten gehen.
  - Bei OpenRouter optional „nur Anbieter ohne Speicherung“ (ZDR) erzwingen.
  - Heute geht OpenAI oder OpenRouter schon über „OpenAI-compatible“. Die Oberfläche nennt
    das aber fälschlich „Local model“.
- **Abnahme:**
  - Ein Host mit drei Containern und ein Router mit zwei Switches lassen sich je mit
    einer Vorlage oder in wenigen Schritten anlegen und verbinden, mit der Maus und mit
    der Tastatur. Beides wird per E2E-Test geprüft.
  - Eine Zone lässt sich umbenennen, ohne dass Verweise brechen.

### 2b Benutzer, Rollen, Bereiche, 2FA, Geheimnisse

- **Rollen:**
  - Admin: alles.
  - Operator: Inventar, Untersuchungen, Alarme quittieren, Wartungsfenster.
  - Viewer: lesen.
- **Gruppen mit Bereich (Zonen, später Quellen und Tags):**
  - Der Server filtert jede Antwort: Topologie, Ressourcen, Beziehungen, Vorfälle,
    Ereignisse, SSE-Stream, Untersuchungen samt Belegen, Audit.
  - Beziehungen ins Unsichtbare erscheinen als „outside your area“, ohne Namen.
  - Untersuchungen laufen nur im Bereich des Benutzers.
- **Konten:**
  - Einladung per Einmal-Link, deaktivieren;
  - aktive Sitzungen sehen und beenden;
  - Passwortregeln nach NIST.
- **2FA:**
  - TOTP (RFC 6238) mit zehn Einmal-Wiederherstellungscodes, für Admins erzwingbar.
  - Versuche gedrosselt; Codes und Geheimnisse nie im Log.
  - Passkeys (WebAuthn) als zweite Methode.
  - Später OIDC (Authentik, Authelia, Keycloak).
- **Geheimnisse verschlüsselt speichern:**
  - betrifft KI-Schlüssel, Kanal-Tokens, TOTP-Geheimnisse;
  - der Schlüssel kommt aus `NEXUS3D_SECRET_KEY` oder einer Datei;
  - Rotation dokumentiert; vorhandene Daten werden migriert.
- **Abnahme:** eine Rechte-Matrix als Test, jede Rolle mal jeder Endpunkt mal jeder Bereich.
  Ein Viewer der Zone A sieht in keiner Antwort einen Namen aus Zone B.

### 2c Alarme

- **Ein Alarm pro Vorfall**, nicht pro Ressource. Die Vorfälle gruppieren über
  Abhängigkeiten schon heute.
- **Auslöser:**
  - Vorfall geöffnet, verschlimmert oder behoben;
  - Status einer Ressource, Zone oder eines Tags;
  - Quelle nicht lesbar;
  - Zertifikat läuft bald ab.
- **Steuerung:**
  - Verzögerung gegen Flattern, Wiederholung, Entwarnung;
  - Wartungsfenster und Stummschalten pro Zone oder Ressource, mit Audit.
- **Kanäle zuerst:** E-Mail (SMTP), Discord, Telegram, Slack.
- **Sicherheit:**
  - Nur ein Admin legt Kanäle an.
  - Kanal-Geheimnisse nur schreibbar, verschlüsselt, nie exportiert.
  - Meldungen enthalten nur Status und Namen, nie Logs.
  - Ziele werden geprüft (keine Zugangsdaten in URLs).
- **Oberfläche:** Glocke mit offenen Alarmen, quittieren, Verlauf.
- **Abnahme:** E2E mit einem lokalen SMTP-Testserver und gemockten Webhooks. Ein simulierter
  Ausfall erzeugt genau eine Meldung, die Entwarnung genau eine.

### 2d KI: Inventar aus einer Beschreibung

- Der Benutzer beschreibt seine Infrastruktur, die KI erzeugt einen **Vorschlag**:
  - nur strukturierte Operationen nach festem Schema: Ressource, Zone und Beziehung
    anlegen;
  - Hand-Ressourcen ändern;
  - Beziehungen **zu** erkannten Ressourcen.
- Der Server prüft jede Operation wie einen Klick.
- Die Vorschau zeigt alles, auch was abgelehnt wurde und warum.
- Erst nach Bestätigung wird angewendet: atomar, auditiert, mit Undo.
- **Erkannte Ressourcen werden nie geändert.** Das erzwingt der Server.
- **Schutz gegen Prompt-Injection.** Grundlage sind die Muster Plan-then-execute,
  Action-Selector und Kontext-Minimierung aus arXiv 2506.08837, dazu OWASP LLM01 und LLM06:
  1. Nichts wird ohne Bestätigung ausgeführt.
  2. Feste Operationen und Felder; unbekannte Felder werden abgelehnt.
  3. **Adressen nur aus dem Text des Benutzers:** URLs, Hosts und Ports in einem Vorschlag
     müssen wörtlich in der Beschreibung stehen, sonst werden sie verworfen.
  4. Wenig Kontext:
     - Die KI bekommt die Beschreibung und die Namen und Typen der vorhandenen Ressourcen,
       als Daten markiert.
     - Keine Logs, Attribute oder Detailtexte.
  5. Budgets für Token und Aufrufe pro Lauf und pro Tag; Kostenanzeige; Prompt-Caching;
     kleines Modell für Vorschläge.
- **Die Untersuchung bleibt wie bisher** (ADR 0012): nur lesende Werkzeuge, Zitat-Pflicht,
  der Text ist nur Anzeige.
- **Abnahme:**
  - Der Prüfstand (M5c) bekommt Injection-Fälle für Vorschläge, auch über Namen erkannter
    Container.
  - Kein Vorschlag enthält eine fremde Adresse oder ändert erkannte Daten.

### M8b Stadt und Themes

- Wie in `docs/phase-1/02-stadt-entwurf.md`:
  - Bezirk = Host oder Zone, Allee = Netz, Gebäudeform = Typ;
  - Höhe = Last, Licht = Status, Bögen = Abhängigkeiten;
  - Kinder (`runs_on`) als Stockwerke oder Anbauten.
- Vier Themes: Neon-Nacht (Vorgabe), Miniatur, Holo, Schwarz-Weiss. Wählbar pro Benutzer.
- Kontextmenüs, Verbinden und „Add here“ wie in der heutigen 3D-Ansicht.
- Performance-Ziel: 300 Ressourcen bei mindestens 50 fps (ADR 0008). Barrierefreiheit:
  Status nie nur über Farbe.
- Für die neue Darstellung muss der Master-Prompt §3.3 per ADR angepasst werden (ADR 0018).
  Den Entwurf zuerst mir vorlegen.

### M7b Agent mit Erkennung

- Wie in `docs/phase-1/01-plan-agent-und-stadt.md`:
  - Go-Agent, ausgehende WSS-Verbindung, Ed25519;
  - Allowlist nur lesender Operationen;
  - signiertes Multi-Arch-Image auf ghcr.io.
- Dazu Erkennung, nur lesend: Docker, ARP-Tabelle, LLDP-Nachbarn, SNMP v2c/v3 lesend.
  Damit entsteht „Netzwerk nachbilden“ von selbst.
- Ein Image zu veröffentlichen ist eine Aktion nach aussen: vorher fragen.

### 2e Szenarien und „Was wäre, wenn“

- Rechtsklick → „What if this fails?“ am eigenen Inventar:
  - Wirkbereich hervorheben, Probe-Vorfall als SIM markiert;
  - nichts an Quellen berührt.
- Szenario-Editor: eine Folge von Ereignissen, gespeichert als YAML, exportierbar,
  abspielbar zum Üben von Alarmen und Untersuchungen.
- **Ändert ADR 0009** (Simulation heute nur Demo): vorher fragen.

### Querschnitt (eigene Gedanken, freigegeben)

- Automatische SQLite-Sicherung mit Aufbewahrung; Wiederherstellung getestet.
- Nexus3d überwacht sich selbst: Gesundheit, optional `/metrics`.
- Lieferkette: signierte Images, SBOM, Abhängigkeits-Updates, Schwachstellen-Scan, sobald
  Actions wieder läuft.
- Das Bedrohungsmodell (`docs/security/threat-model.md`) bei jeder Stufe nachführen.

## 7. Offene Punkte bei mir (nicht ohne mich erledigen)

- **ADR 0016:** Bei den M7a-Review-Korrekturen wurden Details angepasst (Parser-Grenzen,
  Obergrenze von 5000 Abhängigkeiten, `nexus.yaml` wieder wie vorher gelesen). Die
  Entscheidung selbst ist unverändert, aber ich habe das noch nicht abgenickt.
- Fast-Forward von `main` auf `dev` (für Coolify).
- GPU-Messung `/?perf=300`; Live-Auswertung der KI mit meinem Schlüssel (`make eval-llm`,
  kostet Geld).
- Kontaktadresse in `CODE_OF_CONDUCT.md`; Repo öffentlich machen und Tag `v0.1.0`.
- GitHub Actions wieder einschalten, wenn die Minuten zurück sind.

## 8. Erster Schritt

Lies die Dateien aus §1 und prüfe, dass `make check` grün ist. Fasse mir in wenigen Sätzen
zusammen, wie du 2a angehst:

- Datenmodell und Formatänderung;
- welche ADRs neu oder geändert werden;
- Oberfläche;
- Tests.

Dann leg los.
