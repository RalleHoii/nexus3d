# Phase 1: Inventar von Hand und Export (M7a), Agent für entfernte Server (M7b), Stadt-Ansicht (M8)

> Status: **freigegeben** (2026-10-21, Entscheidungen in §6). Planungsdokument wie Phase 0
> auf Deutsch; ADRs, Code und Oberfläche bleiben Englisch.

## 1. Ausgangslage und Ziel

Der Maintainer will Nexus3d produktiv nutzen, nicht als Spielprojekt:

1. **Mehrere Server in verschiedenen Netzen:** Nexus3d läuft auf Server X und überwacht
   die Server Y und Z im selben Netz sowie ein Homelab hinter einem anderen Router (NAT,
   keine Portfreigabe).
2. **Eine Oberfläche mit Wirkung:** eine echte 3D-Stadt, die die Infrastruktur abbildet,
   farblich lebendiger als heute.
3. **Ohne Agent nutzbar:** alles auch von Hand angeben können, und die gesamte
   Konfiguration exportieren und importieren.

Der heutige Docker-Weg (Socket-Proxy, ADR 0013/0014) setzt voraus, dass Nexus3d den Host
direkt erreicht. Das bedeutet unverschlüsseltes HTTP ohne Authentifizierung im Netz und
geht über NAT hinweg gar nicht. Für entfernte Server reicht er nicht.

Massstab ist, wie Portainer (Edge Agent), Komodo (Periphery) und Beszel das Problem lösen:
ein kleiner Agent pro Host. Hier gilt zusätzlich der Grundsatz von Nexus3d: **nur lesen,
technisch erzwungen**.

## 2. M7a: Inventar von Hand, Export und Import

Ziel: Nexus3d soll auch **ganz ohne Agent oder Docker-Zugriff** nutzbar sein, und die
gesamte Konfiguration soll sich sichern, übertragen und versionieren lassen.

### 2.1 Inventar von Hand

- Neue Quellenart **„manual“**: In der Konsole legt der Benutzer Ressourcen selbst an:
  Hosts, Dienste, Container, Datenbanken, Proxys, Netzwerke, aber auch Geräte wie Router,
  NAS oder Switch.
  - Felder: Typ, Name, Zone/Bezirk, frei wählbare Attribute (z. B. IP, Rolle, Standort).
  - Abhängigkeiten zwischen beliebigen Ressourcen, auch zu Ressourcen anderer Quellen
    (eine von Hand angelegte Datenbank, von der eine geprüfte Website abhängt).
- **Status optional per Prüfung:** Jede Ressource kann eine Prüfung erhalten, entweder
  die bestehende HTTP/DNS/TLS-Prüfung oder neu eine **TCP-Port-Prüfung**, die nur
  verbindet und sofort schliesst. Ohne Prüfung ist der Status „unbekannt“ und wird ehrlich
  so angezeigt, nie erfunden.
  - ICMP-Ping entfällt: Er braucht Rohsockets bzw. `NET_RAW` und damit eine
    zusätzliche Fähigkeit im Container.
- Bedienung:
  - Formular und Tabelle mit Mehrfachbearbeitung, Duplizieren und Suche.
  - Massenerfassung per Einfügen einer CSV-Tabelle oder per Import (siehe unten).
- Von Hand angelegte Ressourcen sind in Topologie, Stadt, Incidents und Untersuchungen
  gleichberechtigt. Die Diagnose kann sie über ihre Prüfungen lesen, sonst nicht.

### 2.2 Export und Import

- **Ein Format für alles:** Export als **YAML** (alternativ JSON) mit Versionsnummer,
  kompatibel zu `nexus.yaml`. Dieselbe Datei kann also exportiert, von Hand bearbeitet,
  importiert oder als `nexus.yaml` vom Betreiber eingebunden werden. Enthalten sind:
  - Quellen, das manuelle Inventar, Prüfungen und Abhängigkeiten,
  - Demo, Reverse-Proxy und die Auswahl des KI-Assistenten,
  - die registrierten Server (Agenten, M7b), aber nur als Namen.
- **Nie im Export:** API-Schlüssel, Beitrittstoken, Agent-Schlüssel, Konten,
  Sitzungen. Die Datei sagt ausdrücklich, was neu eingegeben werden muss.
