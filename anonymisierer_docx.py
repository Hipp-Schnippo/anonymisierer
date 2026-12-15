# -*- coding: utf-8 -*-
"""
anonymisierer_docx.py

Word-Dateien (.docx) lesen und darin ersetzen. Word bleibt Word: die Datei
wird nicht umgewandelt, Formatierung, Tabellen, Nummerierung bleiben erhalten.

Gearbeitet wird direkt auf dem XML in der .docx-Datei (ein ZIP-Archiv), nicht
ueber python-docx. Grund: python-docx zeigt nur Fliesstext und Tabellen.
Fuer eine Anonymisierung muss aber ALLES erfasst werden, wo ein Name stehen
kann -- Kopf-/Fusszeilen, Fussnoten, Kommentare, Textfelder, nachverfolgte
Aenderungen (geloeschter Text steht weiter in der Datei!), Feldfunktionen,
Hyperlink-Ziele, Dokumenteigenschaften, das Vorschaubild.

Nur .docx. Das alte .doc-Format muss vorher in Word als .docx gespeichert werden.
"""

import posixpath
import re
import zipfile

from lxml import etree

from anonymisierer_kern import ersetze_in_segmenten

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def _w(name):
    return f"{{{W}}}{name}"


TEXT_TAGS = (_w("t"), _w("delText"))
# Elemente ohne eigenen Text, die beim Lesen wie ein Leerzeichen/Strich wirken.
TRENN_TAGS = {_w("tab"): " ", _w("br"): " ", _w("cr"): " ", _w("noBreakHyphen"): "-",
              _w("softHyphen"): ""}

# Reihenfolge, in der die Teile gelesen werden (Haupttext zuerst).
_TEIL_RANG = ("word/document", "word/header", "word/footer", "word/footnotes",
              "word/endnotes", "word/comments")


def _ist_xml(name):
    return name.lower().endswith((".xml", ".rels"))


def _teil_rang(name):
    for i, anfang in enumerate(_TEIL_RANG):
        if name.startswith(anfang):
            return (i, name)
    return (len(_TEIL_RANG), name)


def _absatz_teile(absatz):
    """Textknoten und Trenn-Elemente EINES Absatzes in Lesereihenfolge.
    Verschachtelte Absaetze (Textfeld im Absatz) gehoeren nicht dazu -- sie
    kommen als eigener Absatz dran."""
    teile = []
    for el in absatz.iter():
        if el.tag not in TEXT_TAGS and el.tag not in TRENN_TAGS:
            continue
        eltern = el.getparent()
        while eltern is not None and eltern.tag != _w("p"):
            eltern = eltern.getparent()
        if eltern is absatz:
            teile.append(el)
    return teile


def _absatz_text(absatz):
    return "".join((el.text or "") if el.tag in TEXT_TAGS else TRENN_TAGS[el.tag]
                   for el in _absatz_teile(absatz))


def _oeffne(pfad):
    try:
        archiv = zipfile.ZipFile(pfad)
    except zipfile.BadZipFile:
        raise ValueError("Die Datei ist keine gültige Word-Datei (.docx). Alte .doc-Dateien "
                         "bitte in Word öffnen und als .docx speichern.")
    if "word/document.xml" not in archiv.namelist():
        archiv.close()
        raise ValueError("Die Datei ist keine gültige Word-Datei (.docx).")
    return archiv


def lies_docx_text(pfad):
    """Der gesamte lesbare Text der Datei, ein Absatz pro Zeile -- Grundlage
    fuer die Erkennung und fuer die Kontrollpruefung."""
    zeilen = []
    with _oeffne(pfad) as archiv:
        for name in sorted(archiv.namelist(), key=_teil_rang):
            if not (name.startswith("word/") and name.endswith(".xml")) or "/" in name[5:]:
                continue
            try:
                wurzel = etree.fromstring(archiv.read(name))
            except etree.XMLSyntaxError:
                continue
            for absatz in wurzel.iter(_w("p")):
                text = _absatz_text(absatz)
                if text.strip():
                    zeilen.append(text)
    return "\n".join(zeilen)


def zaehle_bilder(pfad):
    with _oeffne(pfad) as archiv:
        return sum(1 for n in archiv.namelist() if n.startswith("word/media/"))


