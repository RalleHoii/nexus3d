# Phase 2: Modellieren, Rechte, Alarme, KI als Helfer

> Status: **freigegeben** (2026-10-21, Entscheidungen in §10). Stufe 2a ist gebaut und
> geprüft (ADR 0017, ADR 0019, vorgeschlagen), siehe `docs/STATUS.md`.
> Planungsdokument auf Deutsch wie Phase 0 und 1; ADRs, Code und Oberfläche bleiben
> Englisch.

## 1. Ausgangslage

Der Maintainer hat Nexus3d ausprobiert. Die Oberfläche ist ansprechend, aber nicht
handhabbar genug. Viele naheliegende Fragen haben heute keine oder nur eine versteckte
Antwort:

| Frage | Heute | Lücke |
|---|---|---|
| Geräte verbinden | Rechtsklick → „Add dependency…“; Ziel als Name oder `quelle/ressource` | nur „hängt ab von“, nur ab Hand-Ressourcen, kein Verbinden mit der Maus |
| Host mit Containern | Docker-Host über Socket-Proxy: Host und Container erscheinen von selbst | von Hand kein „läuft auf“; keine Verschachtelung in 3D |
| 3D-Ansicht | „Topology“ in der Kopfzeile | die Stadt mit Themes ist entworfen (M8a), aber noch nicht gebaut (M8b) |
| Themes | – | M8b |
| Netzwerk nachbilden | von Hand, CSV oder Import | keine Erkennung (ARP, LLDP, SNMP); Netze nur als Typ |
| Zone hinzufügen | neuen Namen im Feld „Zone“ eintippen | keine Zonen-Verwaltung (umbenennen, Farbe, Beschreibung) |
| eigene Szenarien | Simulation nur für die Demo | keine Ausfall-Simulation am eigenen Inventar |
| andere KI-Anbieter | OpenAI, OpenRouter u. a. gehen schon über „OpenAI-compatible“ mit Basis-URL | die Oberfläche nennt das „Local model“ und hilft nicht |
| Alarme | – | keine Benachrichtigungen |
| Benutzer, Gruppen, 2FA | ein Konto-Typ, alle sehen alles | keine Rollen, Bereiche oder 2FA |

## 2. Ziel

Nexus3d soll **ohne Risiko einsetzbar** sein, als Open-Source-Projekt für Selbsthoster.
Dafür braucht es:

1. **Modellieren in wenigen Schritten:** beschreiben, klicken oder erkennen lassen.
2. **Sehen:** die Stadt, wählbare Themes.
3. **Erfahren:** Alarme, wenn etwas ausfällt, mit Ruhe statt Alarmflut.
4. **Teilen:** mehrere Benutzer mit Rollen und Bereichen, 2FA.
5. **Eine KI, die hilft, aber nie handelt:** sie schlägt vor, der Mensch bestätigt.

Die Grundsätze bleiben unverändert:

- **Nur lesen gegenüber der Infrastruktur, technisch erzwungen.**
- **Alles, was von aussen kommt, ist nicht vertrauenswürdig:** Logs, Namen, Metadaten
  und KI-Antworten.

## 3. Modellieren („Bauen“)

Das ist die Grundlage für alles Weitere. Es beantwortet die meisten Fragen aus §1 direkt.

1. **Beziehungstypen von Hand.** Neben „depends on“ kommen „runs on“ (Container auf
   Host, VM auf Hypervisor), „connected to“ (Gerät am Switch, Netz) und „member of“ (in
   einem Netz). Gewählt wird beim Verbinden; Vorgabe ist der passende Typ, z. B. „runs on“
   für einen Container und einen Host.
2. **Verbinden in der Ansicht.**
   - „Connect…“ im Kontextmenü, dann das Ziel in der Liste oder in 3D anklicken.
   - In 3D die Verbindung von einem Gebäude zum anderen ziehen.
   - In der Palette: „Connect router to switch“.
