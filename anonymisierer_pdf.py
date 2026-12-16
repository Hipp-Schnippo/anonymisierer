# -*- coding: utf-8 -*-
"""
anonymisierer_pdf.py

PDF lesen und darin ersetzen. PDF bleibt PDF.

Vorgehen -- bewusst NICHT das uebliche "Schwaerzen und Ersatztext darueber":
  1. Der gesamte Text jeder Seite wird mit Position, Groesse und Schriftart
     ausgelesen.
  2. Der Text wird komplett aus der Seite entfernt (Linien, Tabellenrahmen
     und auf Wunsch Bilder bleiben).
  3. Der Text wird -- mit Platzhaltern -- an denselben Stellen neu
     geschrieben, in Lesereihenfolge.

Warum so? Beim ueblichen Schwaerzen landet der Ersatztext technisch am ENDE
der Seite. Am Bildschirm sieht das richtig aus, aber eine KI, die das PDF
liest, bekommt je nach Programm "Zwischen  und  wird vereinbart ... [PERSON_1]
[FIRMA_1]" -- die Platzhalter haengen zusammenhanglos hinten dran. Mit dem
Neuschreiben steht jeder Platzhalter im Satz, wo er hingehoert. Zusaetzlich
kann so kein versteckter Text (unsichtbare Ebenen, Texterkennungs-Schicht
unter einem Scan) unbemerkt in der Datei bleiben.

Preis dafuer: Die Schriftarten werden durch Standardschriften ersetzt
(Helvetica/Times/Courier). Aufbau und Seitenumbruch bleiben, das Schriftbild
weicht leicht ab.

Eingescannte Seiten werden per Texterkennung (Tesseract, lokal) gelesen;
das Scan-Bild selbst wird immer entfernt, weil die Namen darin als Bild
stehen und nicht ersetzt werden koennen.
"""

import math
import os
import shutil
import sys

try:
    import pymupdf
except ImportError:          # aeltere PyMuPDF-Versionen heissen noch "fitz"
    import fitz as pymupdf

from anonymisierer_kern import (TRENNSTRICHE, anhang_vermerk, erkenne_anhaenge, ersetze_in_segmenten,
                                 textebene_fragwuerdig, textebene_spuren)

# Ligaturen (fi, fl) werden beim Auslesen aufgeloest, sonst findet die Suche
# "Hoffmann" nicht, wenn im PDF die Ligatur "ff" gesetzt ist.
LESE_FLAGS = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP

# Unter so vielen Zeichen gilt eine Seite mit Bild als eingescannt.
SCAN_ZEICHEN_SCHWELLE = 20


def finde_tessdata():
    """Sucht die Sprachdaten von Tesseract. Reihenfolge:
    Umgebungsvariable, Unterordner 'tesseract' neben dem Programm,
    tesseract im PATH, uebliche Installationsorte. None, wenn nichts da ist."""
    kandidaten = []
    if os.environ.get("TESSDATA_PREFIX"):
        kandidaten.append(os.environ["TESSDATA_PREFIX"])
    basis = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
    # In der exe mitgelieferte Sprachdaten (_internal/tessdata). Die
    # Texterkennung selbst steckt in PyMuPDF -- mit diesen Dateien braucht
    # die exe kein installiertes Tesseract.
    if getattr(sys, "_MEIPASS", None):
        kandidaten.append(os.path.join(sys._MEIPASS, "tessdata"))
    kandidaten.append(os.path.join(basis, "tessdata"))
    kandidaten.append(os.path.join(basis, "tesseract", "tessdata"))
    exe = shutil.which("tesseract")
    if exe:
        kandidaten.append(os.path.join(os.path.dirname(os.path.realpath(exe)), "tessdata"))
    kandidaten += [
        r"C:\Program Files\Tesseract-OCR\tessdata",
        r"C:\Program Files (x86)\Tesseract-OCR\tessdata",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Tesseract-OCR", "tessdata"),
        "/usr/share/tesseract-ocr/5/tessdata", "/usr/share/tesseract-ocr/4.00/tessdata",
        "/usr/share/tessdata", "/opt/homebrew/share/tessdata", "/usr/local/share/tessdata",
    ]
    for k in kandidaten:
        if k and os.path.isdir(k) and any(n.endswith(".traineddata") for n in os.listdir(k)):
            return k
    return None