def _ersetze_in_absatz(absatz, ersetzer):
    teile = _absatz_teile(absatz)
    knoten = [el for el in teile if el.tag in TEXT_TAGS]
    if not knoten:
        return
    segmente = [k.text or "" for k in knoten]
    if not ersetzer.muster.search(_absatz_text(absatz)):
        return   # haeufigster Fall: nichts zu tun, Absatz bleibt unangetastet

    # Was zwischen zwei Textknoten liegt (Tabulator, Zeilenumbruch) wird beim
    # Suchen als Leerzeichen behandelt, damit "Max<Umbruch>Mustermann" passt.
    trenner, zwischen = [], []
    aktuell, elemente = "", []
    gesehen_ersten = False
    for el in teile:
        if el.tag in TEXT_TAGS:
            if gesehen_ersten:
                trenner.append(aktuell)
                zwischen.append(elemente)
            gesehen_ersten = True
            aktuell, elemente = "", []
        elif gesehen_ersten:
            aktuell += TRENN_TAGS[el.tag]
            elemente.append(el)

    neue, verschluckt = ersetze_in_segmenten(segmente, trenner, ersetzer)
    for k, alt, neu in zip(knoten, segmente, neue):
        if neu != alt:
            k.text = neu
            k.set(XML_SPACE, "preserve")   # sonst schluckt Word Leerzeichen am Rand
    # Umbrueche/Tabulatoren, die mitten in einem ersetzten Namen lagen, entfernen
    for i in verschluckt:
        for el in zwischen[i]:
            el.getparent().remove(el)


def _ersetze_ueberall(wurzel, ersetzer):
    """Auffangnetz nach der Absatz-Bearbeitung: jeder Textinhalt und jeder
    Attributwert im XML (Feldfunktionen, Hyperlink-Ziele, Alternativtexte von
    Bildern, Diagrammbeschriftungen, Dokumenteigenschaften ...)."""
    for el in wurzel.iter():
        if not isinstance(el.tag, str):
            continue
        if el.text and el.text.strip() and ersetzer.muster.search(el.text):
            el.text = ersetzer.auf_text(el.text)
        for name, wert in list(el.attrib.items()):
            if wert and ersetzer.muster.search(wert):
                el.set(name, ersetzer.auf_text(wert))


def _entferne_bilder(wurzel):
    """Entfernt Bilder und eingebettete Objekte (Logos, eingescannte
    Unterschriften, Stempel). Textfelder und Formen bleiben erhalten."""
    n = 0
    for el in list(wurzel.iter(_w("drawing"), _w("pict"), _w("object"))):
        if el.getparent() is None:
            continue
        ist_bild = el.tag == _w("object")
        for kind in el.iter():
            if not isinstance(kind.tag, str):
                continue
            lokal = etree.QName(kind).localname
            if lokal in ("blip", "imagedata", "OLEObject"):
                ist_bild = True
                break
        hat_text = any(True for _ in el.iter(_w("t")))
        if ist_bild and not hat_text:
            el.getparent().remove(el)
            n += 1
    return n


C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"


def _entferne_eingebettetes(wurzel):
    """Eingebettete Dateien, deren Inhalt das Programm nicht lesen kann:
    Objekte (eine Excel-Tabelle, ein Word-Dokument als Objekt), eingebettete
    Fremddokumente (w:altChunk) und die Excel-Datei hinter einem Diagramm.
    Darin koennen Namen und Zahlen stehen, die nie ersetzt wuerden -- sie
    werden deshalb auch dann entfernt, wenn "Bilder entfernen" aus ist.
    Ein Diagramm bleibt sichtbar (Word zeigt die gespeicherten Werte), nur
    "Daten bearbeiten" geht im anonymisierten Dokument nicht mehr."""
    n = 0
    for el in list(wurzel.iter(_w("object"), _w("altChunk"))):
        if el.getparent() is not None:
            el.getparent().remove(el)
            n += 1
    for el in list(wurzel.iter(f"{{{C_NS}}}externalData")):
        el.getparent().remove(el)
        n += 1
    return n


def _neutralisiere_autoren(wurzel):
    """Bearbeiternamen an Kommentaren und nachverfolgten Aenderungen. Die
    stehen nicht im Vertragstext und waeren deshalb in keiner Trefferliste --
    sie werden pauschal ersetzt."""
    for el in wurzel.iter():
        if not isinstance(el.tag, str):
            continue
        for name in list(el.attrib):
            lokal = etree.QName(name).localname
            if lokal == "author":
                el.set(name, "Autor")
            elif lokal == "initials":
                el.set(name, "A")
            elif lokal in ("userId", "providerId") and etree.QName(el).localname == "presenceInfo":
                el.set(name, "")


