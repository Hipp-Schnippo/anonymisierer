# -*- coding: utf-8 -*-
"""
anonymisierer_xlsx.py

Excel-Dateien (.xlsx) lesen und darin ersetzen -- fuer Finanz- und
Ausgabenplaene zu Antraegen. Excel bleibt Excel: Zahlen, Formeln und
Formatierung bleiben erhalten, ersetzt wird nur Text.

Wie bei Word direkt auf dem XML im ZIP-Archiv (anonymisierer_docx):
  - Zelltexte stehen meist gesammelt in xl/sharedStrings.xml (<si>), sonst
    direkt in der Zelle (<is>); dazu Kommentare, Textfelder und Diagramme
    (DrawingML <a:p>).
  - Alles andere (Kopf-/Fusszeilen, zwischengespeicherte Formelergebnisse,
    Pivot-Zwischenspeicher, Diagrammbeschriftungen ...) faengt das
    Auffangnetz _ersetze_ueberall ab.
  - Blattnamen und Formeln vertragen keine eckigen Klammern ('[FIRMA_1]'!A1
    waere eine kaputte Formel). Dort steht der Platzhalter deshalb ohne
    Klammern und ohne Umschreibung: FIRMA_1. Der Rueckweg erkennt ihn trotzdem.

Nur .xlsx. Alte .xls-Dateien und .xlsm (mit Makros) bitte in Excel als
.xlsx speichern.
"""

import re
import zipfile

from lxml import etree

from anonymisierer_docx import (C_NS, _entferne_eingebettetes, _ersetze_ueberall, _leere_eigenschaften,
                                _raeume_beziehungen_auf)
from anonymisierer_kern import Ersetzer, ersetze_in_segmenten

S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
TC = "http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

# Text-"Absaetze": (Element, darin enthaltene Textknoten)
_EINHEITEN = ((f"{{{S}}}si", f"{{{S}}}t"),        # gemeinsame Zelltexte
              (f"{{{S}}}is", f"{{{S}}}t"),        # Text direkt in der Zelle
              (f"{{{S}}}text", f"{{{S}}}t"),      # Kommentar
              (f"{{{A}}}p", f"{{{A}}}t"),         # Textfeld, Diagrammtitel
              (f"{{{TC}}}text", None))            # Kommentar (neue Form)

# Phonetische Lesehilfen (<rPh>) wiederholen Text, gehoeren aber nicht zum
# sichtbaren Inhalt einer Zelle.
_RPH = f"{{{S}}}rPh"


def _oeffne(pfad):
    try:
        archiv = zipfile.ZipFile(pfad)
    except zipfile.BadZipFile:
        raise ValueError("Die Datei ist keine gültige Excel-Datei (.xlsx). Alte .xls-Dateien "
                         "bitte in Excel öffnen und als .xlsx speichern.")
    if "xl/workbook.xml" not in archiv.namelist():
        archiv.close()
        raise ValueError("Die Datei ist keine gültige Excel-Datei (.xlsx).")
    return archiv


def _ist_xml(name):
    return name.lower().endswith((".xml", ".rels"))


def _rang(name):
    """Lesereihenfolge: Zelltexte, Blaetter, Kommentare, Zeichnungen, Rest."""
    for i, anfang in enumerate(("xl/sharedStrings", "xl/worksheets/", "xl/comments",
                                "xl/threadedComments/", "xl/drawings/", "xl/charts/")):
        if name.startswith(anfang):
            return (i, _natuerlich(name))
    return (9, _natuerlich(name))


def _natuerlich(name):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", name)]


def _textknoten(einheit, text_tag):
    if text_tag is None:
        return [einheit]
    return [t for t in einheit.iter(text_tag)
            if not any(v.tag == _RPH for v in t.iterancestors())]


def _einheiten(wurzel):
    """(Einheit, Textknoten) in Dokumentreihenfolge, ohne verschachtelte
    Doppelungen (ein <is> steckt nie in einem <si>, ein <a:p> nie in <si>)."""
    for el in wurzel.iter():
        for tag, text_tag in _EINHEITEN:
            if el.tag == tag:
                yield el, _textknoten(el, text_tag)


def lies_xlsx_text(pfad):
    """Lesbarer Text der Datei, eine Zelle/ein Kommentar pro Zeile."""
    zeilen = []
    with _oeffne(pfad) as archiv:
        for name in sorted(archiv.namelist(), key=_rang):
            if not (name.startswith("xl/") and name.endswith(".xml")):
                continue
            try:
                wurzel = etree.fromstring(archiv.read(name))
            except etree.XMLSyntaxError:
                continue
            for _, knoten in _einheiten(wurzel):
                text = "".join(k.text or "" for k in knoten)
                if text.strip():
                    zeilen.append(text)
            if name == "xl/workbook.xml":
                zeilen += [b.get("name") for b in wurzel.iter(f"{{{S}}}sheet") if b.get("name")]
    return "\n".join(zeilen)


def zaehle_bilder(pfad):
    with _oeffne(pfad) as archiv:
        return sum(1 for n in archiv.namelist() if n.startswith("xl/media/"))


def _ersetze_in_einheit(knoten, ersetzer):
    segmente = [k.text or "" for k in knoten]
    if not segmente or not ersetzer.muster.search("".join(segmente)):
        return
    neue, _ = ersetze_in_segmenten(segmente, [""] * (len(segmente) - 1), ersetzer)
    for k, alt, neu in zip(knoten, segmente, neue):
        if neu != alt:
            k.text = neu
            if etree.QName(k).localname == "t" and k.tag.startswith(f"{{{S}}}"):
                k.set(XML_SPACE, "preserve")