def _ocr_sprachen(tessdata):
    vorhanden = {n[:-len(".traineddata")] for n in os.listdir(tessdata) if n.endswith(".traineddata")}
    sprachen = [s for s in ("deu", "eng") if s in vorhanden]
    return "+".join(sprachen) if sprachen else None


class PdfDokument:
    """Ein eingelesenes PDF. Wird einmal gelesen (inkl. Texterkennung, die
    dauern kann) und kann dann beliebig oft geschrieben werden."""

    def __init__(self, pfad, melde=None):
        self.pfad = pfad
        self.hinweise = []
        self.ocr_seiten = 0
        self.neu_erkannt = []   # Seiten mit fehlerhafter Scanner-Textebene, neu erkannt (#130)
        self.bilder = 0
        self.scan_seiten = []   # Seitennummern (ab 0) eingescannter Seiten
        with open(pfad, "rb") as f:
            self._daten = f.read()    # im Speicher halten: sperrt die Datei nicht
        dok = self._oeffne()
        try:
            self.seiten = []
            tessdata = None
            tessdata_gesucht = False
            for nr, seite in enumerate(dok):
                if melde:
                    melde(nr + 1, len(dok))
                struktur = seite.get_text("dict", flags=LESE_FLAGS)
                bilder = seite.get_image_info()
                self.bilder += len(bilder)
                zeichen = sum(len(s["text"].strip()) for b in struktur["blocks"]
                              for z in b.get("lines", []) for s in z["spans"])
                ist_scan = _hat_grosses_bild(seite, bilder)
                if ist_scan:
                    self.scan_seiten.append(nr)
                if zeichen < SCAN_ZEICHEN_SCHWELLE and ist_scan:
                    if not tessdata_gesucht:
                        tessdata, tessdata_gesucht = finde_tessdata(), True
                    gelesen = self._lies_mit_ocr(seite, tessdata)
                    if gelesen is not None:
                        struktur = gelesen
                        self.ocr_seiten += 1
                    else:
                        self.hinweise.append(
                            f"Seite {nr + 1} ist eingescannt und konnte nicht gelesen werden "
                            f"(Texterkennung Tesseract nicht gefunden). Die Seite ist in der "
                            f"anonymisierten Datei leer.")
                elif ist_scan:
                    # Scan mit eigener Textebene des Scanners (Maggy-Issue #130):
                    # sieht sie nach einer Erkennung ohne Deutsch aus, selbst
                    # neu erkennen. Die alte Ebene verschwindet beim Schreiben
                    # ohnehin (ganze Seite wird geleert, Scan-Bild entfernt).
                    vorhanden = _seiten_text(_zeilen_aus(struktur))
                    if textebene_fragwuerdig(vorhanden):
                        if not tessdata_gesucht:
                            tessdata, tessdata_gesucht = finde_tessdata(), True
                        gelesen = self._lies_mit_ocr(seite, tessdata)
                        neu = _seiten_text(_zeilen_aus(gelesen)) if gelesen is not None else None
                        if neu is not None and textebene_spuren(neu) < textebene_spuren(vorhanden):
                            struktur = gelesen
                            self.ocr_seiten += 1
                            self.neu_erkannt.append(nr + 1)
                        else:
                            self.hinweise.append(
                                f"Seite {nr + 1}: Die Textebene des Scans sieht fehlerhaft aus "
                                f"(z.B. Umlaute falsch erkannt) und ließ sich nicht besser neu "
                                f"erkennen. Namen können dort verstümmelt stehen und werden "
                                f"dann nicht ersetzt.")
                self.seiten.append(_zeilen_aus(struktur))
            if self.neu_erkannt:
                self.hinweise.append(
                    f"Seite(n) {', '.join(map(str, self.neu_erkannt))}: Die Textebene des Scanners "
                    f"sah fehlerhaft aus (z.B. Umlaute falsch erkannt) und wurde neu erkannt.")
            if self.ocr_seiten:
                self.hinweise.append(
                    f"{self.ocr_seiten} eingescannte Seite(n) wurden per Texterkennung gelesen. "
                    f"Dabei k\u00f6nnen Buchstaben falsch erkannt werden \u2013 ein falsch gelesener "
                    f"Name wird dann nicht ersetzt. Bitte die anonymisierte Datei durchsehen, "
                    f"besonders Unterschriftenseite, Anlagen, Tabellen und Kopf-/Fu\u00dfzeilen.")
        finally:
            dok.close()
        # Anhaenge (Absichtserklaerungen, Partnerbriefe): ganze Seiten, die
        # herausgenommen werden koennen
        self.anhaenge = erkenne_anhaenge([_seiten_text(z) for z in self.seiten], self.scan_seiten)

    def _oeffne(self):
        try:
            dok = pymupdf.open(stream=self._daten, filetype="pdf")
        except Exception as e:
            raise ValueError(f"Die PDF-Datei l\u00e4sst sich nicht \u00f6ffnen ({e}).")
        if dok.needs_pass:
            dok.close()
            raise ValueError("Die PDF-Datei ist mit einem Passwort gesch\u00fctzt. Bitte zuerst "
                             "ohne Passwort speichern.")
        # Kommentare und ausgefuellte Formularfelder fest in die Seite
        # uebernehmen -- sonst wuerde ihr Inhalt beim Auslesen fehlen und
        # stillschweigend im Dokument bleiben.
        try:
            dok.bake()
        except Exception:
            pass
        for seite in dok:
            # Gedrehte Seiten (quer eingescannt) auf "nicht gedreht" bringen,
            # ohne das Aussehen zu aendern -- vereinfacht alle Koordinaten.
            if seite.rotation:
                try:
                    seite.remove_rotation()
                except Exception:
                    pass
        return dok

    def _lies_mit_ocr(self, seite, tessdata):
        if not tessdata:
            return None
        sprachen = _ocr_sprachen(tessdata)
        if not sprachen:
            return None
        try:
            tp = seite.get_textpage_ocr(flags=LESE_FLAGS, language=sprachen, dpi=300,
                                        full=True, tessdata=tessdata)
            return seite.get_text("dict", flags=LESE_FLAGS, textpage=tp)
        except Exception:
            return None

    @property
    def text(self):
        return "\n\n".join(_seiten_text(zeilen) for zeilen in self.seiten)

    def schreibe(self, pfad_aus, ersetzer, bereinigen=True, bilder_entfernen=True, seiten_entfernen=None):
        """Schreibt das PDF mit ersetztem Text. bereinigen=False beim
        Zurueckuebersetzen: dann werden keine Bilder/Eigenschaften angefasst.
        seiten_entfernen: {Seitennummer ab 0: Art}, z.B. {6: "Absichtserklärung"}.
        Diese Seiten werden ganz geleert (Text, Bilder, Zeichnungen); nur ein
        Vermerk "[Anlage entfernt: ...]" bleibt stehen."""
        statistik = {"bilder_entfernt": 0, "zeichen_nicht_darstellbar": 0,
                     "seiten_entfernt": 0, "zeichnungen_entfernt": 0}
        seiten_entfernen = seiten_entfernen or {}
        dok = self._oeffne()
        try:
            schriften = _Schriften()
            for nr, seite in enumerate(dok):
                if bereinigen and nr in seiten_entfernen:
                    _leere_seite(seite, anhang_vermerk(seiten_entfernen[nr]))
                    statistik["seiten_entfernt"] += 1
                    continue
                zeilen = self.seiten[nr]
                spans = [s for z in zeilen for s in z["spans"]]
                segmente = [s["text"] for s in spans]
                trenner, weich = _trenner(zeilen)
                neue, _ = ersetze_in_segmenten(segmente, trenner, ersetzer, weich, ersatz_ans_ende=True)

                bilder = seite.get_image_info()
                ist_scan = _hat_grosses_bild(seite, bilder)
                bilder_weg = bereinigen and (bilder_entfernen or ist_scan)
                # Ganze Seite "schwaerzen", aber ohne Fuellfarbe: entfernt den
                # Text wirklich aus der Datei, Linien bleiben stehen.
                seite.add_redact_annot(seite.rect + (-2, -2, 2, 2), fill=False)
                seite.apply_redactions(
                    images=pymupdf.PDF_REDACT_IMAGE_REMOVE if bilder_weg else pymupdf.PDF_REDACT_IMAGE_NONE,
                    graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                    text=pymupdf.PDF_REDACT_TEXT_REMOVE)
                if bilder_weg:
                    statistik["bilder_entfernt"] += len(bilder)
                if bereinigen and bilder_entfernen:
                    statistik["zeichnungen_entfernt"] += _entferne_freihand(seite)
                if seite.get_text("text", flags=LESE_FLAGS).strip():
                    # Darf nicht passieren. Lieber abbrechen als eine Datei
                    # abliefern, in der Originaltext unter dem neuen liegt.
                    raise RuntimeError(f"Der Text auf Seite {nr + 1} lie\u00df sich nicht "
                                       f"vollst\u00e4ndig entfernen.")

                statistik["zeichen_nicht_darstellbar"] += _schreibe_seite(seite, zeilen, spans, neue, schriften)
                if bereinigen:
                    for link in seite.get_links():
                        seite.delete_link(link)

            if bereinigen:
                try:
                    dok.set_toc([])
                except Exception:
                    pass
                try:
                    # Metadaten, Anhaenge, Skripte, Vorschaubilder, versteckter Text
                    dok.scrub()
                except Exception:
                    pass
                dok.set_metadata({})
                try:
                    dok.del_xml_metadata()
                except Exception:
                    pass
            try:
                dok.subset_fonts()    # nur benutzte Zeichen einbetten -> kleine Datei
            except Exception:
                pass
            # garbage=4: nicht mehr benutzte Objekte (entfernte Bilder, alter
            # Text) werden wirklich aus der Datei geloescht.
            dok.save(pfad_aus, garbage=4, deflate=True)
        finally:
            dok.close()
        return statistik


