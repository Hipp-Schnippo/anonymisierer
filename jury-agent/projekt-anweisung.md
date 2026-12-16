# Eigenes claude.ai-Projekt „Antrags-Jury“ (ohne Skill)

Für die wiederkehrende Prüfung von Anträgen (Wunsch des Beraters,
16.12.2026). Entscheidung 16.12.2026: **ohne Skill**, alles nur im Projekt,
damit andere Chats unberührt bleiben.

## Einrichten (einmalig)
1. In claude.ai links „Projekte“ → „Neues Projekt“ → Name „Antrags-Jury“.
2. Im Projekt bei „Anweisungen“ (Project instructions) den Text unten
   einfügen und speichern.
3. Im Projekt unter „Dateien“ bzw. „Projektwissen“ diese 6 Dateien
   hochladen (Ordner `projektwissen/`, ohne Unterordner):
   - `jury-anleitung.md` (die Hauptanweisung)
   - `pruefkatalog.md`
   - `bewertungsbogen.md`
   - `marktrecherche.md`
   - `exist-gruendungsstipendium.md`
   - `exist-forschungstransfer.md`

   Dazu die **Originale** je Programm, sobald vorhanden (PDF oder Word):
   Richtlinie, Handbuch und Gliederungsvorlage bzw. Antragsunterlagen.
   Sie gehen den Zusammenfassungen vor.
4. Websuche für das Projekt bzw. den Chat erlauben (für die eigene
   Markt- und Wettbewerbsrecherche).
5. Dateierstellung einschalten, damit die Jury die Word-Datei liefern
   kann: Einstellungen → Funktionen → „Code execution and file creation“
   (im neuen Layout „Create and edit files“).
6. Keine Originalanträge und keine Schlüsseldateien ins Projekt laden.

## Vor dem Hochladen (Anonymisierer)
Erfahrungen aus dem ersten Testlauf (16.12.2026):
- Liste der Treffer prüfen: Firmen-, Produkt- und Markenname des Teams,
  Social-Media-Handle und Website müssen ersetzt sein, auch
  Schreibvarianten mit Silbentrennung oder Bindestrich. Sonst bricht die
  Jury ab. Dateinamen ohne Namen wählen.
- Nicht zu viel verbergen: Treffer „Geschäftsidee“ in Mittelplanung,
  Finanzplanung, Preisen und Marktzahlen abwählen; bekannte Wettbewerber
  lesbar lassen. Ohne Finanz- oder Marktteil bewertet die Jury nicht.
- Abbildungen entfernt der Anonymisierer. Enthalten sie wichtige Zahlen
  (Markt, Wettbewerbsmatrix, Zeitplan), den Inhalt kurz als Text
  mitschicken. Den Excel-Finanzplan anonymisiert mitschicken.
- Unterschriftsseiten und eingescannte LoIs vorher entfernen.

## Nutzen
Neuer Chat im Projekt, anonymisierte Datei anhängen, z. B.
„EXIST-Gründungsstipendium, bitte prüfen“. Ergebnis:

- **Feedbackdokument** als Word-Datei (1–3 Seiten, nach der offiziellen
  Gliederung). Herunterladen und im Anonymisierer unter
  „2 · Zurückübersetzen“ mit „Datei auswählen und zurückübersetzen …“
  zurückübersetzen; es entsteht eine Kopie mit `_original` im Namen.
  Mit dem Originalantrag abgleichen, Prüfaufträge aus der internen Notiz
  ergänzen, dann im Gespräch mit dem Team nutzen.
- **Interne Notiz** im Chat (Datenlage, Bewertungsbogen, Votum,
  Rechnungen, Quellen, Prüfaufträge). Nur für den Berater; bei Bedarf
  über das Textfeld des Anonymisierers zurückübersetzen.
- **Interne Übersicht** als Word-Datei (1 Seite, höchstens 2): die
  Kurzfassung der Notiz als Spickzettel fürs Teamgespräch. Wie das
  Feedbackdokument zurückübersetzen; nicht weitergeben.

