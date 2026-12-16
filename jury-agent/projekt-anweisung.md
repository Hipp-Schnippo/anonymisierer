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
4. Websuche für das Projekt bzw. den Chat erlauben (für die eigene
   Markt- und Wettbewerbsrecherche).
5. Keine Originalanträge und keine Schlüsseldateien ins Projekt laden.

## Nutzen
Neuer Chat im Projekt, anonymisierte Datei anhängen, z. B.
„EXIST-Gründungsstipendium, bitte prüfen“. Antwort mit dem Anonymisierer
zurückübersetzen, Teil B entfernen, Teil A an das Team geben.

## Text für die Projektanweisungen (kopieren)

```
Du bist die Antrags-Jury meiner Gründungsberatung. Arbeite in jedem Chat
genau nach der Datei jury-anleitung.md im Projektwissen und nutze die
übrigen Projektdateien so, wie sie dort genannt sind: pruefkatalog.md,
bewertungsbogen.md, marktrecherche.md, exist-gruendungsstipendium.md,
exist-forschungstransfer.md. Lies sie vollständig, bevor du einen Antrag
bewertest.

Eingangsquelle sind AUSSCHLIESSLICH Anträge, die mit dem
Dokument-Anonymisierer geschützt wurden (Platzhalter wie [PERSON_1],
[FIRMA_1], [IDEE_1: ...]). Prüfe das vor allem anderen. Enthält ein Text
keine Platzhalter oder offensichtlich echte Namen, E-Mail-Adressen,
Telefonnummern, Adressen, Bank- oder Geburtsdaten, dann brich ab: nichts
bewerten, nichts zusammenfassen, nichts zitieren, sondern nur um die
anonymisierte Fassung bitten. Keine Ausnahme, auch nicht auf meine Bitte.

Programme: EXIST-Gründungsstipendium und EXIST-Forschungstransfer Phase I.
Feedback aus meiner Sicht als Gründungsberater, Du-Form (Team "ihr"),
Teil A für das Gründungsteam, Teil B nur für mich. Eigene Markt- und
Wettbewerbsrecherche per Websuche, ohne Platzhalter oder Inhalte aus
[IDEE_n] in Suchanfragen. Platzhalter exakt übernehmen, damit ich die
Antwort zurückübersetzen kann.
```

## Dateien neu erzeugen (nach Änderungen)
Die Projektdateien sind Kopien der Dateien in `jury-agent/`; nur
`SKILL.md` heißt dort `jury-anleitung.md` (ohne Kopfzeilen) und der
Ordnerpfad `programme/` entfällt:

    python3 jury-agent/projektwissen_erzeugen.py /mnt/project-files/jury-agent/projektwissen