# Gezeichnete Formen mit Kurven bis zu diesem Anteil der Seitenflaeche gelten
# als Unterschrift, Paraphe, Stempel oder Logo (Vektorgrafik statt Bild).
FREIHAND_MAX_ANTEIL = 0.25


def _ist_freihand(zeichnung):
    """Kurven, oder mehrere schraege Striche (Unterschrift als Linienzug).
    Tabellen und Rahmen bestehen aus waagerechten/senkrechten Linien."""
    schraeg = 0
    for teil in zeichnung.get("items", []):
        if teil[0] == "c":
            return True
        if teil[0] == "l":
            p, q = teil[1], teil[2]
            if abs(p.x - q.x) > 0.5 and abs(p.y - q.y) > 0.5:
                schraeg += 1
    return schraeg >= 2


def _freihand_flaechen(seite):
    flaeche = abs(seite.rect.width * seite.rect.height) or 1
    return [z["rect"] for z in seite.get_drawings()
            if z.get("rect") is not None and _ist_freihand(z)
            and abs(z["rect"].width * z["rect"].height) <= FREIHAND_MAX_ANTEIL * flaeche]


def _entferne_freihand(seite):
    """Entfernt gezeichnete Formen mit Kurven oder schraegen Strichen
    (Unterschrift mit dem Stift am Tablet, Logo oder Stempel als
    Vektorgrafik). Gerade Linien und Rechtecke -- Tabellen, Rahmen,
    Balkendiagramme -- bleiben. Wird vor dem Neuschreiben des Textes
    aufgerufen; der Text ist da schon entfernt.

    Geloescht wird, was die INNERE Flaeche der Form beruehrt: der Strich
    selbst geht da durch, eine Tabellenlinie am Rand bleibt meist stehen."""
    vorher = _freihand_flaechen(seite)
    if not vorher:
        return 0
    for r in vorher:
        innen = pymupdf.Rect(r.x0 + r.width / 4, r.y0 + r.height / 4,
                             r.x1 - r.width / 4, r.y1 - r.height / 4)
        if innen.width < 1 or innen.height < 1:
            innen = r + (-1, -1, 1, 1)
        seite.add_redact_annot(innen, fill=False)
    seite.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                           graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
                           text=pymupdf.PDF_REDACT_TEXT_NONE)
    return max(0, len(vorher) - len(_freihand_flaechen(seite)))


