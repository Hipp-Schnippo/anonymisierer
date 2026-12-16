# -*- coding: utf-8 -*-
"""
anonymisierer_dateien.py

Einheitlicher Zugang zu den unterstuetzten Dateiarten. Die Oberflaeche muss
nicht wissen, ob sie gerade ein PDF oder eine Word-Datei vor sich hat:

    dok = oeffne_dokument(pfad)
    dok.text                      -> Text fuer die Erkennung
    dok.schreibe(ziel, ersetzer)  -> gleiche Dateiart wieder herausschreiben
    lies_text(ziel)               -> Text der fertigen Datei fuer die Kontrolle

Word bleibt Word, PDF bleibt PDF, Text bleibt Text -- in beide Richtungen.
Die Format-Module werden erst bei Bedarf geladen: fehlt z.B. PyMuPDF,
funktionieren Word-Dateien trotzdem.
"""

import os

ENDUNGEN_VERTRAG = (".docx", ".pdf", ".xlsx", ".txt", ".md")

DATEITYPEN_DIALOG = [
    ("Dokumente (PDF, Word, Excel)", "*.pdf *.docx *.xlsx"),
    ("Textdateien", "*.txt *.md"),
    ("Alle Dateien", "*.*"),
]


class _TextDokument:
    def __init__(self, pfad):
        self.pfad = pfad
        self.hinweise = []
        self.bilder = 0
        self.anhaenge = []
        with open(pfad, "rb") as f:
            roh = f.read()
        # utf-8-sig entfernt ein evtl. vorhandenes BOM; Windows-Altbestand
        # (cp1252) als Rueckfall, damit Umlaute nicht zu Fragezeichen werden.
        try:
            self.text = roh.decode("utf-8-sig")
        except UnicodeDecodeError:
            self.text = roh.decode("cp1252", errors="replace")

    def schreibe(self, pfad_aus, ersetzer, bereinigen=True, bilder_entfernen=True, seiten_entfernen=None):
        with open(pfad_aus, "w", encoding="utf-8", newline="") as f:
            f.write(ersetzer.auf_text(self.text))
        return {}


class _WordDokument:
    def __init__(self, pfad):
        import anonymisierer_docx as modul
        self._modul = modul
        self.pfad = pfad
        self.hinweise = []
        self.text = modul.lies_docx_text(pfad)
        self.bilder = modul.zaehle_bilder(pfad)
        from anonymisierer_kern import erkenne_anhaenge
        self.anhaenge = erkenne_anhaenge(modul.lies_docx_seiten(pfad))

    def schreibe(self, pfad_aus, ersetzer, bereinigen=True, bilder_entfernen=True, seiten_entfernen=None):
        return self._modul.verarbeite_docx(self.pfad, pfad_aus, ersetzer, bereinigen, bilder_entfernen,
                                           seiten_entfernen)


class _ExcelDokument:
    def __init__(self, pfad):
        import anonymisierer_xlsx as modul
        self._modul = modul
        self.pfad = pfad
        self.hinweise = []
        self.text = modul.lies_xlsx_text(pfad)
        self.bilder = modul.zaehle_bilder(pfad)
        self.anhaenge = []

    def schreibe(self, pfad_aus, ersetzer, bereinigen=True, bilder_entfernen=True, seiten_entfernen=None):
        return self._modul.verarbeite_xlsx(self.pfad, pfad_aus, ersetzer, bereinigen, bilder_entfernen)


def oeffne_dokument(pfad, melde=None):
    """Oeffnet eine Datei passend zur Endung. Wirft ValueError mit einer
    Meldung, die man der Nutzerin direkt zeigen kann."""
    endung = os.path.splitext(pfad)[1].lower()
    if endung == ".docx":
        return _WordDokument(pfad)
    if endung == ".pdf":
        try:
            import anonymisierer_pdf
        except ImportError as e:
            raise ValueError(f"Für PDF-Dateien fehlt das Paket PyMuPDF ({e}). "
                             f"Installation: pip install pymupdf")
        return anonymisierer_pdf.PdfDokument(pfad, melde=melde)
    if endung == ".xlsx":
        return _ExcelDokument(pfad)
    if endung in (".txt", ".md"):
        return _TextDokument(pfad)
    if endung == ".doc":
        raise ValueError("Alte Word-Dateien (.doc) werden nicht unterstützt. Bitte die Datei "
                         "in Word öffnen und als .docx speichern.")
    if endung in (".xls", ".xlsm", ".xlsb"):
        raise ValueError("Diese Excel-Dateiart wird nicht unterstützt. Bitte die Datei in Excel "
                         "öffnen und als „Excel-Arbeitsmappe (.xlsx)“ speichern.")
    raise ValueError(f"Dateiart „{endung or '?'}“ wird nicht unterstützt. "
                     f"Möglich sind PDF, Word (.docx), Excel (.xlsx) und Textdateien.")


def lies_text(pfad):
    """Nur den Text einer (fertigen) Datei lesen -- fuer die Kontrollpruefung."""
    endung = os.path.splitext(pfad)[1].lower()
    if endung == ".docx":
        import anonymisierer_docx
        return anonymisierer_docx.lies_docx_text(pfad)
    if endung == ".pdf":
        import anonymisierer_pdf
        return anonymisierer_pdf.lies_pdf_text(pfad)
    if endung == ".xlsx":
        import anonymisierer_xlsx
        return anonymisierer_xlsx.lies_xlsx_text(pfad)
    return _TextDokument(pfad).text