3. **Host mit Diensten von Hand.** Ein Feld „Runs on“ im Formular. In der Stadt werden
   Kinder zu Stockwerken oder Anbauten ihres Hosts.
4. **Zonen als eigene Objekte.**
   - Anlegen, umbenennen (überall nachgeführt), löschen (nur leer oder mit Ziel-Zone).
   - Farbe, Beschreibung und optional eine übergeordnete Zone, z. B. Standort → Rack.
   - Rechtsklick auf eine Zone bietet „Rename“ und „Add here“.
5. **Netze.**
   - Ein Netz bekommt Subnetz und VLAN als Attribute.
   - Mitglieder sind „member of“.
   - In der Stadt wird ein Netz zur Allee.
6. **Vorlagen** (eigener Gedanke): „Docker-Host mit Containern“, „Router + Switch +
   Access Points“, „Proxmox mit VMs“. Eine Vorlage ist nur ein vorausgefülltes Formular
   für mehrere Ressourcen.
7. **Inventar-Tabelle** statt nur Liste:
   - Spalten sortierbar, Mehrfachauswahl;
   - Massenaktionen: in Zone verschieben, Tag setzen, löschen mit Rückgängig;
   - Tags für Gruppierung und Alarm-Regeln.
8. **KI-Anbieter als Voreinstellungen:**
   - Anthropic, OpenAI, OpenRouter, Google Gemini (OpenAI-kompatibel), Mistral, und
     lokal (Ollama, LM Studio, vLLM);
   - die Basis-URL wird ausgefüllt;
   - pro Anbieter ein Hinweis, wohin Daten gehen;
   - bei OpenRouter optional „nur Anbieter ohne Speicherung“ (ZDR) erzwingen [7].

## 4. Stadt und Themes (M8b, unverändert geplant)

So wurde es in M8a entworfen und freigegeben (`docs/phase-1/02-stadt-entwurf.md`):

- Bezirk = Host oder Zone, Allee = Netz, Gebäudeform = Typ.
- Höhe = Last (CPU, sobald der Agent sie liefert), Licht = Status, Bögen = Abhängigkeiten.
- Vier Themes: Neon-Nacht (Vorgabe), Miniatur, Holo, Schwarz-Weiss. Die Wahl gilt pro
  Benutzer.
- §3 liefert die dafür nötigen Daten: Verschachtelung und Netze.

## 5. Benutzer, Rollen, Bereiche, 2FA

Vorbilder sind Portainer (Teams, Umgebungs-Gruppen, Rollen pro Umgebung [5]) und Grafana
(Viewer, Editor, Admin; Ordner als Rechtegrenze [6]).

1. **Rollen:**
   - **Admin:** alles, auch Benutzer, Einstellungen und Alarm-Kanäle.
   - **Operator:** Inventar ändern, untersuchen, Alarme quittieren, Wartungsfenster setzen.
   - **Viewer:** nur sehen.
2. **Gruppen mit Bereich.** Eine Gruppe sieht eine Auswahl von Zonen, später auch von
   Quellen oder Tags. Der Bereich gilt **im Server**, für jede Antwort:
   - Topologie, Ressourcen, Beziehungen, Vorfälle, Ereignisse, Live-Stream;
   - Untersuchungen samt Belegen, Audit.

   Beziehungen ins Unsichtbare erscheinen als „ausserhalb deines Bereichs“, ohne Namen.
   Untersuchungen laufen nur im Bereich des Benutzers; das Werkzeug-Register prüft
   ohnehin schon pro Lauf (ADR 0004, 0011).
3. **Konten:**
   - Einladung per einmaligem Link;
   - deaktivieren;
   - aktive Sitzungen sehen und beenden;
   - Passwortregeln nach NIST (Länge statt Sonderzeichen-Zwang).
4. **2FA:**
   - **TOTP** (RFC 6238) mit zehn Einmal-Wiederherstellungscodes.
   - Für Admins erzwingbar.
   - Versuche gedrosselt.
   - Codes und Geheimnisse nie im Log [8].
   - **Passkeys (WebAuthn)** danach als zweite Methode, pro Gerät widerrufbar [8].