def _leere_seite(seite, vermerk):
    """Ganze Seite leeren (Text, Bilder, Zeichnungen) und nur den Vermerk
    oben hinschreiben. Die Seite bleibt, damit Seitenzahlen stimmen."""
    seite.add_redact_annot(seite.rect + (-2, -2, 2, 2), fill=False)
    seite.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE,
                           graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
                           text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    for link in seite.get_links():
        seite.delete_link(link)
    seite.insert_text((56, 72), vermerk, fontname="helv", fontsize=12)


def lies_pdf_text(pfad):
    """Text eines fertigen PDFs fuer die Kontrollpruefung (ohne Texterkennung)."""
    dok = pymupdf.open(pfad)
    try:
        return "\n\n".join(_seiten_text(_zeilen_aus(s.get_text("dict", flags=LESE_FLAGS))) for s in dok)
    finally:
        dok.close()


def zaehle_pdf_bilder(pfad):
    dok = pymupdf.open(pfad)
    try:
        return sum(len(s.get_image_info()) for s in dok)
    finally:
        dok.close()


# ---------- Auslesen ----------

def _hat_grosses_bild(seite, bilder):
    flaeche = abs(seite.rect.width * seite.rect.height) or 1
    for b in bilder:
        x0, y0, x1, y1 = b["bbox"]
        if abs((x1 - x0) * (y1 - y0)) > 0.5 * flaeche:
            return True
    return False


