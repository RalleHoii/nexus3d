# Phase 1: Agent für entfernte Server (M7) und Stadt-Ansicht (M8)

> Status: **Entwurf zur Freigabe** (2026-10-21). Planungsdokument wie Phase 0 auf Deutsch;
> ADRs, Code und Oberfläche bleiben Englisch. Nichts davon ist umgesetzt.

## 1. Ausgangslage und Ziel

Der Maintainer will Nexus3d produktiv nutzen, nicht als Spielprojekt:

1. **Mehrere Server in verschiedenen Netzen:** Nexus3d läuft auf Server X und überwacht
   die Server Y und Z im selben Netz sowie ein Homelab hinter einem anderen Router (NAT,
   keine Portfreigabe).
2. **Eine Oberfläche mit Wirkung:** eine echte 3D-Stadt, die die Infrastruktur abbildet,
   farblich lebendiger als heute.

Der heutige Docker-Weg (Socket-Proxy, ADR 0013/0014) setzt voraus, dass Nexus3d den Host
direkt erreicht. Das bedeutet unverschlüsseltes HTTP ohne Authentifizierung im Netz und
geht über NAT hinweg gar nicht. Für entfernte Server reicht er nicht.

Massstab ist, wie Portainer (Edge Agent), Komodo (Periphery) und Beszel das Problem lösen:
ein kleiner Agent pro Host. Hier gilt zusätzlich der Grundsatz von Nexus3d: **nur lesen,
technisch erzwungen**.

## 2. M7: Nexus3d Agent

### 2.1 Architekturentscheidung: ausgehende Verbindung vom Agenten

| Variante | Über NAT | Offener Port am Host | Bewertung |
|---|---|---|---|
| Hub verbindet zum Agenten (Komodo, älteres Beszel) | nein, nur mit Portfreigabe oder VPN | ja | scheidet aus: das Homelab-Szenario fällt weg |
| **Agent verbindet zum Hub** (Portainer Edge, neueres Beszel) | **ja** | **nein** | **gewählt** |
| VPN (WireGuard/Tailscale) plus Proxy | ja, mit Aufwand | im VPN | als Betriebsoption dokumentiert, nicht der Standard |

Der Agent baut eine **WebSocket-Verbindung über TLS** (`wss://`) zu Nexus3d auf. Sie läuft
durch den bestehenden Reverse Proxy (Coolify/Traefik, Caddy, nginx). Über diese eine
Verbindung laufen Anfragen und Antworten in beide Richtungen, mit ID-Zuordnung
(Multiplexing). Der Agent öffnet keinen Port.

### 2.2 Read-only, technisch erzwungen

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

### 2.3 Identität und Vertrauen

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

### 2.4 Robustheit und Effizienz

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

### 2.5 Agent selbst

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

### 2.6 Oberfläche

- Neuer Bereich **Servers**: Liste aller Agenten mit Status (verbunden, getrennt seit …,
  gesperrt), Version, letzter Verbindung und Anzahl Container. Dazu die Aktionen
  *Add server*, *Revoke* und *Rotate key*.
- **Add server** zeigt den Befehl für `docker run`, für Compose und für Coolify (als
  Text) und wartet live, bis sich der Agent meldet („Verbunden: 14 Container gefunden“).
- Der Docker-Schritt im Einrichtungsassistenten wird zu „Server hinzufügen“. Der heutige
  Socket-Proxy bleibt für den lokalen Host möglich.

### 2.7 ADR, Bedrohungsmodell, Abnahme

- **ADR 0016** (Agent und Protokoll) und eine Ergänzung des Bedrohungsmodells um diese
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

## 3. M8: Stadt-Ansicht

### 3.1 Den Einwand aus Phase 0 ernst nehmen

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

### 3.2 Gestaltung

- **Nachtstadt** als Grundstimmung: tiefes Blauschwarz, Nebel in der Tiefe, weiche
  Schatten. Akzente in **Neon**, sparsam und bedeutungstragend (Bezirksfarben, Verkehr,
  Warnlichter). Dazu eine Bloom-Nachbearbeitung nur auf leuchtenden Teilen.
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

### 3.3 Technik und Leistung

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

### 3.4 Vorgehen: erst Entwurf, dann Bau

1. **Design-Spike (zuerst, ohne Umbau):** Drei visuelle Richtungen als gerenderte
   Standbilder derselben Demo-Infrastruktur, zum Beispiel „Neon-Nacht“, „Miniatur-Modell
   (Tilt-Shift, warm)“ und „Holografische Blaupause“. **Du wählst eine aus**, wir
   schärfen sie in ein bis zwei Runden nach.
2. Danach Umsetzung als neue Standardansicht, die technische Topologie und die Liste
   bleiben.
3. **ADR 0017** (Stadt-Ansicht, löst Teile von ADR 0008 und 0007 ab) und eine Änderung des
   Master-Prompts §3.3: Die Stadt-Metapher war dort ausdrücklich ausgeschlossen.
4. **Abnahme:**
   - Du hast die Richtung freigegeben.
   - Jede Kodierung steht in einer Legende.
   - Die Status sind auch ohne Farbe erkennbar.
   - Das Leistungsbudget ist auf deiner Hardware gemessen.
   - E2E und Screenshot-Tests sind grün.
   - Die 2D-Liste ist unverändert vollständig.

## 4. Reihenfolge und Aufwand

| Schritt | Inhalt | Aufwand (grob) |
|---|---|---|
| M8a | Design-Spike Stadt: drei Richtungen als Bilder, du wählst | 1–2 Tage, parallel möglich |
| M7 | Agent, Protokoll, Registrierung, Servers-Bereich, Härtung, Prüfung | ≈ 2 Wochen |
| M8b | Stadt-Ansicht bauen, neues Farbsystem, Leistung | ≈ 2 Wochen |

Empfehlung: **M8a sofort**, weil es nur Bilder sind und deine Entscheidung früh braucht.
**Danach M7**, weil der Agent den grössten Nutzen bringt und die Stadt mit echten
Kennzahlen (CPU, Speicher) speist. **Dann M8b.**

## 5. Entscheidungen, die ich von dir brauche

1. **Agent in Go** (Empfehlung, Stack-Erweiterung) oder in Python (gleicher Stack)?
2. **Agent-Image auf ghcr.io veröffentlichen**, auch solange das Repo privat ist: Das
   Paket kann öffentlich sein, der Code bleibt privat. Das ist eine externe Aktion.
   Multi-Arch-Builds brauchen GitHub-Actions-Minuten (derzeit pausiert) oder werden lokal
   gebaut.
3. **Stadt-Metapher und neues Farbsystem** freigeben: Änderung von Master-Prompt §3.3,
   ADR 0007 und ADR 0008.
4. **Reihenfolge** wie empfohlen (M8a → M7 → M8b)?