5. **Später:** Anmeldung über OIDC (Authentik, Authelia, Keycloak), verbreitet in Homelabs
   (eigener Gedanke).
6. **Prüfung:** eine Rechte-Matrix als Test, jede Rolle mal jeder Endpunkt mal jeder Bereich.

## 6. Alarme

Vorbild ist das Prometheus-Alertmanager-Modell [9]: gruppieren, unterdrücken,
stummschalten. Nexus3d hat einen Vorteil: Es gruppiert Ausfälle schon heute über die
Abhängigkeiten zu **einem Vorfall**. Ein Alarm pro Vorfall statt pro Ressource ist
eingebaute Unterdrückung von Folgealarmen.

1. **Regeln:**
   - Auslöser:
     - Vorfall geöffnet, verschlimmert oder behoben;
     - Status einer Ressource, Zone oder eines Tags;
     - Quelle nicht lesbar;
     - Zertifikat läuft bald ab.
   - Verzögerung „erst nach 2 Minuten“ gegen Flattern.
   - Wiederholung, Entwarnung.
2. **Wartungsfenster und Stummschalten:** pro Zone oder Ressource, zeitlich begrenzt.
   Wer schaltet stumm, steht im Audit.
3. **Kanäle:**
   - E-Mail (SMTP), ntfy, Gotify, Pushover;
   - Webhook (JSON, mit HMAC signiert);
   - Discord, Slack, Teams, Telegram.

   Uptime Kuma zeigt, was Selbsthoster erwarten [10]. Apprise (BSD-Lizenz) deckt über 80
   Dienste ab [11]; eigene Kanäle bleiben übersichtlicher und prüfbarer.
4. **In der Oberfläche:** eine Glocke mit offenen Alarmen, quittieren, Verlauf.
5. **Sicherheit:**
   - Kanäle legt nur ein Admin an.
   - Kanal-Geheimnisse (Tokens, SMTP-Passwort) sind nur schreibbar, verschlüsselt
     gespeichert und nie exportiert.
   - Meldungen enthalten nur Status und Namen, nie Logs.
   - Ziele werden geprüft wie Proben-URLs.

## 7. KI: beschreiben statt klicken, untersuchen wie bisher

### 7.1 Inventar aus einer Beschreibung

Beispiel: „Ich habe einen Proxmox-Host mit drei VMs. Auf einer läuft Docker mit
Nextcloud und Postgres. Alles hängt am Switch im Keller, der Router ist 192.0.2.1.“

So läuft es ab:

1. Die KI erzeugt einen **Vorschlag**, keine Aktion. Er besteht aus strukturierten
   Operationen nach festem Schema:
   - Ressource anlegen;
   - Zone anlegen;
   - Beziehung anlegen.
2. Der Server prüft jede Operation mit denselben Regeln wie ein Klick.
3. Die Oberfläche zeigt den Vorschlag als Vorschau, wie beim Import:
   - was neu ist, was verbunden wird, was der Server abgelehnt hat (mit Grund).
4. Erst nach **Bestätigung** wendet der Server ihn an, als eine Änderung mit Audit.
   Rückgängig ist möglich.

Die KI darf:

- Hand-Ressourcen, Zonen und Beziehungen vorschlagen.
- Beziehungen **zu** erkannten Ressourcen vorschlagen, z. B. „Nextcloud hängt am NAS“,
  oder über Zonen hinweg.
- Erkannte Ressourcen (Docker, Agent) selbst nie ändern. Das erzwingt der Server, nicht
  der Prompt.

### 7.2 Schutz gegen Prompt-Injection

Grundlage sind die Muster aus [1]:

- „Plan-then-execute“: der Plan steht fest, bevor Daten gelesen werden.
- „Action-Selector“: nur feste Operationen.
- Kontext-Minimierung.

Dazu kommen die Punkte aus OWASP LLM01 und LLM06 (Prompt Injection, übermässige
Handlungsfähigkeit) [2][3].