def _zeilen_aus(struktur):
    zeilen = []
    for block_nr, block in enumerate(struktur["blocks"]):
        for zeile in block.get("lines", []):
            spans = [{"text": s["text"], "origin": tuple(s["origin"]), "bbox": tuple(s["bbox"]),
                      "size": s["size"], "flags": s["flags"], "color": s.get("color", 0),
                      "font": s.get("font", "")}
                     for s in zeile["spans"] if s["text"]]
            if spans:
                zeilen.append({"spans": spans, "block": block_nr, "dir": tuple(zeile.get("dir", (1, 0)))})
    return zeilen


def _trenner(zeilen):
    """Gedachter Text zwischen aufeinanderfolgenden Textstuecken (nur fuer die
    Suche): Leerzeichen am Zeilenende, Absatz zwischen Bloecken. Endet eine
    Zeile mit Trennstrich (jede Art, siehe kern.TRENNSTRICHE), wird direkt
    angeschlossen; folgt ein Kleinbuchstabe, gilt der Strich als
    Silbentrennung ("Muster-" + "mann")."""
    flach = [(z, s) for z in zeilen for s in z["spans"]]
    trenner, weich = [], []
    for i, (zeile, span) in enumerate(flach):
        ist_weich = False
        if i < len(flach) - 1:
            n_zeile, n_span = flach[i + 1]
            text, n_text = span["text"], n_span["text"]
            if n_zeile is zeile:
                luecke = n_span["bbox"][0] - span["bbox"][2]
                eng = text.endswith(" ") or n_text.startswith(" ") or luecke < 0.2 * span["size"]
                trenner.append("" if eng else " ")
            elif n_zeile["block"] != zeile["block"]:
                trenner.append("\n")
            else:
                gestrippt = text.rstrip()
                if len(gestrippt) > 1 and gestrippt == text and text[-1] in TRENNSTRICHE and text[-2].isalnum():
                    trenner.append("")          # "Max-" + "Planck", "880-" + "5555": direkt anschliessen
                    ist_weich = text[-2].isalpha() and n_text[:1].islower()
                else:
                    trenner.append("" if text.endswith(" ") else " ")
        weich.append(ist_weich)
    return trenner, weich


def _seiten_text(zeilen):
    segmente = [s["text"] for z in zeilen for s in z["spans"]]
    trenner, weich = _trenner(zeilen)
    teile = []
    for i, seg in enumerate(segmente):
        teile.append(seg[:-1] if weich[i] else seg)
        if i < len(trenner):
            teile.append(trenner[i])
    return "".join(teile)


# ---------- Schreiben ----------

