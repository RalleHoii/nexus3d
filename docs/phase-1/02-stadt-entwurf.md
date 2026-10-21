# M8a: Stadt-Entwurf, vier Themes

> Status: **entschieden** (2026-10-21): **Alle vier Richtungen werden wählbare Themes.**
> Standard ist A (Neon-Nacht). Je ein Bild der ganzen Stadt und eines der Nahansicht des
> Incidents, so wie die Kamera bei einer Störung endet.

Alle Bilder zeigen **dieselbe Demo-Infrastruktur im selben Layout** (Prototyp mit `?style=neon|diorama|holo|mono`). Unterschiedlich ist
nur die Gestaltung. Simuliert ist die Störung „postgres down · 6 affected“. Die Bilder
stammen aus einem Prototyp (`design/spike/`) und sind kein Produktcode. Gerendert wurde
mit Software-WebGL; auf einer echten GPU sieht es gleich aus, nur flüssiger.

## Was in allen drei Richtungen gleich ist (die Kodierung)

| Stadt | Bedeutet |
|---|---|
| Bezirk mit Namen auf dem Boden | ein Host bzw. eine Zone (app-vps, edge-vps, homeserver), jeder mit eigener Akzentfarbe |
| Hauptstrasse mit Verkehr zwischen den Bezirken | das Netzwerk, das die Hosts verbindet (`wg-mesh`) |
| Gebäudeform | Typ: Turm = Container/Dienst, Silo = Datenbank, Tor = Proxy, Halle mit Antenne = Host, schlanker Leuchtturm = Website, Gittermast = DNS, Pavillon = Zertifikat |
| Gebäudehöhe | CPU-Last; **in den Entwürfen Platzhalterwerte**, im Produkt echte Werte vom Agenten (M7b) |
| Licht bzw. Farbe | Status: gesund, degradiert (Bernstein), ausgefallen (dunkel, rotes Warnlicht, Ring, Rauch), unbekannt (grau) |
| Bögen mit Lichtpunkten | Abhängigkeiten, Verkehr fliesst zur Abhängigkeit; rot und gestaut, wo das Ziel ausgefallen ist |
| Farbiger Streifen im Bezirk | ein Docker-Netzwerk im Host (`shop_default`) |

Es gibt keine Deko-Gebäude: Alles, was in der Stadt steht, existiert in der
Infrastruktur. Beschriftungen bleiben gleich gross. Sichtbar sind sie in der Übersicht
nur für Hosts und auffällige Ressourcen, in der Nähe für alle. Im Produkt kommen Hover und
Auswahl dazu.

## A: Neon-Nacht

![Neon-Nacht, Übersicht](design/neon.jpg)
![Neon-Nacht, Incident](design/neon-incident.jpg)

Dunkle Stadt, beleuchtete Fenster, Neon-Kanten in der Bezirksfarbe, Leuchteffekt. Gesunde
Gebäude leuchten warm, Störungen fallen sofort auf: Ein ausgefallenes Gebäude ist dunkel
mit roter Kante und rotem Ring, die gestauten roten Bögen zeigen den Weg der Störung.

## B: Miniatur-Modell

![Miniatur, Übersicht](design/diorama.jpg)
![Miniatur, Incident](design/diorama-incident.jpg)

Helles Architekturmodell bei Tageslicht, weiche Schatten, leichte Tiefenunschärfe
(Tilt-Shift). Freundlich und gut für helle Umgebungen. Status wirkt weniger dramatisch:
Ausgefallene Gebäude sind dunkelbraun mit rotem Ring und Rauch.

## C: Holo-Blaupause

![Holo, Übersicht](design/holo.jpg)
![Holo, Incident](design/holo-incident.jpg)

Durchscheinende Volumen mit leuchtenden Kanten über einem Raster, wie ein Hologramm.
Sehr technisch und eindrucksvoll. Durch die Transparenz überlagern sich Gebäude aber
leichter, und Tiefe ist schwerer zu lesen.

## D: Schwarz-Weiss

![Schwarz-Weiss, Übersicht](design/mono.jpg)
![Schwarz-Weiss, Incident](design/mono-incident.jpg)

Schlichtes Papiermodell mit Strichzeichnung. Der Status kommt **ganz ohne Farbe** aus:

- weiss: gesund
- schraffiert: degradiert
- schwarz, mit Ring und Rauch: ausgefallen
- blass: unbekannt
- dicke schwarze Bögen: gestörte Abhängigkeiten

Damit ist D auch das Theme für Farbsehschwäche, Ausdrucke und Präsentationen. Die
Schraffur ist im Entwurf aus der Ferne noch schwach; im Produkt wird sie ein Shader mit
Muster in fester Bildschirmgrösse.

## Entscheidung (2026-10-21)

**Alle vier sind Themes**, wählbar unter **Settings → Appearance**:

- Gespeichert wird die Wahl pro Benutzer; ohne eigene Wahl gilt der Standard der
  Installation.
- Standard ist **A (Neon-Nacht)**.
- Ein Theme färbt die ganze Oberfläche (Panels, Listen, Dialoge), nicht nur die Stadt.
- Die Kodierung ist in allen Themes dieselbe. Die Legende beschreibt die Merkmale des
  gewählten Themes.

Umsetzung in M8b:

- **Theme-Tokens** als eine Quelle für Konsole und Szene: Farben, Materialien, Licht,
  Nachbearbeitung.
- Jedes Theme muss dieselben Prüfungen bestehen:
  - Kontrast nach WCAG,
  - Status ohne Farbe erkennbar (Simulation für Deuteranopie und Protanopie),
  - Leistungsbudget,
  - Screenshot-Test pro Theme.
- B und D sind die hellen Themes; der helle Systemmodus kann B oder D vorschlagen.
- Dichte Bezirke (homeserver) brauchen mehr Abstand oder eine zweite Gebäudereihe.
- Die Legende wird ein einklappbares Panel der Konsole und kein Bildbestandteil.