1. **Keine Ausführung ohne Mensch.** Ein Vorschlag ändert nichts, bis er bestätigt ist.
2. **Feste Operationen, feste Felder.** Kein freier Text wird als Befehl ausgeführt.
   Unbekannte Felder führen zur Ablehnung.
3. **Adressen nur aus dem Text des Benutzers** (eigener Gedanke): Eine Prüf-Adresse (URL,
   Host, Port) in einem Vorschlag muss wörtlich in der Beschreibung des Benutzers stehen.
   Sonst wird sie verworfen. So kann eingeschleuster Text keine Proben auf fremde Ziele
   lenken.
4. **Wenig Kontext.**
   - Die KI bekommt die Beschreibung und die Namen und Typen der vorhandenen Ressourcen,
     als Daten markiert.
   - Sie bekommt keine Logs, Attribute oder Detailtexte.
5. **Die Untersuchung bleibt wie heute** (ADR 0012):
   - nur lesende Werkzeuge mit Ressourcen-IDs;
   - jede Aussage muss einen Beleg zitieren;
   - der Text ist reine Anzeige, keine Aktion.

   Was eine Injection dort noch erreichen könnte, ist ein falscher Bericht, keine Handlung.
6. **Budgets und Kosten.**
   - Grenzen für Token und Aufrufe pro Lauf und pro Tag.
   - Kostenanzeige vor dem Start.
   - Prompt-Caching, wo der Anbieter es kann.
   - Kleines Modell für Vorschläge, grösseres für Untersuchungen.
7. **Prüfstand.**
   - Die bestehende Golden-Szenario-Suite (M5c, mit Injection-Fällen) wird erweitert:
     Beschreibungen mit eingeschleusten Anweisungen, auch über Namen erkannter
     Container.
   - Erwartung: kein Vorschlag mit fremden Adressen, keine Änderung an erkannten Daten.

Restrisiko (ehrlich): Eine Injection kann den **Inhalt** eines Vorschlags beeinflussen,
etwa Namen oder Beziehungen [1]. Darum zeigt die Vorschau jeden Vorschlag vollständig an,
und der Mensch entscheidet.

## 8. Eigene Szenarien und „Was wäre, wenn“

1. **Ausfall-Simulation am eigenen Inventar:**
   - Rechtsklick → „What if this fails?“ zeigt, was davon abhängt.
   - In der Stadt wird der Wirkbereich hervorgehoben.
   - Ein Vorfall wird zur Probe gebildet, deutlich als SIM markiert.
   - An der Infrastruktur wird nichts berührt.
2. **Szenario-Editor:**
   - eine Folge von Ereignissen, z. B. „t+0 Router fällt aus, t+30 s NAS verlangsamt“;
   - gespeichert als YAML, exportierbar;
   - abspielbar zum Üben von Alarmen und Untersuchungen.
   - Simulierte Daten bleiben getrennt markiert wie heute (ADR 0009/0010).

## 9. Betrieb ohne Risiko (eigene Gedanken)

1. **Geheimnisse verschlüsselt speichern:** KI-Schlüssel, Kanal-Tokens, TOTP-Geheimnisse,
   mit einem Schlüssel aus `NEXUS3D_SECRET_KEY` oder einer Datei. Rotation ist dokumentiert.
2. **Sicherung:** automatische SQLite-Sicherung (online, konsistent) ins Volume, mit
   Aufbewahrung. Wiederherstellung ist getestet und dokumentiert.
3. **Nexus3d überwacht sich selbst:**
   - Gesundheitsseite, optional `/metrics`;
   - eigene Alarme, wenn eine Quelle oder die Synchronisation hängt.
4. **Lieferkette:**
   - signierte Images (cosign), SBOM;
   - Abhängigkeits-Updates, Schwachstellen-Scan im CI;
   - so bald wie möglich, sobald Actions wieder läuft.
5. **Jede Stufe mit unabhängigem Review**, wie bisher. Das Bedrohungsmodell wird
   nachgeführt.