class _Schriften:
    """Standardschriften, passend zu fett/kursiv/Serifen der Vorlage. Fuer
    Zeichen, die es darin nicht gibt (z.B. chinesische Namen), eine
    Ausweichschrift."""

    def __init__(self):
        self._cache = {}

    def _hole(self, kuerzel):
        if kuerzel not in self._cache:
            self._cache[kuerzel] = pymupdf.Font(kuerzel)
        return self._cache[kuerzel]

    def fuer(self, span):
        flags = span["flags"]
        name = span["font"].lower()
        fett = bool(flags & 16) or "bold" in name or "black" in name
        kursiv = bool(flags & 2) or "italic" in name or "oblique" in name
        if flags & 8:
            familie = ("cour", "cobo", "coit", "cobi")
        elif flags & 4:
            familie = ("tiro", "tibo", "tiit", "tibi")
        else:
            familie = ("helv", "hebo", "heit", "hebi")
        return self._hole(familie[(1 if fett else 0) + (2 if kursiv else 0)])

    def ausweich(self):
        return self._hole("cjk")


# Zeichen, die die Standardschriften oft nicht kennen, und ihr gewoehnliches
# Gegenstueck
_ERSATZZEICHEN = {"\u202f": " ", "\u2009": " ", "\u2007": " ", "\u2008": " ", "\u200a": " ",
                  "\u2002": " ", "\u2003": " ", "\u2004": " ", "\u2005": " ", "\u2006": " ",
                  "\u205f": " ", "\u3000": " ", "\u00a0": " ", "\u2010": "-", "\u2011": "-",
                  "\u2012": "-", "\u00ad": "-", "\u2212": "-", "\u2060": "", "\u200b": "",
                  "\ufeff": ""}


def _laeufe(text, schrift, schriften):
    """Teilt Text in Stuecke je Schrift: Hauptschrift, wo sie das Zeichen
    kennt, sonst Ausweichschrift. Gibt ([(schrift, text)], nicht_darstellbar)."""
    laeufe, fehlend = [], 0
    for zeichen in text:
        if zeichen in "\r\n\t":
            zeichen = " "
        if not schrift.has_glyph(ord(zeichen)) and zeichen in _ERSATZZEICHEN:
            # Schmales Leerzeichen ("0,30 €"), Sonder-Bindestrich: lieber das
            # gewoehnliche Zeichen als ein "?" (Version 1.5)
            zeichen = _ERSATZZEICHEN[zeichen]
            if not zeichen:
                continue
        if schrift.has_glyph(ord(zeichen)):
            wahl = schrift
        elif schriften.ausweich().has_glyph(ord(zeichen)):
            wahl = schriften.ausweich()
        else:
            wahl, zeichen, fehlend = schrift, "?", fehlend + 1
        if laeufe and laeufe[-1][0] is wahl:
            laeufe[-1][1] += zeichen
        else:
            laeufe.append([wahl, zeichen])
    return laeufe, fehlend


def _farbe(wert):
    return ((wert >> 16) & 255) / 255.0, ((wert >> 8) & 255) / 255.0, (wert & 255) / 255.0