- **Import mit Vorschau:**
  - Die Datei wird streng gegen das Schema geprüft: unbekannte Felder und Ressourcentypen
    abgelehnt, Grössenlimit, YAML ohne Aliase gegen „Billion Laughs“.
  - Die Konsole zeigt die Unterschiede (neu, geändert, entfernt).
  - Du wählst **Zusammenführen** oder **Ersetzen** und bestätigst.
  - Der Import ist atomar: ganz oder gar nicht. Er wird im Audit-Log festgehalten.
  - Die importierte Datei gilt als nicht vertrauenswürdig. Es gelten dieselben Regeln wie
    für Eingaben in der Konsole (keine Zugangsdaten in URLs, Docker nur über Proxy bzw.
    Agent).
- **Auch per API und Befehlszeile** (`nexus3d export` / `nexus3d import --dry-run`), für
  Backups und Versionsverwaltung (z. B. die Konfiguration in einem eigenen Git-Repo).

### 2.3 Abnahme

- Ein Homelab nur aus Hand-Ressourcen mit TCP- und HTTP-Prüfungen ist vollständig
  darstellbar.
- Export → leere Instanz → Import ergibt dieselbe Konfiguration, ohne Geheimnisse
  (Rundlauftest).
- Ungültige oder bösartige Importdateien werden mit klarer Fehlermeldung abgelehnt, ohne
  Teiländerung (Testsuite).
- ADR 0016 (Inventar von Hand, Exportformat) und eine Ergänzung des Bedrohungsmodells.

## 3. M7b: Nexus3d Agent

### 3.1 Architekturentscheidung: ausgehende Verbindung vom Agenten

| Variante | Über NAT | Offener Port am Host | Bewertung |
|---|---|---|---|
| Hub verbindet zum Agenten (Komodo, älteres Beszel) | nein, nur mit Portfreigabe oder VPN | ja | scheidet aus: das Homelab-Szenario fällt weg |
| **Agent verbindet zum Hub** (Portainer Edge, neueres Beszel) | **ja** | **nein** | **gewählt** |
| VPN (WireGuard/Tailscale) plus Proxy | ja, mit Aufwand | im VPN | als Betriebsoption dokumentiert, nicht der Standard |

Der Agent baut eine **WebSocket-Verbindung über TLS** (`wss://`) zu Nexus3d auf. Sie läuft
durch den bestehenden Reverse Proxy (Coolify/Traefik, Caddy, nginx). Über diese eine
Verbindung laufen Anfragen und Antworten in beide Richtungen, mit ID-Zuordnung
(Multiplexing). Der Agent öffnet keinen Port.

### 3.2 Read-only, technisch erzwungen

- Der Agent kennt eine **feste, kleine Liste von Lese-Operationen**: `host_info`,
  `list_containers`, `list_networks`, `container_logs(id, since, tail ≤ 500)` und
  `container_stats(id)` (einmalig, `one-shot`). Dazu kommt eine lokale Abonnierung von
  Docker-`events`, gefiltert auf Container-Zustandswechsel. Er sendet sie als
  Zustandsänderung, damit die Topologie in Sekunden aktuell ist statt erst nach dem
  nächsten Abgleich.
- **Keine generische Weiterleitung:** Der Hub schickt Operationsnamen (Enum) mit
  begrenzten, typisierten Parametern, keine Pfade, URLs oder Befehle. Unbekannte
  Operationen und Parameter lehnt der Agent ab. Auch ein kompromittierter Hub kann dem
  Agenten also nichts befehlen, was er nicht kennt. Container-IDs werden auf
  `[0-9a-f]{12,64}` geprüft.
- Gegenüber dem Docker-Socket sendet der Agent ausschliesslich `GET` auf genau die
  Endpunkte dieser Liste. Container-Inspect (Umgebungsvariablen), `exec`, `attach`,
  `archive` und `export` ruft er nie auf. Wie heute verwirft er Kommandozeilen und Labels
  bis auf Compose-Projekt und -Service schon an der Quelle.
- Tests belegen es wie in M6: ein Integrationstest gegen einen echten Docker-Daemon, der
  zeigt, dass jede nicht gelistete Operation abgelehnt wird und kein Schreibzugriff
  stattfindet.

### 3.3 Identität und Vertrauen

1. **Registrierung:** In der Konsole unter *Servers → Add server* gibt der Benutzer einen
   Namen ein. Nexus3d erzeugt einen **Einmal-Beitrittstoken**: zufällig, 256 Bit, 1 Stunde
   gültig, nur gehasht gespeichert, nur einmal angezeigt. Die Konsole zeigt einen
   fertigen `docker run`- bzw. Compose-Schnipsel zum Kopieren.
