# M8a: Stadt-Entwurf, drei Richtungen

> Status: **zur Auswahl** (2026-10-21). Ein Bild pro Richtung von der ganzen Stadt und
> eines von der Nahansicht des Incidents, so wie die Kamera bei einer Störung endet.

Alle Bilder zeigen **dieselbe Demo-Infrastruktur im selben Layout**. Unterschiedlich ist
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

## Empfehlung

**A, Neon-Nacht, als Standard.** Begründung:

- Der stärkste Kontrast für das Wichtigste: Störungen springen ins Auge.
- Lebendige Farben ohne Beliebigkeit, weil jede Farbe eine Bedeutung trägt.
- Die Lesbarkeit bleibt gut, weil die Gebäude undurchsichtig sind.

B eignet sich später als **helles Thema**, abgeleitet aus derselben Kodierung, für den
hellen Modus des Systems und für Präsentationen. C würde ich nicht als Standard nehmen.

Was nach deiner Wahl nachgeschärft wird, ein bis zwei Runden:

- Bezirksfarben und Statusfarben gemeinsam auf Kontrast und Farbsehschwäche prüfen
  (WCAG, Simulation für Deuteranopie und Protanopie).
- Dichte Bezirke (homeserver) brauchen mehr Abstand oder eine zweite Gebäudereihe.
- Die Legende wird ein einklappbares Panel der Konsole und kein Bildbestandteil.
