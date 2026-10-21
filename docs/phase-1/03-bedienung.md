# M7c: Bedienung direkt in der Ansicht

> Status: **gebaut und geprüft** (2026-10-21), Befunde des unabhängigen Reviews behoben. Wunsch des Maintainers: Ressourcen mit einfachen
> Klicks in der Ansicht hinzufügen und löschen. Die Bedienung insgesamt soll einfacher
> werden, mit mehreren Wegen, auf hohem Niveau. Vorbilder: Linear, Vercel, Portainer.

## Grundsätze

- **Alltägliches in der Ansicht, Globales in den Einstellungen.** Ressourcen anlegen,
  ändern und löschen passiert dort, wo man sie sieht.
- **Mehrere Wege zur selben Aktion:** Knopf, Rechtsklick, „⋯“-Menü, Befehlspalette,
  Tastenkürzel. Alle führen zur selben Aktion mit demselben Formular.
- **Kurze Formulare mit guten Vorgaben:** Name, Typ und Adresse genügen; Prüfung, Zone
  und Abhängigkeiten sind optional und vorausgefüllt, wo es geht.
- **Rückgängig statt Rückfrage:** Löschen geschieht sofort, eine Meldung bietet
  „Rückgängig“.
- **Ehrlich:** Was nicht geht, ist sichtbar ausgegraut und begründet, etwa „von Docker
  erkannt: entferne die Quelle“.

## Bausteine

1. **„+ Add“** in der Kopfzeile (Taste `N`) mit vier Wegen: Website, Gerät oder Dienst,
   Docker-Host, Import.
2. **Kontextmenü** per Rechtsklick in 3D und Liste sowie über „⋯“: Investigate, Edit,
   Add dependency, Duplicate, Delete, Copy name. Rechtsklick auf eine Zone oder freie
   Fläche bietet „Add here“ mit der Zone vorausgefüllt.
3. **Detailpanel:** Bearbeiten direkt im Panel, Aktionen im Kopf.
4. **Befehlspalette** `Strg/⌘+K`: Ressourcen, Aktionen und Einstellungen in einer Suche.
5. **Tastenkürzel:** `N` neu, `E` bearbeiten, `Entf` löschen, `I` untersuchen, `/`
   suchen, `?` Übersicht, `Esc` schliessen.
6. **Meldungen** (Toasts) einheitlich für Erfolg, Fehler und „Rückgängig“.
7. **Assistent in vier Schritten:**
   1. Willkommen: neu oder Import, Demo an/aus.
   2. Was überwachen: Websites und Geräte auf einer Seite.
   3. KI, optional.
   4. Fertig.
   Hinter einem Proxy wird nur noch bestätigt.
8. **Einstellungen nur für Globales:** KI, Proxy, Demo, Backup und später das Theme.
   Die Tabelle aller Hand-Ressourcen bleibt für Massenpflege und CSV.

## Backend

- Einzelne Ressourcen statt ganzer Quellen ändern:
  - `POST /inventory/manual`, `PUT /inventory/manual/{source}/{name}`,
    `DELETE …`;
  - `POST /inventory/websites` und `DELETE …` für einzelne Websites.
  Jede dieser Operationen ist serialisiert und auditiert, mit derselben Validierung wie
  bisher.
- Jede Ressource sagt, ob und wie sie in der Konsole änderbar ist (`managed`): von Hand
  (änderbar), Website der Konsole (löschbar), aus `nexus.yaml` oder von einem Connector
  (nicht änderbar, mit Grund).
- Beim Löschen werden Abhängigkeiten auf die Ressource mit entfernt. Die Antwort enthält
  die gelöschte Ressource, damit „Rückgängig“ sie exakt wiederherstellen kann.

## Abnahme

- Eine Website und ein Gerät lassen sich je in höchstens drei Klicks hinzufügen, ein
  Gerät per Rechtsklick löschen und per „Rückgängig“ zurückholen (E2E-Test).
- Jede Aktion ist mit Maus, Kontextmenü, Befehlspalette und Tastatur erreichbar.
- Nicht änderbare Ressourcen zeigen den Grund.
- Tastaturbedienung und Fokusführung sind vollständig (Tests mit Rollen und Fokus).

## Umgesetzt

- „+ Add“ (Taste `N`) mit vier Reitern; Website in zwei, Gerät in drei Klicks (E2E-Test
  `web/e2e/manage.spec.ts`). Ein einziges Adressfeld wird zur HTTP- oder TCP-Prüfung.
- Kontextmenü in Liste und 3D (Rechtsklick, „⋯“, Kontextmenü-Taste), Zonen-Menü mit
  „Add … in <Zone>“; ein Rechts-Ziehen schwenkt die 3D-Ansicht weiterhin und öffnet
  kein Menü. Nicht änderbare Einträge bleiben sichtbar, ausgegraut, mit Grund.
- Detailpanel mit „Edit“, „Delete“ und „⋯“; Bearbeiten im Panel. Umbenennen hält die
  Abhängigkeiten (auch in der Form `<quelle>/<name>`).
- Löschen ohne Rückfrage, Meldung mit „Undo“ sofort (auch `Strg/⌘+Z`); die Ansicht
  zeigt die Änderung, bevor die Synchronisation sie bestätigt.
- Befehlspalette `Strg/⌘+K` (Ressourcen, Aktionen, Ansichten, Einstellungen),
  Tastenkürzel mit Übersicht (`?`), leerer Zustand mit den ersten Schritten.
- Assistent in vier Schritten; Einstellungen getrennt in Quellen (Tabellen, CSV) und
  Globales.
- Investigate aus Menü, Palette oder `I` startet ohne KI sofort; mit KI führt es zum
  Abschnitt, der zeigt, was gesendet würde (ADR 0012).

## Nach dem Review

- Namen gehen als ein kodiertes Segment in die URL; Namen mit den Teilen `.` oder `..`
  werden abgelehnt (der Browser hätte sie aufgelöst und eine andere Ressource getroffen).
- Speichern ganzer Listen (Einstellungen, Docker-Host) sendet die `revision` der
  gelesenen Einstellungen; hat sich inzwischen etwas geändert, antwortet der Server mit
  409 statt Änderungen still zu überschreiben, und das Panel bietet „Load the current
  state“.
- Viele gleichzeitige Änderungen warten in einer Warteschlange, ohne Datenbank-
  verbindungen zu belegen.
- Umbenennen und Löschen einer Website nimmt die Abhängigkeiten mit; „Rückgängig“ stellt
  sie an derselben Stelle wieder her und nimmt nur Verweise auf die Ressource selbst an.
  Fehlt eine eigene Abhängigkeit inzwischen, sagt die Meldung das.
- Von `nexus.yaml` überdeckte Quellen bleiben unangetastet.
- `E`, `Entf`, `I` wirken auf die Zeile mit dem Fokus; `⌫` nur auf dem Mac. Die
  Befehlspalette öffnet nicht über einem Dialog, zeigt Unmögliches ausgegraut mit Grund.
- Fokus: Formulare erhalten ihn beim Öffnen, nach dem Löschen geht er zur nächsten Zeile,
  nach dem Bearbeiten zur Überschrift des Panels. Meldungen in dauerhaften Live-Regionen;
  eine Meldung mit „Undo“ wird nicht von späteren verdrängt.