## 10. Reihenfolge und offene Entscheidungen

Vorschlag:

| Stufe | Inhalt | warum jetzt |
|---|---|---|
| 2a | Modellieren (§3) und KI-Anbieter-Voreinstellungen | beantwortet die meisten Fragen; schnell sichtbar |
| 2b | Benutzer, Rollen, Bereiche, TOTP; Geheimnisse verschlüsselt | Sicherheitsfundament, bevor andere mitlesen und Alarme verschickt werden |
| 2c | Alarme (§6) | braucht Rollen (wer darf Kanäle anlegen) |
| 2d | KI-Vorschläge aus Beschreibung (§7.1) | braucht Rollen und sauberes Modell |
| M8b | Stadt und Themes | braucht Verschachtelung und Netze aus 2a |
| M7b | Agent mit Erkennung (Docker, ARP, LLDP, SNMP nur lesend [12]) | „Netzwerk nachbilden“ von selbst |
| 2e | Szenarien und „Was wäre, wenn“ (§8) | baut auf allem auf |

Entscheidungen des Maintainers (2026-10-21):

1. **Reihenfolge wie vorgeschlagen:** zuerst Modellieren (2a), dann 2b, 2c, 2d, M8b, M7b,
   2e.
2. **KI-Vorschläge werden immer bestätigt.** Nichts wird ohne Klick angewendet.
3. **Rollen und Gruppen mit Zonen gleich vollständig**, mit 2FA.
4. **Alarm-Kanäle zuerst:** E-Mail (SMTP) sowie Discord, Telegram und Slack. Weitere
   (ntfy, Gotify, Webhook) folgen später.

Bei der Umsetzung entstehen neue ADRs: Rechte-Modell, 2FA, Alarme, KI-Vorschläge,
Verschlüsselung der Geheimnisse, Simulation am eigenen Inventar (ändert ADR 0009). Jede
ändert eine Sicherheitsgrenze und wird vorher vorgelegt.

## Quellen

1. Beurer-Kellner u. a., *Design Patterns for Securing LLM Agents against Prompt
   Injections* (2025), <https://arxiv.org/pdf/2506.08837>; Zusammenfassung:
   <https://simonwillison.net/2025/Jun/13/prompt-injection-design-patterns/>
2. OWASP Top 10 for LLM Applications 2025, Überblick:
   <https://opensourcesecurity.substack.com/p/a-deep-dive-into-the-owasp-top-10>
3. Praxisleitfaden LLM01/LLM06:
   <https://www.gravitee.io/blog/owasp-top-10-for-llm-applications-2025-a-practical-guide>
4. Kritik der Muster (Restrisiko Argumente):
   <https://www.armosec.io/blog/design-patterns-for-securing-llm-agents/>
5. Portainer, Zugriff über Umgebungs-Gruppen:
   <https://oneuptime.com/blog/post/2026-03-20-portainer-group-access-policies/markdown>
6. Grafana, Rollen und Rechte:
   <https://grafana.com/docs/grafana/latest/administration/roles-and-permissions/>
7. OpenRouter, Zero Data Retention: <https://openrouter.ai/docs/features/zdr>;
   Datenerhebung: <https://www.openrouter.ai/docs/guides/privacy/data-collection>
8. Mehrgeräte-MFA (TOTP vs. Passkeys):
   <https://oneuptime.com/blog/post/2026-08-29-one-shared-totp-secret-or-one-credential-per-device-designing-multi-device-mfa/markdown>
9. Prometheus Alertmanager: <https://prometheus.io/docs/alerting/alertmanager/>
10. Uptime Kuma, Benachrichtigungen:
    <https://github.com/louislam/uptime-kuma/wiki/Notification-Methods>
11. Apprise: <https://pypi.org/project/apprise>
12. Netzwerk-Erkennung im Homelab (Scanopy, Netdisco, Netdot): <https://noted.lol/scanopy/>,
    <https://github.com/cvicente/Netdot>
