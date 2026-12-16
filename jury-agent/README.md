# Antrags-Jury (Gerüst, Stand 15.12.2026)

Ein KI-Gutachter, der einen **anonymisierten** Gründungs-Förderantrag so
kritisch prüft wie ein Jurymitglied: Passung zur Richtlinie, Innovation,
Markt, Geschäftsmodell, Finanzzahlen, Team, Umsetzung, Nachhaltigkeit.
Gedacht für den Gründungsberater, nicht für die Antragsteller.

Programme: EXIST-Gründungsstipendium und EXIST-Forschungstransfer
(Phase I). Gründungsstipendium SH ist vorbereitet, aber zurückgestellt.

Ergebnis (Format seit 16.12.2026): ein **Feedbackdokument als
Word-Datei** (1–3 Seiten, nach der offiziellen Antragsgliederung, je
Abschnitt eine Zeile Stärke und nur die Kritikpunkte, die das Team
unbedingt ändern muss, mit Änderungsvorschlag), das der Berater mit dem
Originalantrag für das Gespräch mit dem Team nutzt, eine **interne
Notiz** im Chat (Bewertungsbogen, Votum, Rechnungen, Quellen,
Prüfaufträge) und deren Kurzfassung als **interne Übersicht** (Word,
1 Seite, nur für den Berater). Die Jury recherchiert Markt und Wettbewerb selbst im Web
und prüft besonders die Kette Technologie → Markt → Geschäftsmodell →
Finanzen und den roten Faden über die Kapitel.

## Ablauf
1. Antrag mit dem **Anonymisierer** schützen (Häkchen „Geschäftsidee“ an).
2. Den anonymisierten Text der Antrags-Jury geben (siehe unten).
3. Die Word-Datei mit dem Anonymisierer **zurückübersetzen** (Reiter
   „2 · Zurückübersetzen“, „Datei auswählen und zurückübersetzen …“),
   dann stehen wieder echte Namen drin. Die Platzhalter bleiben dafür im
   Feedback unverändert.

**Nur anonymisierte Anträge** (Vorgabe des Beraters). Die Jury prüft das
zuerst und bricht sonst ab. Nur der anonymisierte Text geht an die externe KI. Das Original und die
Schlüsseldatei bleiben auf dem Rechner.

## Dateien
| Datei | Inhalt |
|---|---|
| `SKILL.md` | Rolle, Regeln für Platzhalter, Ablauf (die eigentliche Anweisung) |
| `pruefkatalog.md` | Verknüpfungskette, Leitfragen je Kriterium, Konsistenz über die Kapitel, Gutachterblick, Warnsignale |
| `marktrecherche.md` | Eigene Markt- und Wettbewerbsrecherche, Datenschutz bei der Suche |
| `bewertungsbogen.md` | Ausgabeformat: Feedbackdokument (Word), interne Notiz mit Bewertungsskala, interne Übersicht (Word) |
| `programme/*.md` | Voraussetzungen, offizielle Gliederung (Feedbackgliederung) und Prüfbereiche je Programm, mit Quellen |
| `projekt-anweisung.md` | Eigenes claude.ai-Projekt „Antrags-Jury“ mit Text für die Projektanweisungen |
| `projektwissen_erzeugen.py` | Erzeugt die 6 Dateien fürs Projektwissen |
| `beispiel/` | Erfundener Antrag und Beispiel-Gutachten |

## In claude.ai einrichten (gewählter Weg: eigenes Projekt, ohne Skill)
Entscheidung des Beraters, 16.12.2026: Die Jury lebt nur im claude.ai-Projekt
„Antrags-Jury“, damit andere Chats unberührt bleiben. Anleitung und Text für
die Projektanweisungen: `projekt-anweisung.md`. Die 6 Dateien fürs
Projektwissen erzeugt `projektwissen_erzeugen.py` aus den Dateien hier
(SKILL.md wird dort zu `jury-anleitung.md`).

**Alternative Skill** (nicht genutzt): Ordner als zip `antrags-jury/`
(Name muss zum Skill passen) in claude.ai unter „Plugins“ bzw.
„Customize → Skills“ hochladen,
siehe https://support.claude.com/en/articles/12512180-use-skills-in-claude

    cd jury-agent && rm -rf /tmp/aj && mkdir -p /tmp/aj/antrags-jury/programme \
      && cp SKILL.md pruefkatalog.md bewertungsbogen.md marktrecherche.md /tmp/aj/antrags-jury/ \
      && cp programme/exist-*.md /tmp/aj/antrags-jury/programme/ \
      && (cd /tmp/aj && zip -qr antrags-jury.zip antrags-jury)

## Kennzeichnung
Alles, was nicht aus den verlinkten offiziellen Quellen stammt, ist mit
„Annahme“ markiert. Die Quellen vor Gebrauch auf neue Fassungen prüfen.

## Offen
Siehe `offene-fragen.md`.