2. **Schlüsselpaar statt Dauertoken:** Beim ersten Start erzeugt der Agent lokal ein
   **Ed25519-Schlüsselpaar**. Der private Schlüssel liegt in seinem Volume und verlässt den
   Host nie. Mit dem Beitrittstoken registriert der Agent seinen öffentlichen Schlüssel.
   Danach ist der Token verbraucht.
3. **Jede Verbindung:** Der Hub schickt eine Zufalls-Challenge, der Agent signiert sie.
   Damit gibt es kein wiederverwendbares Geheimnis in der Leitung und keinen Replay.
4. **Widerruf und Rotation:** Ein Agent lässt sich in der Konsole sofort sperren; offene
   Verbindungen werden getrennt. Eine Schlüsselrotation ist möglich. Jede dieser Aktionen
   landet im Audit-Log.
5. **TLS:** Der Agent verlangt `wss://`. `ws://` ist nur für Loopback und private Netze mit
   ausdrücklichem Schalter erlaubt (`NEXUS3D_AGENT_INSECURE=1`). Für Homelabs mit eigenem
   Zertifikat gibt es optional das **Pinning** des Server-Zertifikats, dessen Fingerprint im
   Beitrittsschnipsel steht.

### 3.4 Robustheit und Effizienz

- **Heartbeat** alle 15 s. Ohne Heartbeat gelten die Signale des Hosts nach der TTL als
  veraltet, und es entsteht ein Incident „host unreachable“; die bestehende Logik aus M3
  greift.
- **Reconnect** mit exponentiellem Backoff und Jitter, damit nach einem Hub-Neustart
  nicht alle Agenten gleichzeitig anklopfen.
- **Grenzen** auf beiden Seiten: maximale Nachrichtengrösse, gleichzeitige Anfragen pro
  Agent, Timeouts pro Operation, Rate-Limit für Ereignisse. Zielgrösse sind 50 Hosts und
  2000 Container auf einer bescheidenen Instanz. Ein Lasttest belegt das.
- **Versionierung:** Das Protokoll ist versioniert und wird beim Verbindungsaufbau
  ausgehandelt. Die Konsole zeigt die Agent-Version und warnt vor veralteten Agenten.
  Beide Seiten validieren gegen ein Schema; fehlerhafte Nachrichten verwerfen sie und
  zählen mit.
- **Laufende Untersuchungen** nutzen den Agenten wie heute den Docker-Connector über das
  Source-Gateway (Werkzeuge nehmen weiterhin nur Ressourcen-IDs, ADR 0004).

### 3.5 Agent selbst

- **Sprache: Go (Empfehlung).** Damit entsteht ein einzelnes statisches Binary
  (`CGO_ENABLED=0`) in einem **distroless/static**-Image von etwa 10 MB, mit wenig
  Angriffsfläche, ohne Interpreter und für amd64, arm64 und armv7 (Raspberry Pi im
  Homelab). Portainer- und Beszel-Agenten sind ebenfalls in Go geschrieben.
  Alternative ist **Python**, gleicher Stack wie das Backend: ein Image von etwa 60 MB mit
  Interpreter, langsamerer Start, aber keine zweite Sprache im Repo. Go ist eine
  Stack-Erweiterung und braucht deine Freigabe.
- **Härtung:** Read-only-Dateisystem, `cap_drop: ALL`, `no-new-privileges`, Socket mit
  `:ro` eingebunden (schützt nur die Datei; die eigentliche Sperre ist die Operationsliste)
  und eine Speicherbegrenzung. Er läuft als Nicht-Root mit der Gruppe des Sockets, wo das
  geht (`--group-add`).
- **Lieferkette:** Image auf **ghcr.io**, Multi-Arch, mit **SBOM** und **Signatur**
  (cosign, keyless über GitHub OIDC) und reproduzierbarem Build. Die Versionen sind
  gepinnt, die Abhängigkeiten minimal und lizenzgeprüft (keine Copyleft-Lizenzen ohne
  Rückfrage).

### 3.6 Oberfläche

- Neuer Bereich **Servers**: Liste aller Agenten mit Status (verbunden, getrennt seit …,
  gesperrt), Version, letzter Verbindung und Anzahl Container. Dazu die Aktionen
  *Add server*, *Revoke* und *Rotate key*.
- **Add server** zeigt den Befehl für `docker run`, für Compose und für Coolify (als
  Text) und wartet live, bis sich der Agent meldet („Verbunden: 14 Container gefunden“).
- Der Docker-Schritt im Einrichtungsassistenten wird zu „Server hinzufügen“. Der heutige
  Socket-Proxy bleibt für den lokalen Host möglich.

