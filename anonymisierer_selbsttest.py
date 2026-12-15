# -*- coding: utf-8 -*-
"""
anonymisierer_selbsttest.py

Prueft, ob eine fertig gebaute exe wirklich funktioniert -- ohne Oberflaeche,
ohne LM Studio, ohne Python auf dem Rechner:

    Anonymisierer.exe --selbsttest

Baut je einen kleinen Beispielvertrag als PDF und als Word-Datei, anonymisiert
ihn, prueft dass kein Name mehr drinsteht, uebersetzt zurueck und vergleicht.
Damit faellt sofort auf, wenn PyInstaller ein Paket (PyMuPDF, lxml) nicht
richtig eingepackt hat -- das zeigt sich sonst erst beim ersten echten Dokument.

Das Ergebnis steht in selbsttest_ergebnis.txt neben der exe (eine Fenster-exe
hat keine Konsole, in die man schreiben koennte). Rueckgabewert 0 = in Ordnung.
Alle Namen sind frei erfunden.
"""

import importlib
import os
import shutil
import tempfile
import traceback
import zipfile

import anonymisierer_kern as kern
from anonymisierer_dateien import oeffne_dokument, lies_text

TEXT = ("Zwischen der Nordlicht Sensorik GmbH, Hafenstraße 12, 24103 Kiel, vertreten durch "
        "Dr. Jonas Petersen, und der Beispiel-Universität. Kontakt: j.petersen@nordlicht.example, "
        "IBAN DE89 3704 0044 0532 0130 00. Herr Petersen unterschreibt. Unser Pflaster misst "
        "mit Mikronadeln aus Chitosan den Laktatwert im Schweiß von Ausdauersportlern.")
NAMEN = [("Nordlicht Sensorik GmbH", "FIRMA"), ("Dr. Jonas Petersen", "PERSON"),
         ("Beispiel-Universität", "FIRMA")]
# Geschaeftsidee mit Umschreibung (laeuft im PDF ueber einen Zeilenumbruch)
IDEE = [("mit Mikronadeln aus Chitosan den Laktatwert im Schweiß", "ohne Blutentnahme einen Stoffwechselwert")]
GEHEIM = ["Petersen", "Nordlicht", "Hafenstra", "24103", "DE89", "Beispiel-Univ", "Mikronadel", "Chitosan"]

_DOCX_TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
               '<Default Extension="xml" ContentType="application/xml"/>'
               '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
               'officedocument.wordprocessingml.document.main+xml"/></Types>')
_DOCX_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
              '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
              'relationships/officeDocument" Target="word/document.xml"/></Relationships>')


def _baue_docx(pfad):
    """Minimale Word-Datei ohne python-docx (ist in der exe nicht enthalten).
    Der Name 'Jonas Petersen' ist absichtlich auf zwei Abschnitte verteilt."""
    vorn, hinten = TEXT.split("Jonas ", 1)
    absatz = (f'<w:p><w:r><w:t xml:space="preserve">{vorn}Jonas </w:t></w:r>'
              f'<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">{hinten}</w:t></w:r></w:p>')
    dok = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f'<w:body>{absatz}</w:body></w:document>')
    with zipfile.ZipFile(pfad, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _DOCX_TYPES)
        z.writestr("_rels/.rels", _DOCX_RELS)
        z.writestr("word/document.xml", dok)


_XLSX_TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
               '<Default Extension="xml" ContentType="application/xml"/>'
               '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-'
               'officedocument.spreadsheetml.sheet.main+xml"/>'
               '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-'
               'officedocument.spreadsheetml.worksheet+xml"/></Types>')
_XLSX_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
              '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
              'relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
_XLSX_WB_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                 'relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')


def _baue_xlsx(pfad):
    """Minimale Excel-Datei (Finanzplan) ohne Zusatzpaket: Text als
    Inline-Text in den Zellen, eine Zahl, eine Formel mit Blattnamen."""
    from xml.sax.saxutils import escape
    zellen = "".join(f'<row r="{i}"><c r="A{i}" t="inlineStr"><is><t xml:space="preserve">{escape(t)}</t></is></c>'
                     f'<c r="B{i}"><v>{1000 * i}</v></c></row>'
                     for i, t in enumerate(TEXT.split(". "), start=1))
    blatt = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             f'<sheetData>{zellen}<row r="20"><c r="B20"><f>SUM(\'Nordlicht Sensorik GmbH\'!B1:B9)</f></c></row>'
             '</sheetData></worksheet>')
    mappe = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
             'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
             '<sheets><sheet name="Nordlicht Sensorik GmbH" sheetId="1" r:id="rId1"/></sheets></workbook>')
    with zipfile.ZipFile(pfad, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _XLSX_TYPES)
        z.writestr("_rels/.rels", _XLSX_RELS)
        z.writestr("xl/workbook.xml", mappe)
        z.writestr("xl/_rels/workbook.xml.rels", _XLSX_WB_RELS)
        z.writestr("xl/worksheets/sheet1.xml", blatt)


def _baue_pdf(pfad):
    import anonymisierer_pdf
    pymupdf = anonymisierer_pdf.pymupdf
    dok = pymupdf.open()
    seite = dok.new_page()
    y = 80
    woerter, zeile = TEXT.split(" "), ""
    for wort in woerter:
        if len(zeile) + len(wort) > 70:
            seite.insert_text((72, y), zeile, fontsize=11)
            y, zeile = y + 15, ""
        zeile += ("" if not zeile else " ") + wort
    seite.insert_text((72, y), zeile, fontsize=11)
    dok.save(pfad)
    dok.close()


