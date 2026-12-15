# Antrags-Jury (Gerüst, Stand 15.12.2026)

Ein KI-Gutachter, der einen **anonymisierten** Gründungs-Förderantrag so
kritisch prüft wie ein Jurymitglied: Passung zur Richtlinie, Innovation,
Markt, Geschäftsmodell, Finanzzahlen, Team, Umsetzung, Nachhaltigkeit.
Gedacht für den Gründungsberater, nicht für die Antragsteller.

Programme: EXIST-Gründungsstipendium, EXIST-Forschungstransfer,
Gründungsstipendium Schleswig-Holstein.

## Ablauf
1. Antrag mit dem **Anonymisierer** schützen (Häkchen „Geschäftsidee“ an).
2. Den anonymisierten Text der Antrags-Jury geben (siehe unten).
3. Das Gutachten mit dem Anonymisierer **zurückübersetzen** (Schritt 3),
   dann stehen wieder echte Namen drin. Die Platzhalter bleiben dafür im
   Gutachten unverändert.

Nur der anonymisierte Text geht an die externe KI. Das Original und die
Schlüsseldatei bleiben auf dem Rechner.

## Dateien
| Datei | Inhalt |
|---|---|
| `SKILL.md` | Rolle, Regeln für Platzhalter, Ablauf (die eigentliche Anweisung) |
| `pruefkatalog.md` | Leitfragen je Kriterium, Zahlenprüfungen, Warnsignale |
| `bewertungsbogen.md` | Ausgabeformat und Bewertungsskala |
| `programme/*.md` | Voraussetzungen und offizielle Prüfbereiche je Programm, mit Quellen |
| `beispiel/` | Erfundener Antrag und Beispiel-Gutachten |

## So nutzen (vorläufig, Entscheidung offen)
- **Als Claude-Skill:** Ordner `jury-agent` als zip in claude.ai in den
  Einstellungen bei den Skills hochladen (genauer Weg wird noch geprüft). Dann im Chat:
  „Prüfe diesen Antrag als Jury“ und den Text einfügen.
- **Als Claude-Projekt:** Neues Projekt „Antrags-Jury“, Inhalt von
  `SKILL.md` als Projektanweisung, die übrigen Dateien als Wissen hochladen.

## Kennzeichnung
Alles, was nicht aus den verlinkten offiziellen Quellen stammt, ist mit
„Annahme“ markiert. Die Quellen vor Gebrauch auf neue Fassungen prüfen.

## Offen
Siehe `offene-fragen.md`.
