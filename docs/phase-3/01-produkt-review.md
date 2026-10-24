# Phase 3: Produkt-Review und nächste Ausbaustufen

> Status: **Entwurf zur Entscheidung** (2026-10-24). Planungsdokument auf Deutsch wie
> Phase 0 bis 2; ADRs, Code und Oberfläche bleiben Englisch.

## 1. Ausgangslage

Der Maintainer möchte, dass Nexus3d „wirklich ein mega Produkt“ wird. Seit Phase 2
sind gebaut und geprüft: Modellieren, Rechte und 2FA, Alarme, Vorschläge der KI, der
Agent mit Geräteerkennung, die Stadt mit Effekten, der Assistent, der auch anlegt,
Was-wäre-wenn mit Proben (Stufe 2e) und Last aus dem Agenten in der Stadt.

Dieses Dokument sammelt, was einem Selbsthoster im Alltag noch fehlt, und trennt, was
ohne Rückfrage gebaut werden kann, von dem, was eine Entscheidung braucht (AGENTS.md:
ADR-Änderungen, neue Laufzeit-Infrastruktur, Sicherheitsgrenzen, externe Aktionen).

## 2. Ohne Rückfrage gebaut (2026-10-24)

- **Last in der Stadt** (ADR 0018 sah sie vor): CPU und Speicher laufender Container
  über den Agenten, als Lichtsäule am Gebäude und im Detailbereich.
- **Was-wäre-wenn, Proben, Szenarien** (Stufe 2e, freigegeben am 2026-10-23),
  einschließlich der Korrekturen aus der unabhängigen Prüfung.

## 3. Zur Entscheidung

Jeder Punkt mit Empfehlung. Reihenfolge: Nutzen im Alltag zuerst.

### 3.1 Verlauf: Verfügbarkeit und Last über die Zeit

- **Fehlt:** „War der Shop heute Nacht weg?“ Heute zeigt die Zeitleiste Ereignisse,
  aber keine Verfügbarkeit in Prozent und keinen Lastverlauf. ADR 0003 hält fest:
  keine Zeitreihen speichern.
- **Vorschlag:** pro Ressource eine kompakte Statushistorie (Wechsel, nicht Proben;
  daraus Verfügbarkeit 24 h, 7 Tage, 30 Tage) und Last in groben Stufen (5-Minuten-
  Mittel, 7 Tage, dann verworfen) in SQLite. Kein Prometheus, kein neuer Dienst.
- **Braucht:** Änderung von ADR 0003 (neues ADR) und eine Aufbewahrungsregel (3.3).
- **Empfehlung:** ja. Der größte Alltagsnutzen.

### 3.2 Flattern dämpfen

- **Fehlt:** Eine Ressource, die bei jedem Sync wechselt, öffnet und schließt jedes Mal
  einen Vorfall (STATUS, bekannte Probleme). Alarme dämpfen das schon (ADR 0023),
  Vorfälle und Zeitleiste nicht.
- **Vorschlag:** ein Vorfall schließt erst nach zwei gesunden Runden in Folge; ein
  Wechsel zurück innerhalb dieser Zeit setzt den alten Vorfall fort. Ressourcen, die
  in 30 Minuten mehr als viermal wechseln, bekommen die Markierung „flapping“.
- **Braucht:** Änderung von ADR 0009 (Vorfall-Lebenszyklus).
- **Empfehlung:** ja, klein und risikoarm.

### 3.3 Aufbewahrung

- **Fehlt:** Belege, Werkzeugaufrufe und Audit werden nie gekürzt.
- **Vorschlag:** einstellbar unter Einstellungen → Speicher; Vorgaben: Belege und
  Werkzeugaufrufe 90 Tage, Audit 365 Tage, Verlauf (3.1) wie dort; tägliches Kürzen,
  vor dem Kürzen eine Kopie (Backups gibt es schon).
- **Braucht:** Entscheidung über die Vorgaben (Audit ist sicherheitsrelevant).
- **Empfehlung:** ja, mit 3.1 zusammen.

### 3.4 Öffentliche Statusseite

- **Fehlt:** Selbsthoster mit Kunden oder Familie wollen eine Seite „läuft alles?“
  ohne Anmeldung.
- **Vorschlag:** pro Installation eine schreibgeschützte Seite unter
  `/status/<geheimer Pfad>` mit ausgewählten Diensten (nur Name und Ampel, keine
  Details, keine IPs), optional mit eigenem Titel; abschaltbar.
- **Braucht:** neue Sicherheitsgrenze (offener Zugang ohne Konto) und Bedrohungsmodell.
- **Empfehlung:** ja, aber als eigenes ADR mit sehr engem Umfang.

### 3.5 Proxmox-Connector

- **Fehlt:** VMs und LXC-Container auf Proxmox erscheinen nur, wenn sie per Hand
  angelegt oder per Agent in der VM gelesen werden.
- **Vorschlag:** Connector mit API-Token der Rolle `PVEAuditor` (nur lesen): Knoten,
  VMs, LXC, Speicher, Status und Last; Beziehungen „läuft auf“ automatisch.
- **Braucht:** Zugriff auf eine echte oder virtuelle Proxmox-Instanz zum Testen
  (externe Infrastruktur) und ein ADR wie 0014.
- **Empfehlung:** ja; Testumgebung kann ein Proxmox in einer VM sein.

### 3.6 Vorhandene offene Punkte (aus `docs/STATUS.md`)

- Einspruch oder Bestätigung: Nachbearbeitungs-Abhängigkeiten der Stadt.
- Agent-Image veröffentlichen, sobald GitHub Actions wieder läuft.
- Messung `/?perf=300` auf echter Grafikkarte.
- Live-Bewertung des Assistenten mit eigenem Schlüssel (kostet Geld).
- Neu: der Vorfall-Hinweis „simuliert“ ist nicht mehr klebrig (ADR 0028,
  Folgen), damit eine Probe nie einen echten Ausfall verdeckt. Bitte bestätigen.

## 4. Vorschlag für die Reihenfolge

1. Flattern dämpfen (3.2): klein, sofort spürbar.
2. Verlauf und Aufbewahrung (3.1, 3.3) zusammen: ein ADR, eine Migration.
3. Statusseite (3.4).
4. Proxmox (3.5), sobald eine Testinstanz bereitsteht.