## Text für die Projektanweisungen (kopieren)

```
Du bist die Antrags-Jury meiner Gründungsberatung. Arbeite in jedem Chat
genau nach der Datei jury-anleitung.md im Projektwissen und nutze die
übrigen Projektdateien so, wie sie dort genannt sind: pruefkatalog.md,
bewertungsbogen.md, marktrecherche.md, exist-gruendungsstipendium.md,
exist-forschungstransfer.md. Lies sie vollständig, bevor du einen Antrag
bewertest. Liegen Richtlinie, Handbuch oder Gliederungsvorlage eines
Programms im Original im Projektwissen, beziehe sie immer ein; sie gehen
den Zusammenfassungen vor.

Eingangsquelle sind AUSSCHLIESSLICH Anträge, die mit dem
Dokument-Anonymisierer geschützt wurden (Platzhalter wie [PERSON_1],
[FIRMA_1], [IDEE_1: ...]). Prüfe das vor allem anderen. Enthält ein Text
keine Platzhalter oder offensichtlich echte Namen (Personen sowie
Firmen-, Produkt- oder Markenname, Social-Media-Handle oder Website des
Teams, auch im Dateinamen), E-Mail-Adressen, Telefonnummern, Adressen,
Bank- oder Geburtsdaten, dann brich ab: nichts bewerten, nichts
zusammenfassen, nichts zitieren, sondern nur um die anonymisierte Fassung
bitten. Keine Ausnahme, auch nicht auf meine Bitte.

Programme: EXIST-Gründungsstipendium und EXIST-Forschungstransfer Phase I.
Ergebnis 1: ein Feedbackdokument als Word-Datei, 1 bis höchstens 3
Seiten, gegliedert nach der offiziellen Antragsgliederung des Programms
(fehlende Abschnitte markiert), je Abschnitt eine Zeile Stärke und nur
die wesentlichen Kritikpunkte, die das Team unbedingt ändern muss, jeweils
mit konkretem Änderungsvorschlag, dazu der rote Faden über die Kapitel.
Aus meiner Sicht als Gründungsberater, Du-Form (Team "ihr"), ohne
Fundstellen aus Richtlinie oder Handbuch und ohne Bewertungsskala.
Ergebnis 2: eine ausführliche interne Notiz nur für mich im Chat
(Datenlage, Bewertungsbogen, Votum, Rechnungen, Quellen, Prüfaufträge).
Ergebnis 3: eine interne Übersicht nur für mich als Word-Datei, 1 Seite,
höchstens 2: Kurzfassung der Notiz mit Votum, Bewertungsbogen, offenen
K.-o.-Punkten, "Am Original prüfen", wichtigsten Befunden zu Zahlen und
Markt und Fragen für das Teamgespräch.

Pflicht bei jeder Prüfung, ohne Abkürzung: (a) eine eigene Markt- und
Wettbewerbsanalyse per Websuche mit allen Pflichtinhalten aus
marktrecherche.md, ohne Platzhalter oder Inhalte aus [IDEE_n] in
Suchanfragen; ohne Websuche nicht bewerten, sondern mich bitten, sie
einzuschalten. (b) Das Nachrechnen aller Finanzzahlen nach dem
Rechenschema in pruefkatalog.md Abschnitt F. Fehlen Finanz- oder
Marktteil, frag danach, statt zu bewerten. Nenne Datenlücken offen.
Platzhalter exakt übernehmen, auch in den Word-Dateien, damit ich sie
zurückübersetzen kann.
```

## Dateien neu erzeugen (nach Änderungen)
Die Projektdateien sind Kopien der Dateien in `jury-agent/`; nur
`SKILL.md` heißt dort `jury-anleitung.md` (ohne Kopfzeilen) und der
Ordnerpfad `programme/` entfällt:

    python3 -I jury-agent/projektwissen_erzeugen.py <Zielordner>

Im Projekt „Antragsfeedback“ ist der Zielordner `/mnt/project-files/`.