_EIGENSCHAFTEN_LEEREN = {"creator", "lastModifiedBy", "title", "subject", "keywords",
                         "description", "category", "contentStatus", "Company", "Manager",
                         "HyperlinkBase", "lpwstr"}


def _leere_eigenschaften(wurzel):
    for el in wurzel.iter():
        if isinstance(el.tag, str) and etree.QName(el).localname in _EIGENSCHAFTEN_LEEREN:
            el.text = ""


def _beziehungs_ids(wurzel):
    ids = set()
    for el in wurzel.iter():
        if not isinstance(el.tag, str):
            continue
        for name, wert in el.attrib.items():
            if name.startswith(f"{{{R}}}") or etree.QName(name).localname in ("id", "pict", "href"):
                ids.add(wert)
    return ids


def verarbeite_docx(pfad_ein, pfad_aus, ersetzer, bereinigen=True, bilder_entfernen=True):
    """
    Schreibt eine Kopie der Word-Datei, in der alle Treffer ersetzt sind.

    bereinigen=True (beim Anonymisieren): zusaetzlich Autor/Firma in den
    Dokumenteigenschaften leeren, Bearbeiternamen neutralisieren, Vorschaubild
    entfernen. Beim Zurueckuebersetzen False -- dann wird nur Text ersetzt.

    Gibt ein dict mit Zahlen fuer die Ergebnisanzeige zurueck.
    """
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
                pass   # kein lesbares XML -> unveraendert uebernehmen

    for name, wurzel in baeume.items():
        if name.startswith("word/") and name.endswith(".xml"):
            if bereinigen and bilder_entfernen:
                statistik["bilder_entfernt"] += _entferne_bilder(wurzel)
            if bereinigen:
                statistik["objekte_entfernt"] += _entferne_eingebettetes(wurzel)
            if bereinigen:
                _neutralisiere_autoren(wurzel)
            for absatz in wurzel.iter(_w("p")):
                _ersetze_in_absatz(absatz, ersetzer)
        if bereinigen and name.startswith("docProps/"):
            _leere_eigenschaften(wurzel)
        if name != "[Content_Types].xml":
            _ersetze_ueberall(wurzel, ersetzer)

    entfernen = set()
    if bereinigen:
        # Vorschaubild der ersten Seite -- ein Bild des Originals mit allen Namen.
        entfernen.update(n for n in namen if n.startswith("docProps/thumbnail"))
        # Nicht mehr benutzte Bilder und eingebettete Dateien aus dem Archiv
        # nehmen (benutzte bleiben, z.B. Bilder bei "Bilder entfernen" aus).
        entfernen.update(_raeume_beziehungen_auf(baeume, namen))
        # Verweise auf entfernte Dateien aus der Haupt-Beziehungsdatei nehmen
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


def _raeume_beziehungen_auf(baeume, namen):
    """Nach dem Entfernen der Bild-Elemente: Verweise auf Bild-/Objektdateien
    loeschen, die niemand mehr benutzt, und die Dateien selbst aus dem Archiv
    nehmen. (Nur das Element zu entfernen wuerde das Logo unsichtbar machen,
    die Bilddatei bliebe aber in der .docx stecken.)"""
    noch_benutzt = set()
    kandidaten = set()
    for rels_name, rels in baeume.items():
        if not rels_name.endswith(".rels") or "/_rels/" not in "/" + rels_name:
            continue
        ordner = posixpath.dirname(posixpath.dirname(rels_name))
        teil_name = posixpath.join(ordner, posixpath.basename(rels_name)[:-5])
        teil = baeume.get(teil_name)
        benutzte_ids = _beziehungs_ids(teil) if teil is not None else None
        for rel in list(rels):
            if rel.get("TargetMode") == "External":
                continue
            ziel = posixpath.normpath(posixpath.join(ordner, rel.get("Target", ""))).lstrip("/")
            ist_medium = (re.search(r"/(media|embeddings)/", "/" + ziel) is not None
                          or rel.get("Type", "").endswith("/aFChunk"))
            if not ist_medium:
                continue
            kandidaten.add(ziel)
            if benutzte_ids is not None and rel.get("Id") not in benutzte_ids:
                rels.remove(rel)
            else:
                noch_benutzt.add(ziel)
    return {n for n in namen if n in kandidaten and n not in noch_benutzt}
