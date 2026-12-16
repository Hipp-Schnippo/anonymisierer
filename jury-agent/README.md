# Antrags-Jury (Gerüst, Stand 15.12.2026)

Ein KI-Gutachter, der einen **anonymisierten** Gründungs-Förderantrag so
kritisch prüft wie ein Jurymitglied: Passung zur Richtlinie, Innovation,
Markt, Geschäftsmodell, Finanzzahlen, Team, Umsetzung, Nachhaltigkeit.
Gedacht für den Gründungsberater, nicht für die Antragsteller.

Programme: EXIST-Gründungsstipendium und EXIST-Forschungstransfer
(Phase I). Gründungsstipendium SH ist vorbereitet, aber zurückgestellt.

Das Feedback geht an das Gründungsteam (Teil A, aus Sicht des Beraters);
Teil B ist nur für den Berater. Die Jury recherchiert Markt und Wettbewerb
selbst im Web und prüft besonders die Kette Technologie → Markt →
Geschäftsmodell → Finanzen.

## Ablauf
1. Antrag mit dem **Anonymisierer** schützen (Häkchen „Geschäftsidee“ an).
2. Den anonymisierten Text der Antrags-Jury geben (siehe unten).
3. Das Gutachten mit dem Anonymisierer **zurückübersetzen** (Schritt 3),
   dann stehen wieder echte Namen drin. Die Platzhalter bleiben dafür im
   Gutachten unverändert.

**Nur anonymisierte Anträge** (Vorgabe des Beraters). Die Jury prüft das
zuerst und bricht sonst ab. Nur der anonymisierte Text geht an die externe KI. Das Original und die
Schlüsseldatei bleiben auf dem Rechner.

## Dateien
| Datei | Inhalt |
|---|---|
| `SKILL.md` | Rolle, Regeln für Platzhalter, Ablauf (die eigentliche Anweisung) |
| `pruefkatalog.md` | Verknüpfungskette, Leitfragen je Kriterium, Zahlenprüfungen, Warnsignale |
| `marktrecherche.md` | Eigene Markt- und Wettbewerbsrecherche, Datenschutz bei der Suche |
| `bewertungsbogen.md` | Ausgabeformat und Bewertungsskala |
| `programme/*.md` | Voraussetzungen und offizielle Prüfbereiche je Programm, mit Quellen |
| `projekt-anweisung.md` | Eigenes claude.ai-Projekt „Antrags-Jury“ mit Text für die Projektanweisungen |
| `beispiel/` | Erfundener Antrag und Beispiel-Gutachten |

## In claude.ai einrichten
1. Einmalig: In claude.ai unter Einstellungen → Fähigkeiten
   („Capabilities“) die Code-Ausführung bzw. „Dateien erstellen und
   bearbeiten“ einschalten (Skills brauchen das) und die Websuche
   erlauben.
2. Die Datei `antrags-jury.zip` hochladen: in der Seitenleiste
   „Plugins“ (claude.ai/plugins) → „Add“ → „Upload plugin“; in älteren
   Ansichten „Customize“ → „Skills“ → „+“ → „Upload a skill“.
   Quelle: https://support.claude.com/en/articles/12512180-use-skills-in-claude
3. Neuer Chat: „Prüfe diesen EXIST-Antrag als Jury“ und die anonymisierte
   Datei anhängen oder den Text einfügen.

Die zip enthält den Ordner `antrags-jury/` (Name muss zum Skill passen) mit
SKILL.md, Prüfkatalog, Bewertungsbogen, Marktrecherche und den beiden
EXIST-Programmdateien. Neu bauen nach Änderungen:

    cd jury-agent && rm -rf /tmp/aj && mkdir -p /tmp/aj/antrags-jury/programme \
      && cp SKILL.md pruefkatalog.md bewertungsbogen.md marktrecherche.md /tmp/aj/antrags-jury/ \
      && cp programme/exist-*.md /tmp/aj/antrags-jury/programme/ \
      && (cd /tmp/aj && zip -qr antrags-jury.zip antrags-jury)

## Kennzeichnung
Alles, was nicht aus den verlinkten offiziellen Quellen stammt, ist mit
„Annahme“ markiert. Die Quellen vor Gebrauch auf neue Fassungen prüfen.

## Offen
Siehe `offene-fragen.md`.