### 3.7 ADR, Bedrohungsmodell, Abnahme

- **ADR 0017** (Agent und Protokoll) und eine Ergänzung des Bedrohungsmodells um diese
  Bedrohungen: übernommener Hub, übernommener Agent, gestohlener Beitrittstoken,
  Man-in-the-Middle, Replay, falsche Daten eines Agenten über fremde Hosts
  (Identitätsbindung), Überlastung, Log-Injection.
- **Unabhängige Sicherheitsprüfung** mit aktiven Angriffsversuchen auf Protokoll und
  Agent, wie bei ADR 0014.
- **Abnahme:**
  - Ein Agent auf einem zweiten Host hinter NAT erscheint innerhalb von 30 s in der
    Konsole.
  - Zustandswechsel eines Containers sind innerhalb von 5 s sichtbar.
  - Jede nicht gelistete Operation wird im Integrationstest abgelehnt.
  - Ein widerrufener Agent ist sofort getrennt und kann sich nicht wieder verbinden.
  - Ein Lasttest mit 50 simulierten Agenten und 2000 Containern hält die Grenzen ein.
  - Die Images sind signiert, mit SBOM, für amd64 und arm64.

## 4. M8: Stadt-Ansicht

### 4.1 Den Einwand aus Phase 0 ernst nehmen

Phase 0 hat die Stadt abgelehnt: „Höhe ≠ Bedeutung, Abhängigkeiten schlecht kodiert“.
Die Stadt wird deshalb so entworfen, dass **jede sichtbare Eigenschaft genau eine feste
Bedeutung hat**, und die Legende sagt welche. Die 2D-Liste bleibt vollwertig, die heutige
technische Topologie bleibt als Ansicht wählbar.

| Stadt | Bedeutet | Kodierung |
|---|---|---|
| **Bezirk** (Häuserblock auf eigener Platte) | ein Host bzw. eine Zone | eigene Akzentfarbe pro Bezirk, Name als Strassenschild |
| **Gebäude** | Container, Dienst, VM | Grundriss und Form nach Typ (Datenbank = Silo, Proxy = Torbau, Website = Turm mit Antenne am Stadtrand) |
| **Gebäudehöhe** | **eine** wählbare Kennzahl, Standard CPU- oder Speicherlast (aus `container_stats`) | stufenlos, mit Legende; ohne Messwert flach mit gestrichelter Kante |
| **Fensterlicht** | Status | gesund: warmes, ruhiges Licht; degradiert: Bernstein, flackernd; ausgefallen: dunkel, rotes Warnlicht auf dem Dach, Rauchsäule; unbekannt/veraltet: ausgegraut |
| **Strassen** | Netzwerke und Abhängigkeiten | Hauptstrassen = Netzwerke, Gassen = direkte Abhängigkeiten. **Verkehr** (Lichtpunkte) zeigt die Richtung der Abhängigkeit; bei einem Incident stockt er rot entlang des betroffenen Pfads |
| **Stadtrand** | Aussenwelt | DNS, Zertifikate, externe Websites als Leuchttürme und Antennen |

Status wird nie nur über Farbe kodiert: Warnlicht, Rauch, Flackern und dazu die Symbole
der Liste (Farbsehschwäche, WCAG).

### 4.2 Gestaltung

- **Nachtstadt** als Grundstimmung: tiefes Blauschwarz, Nebel in der Tiefe, weiche
  Schatten. Akzente in **Neon**, sparsam und bedeutungstragend (Bezirksfarben, Verkehr,
  Warnlichter). Dazu eine Bloom-Nachbearbeitung nur auf leuchtenden Teilen.
- **Themes (entschieden 2026-10-21, `02-stadt-entwurf.md`):** Neon-Nacht (Standard),
  Miniatur-Modell, Holo-Blaupause und Schwarz-Weiss, wählbar pro Benutzer. Gleiche
  Kodierung in allen; Schwarz-Weiss zeigt den Status ohne Farbe.
- **Farbsystem neu:** Die heutige Palette (ADR 0007, angelehnt an deine Website, Ember-Orange)
  wirkt zurückhaltend. Vorschlag: eine dunkle Basis mit kühler Grundtönung (Petrol,
  Indigo), Bezirksakzente aus einer harmonischen Reihe (Cyan, Violett, Magenta, Lime,
  Bernstein) und klar abgesetzte Statusfarben. Ember bleibt die Markenfarbe für
  Aktionen. Diese Abweichung von ADR 0007 braucht deine Freigabe.