def _schreibe_seite(seite, zeilen, spans, neue_texte, schriften):
    """Schreibt alle Zeilen der Seite neu. Gibt die Zahl der nicht
    darstellbaren Zeichen zurueck."""
    nicht_darstellbar = 0
    seitenrand = seite.rect.x1 - 4
    # Wie weit darf eine durch Platzhalter laenger gewordene Zeile reichen?
    # Bis zum naechsten Text rechts daneben auf gleicher Hoehe (Nachbarspalte,
    # naechste Tabellenzelle) -- gibt es keinen, bis zum rechten Textrand der
    # Seite.
    kaesten = []
    for zeile in zeilen:
        boxen = [s["bbox"] for s in zeile["spans"]]
        kaesten.append((min(b[0] for b in boxen), min(b[1] for b in boxen),
                        max(b[2] for b in boxen), max(b[3] for b in boxen)))
    textrand = min(seitenrand, max((k[2] for k in kaesten), default=seitenrand))

    def grenze_fuer(nr):
        x0, y0, x1, y1 = kaesten[nr]
        grenze = textrand
        for i, (a0, b0, a1, b1) in enumerate(kaesten):
            if i == nr or a0 <= x0 + 1:
                continue
            ueberlappung = min(y1, b1) - max(y0, b0)
            if ueberlappung > 0.5 * min(y1 - y0, b1 - b0) and a0 >= x1 - 1:
                grenze = min(grenze, a0 - 3)
        return max(grenze, x1) + 1

    index = 0
    for zeilen_nr, zeile in enumerate(zeilen):
        dx, dy = zeile["dir"]
        gedreht = abs(dy) > 0.01 or dx < 0
        teile = []      # je Textstueck: Vorlage, Laeufe, unveraendert?
        for span in zeile["spans"]:
            text = neue_texte[index]
            unveraendert = text == spans[index]["text"]
            index += 1
            laeufe, fehlend = _laeufe(text, schriften.fuer(span), schriften) if text else ([], 0)
            nicht_darstellbar += fehlend
            teile.append((span, laeufe, unveraendert))
        if not any(l for _, l, _ in teile):
            continue

        def setze(faktor):
            """Berechnet die Positionen aller Stuecke der Zeile bei gegebener
            Verkleinerung. Gibt (platzierungen, rechtes_ende) zurueck."""
            platzierungen = []
            cursor = None           # wo das vorige Stueck tatsaechlich endet
            vorlage_ende = None     # wo es in der Vorlage endete
            for span, laeufe, unveraendert in teile:
                groesse = span["size"] * faktor
                x, y = span["origin"]
                if cursor is not None:
                    luecke = x - vorlage_ende
                    if gedreht or luecke < 0.5 * span["size"]:
                        x = cursor + max(0.0, luecke)   # schloss direkt an -> wieder direkt anschliessen
                    else:
                        x = max(x, cursor)              # eigene Spalte/Tabulator -> Position halten
                breite = sum(f.text_length(t, fontsize=groesse) for f, t in laeufe)
                platz = span["bbox"][2] - span["bbox"][0]
                if unveraendert and not gedreht and breite > platz * 1.01 > 0:
                    # Standardschrift laeuft breiter als die Originalschrift:
                    # verkleinern, damit nichts in den Nachbartext ragt.
                    groesse *= platz / breite
                    breite = platz
                if laeufe:
                    platzierungen.append((x, y, groesse, laeufe, span["color"]))
                cursor = x + breite
                vorlage_ende = span["bbox"][2] if not gedreht else x + platz
            return platzierungen, cursor

        platzierungen, ende = setze(1.0)
        if not gedreht:
            anfang = teile[0][0]["origin"][0]
            grenze = grenze_fuer(zeilen_nr)
            if ende > grenze and ende > anfang:
                # Zeile ist durch Platzhalter laenger geworden: leicht
                # verkleinern statt in den Rand/Nachbarn zu schreiben.
                # Nicht unter 70 % -- lieber etwas Ueberstand als unlesbar klein.
                platzierungen, ende = setze(max(0.7, (grenze - anfang) / (ende - anfang)))

        schreiber, schreiber_farbe = None, None
        drehpunkt = pymupdf.Point(*teile[0][0]["origin"])

        def abschliessen(schreiber):
            if schreiber is None:
                return
            if gedreht:
                # Gedrehte Zeilen (z.B. Wasserzeichen): waagerecht gesetzt,
                # als Ganzes um den Zeilenanfang gedreht.
                winkel = math.degrees(math.atan2(-dy, dx))
                schreiber.write_text(seite, morph=(drehpunkt, pymupdf.Matrix(winkel)))
            else:
                schreiber.write_text(seite)

        for x, y, groesse, laeufe, farbwert in platzierungen:
            if gedreht:
                y = drehpunkt.y
            farbe = _farbe(farbwert)
            if schreiber is None or farbe != schreiber_farbe:
                abschliessen(schreiber)
                schreiber, schreiber_farbe = pymupdf.TextWriter(seite.rect, color=farbe), farbe
            for f, t in laeufe:
                _, punkt = schreiber.append(pymupdf.Point(x, y), t, font=f, fontsize=groesse)
                x = punkt.x
        abschliessen(schreiber)
    return nicht_darstellbar
