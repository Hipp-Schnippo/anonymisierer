# Dokument-Anonymisierer: Technik

Eigenständiges Programm, herausgelöst aus Maggy (dort „Vertrags-Anonymisierer“,
`AHansenCAU/maggy`, Stand 15.12.2026 inkl. Maggy-Issue #130). Gedacht auch
für Kolleginnen ohne Maggy, z.B. im ZfE.

## Was er tut
Dokumente (PDF, Word) werden für eine externe KI vorbereitet: Namen, Firmen,
Adressen, Kontaktdaten, Bank-/Registerdaten und Aktenzeichen werden durch
Platzhalter ersetzt (`[PERSON_1]`, `[FIRMA_1]`). Bei Anträgen zusätzlich der
Kern der Geschäftsidee durch eine allgemeine Umschreibung (`[IDEE_1: …]`). Die Antwort der KI wird
lokal zurückübersetzt. Die Zuordnung („Schlüssel“) verlässt den Rechner nie.
Streng genommen Pseudonymisierung.

## Aufruf
- `Anonymisierer.exe` (Fenster), `Anonymisierer.exe --selbsttest` (ohne
  Oberfläche, schreibt `selbsttest_ergebnis.txt` neben die exe).
- Entwicklung: `python anonymisierer_gui.py`.

## LM Studio und Modell
- `lm_studio.py` ist eine Kopie von Maggys `maggy/kern/llm.py`, gekürzt um
  JSON-Schema und System-Rollen-Rückfall (der Anonymisierer schickt nur eine
  Nutzernachricht). Adressprüfung und „kein Proxy“ sind unverändert.
- **Modell beim Start laden:** Gleich nach dem Start ruft die Oberfläche im
  Hintergrund `stelle_bereit()` auf: LM Studio starten (`lms server start`),
  Modell laden (Standard `google/gemma-3n-e4b`, Kontext 8192). Der Stand
  steht in der Seitenleiste; ein Fehler erscheint dort, nicht als Dialog
  (wer nur zurückübersetzt, braucht keine KI). Nur für eine Adresse auf
  diesem Rechner oder eine schon bestätigte.
- **Fehlt das Modell**, fragt das Programm einmal, ob es heruntergeladen
  werden soll (`POST /api/v1/models/download`, Stand über
  `/api/v1/models/download/status/<job>`, ab LM Studio 0.4). Ohne Zustimmung
  nur die bisherige Meldung. Hinaus geht nur der Modellname.
- Start und „Dokument prüfen“ können gleichzeitig bereitstellen; eine Sperre
  in `stelle_bereit()` verhindert doppeltes Laden.

## Aufbau
| Modul | Aufgabe |
|---|---|
| `anonymisierer_gui.py` | Oberfläche (drei Schritte) |
| `lm_studio.py` | LM Studio starten, Modell herunterladen/laden, Adressprüfung, ohne Proxy |
| `anonymisierer_kern.py` | Regel-Erkennung, Platzhaltervergabe, Schlüsseldatei, Ersetzen/Zurückübersetzen, Kontrollprüfung |
| `anonymisierer_llm.py` | Namenserkennung und Geschäftsidee über LM Studio |
| `anonymisierer_docx.py` | Word, direkt auf dem XML im ZIP (nicht python-docx) |
| `anonymisierer_xlsx.py` | Excel (Finanzplan), ebenso direkt auf dem XML |
| `anonymisierer_pdf.py` | PDF mit PyMuPDF, Texterkennung für Scans |
| `anonymisierer_dateien.py` | Auswahl nach Dateiart |
| `anonymisierer_selbsttest.py` | Word, PDF und Scan einmal hin und zurück; läuft im Selbsttest der exe mit |
| `tests/test_anonymisierer.py` | Tests (erfundene Vertragsdaten) |
| `tests/test_lm_studio.py` | LM-Studio-Anbindung gegen eine Attrappe |

## Speicherorte
- Einstellungen: `anonymisierer_config.json` im Datenordner.
- Datenordner: `%LOCALAPPDATA%\Anonymisierer` (exe) bzw. neben dem Programm
  (Python-Fassung). Darin `schluessel\` und `anonymisierer_fehler.log`.
  Bewusst nicht im Programmordner: Startet jemand das Programm von einem
  Netzlaufwerk, lägen sonst die Schlüssel aller Kolleginnen in einem
  gemeinsamen Ordner. Ein Update (neuer Programmordner) lässt sie unberührt.
- Programm: `Einrichten.bat` kopiert den entpackten Ordner nach
  `%LOCALAPPDATA%\Programs\Anonymisierer` und legt Verknüpfungen an
  (Desktop, Startmenü). Desktop/Dokumente sind an der Uni oft umgeleitet.

## Auslieferung
- `.github/workflows/pruefen.yml`: bei jedem Push Tests (Linux) und
  exe-Build mit Selbsttest (Windows). Keine exe als Artefakt (Speicher).
- Release veröffentlichen → `release.yml` hängt `Anonymisierer-<VERSION>.zip`
  an (Version aus `VERSION` in `anonymisierer_gui.py`).
- Die zip enthält `Anonymisierer.exe`, `_internal\`, `tessdata\` (deu, eng),
  `Einrichten.bat`, `ANLEITUNG.txt`. Tesseract selbst wird nicht gebraucht,
  die Texterkennung steckt in PyMuPDF.
- Paketversionen fest in `requirements-exe.txt`.
- Lizenz AGPL-3.0, weil die exe PyMuPDF (AGPL) enthält. Die zip enthält
  `LICENSE`. Weitergabe nur CAU-intern (Annas Entscheidung, 15.12.2026).

## Entscheidungen
- **Das Modell findet nur, der Code ersetzt.** LM Studio liefert eine Liste
  von Namen; übernommen wird nur, was zeichengenau im Dokument steht.
  Ersetzen und Zurückübersetzen sind deterministisch.
- **Jede Schreibweise bekommt einen eigenen Platzhalter** (`[PERSON_1]`,
  `[PERSON_1B]` für „Mustermann“ allein). Dadurch ist der Rückweg eindeutig.
- **PDF: Text wird komplett entfernt und neu geschrieben**, nicht geschwärzt
  und überdeckt (beim Schwärzen landet der Ersatztext technisch am
  Seitenende). Preis: Standardschriften statt Originalschrift.
- **Scan-Bilder werden immer entfernt**, auch wenn „Bilder entfernen“
  abgewählt ist.
- **Schlüssel wird vor der anonymisierten Datei gespeichert.**
- **Warnung vor nicht-lokaler LM-Studio-Adresse**, bevor Dokumenttext
  gesendet wird.
- **Magenta nicht als Schrift auf Schwarz** (Kontrast 2,3:1); im dunklen
  Modus aufgehelltes Magenta (Kontrasttests in `tests/test_anonymisierer.py`).
- **Tesseract-Programm wird nicht gebraucht:** Die Texterkennung steckt in
  PyMuPDF/MuPDF, nötig sind nur die Sprachdateien. Gefunden werden sie u.a.
  in `tessdata` neben der exe.

- **Fehlerhafte Textebene eines Scans wird neu erkannt** (Maggy-Issue #130):
  Viele Scanner legen eine eigene Textebene an, oft ohne Deutsch erkannt
  („fur“, „regelmaBig“, „Férderung“). Namen stehen dann nur verstümmelt im
  Text. `textebene_fragwuerdig` (Kern) erkennt das an typischen Fehlern oder
  an einem längeren deutschen Text ganz ohne Umlaute; dann liest
  `PdfDokument` die Seite selbst mit `deu+eng` und nimmt das Ergebnis, wenn
  es weniger Fehlerspuren hat. Automatisch statt Rückfrage: ein Fehlalarm
  kostet nur Zeit. Die alte Ebene verschwindet beim Schreiben ohnehin.
- **Unsichere Regeln nur als Vorschlag** (`REGELN_VORSCHLAG`, Maggy-Issue #130):
  Vertragsnummern, interne Kennungen mit Bindestrich und Dateinamen
  erscheinen in der Liste, sind aber nicht angekreuzt. Sie kommen erst nach
  den sicheren Regeln dran und nur, wo diese nichts gefunden haben; ein
  gleichlautender KI-Treffer ersetzt den Vorschlag (`fuehre_zusammen`).
- **Deutsche Aktenzeichen ohne „DE“** nur mit Prüfziffer
  (`10 2099 123 456.7`), sonst wären beliebige lange Zahlen betroffen.
- **Ähnliche Schreibweisen nur melden, nicht ersetzen** (`finde_aehnliche`,
  Maggy-Issue #130): Nach dem Erstellen sucht die Kontrolle im fertigen Text
  Wörter, die einem ersetzten Begriff ähneln (Umlaute/ß/Akzente
  vereinheitlicht, dazu 1 Abweichung bis 8 Buchstaben, sonst 2), z.B.
  „Munchen“ zu „München“. Das Ergebnis nennt sie als Hinweis. Ableitungen
  („Kieler“) zählen nicht. Automatisch ersetzt wird nichts: Jede Variante
  braucht für den Rückweg einen eigenen Platzhalter.
- **Geschäftsidee in Anträgen (Typ `IDEE`, ab 1.1, Wunsch Henrik)**: Für
  EXIST-Anträge und das Gründungsstipendium SH soll eine externe KI Markt,
  Wettbewerb und Geschäftsmodell prüfen können, ohne die Idee zu erfahren.
  - Eigener Durchgang `finde_idee_mit_llm`: Das Modell meldet Textstellen
    (Satzteil bis ein Satz, höchstens `IDEE_MAX_ZEICHEN`), die verraten, *wie*
    die Lösung funktioniert, plus je eine allgemeine Umschreibung. Bleiben
    sollen Branche, Zielgruppe, Problem, Geschäftsmodell, Preise, Marktzahlen
    (Henrik, 15.12.2026).
  - Schutzstufe `vorsichtig` / `ausgewogen` (Standard) / `streng`
    (`IDEE_STUFEN`), jede schließt die vorige ein; gespeichert als
    `idee_stufe` in der Einstellungsdatei.
  - Ersatz `[IDEE_1: Umschreibung]` (`ersatztexte`). Steht in der
    Umschreibung etwas, das selbst ersetzt wird, kommt dort dessen blosser
    Platzhalter hin. Klammern/Doppelpunkte werden aus der Umschreibung
    entfernt (`bereinige_umschreibung`), damit der Rückweg eindeutig bleibt.
    Der Rückweg erkennt `[IDEE_1]`, `IDEE_1` und `[IDEE_1: …]` (auch mit
    einem inneren Platzhalter). Die Umschreibung steht im Schlüssel.
  - Weiterhin gilt „das Modell findet nur“: Stellen, die nicht zeichengenau
    im Text stehen, werden verworfen und als Hinweis gezählt.
  - Teilstellen einer längeren Stelle werden wie Schreibweisen gruppiert
    (`[IDEE_1B]`).
  - Bekannte Wettbewerber bleiben lesbar: Mit Häkchen „Geschäftsidee“ fragt
    die Namenssuche zusätzlich nach `WETTBEWERBER`; diese kommen als FIRMA
    ohne Häkchen in die Liste (Quelle „Wettbewerber, bleibt“), Kurzformen
    ebenso. Ohne das Häkchen ändert sich an der Namenssuche nichts.
  - PDF: Ein Ersatz aus mehreren Wörtern, dessen Treffer über mehrere Zeilen
    lief, wird auf diese Zeilen verteilt (`_verteile`), sonst liefe er über
    den Rand.
  - `finde_aehnliche` übergeht IDEE-Stellen (gewöhnliche Wörter, sonst nur
    Fehlalarme).
  - Häkchen standardmäßig an: Henrik nutzt das Werkzeug für Anträge.
- **Prüfung für Anträge (1.2, 15.12.2026)**, Ergebnis und Änderungen:
  - Excel (.xlsx) wird unterstützt (Finanz-/Ausgabenpläne). Ersetzt werden
    Zelltexte (`<si>`, `<is>`), Kommentare, Textfelder/Diagrammtitel
    (DrawingML `<a:p>`), der Rest über `_ersetze_ueberall`. Blattnamen und
    alles, was auf sie zeigt (Formeln, benannte Bereiche, Diagramm- und
    Pivot-Bezüge), bekommen den Platzhalter **ohne** eckige Klammern
    (`FIRMA_1`), weil Excel dort keine `[ ]` erlaubt; der Rückweg erkennt
    ihn. Zahlen bleiben unberührt. .xls/.xlsm: Meldung „als .xlsx speichern“.
  - Word: eingebettete Objekte (`w:object`, `w:altChunk`) und die
    Excel-Datei hinter Diagrammen (`c:externalData`) werden beim
    Anonymisieren **immer** entfernt, auch bei „Bilder entfernen“ aus: ihr
    Inhalt wurde nie gelesen und wäre unersetzt mitgegangen. Diagramme
    bleiben sichtbar (zwischengespeicherte Werte).
  - Neue Regeln: Internetadressen ohne `www.` (gängige Endungen), DOI,
    ORCID, Förderkennzeichen (mit Vorsatz jedes Format, ohne Vorsatz
    `0[1-3]` + Buchstaben + Ziffern wie bei Bundesförderung),
    Geburtsdatum (`geb.`, `geboren am`, `date of birth`) – hängt an
    „Personen“, nicht an „Datumsangaben“ (`REGELN_PERSONENBEZUG`).
  - Geschäftsidee: teilweise überlappende Stellen werden zu einer
    verbunden (`verbinde_ueberlappende_ideen`); nach dem Erstellen meldet
    `finde_idee_reste` Fachwörter aus ersetzten Stellen, die anderswo noch
    stehen (nur Hinweis); Warnung, wenn Abbildungen bleiben.
  - Ein Name, den das Modell einmal als Wettbewerber und anderswo als
    Firma/Produkt meldet, wird ersetzt (eigenes Start-up in einer
    Vergleichstabelle).
- **Anhänge (Version 1.4):** `erkenne_anhaenge` (Kern, feste Regeln)
  schlägt ganze Seiten zum Herausnehmen vor: kurze Überschrift oben auf
  der Seite (Letter of Intent, Absichtserklärung, Unterstützungsschreiben,
  Kooperationserklärung, Empfehlungsschreiben, Anlage), Brief (Anrede +
  Gruß/Unterschrift, nicht Seite 1) oder Scan (wenn weniger als die Hälfte
  eingescannt ist). Angehakt ist alles außer einer bloßen „Anlage“-
  Überschrift ohne Gruß. Statt der Seite steht `[Anlage entfernt: <Art>,
  1 Seite]`, nie Inhalt der Seite. PDF: Seite bleibt (leer + Vermerk);
  Word: Blöcke der Seite werden entfernt, Abschnittsende bleibt.
- **Gezeichnete Unterschriften:** PDF entfernt mit „Bilder und
  Unterschriften entfernen“ Vektorformen mit Kurven oder mehreren schrägen
  Strichen bis 25 % der Seitenfläche (Stift-Unterschrift, Logo, Stempel,
  auch kleine Liniendiagramme); Tabellen und Rahmen (nur waagerecht/
  senkrecht) bleiben. Word entfernt Freihand (`contentPart`, `word/ink/`).
- **Diagramme und SmartArt in Word** werden mitgelesen (`a:t`, `c:v` mit
  Buchstaben): Namen darin werden gefunden und kontrolliert.
- **Hausnummer hinter einer ersetzten Adresse** (`[ADRESSE_1] 40`) meldet
  die Kontrollprüfung als „möglich“: Die Straße wurde dann ohne Nummer
  erkannt, oft weil die Texterkennung den Namen verstümmelt hat.

- **Nachschärfung nach dem ersten echten Antrag (Version 1.5, 16.12.2026):**
  Henrik ließ einen anonymisierten EXIST-Antrag prüfen (Stufe „ausgewogen“).
  Befund: Der Projektname stand noch dreimal da, die Geschäftsidee war nur
  zum Teil geschützt, und die Hälfte der IDEE-Stellen lag in Team, Markteintritt,
  Finanz- und Mittelplanung (geschützt hat das nichts, der Bewertung fehlte
  der Text). Änderungen:
  - **Bindestriche:** `schluessel_fuer` und das Suchmuster behandeln `-`,
    U+2010 (oft aus kopiertem KI-Text), U+2011, U+2012 gleich, ebenso einen
    Zeilenumbruch hinter dem Strich; das PDF schließt Zeilen auch bei diesen
    Strichen und U+00AD direkt an (`TRENNSTRICHE`). Die Kontrollprüfung
    findet solche Reste jetzt auch. Rückweg: normaler Bindestrich.
  - **Kompaktform** (`_kompakte_schreibweisen`): Für Firmen-/Projektnamen aus
    mehreren Teilen kommt die Form ohne Strich/Leerzeichen dazu, wenn sie im
    Text steht (`#musterapp`), als Schreibweise derselben Nummer (`[BEGRIFF_1B]`).
  - **Social-Media-Name** `@name` ist eine Regel (WEB), nicht Teil einer E-Mail.
  - **Abkürzung und Langform in Klammern** (`_abkuerzung_und_langform`):
    `ABK (Lange Form)` und `Lange Form (ABK)` werden gegenseitig ergänzt, wenn
    die Großbuchstaben der Abkürzung zu den Anfangsbuchstaben passen.
  - **Fehltreffer weg:** Hausnummer ist keine Jahreszahl („Arbeitsmarkt
    2030“); Postleitzahl nicht hinter Komma/Punkt und nicht vor Einheiten
    („0,85543 Euro“, „12500 Nutzer“, `_KEIN_ORT`). Das Modell darf keine
    Rollen (CEO), gegenderten Gruppen („Imker:innen“, `_GRUPPE`) und
    allgemeinen Begriffe (MVP, API, EXIST) mehr als Namen melden (`STOPPWOERTER`).
  - **Geschäftsidee nur Vorschlag in Team/Finanzen** (`abschnitte_ohne_idee`,
    `ideen_ausserhalb_nur_vorschlagen`): Erkannt an nummerierten
    Überschriften mit Stichwort (Team, Gründer, Finanz, Mittelplanung,
    Markteintritt, Marketing, Vertrieb, Organisation, Coaching …),
    Unterabschnitte erben. Fußnoten und Inhaltsverzeichnis zählen nicht
    (Ziffern/Punktreihe im Titel, Nummer muss in die Gliederung passen).
    Stellen, die NUR dort stehen, kommen ohne Häkchen in die Liste
    („KI, nur Vorschlag“). Ohne nummerierte Gliederung (Word mit
    automatischer Nummerierung) bleibt alles wie bisher angehakt.
  - **Anweisung an das Modell:** bei Software/KI Verfahren, Datenquellen und
    Schnittstellen samt Zweck melden, auch in Aufzählungen und
    Vergleichstabellen; Nutzen, Team, Zeitplan, Finanzen, Marketing nicht;
    Stelle so wählen, dass der Satz lesbar bleibt; zweites Beispiel
    (Software). Abschnitte für die Idee 3000 statt 4000 Zeichen
    (`IDEE_ABSCHNITT_ZEICHEN`), dadurch etwas mehr Anfragen.
    Ungetestet mit dem echten Modell.
  - **Dateiname:** `anonymer_dateiname` setzt dieselben Platzhalter in den
    Namen der Ausgabedatei („Ideenpapier_[BEGRIFF_1]_anonym.pdf“),
    `dateiname_zurueck` beim Zurückübersetzen wieder die Originale ein.
    Namen, die nur im Dateinamen stehen, findet das Programm nicht.
  - **PDF-Schrift:** Schmale Leerzeichen und Sonder-Bindestriche, die die
    Standardschrift nicht kennt, werden zu Leerzeichen/Bindestrich statt „?“.
- **Zweiter Lauf desselben Antrags (Version 1.6, 16.12.2026):** Mit 1.5
  waren Projektname, Social-Media-Name, Dateiname und die Fehltreffer
  erledigt, Team/Finanzen wieder lesbar. Neu aufgefallen: Wettbewerber
  wurden als Firma ersetzt, IDEE-Stellen schlossen Zwischenüberschriften ein.
  (Hochschule und Landesförderer standen noch da: von Henrik bewusst
  abgewählt, kein Fehler.) Änderungen:
  - **Wettbewerber:** Meldet das Modell einen Namen mal als Wettbewerber, mal
    als Firma, entscheidet die Häufigkeit (`WETTBEWERBER_HOECHSTENS` = 3):
    selten → ohne Häkchen, „Wettbewerber? bitte prüfen“; oft (eigenes
    Start-up in der Vergleichstabelle) → ersetzen. Dazu
    `wettbewerber_im_vergleich`: eine nur als Firma gemeldete, selten
    genannte Firma, die im Abschnitt Wettbewerb/Konkurrenz steht, ebenso;
    nicht, wenn ein häufiger angehakter Name in ihr steckt („Muster GmbH“).
    Nur mit Häkchen „Geschäftsidee“.
  - **Zwischenüberschriften** (`idee_ohne_ueberschriften`): Eine IDEE-Stelle
    über eine Überschriftzeile hinweg wird dort geteilt. Überschrift = ganze
    kurze Zeile, groß anfangend und endend, ohne Satzzeichen, davor Satzende,
    danach Satzanfang; Aufzählungspunkte und Zeilenumbrüche mitten im Satz
    zählen nicht.
  - Abschnitt „Gründungsvorgeschichte“/„Historie“ gehört jetzt zu den
    Abschnitten, in denen die Idee nur Vorschlag ist.
  - Noch offen: technische Aufzählungen (Verfahren, Werkzeuge) blieben zum
    Teil lesbar; Nutzen-Sätze wurden manchmal ersetzt; Lebenslauf-Details
    (Orte, Schulen) erkennt das Modell nicht sicher. Ungetestet mit dem
    echten Modell.
  - Version 1.6 hatte zusätzlich eine feste Liste „Immer ersetzen“ (Hochschule,
    Gründungszentrum, Landesförderer). **Mit Version 1.7 wieder entfernt,
    Henriks Entscheidung (16.12.2026):** Hochschule und Landesförderer nimmt er
    bewusst selbst heraus (Häkchen weg); der Bezug zum Standort darf stehen
    bleiben. Was die KI findet, steht wie bisher als Vorschlag in der Liste.

## Stolperfallen
- **`except`/`lambda`-Falle** (behoben beim Import, Dezember 2026): Fehler der
  Hintergrundarbeit wurden nie angezeigt, weil `fehler` beim späteren
  Lambda-Aufruf schon gelöscht war. Gefunden von pyflakes.
- Ein `<Configure>`-Handler, der `wraplength` am Label selbst misst, erzeugt
  eine Endlosschleife (Breite hängt vom Umbruch ab). Gemessen wird der
  umgebende Rahmen.
- CTk-Schaltflächen sind von Haus aus nicht per Tabulator erreichbar;
  nachgerüstet über das interne `_canvas` (abgesichert mit try/except).
- Word: Vorschaubild `docProps/thumbnail`, Autorennamen an Kommentaren und
  nachverfolgten Änderungen sowie gelöschter Text (`w:delText`) stehen nicht
  im sichtbaren Text und müssen eigens behandelt werden.
- Eine Fenster-exe hat kein `stdout`/`stderr`: Fehlerdetails gehen ins
  Fehlerprotokoll.
- Erster eigenständiger Bauversuch (vor Maggy) hing, weil auf dem
  Netzlaufwerk gebaut wurde (venv mit Tausenden Dateien, jede vom
  Virenscanner geprüft) und `pip` still bei Proxy-Problemen wartete. Deshalb
  wird die exe nur auf GitHub gebaut.

## Offene Punkte
- PowerPoint (Pitch-Deck) wird nicht unterstützt; Umweg: als PDF speichern.
- Technische Zeichnungen aus geraden Linien (Vektorgrafik) bleiben stehen,
  auch mit „Bilder und Unterschriften entfernen“; in Word gilt das für alle
  Formen ohne Bild.
- Seiten in Word sind nur ungefähr bestimmbar (`lastRenderedPageBreak`,
  harte Umbrüche, Abschnitte): Dokumente, die nie in Word gespeichert
  wurden, haben oft nur eine „Seite“, Anhänge darin werden dann nicht als
  eigene Seite erkannt.
- Dateipfade in Verknüpfungen (z.B. `C:\Users\<Name>\...` in externen
  Excel-Bezügen) werden nicht eigens bereinigt.
- Dauer: Mit „Geschäftsidee“ liest das Modell den Antrag zweimal. Für
  bessere Fundstellen ist ein größeres lokales Modell sinnvoll, wenn der
  Rechner es schafft (Einstellung links in der Oberfläche).
- Geschäftsidee: Qualität mit dem kleinen Standardmodell (Gemma 3n E4B) an
  echten Anträgen noch nicht geprüft; lange Stellen gibt es oft nicht
  zeichengenau wieder (werden dann verworfen und gemeldet).
- Echtes LM-Studio-Modell unter Windows noch nicht durchgetestet.
- Bildschirmleseprogramme erkennen CustomTkinter-Elemente kaum.
- Dauerhafte Liste „immer ersetzen“ (z.B. CAU, eigener Name) fehlt.
- Gezeichnete Unterschriften (Vektorpfade) in PDFs bleiben stehen.
- Schlüsseldateien sind unverschlüsselt.
- `Einrichten.bat` und das automatische Laden/Herunterladen des Modells
  sind nur unter Linux gegen eine Attrappe getestet, nicht mit echtem
  LM Studio unter Windows.
- Maggy enthält weiterhin eine eigene Fassung. Verbesserungen bei Bedarf in
  beide Repositories übernehmen.