- **Bewegung mit Zweck:** Verkehr, Flackern bei Störungen und eine sanfte Kamerafahrt zum
  Incident. „Reduzierte Bewegung“ wird respektiert. Es gibt keine Dauer-Animation ohne
  Bedeutung; das hält auch die GPU-Last klein.
- **Bedienung:**
  - Orbit, Zoom und Klick auf ein Gebäude öffnet das Detailpanel.
  - Ein Doppelklick auf einen Bezirk zoomt hinein.
  - Die Suche fliegt zur Ressource.
  - Ein Incident hebt den betroffenen Pfad hervor und blendet den Rest ab.

### 4.3 Technik und Leistung

- Bleibt bei React Three Fiber und three.js. Neu dazu kommt `@react-three/postprocessing`
  (MIT) für Bloom; die Lizenz wird vor Aufnahme geprüft.
- Gleichartige Gebäude werden mit `InstancedMesh` gezeichnet, die Bezirke aus
  zusammengeführter Geometrie. Dazu kommen Detailstufen (LOD: Fenster und Rauch nur aus
  der Nähe), Labels nur bei Hover, Auswahl oder in der Nähe, und gerendert wird bei
  Bedarf wie heute.
- **Layout deterministisch** wie heute (ADR 0008): Bezirke im Raster, Gebäude nach Ebene,
  Strassen aus den Relationen. Gleiches Inventar ergibt dieselbe Stadt, das ist wichtig
  für Orientierung und Screenshot-Tests.
- **Budget:** 300 Ressourcen ≥ 50 fps auf integrierter GPU, 2000 Ressourcen ≥ 30 fps.
  Gemessen wird auf echter Hardware (offen seit ADR 0008, `/?perf=…`).

### 4.4 Vorgehen: erst Entwurf, dann Bau

1. **Design-Spike (zuerst, ohne Umbau):** Drei visuelle Richtungen als gerenderte
   Standbilder derselben Demo-Infrastruktur, zum Beispiel „Neon-Nacht“, „Miniatur-Modell
   (Tilt-Shift, warm)“ und „Holografische Blaupause“. **Du wählst eine aus**, wir
   schärfen sie in ein bis zwei Runden nach.
2. Danach Umsetzung als neue Standardansicht, die technische Topologie und die Liste
   bleiben.
3. **ADR 0018** (Stadt-Ansicht, löst Teile von ADR 0008 und 0007 ab) und eine Änderung des
   Master-Prompts §3.3: Die Stadt-Metapher war dort ausdrücklich ausgeschlossen.
4. **Abnahme:**
   - Du hast die Richtung freigegeben.
   - Jede Kodierung steht in einer Legende.
   - Die Status sind auch ohne Farbe erkennbar.
   - Das Leistungsbudget ist auf deiner Hardware gemessen.
   - E2E und Screenshot-Tests sind grün.
   - Die 2D-Liste ist unverändert vollständig.

## 5. Reihenfolge und Aufwand

| Schritt | Inhalt | Aufwand (grob) |
|---|---|---|
| M8a | Design-Spike Stadt: drei Richtungen als Bilder, du wählst | 1–2 Tage, parallel möglich |
| M7a | Inventar von Hand, TCP-Prüfung, Export/Import mit Vorschau | ≈ 1 Woche |
| M7b | Agent, Protokoll, Registrierung, Servers-Bereich, Härtung, Prüfung | ≈ 2 Wochen |
| M8b | Stadt-Ansicht bauen, neues Farbsystem, Leistung | ≈ 2 Wochen |

Empfehlung: **M8a sofort**, weil es nur Bilder sind und deine Entscheidung früh braucht.
Danach **M7a**: Es ist ohne neue Infrastruktur sofort nutzbar und legt das Exportformat
fest, das der Agent später mitbenutzt. Dann **M7b**, das die Stadt mit echten Kennzahlen
(CPU, Speicher) speist, und zuletzt **M8b**.

## 6. Entscheidungen (2026-10-21)

1. Agent in **Go**: Stack-Erweiterung freigegeben.
2. Agent-Image wird **öffentlich auf ghcr.io** veröffentlicht, auch solange das Repo privat
   ist: freigegeben.
3. **Stadt-Metapher und neues Farbsystem**: freigegeben. Master-Prompt §3.3 sowie ADR 0007
   und 0008 werden mit ADR 0018 angepasst.
4. Reihenfolge **M8a → M7a → M7b → M8b**: freigegeben. Die Dauer ist zweitrangig.