_ECKIG = re.compile(r"\[([A-Za-z]+_\d+[A-Za-z]?)(?::[^\[\]]*(?:\[[^\[\]]*\][^\[\]]*)*)?\]")


def _ohne_eckige_klammern(ersetzer):
    """Gleiches Suchmuster, aber Platzhalter als FIRMA_1 ohne Klammern und
    Umschreibung: fuer Blattnamen (hoechstens 31 Zeichen, keine [ ]) und
    Formeln."""
    def ersatz_fn(treffer, e):
        return _ECKIG.sub(r"\1", ersetzer.ersatz_fn(treffer, e))
    neu = Ersetzer(ersetzer.muster, ersatz_fn)
    neu.zaehler, neu.unbekannt = ersetzer.zaehler, ersetzer.unbekannt
    return neu


def _ersetze_namen_und_formeln(wurzel, ersetzer):
    """Blattnamen und alles, was sich auf sie bezieht: Formeln in Zellen,
    benannte Bereiche, Datenbezuege von Diagrammen ('Blatt'!$A$1) und die
    Quelle von Pivot-Tabellen. Ueberall gleich ersetzt, damit die Bezuege
    stimmen."""
    rund = None
    for el in wurzel.iter(f"{{{S}}}sheet", f"{{{S}}}worksheetSource", f"{{{S}}}f",
                          f"{{{S}}}definedName", f"{{{C_NS}}}f"):
        rund = rund or _ohne_eckige_klammern(ersetzer)
        if el.tag in (f"{{{S}}}sheet", f"{{{S}}}worksheetSource"):
            attr = "name" if el.tag == f"{{{S}}}sheet" else "sheet"
            name = el.get(attr) or ""
            if name and ersetzer.muster.search(name):
                el.set(attr, rund.auf_text(name)[:31])
        elif el.text and ersetzer.muster.search(el.text):
            el.text = rund.auf_text(el.text)


def _entferne_bilder(wurzel):
    """Bilder in Zeichnungen (Logos, Fotos, Skizzen). Textfelder und
    Diagramme bleiben."""
    n = 0
    for anker in list(wurzel):
        if etree.QName(anker).localname not in ("twoCellAnchor", "oneCellAnchor", "absoluteAnchor"):
            continue
        if anker.find(f".//{{{XDR}}}pic") is not None:
            wurzel.remove(anker)
            n += 1
    return n


def _neutralisiere_personen(wurzel):
    """Kommentar-Autorinnen (stehen nicht im Zelltext)."""
    for el in wurzel.iter(f"{{{S}}}author"):
        el.text = "Autor"
    for el in wurzel.iter(f"{{{TC}}}person"):
        for name, wert in (("displayName", "Autor"), ("userId", ""), ("providerId", "None")):
            if el.get(name) is not None:
                el.set(name, wert)


def verarbeite_xlsx(pfad_ein, pfad_aus, ersetzer, bereinigen=True, bilder_entfernen=True):
    """Schreibt eine Kopie der Excel-Datei, in der alle Treffer ersetzt sind
    (Schnittstelle wie verarbeite_docx)."""
    statistik = {"bilder_entfernt": 0, "objekte_entfernt": 0}
    with _oeffne(pfad_ein) as archiv:
        namen = archiv.namelist()
        inhalte = {n: archiv.read(n) for n in namen}
        infos = {n: archiv.getinfo(n) for n in namen}

    baeume = {}
    for name in namen:
        if _ist_xml(name):
            try:
                baeume[name] = etree.fromstring(inhalte[name])
            except etree.XMLSyntaxError:
                pass

    for name, wurzel in baeume.items():
        if name.startswith("xl/") and name.endswith(".xml"):
            if bereinigen:
                if bilder_entfernen and name.startswith("xl/drawings/"):
                    statistik["bilder_entfernt"] += _entferne_bilder(wurzel)
                # Eingebettete Objekte (Word-/Excel-Datei im Blatt) und
                # Steuerelemente: Inhalt nicht lesbar -> immer entfernen
                for el in list(wurzel.iter(f"{{{S}}}oleObjects", f"{{{S}}}controls")):
                    el.getparent().remove(el)
                    statistik["objekte_entfernt"] += 1
                statistik["objekte_entfernt"] += _entferne_eingebettetes(wurzel)
                _neutralisiere_personen(wurzel)
            _ersetze_namen_und_formeln(wurzel, ersetzer)
            for _, knoten in _einheiten(wurzel):
                _ersetze_in_einheit(knoten, ersetzer)
        if bereinigen and name.startswith("docProps/"):
            _leere_eigenschaften(wurzel)
        if name != "[Content_Types].xml":
            _ersetze_ueberall(wurzel, ersetzer)

    entfernen = set()
    if bereinigen:
        entfernen.update(n for n in namen if n.startswith("docProps/thumbnail"))
        entfernen.update(_raeume_beziehungen_auf(baeume, namen))
        haupt = baeume.get("_rels/.rels")
        if haupt is not None:
            for rel in list(haupt):
                if rel.get("Target", "").lstrip("/") in entfernen:
                    haupt.remove(rel)

    with zipfile.ZipFile(pfad_aus, "w", zipfile.ZIP_DEFLATED) as ziel:
        for name in namen:
            if name in entfernen:
                continue
            if name in baeume:
                daten = etree.tostring(baeume[name], xml_declaration=True,
                                       encoding="UTF-8", standalone=True)
            else:
                daten = inhalte[name]
            neu = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0) if bereinigen
                                  else infos[name].date_time)
            neu.compress_type = zipfile.ZIP_DEFLATED
            neu.external_attr = infos[name].external_attr
            ziel.writestr(neu, daten)
    return statistik