def _pruefe_datei(pfad, protokoll):
    dok = oeffne_dokument(pfad)
    typen = [t for _, ts, an in kern.KATEGORIEN if an for t in ts]
    eintraege = kern.fuehre_zusammen(kern.finde_regel_treffer(dok.text, typen),
                                     [kern.Eintrag(t, typ, quelle="ki") for t, typ in NAMEN]
                                     + [kern.Eintrag(t, "IDEE", quelle="ki", umschreibung=u) for t, u in IDEE])
    eintraege = kern.leite_schreibweisen_ab(eintraege, dok.text)
    kern.zaehle_vorkommen(eintraege, dok.text)
    eintraege = [e for e in eintraege if e.anzahl]
    kern.vergib_platzhalter(eintraege, text=dok.text)

    stamm, endung = os.path.splitext(pfad)
    anonym, zurueck = f"{stamm}_anonym{endung}", f"{stamm}_original{endung}"
    dok.schreibe(anonym, kern.baue_anonymisierer(eintraege))
    text_anonym = lies_text(anonym)
    reste = [w for w in GEHEIM if w in text_anonym]
    if reste:
        raise AssertionError(f"Nach dem Anonymisieren noch lesbar: {reste}")
    if "Stoffwechselwert" not in text_anonym:
        raise AssertionError("Umschreibung der Geschaeftsidee fehlt")
    r = kern.baue_rueckuebersetzer(eintraege)
    oeffne_dokument(anonym).schreibe(zurueck, r, bereinigen=False)
    if kern.normalisiere_leerraum(lies_text(zurueck)) != kern.normalisiere_leerraum(dok.text):
        raise AssertionError("Zurückübersetzung weicht vom Original ab.")
    protokoll.append(f"OK   {endung[1:].upper()}: {len(eintraege)} Begriffe ersetzt und "
                     f"zurückübersetzt.")


def _pruefe_texterkennung(ordner):
    """Macht aus dem Test-PDF einen 'Scan' (nur Bild, kein Text) und liest ihn
    per Texterkennung zurueck."""
    import anonymisierer_pdf
    pymupdf = anonymisierer_pdf.pymupdf
    tess = anonymisierer_pdf.finde_tessdata()
    if not tess:
        return "INFO Texterkennung für Scans: nicht verfügbar (keine Sprachdaten)."
    quelle = pymupdf.open(os.path.join(ordner, "test.pdf"))
    bild = quelle[0].get_pixmap(dpi=200)
    scan = pymupdf.open()
    seite = scan.new_page(width=quelle[0].rect.width, height=quelle[0].rect.height)
    seite.insert_image(seite.rect, pixmap=bild)
    pfad = os.path.join(ordner, "scan.pdf")
    scan.save(pfad)
    scan.close()
    quelle.close()
    dok = oeffne_dokument(pfad)
    if dok.ocr_seiten != 1 or "Nordlicht" not in dok.text:
        raise AssertionError(f"Scan nicht gelesen. Erkannt: {dok.text[:200]!r}")
    return f"OK   Texterkennung für Scans ({tess})."


def selbsttest(ausgabe_ordner):
    """Gibt 0 zurueck, wenn alles funktioniert, sonst 1."""
    protokoll, fehler = ["Selbsttest Dokument-Anonymisierer", ""], False
    ordner = tempfile.mkdtemp(prefix="anonymisierer_test_")
    try:
        for name, bauen in (("test.docx", _baue_docx), ("test.pdf", _baue_pdf), ("test.xlsx", _baue_xlsx)):
            try:
                pfad = os.path.join(ordner, name)
                bauen(pfad)
                _pruefe_datei(pfad, protokoll)
            except Exception:
                fehler = True
                protokoll.append(f"FEHLER {name}:\n{traceback.format_exc()}")
        try:
            protokoll.append(_pruefe_texterkennung(ordner))
        except Exception:
            # Scans sind ein Zusatz -- ein Fehler hier macht die exe nicht unbrauchbar.
            protokoll.append(f"WARNUNG Texterkennung für Scans funktioniert nicht:\n{traceback.format_exc()}")
        # Oberflaeche und LM-Studio-Anbindung muessen mit eingepackt sein
        # (nur Verfuegbarkeitspruefung; LM Studio selbst gibt es im Build nicht).
        for modul, was in (("customtkinter", "Oberfläche"), ("requests", "Verbindung zu LM Studio"),
                           ("lm_studio", "LM-Studio-Anbindung")):
            try:
                importlib.import_module(modul)
                protokoll.append(f"OK   {was} ({modul}) vorhanden.")
            except Exception:
                fehler = True
                protokoll.append(f"FEHLER {was} ({modul}):\n{traceback.format_exc()}")
    finally:
        shutil.rmtree(ordner, ignore_errors=True)

    protokoll += ["", "ERGEBNIS: " + ("FEHLER" if fehler else "alles in Ordnung")]
    with open(os.path.join(ausgabe_ordner, "selbsttest_ergebnis.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(protokoll) + "\n")
    return 1 if fehler else 0
