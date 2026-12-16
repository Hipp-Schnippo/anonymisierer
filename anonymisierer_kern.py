# -*- coding: utf-8 -*-
"""
anonymisierer_kern.py

Kernlogik des Dokument-Anonymisierers -- ohne Oberflaeche, ohne Dateiformate,
ohne Netzwerk. Alles hier ist reine Textverarbeitung und damit einzeln testbar.

Grundidee:
  - ERKENNEN, was schuetzenswert ist: feste Regeln (dieses Modul) plus das
    lokale Sprachmodell (anonymisierer_llm.py). Ein Mensch prueft die Liste.
  - ERSETZEN und ZURUECKUEBERSETZEN macht ausschliesslich deterministischer
    Code. Das Sprachmodell schreibt nie selbst am Dokument -- es koennte sonst
    Text veraendern, auslassen oder erfinden, und die Rueckuebersetzung waere
    nicht mehr verlaesslich.

Jede unterschiedliche Schreibweise bekommt einen EIGENEN Platzhalter
("Dr. Max Mustermann" -> [PERSON_1], "Mustermann" -> [PERSON_1B]). Dadurch
ist die Rueckuebersetzung immer eindeutig. Die gleiche Nummer zeigt der
externen KI trotzdem, dass dieselbe Person/Firma gemeint ist.

Streng genommen ist das Pseudonymisierung, nicht Anonymisierung: mit der
Schluesseldatei laesst sich alles wiederherstellen. Die Schluesseldatei ist
deshalb genauso vertraulich wie das Originaldokument und bleibt lokal.
"""

import datetime
import json
import os
import re

# ============================================================
# Typen und Kategorien
# ============================================================

# Kuerzel im Platzhalter -> Anzeigename in der Oberflaeche.
TYPEN = {
    "PERSON": "Person",
    "FIRMA": "Firma / Einrichtung",
    "ORT": "Ort",
    "ADRESSE": "Adresse",
    "EMAIL": "E-Mail",
    "TELEFON": "Telefon",
    "WEB": "Internetadresse",
    "BANK": "Bankdaten",
    "REGISTER": "Register- / Steuernummer",
    "AKTENZEICHEN": "Aktenzeichen / Schutzrecht",
    "BEGRIFF": "Projekt- / Produktname",
    "IDEE": "Gesch\u00e4ftsidee (Kern)",
    "BETRAG": "Geldbetrag",
    "DATUM": "Datum",
}

# Kategorien = die Ankreuzfelder in der Oberflaeche. (Name, Typen, Standard an?)
# Betraege und Daten sind bewusst standardmaessig AUS: fuer eine inhaltliche
# Pruefung durch die externe KI (Fristen, Verguetung) werden sie meist
# gebraucht und sie identifizieren fuer sich genommen niemanden.
KATEGORIEN = [
    ("Personen", ("PERSON",), True),
    ("Firmen und Einrichtungen", ("FIRMA",), True),
    ("Adressen und Orte", ("ADRESSE", "ORT"), True),
    ("Kontaktdaten (E-Mail, Telefon, Internet)", ("EMAIL", "TELEFON", "WEB"), True),
    ("Bank- und Registerdaten", ("BANK", "REGISTER"), True),
    ("Aktenzeichen und Schutzrechtsnummern", ("AKTENZEICHEN",), True),
    ("Projekt- und Produktnamen", ("BEGRIFF",), True),
    # Fuer Antraege (EXIST, Gruendungsstipendium): der Kern der Idee wird
    # durch eine allgemeine Umschreibung ersetzt, Markt und Geschaeftsmodell
    # bleiben lesbar. Siehe docs/technik.md, "Geschaeftsidee".
    ("Gesch\u00e4ftsidee (Kern sch\u00fctzen, Kontext behalten)", ("IDEE",), True),
    ("Geldbetr\u00e4ge", ("BETRAG",), False),
    ("Datumsangaben", ("DATUM",), False),
]

# Diese Typen findet nur das Sprachmodell (bzw. die Nutzerin von Hand) --
# fuer Namen gibt es keine verlaessliche Regel.
LLM_TYPEN = ("PERSON", "FIRMA", "ORT", "ADRESSE", "BEGRIFF", "IDEE")
# Davon sucht die Namenssuche diese; IDEE hat einen eigenen Durchgang.
NAMEN_TYPEN = ("PERSON", "FIRMA", "ORT", "ADRESSE", "BEGRIFF")

QUELLE_ANZEIGE = {"regel": "Regel", "ki": "KI", "abgeleitet": "abgeleitet", "manuell": "eigene",
                  "wettbewerber": "Wettbewerber, bleibt",
                  # Geschaeftsidee in Team/Finanzen/Markteintritt: nur Vorschlag
                  "ki_vorschlag": "KI, nur Vorschlag (Team/Finanzen)",
                  # mal als Wettbewerber, mal als Firma gemeldet, selten genannt
                  "wettbewerber_pruefen": "Wettbewerber? bitte prüfen",
                  "liste": "Liste „Immer ersetzen“"}
WETTBEWERBER_QUELLEN = ("wettbewerber", "wettbewerber_pruefen")
# Ein Wettbewerber wird nur ein paarmal genannt, das eigene Vorhaben oefter.
WETTBEWERBER_HOECHSTENS = 3

# Laengste erlaubte Umschreibung einer Geschaeftsidee (Zeichen).
UMSCHREIBUNG_MAX = 160


class Eintrag:
    """Ein zu ersetzender Begriff. Bewusst eine schlichte Klasse (kein
    dataclass-Zauber), damit sie in jeder Python-3-Version gleich funktioniert."""

    def __init__(self, text, typ, quelle="manuell", aktiv=True, platzhalter="", anzahl=0,
                 umschreibung=""):
        self.text = normalisiere_leerraum(text)
        self.typ = typ if typ in TYPEN else "BEGRIFF"
        self.quelle = quelle
        self.aktiv = aktiv
        self.platzhalter = platzhalter
        self.anzahl = anzahl
        # Nur Typ IDEE: allgemeine Beschreibung, die im Platzhalter mitlaeuft
        # ("[IDEE_1: tragbares Messgeraet fuer Sportler]"), damit die externe
        # KI weiss, worum es ungefaehr geht.
        self.umschreibung = bereinige_umschreibung(umschreibung)

    def als_dict(self):
        d = {"platzhalter": self.platzhalter, "original": self.text, "typ": self.typ}
        if self.umschreibung:
            d["umschreibung"] = self.umschreibung
        return d

    def __repr__(self):
        return f"Eintrag({self.text!r}, {self.typ}, {self.platzhalter or '-'})"


def normalisiere_leerraum(text):
    return re.sub(r"\s+", " ", text or "").strip()


def bereinige_umschreibung(text):
    """Eckige Klammern und Doppelpunkte wuerden den Platzhalter fuer den
    Rueckweg unkenntlich machen; Zeilenumbrueche ebenso."""
    text = normalisiere_leerraum(re.sub(r"[\[\]{}]", " ", str(text or "")))
    text = text.strip(" .,;:\"'\u201e\u201c")
    if len(text) > UMSCHREIBUNG_MAX:
        text = text[:UMSCHREIBUNG_MAX].rsplit(" ", 1)[0] + " \u2026"
    return text


# Bindestriche, die in Dokumenten fuer denselben Strich stehen: normaler
# Bindestrich, typografischer (U+2010, oft aus kopiertem KI-Text), geschuetzter
# (U+2011, Word: Strg+Umschalt+-) und Ziffernstrich (U+2012). Dazu der weiche
# Trennstrich (U+00AD) der Silbentrennung. "Muster-App" und dasselbe mit U+2010
# sind fuer das Ersetzen derselbe Name (Version 1.5: ein Projektname blieb so
# im Antrag stehen).
BINDESTRICHE = "-\u2010\u2011\u2012"
# Am Zeilenende zaehlt auch der sichtbar gewordene weiche Trennstrich.
TRENNSTRICHE = BINDESTRICHE + "\u00ad"
# fuer Zeichenklassen in Suchmustern (Bindestrich maskiert, sonst liest re einen Bereich)
_STRICHE_KLASSE = "\\-" + BINDESTRICHE[1:]
_BINDESTRICH_EINHEIT = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u00ad": None})


def schluessel_fuer(text):
    """Vergleichsschluessel: Leerraum vereinheitlicht, Gross-/Kleinschreibung
    egal, alle Bindestriche gleich und ohne Leerraum dahinter ("Muster-\\nApp"
    am Zeilenende = "Muster-App")."""
    text = normalisiere_leerraum(str(text or "").translate(_BINDESTRICH_EINHEIT))
    return re.sub(r"-\s+", "-", text).casefold()


def kompaktform(text):
    """Name ohne Leerzeichen, Bindestriche und Punkte: "Muster-App" ->
    "musterapp". So steht ein Name in Social-Media-Namen, Hashtags und
    Internetadressen (@musterapp, #MusterApp)."""
    return re.sub("[" + _STRICHE_KLASSE + "\u00ad" + r"\s.]", "", str(text or "")).casefold()


# ============================================================
# Qualitaet einer vorhandenen Textebene (Scans)
# ============================================================

# Viele Scanner legen selbst eine Textebene an, oft nur auf Englisch
# erkannt. Dann stehen Namen nur verstuemmelt im Text ("Munchen",
# "Musterstrage") und weder Regeln noch Modell finden sie (Maggy-Issue #130).
# Typische Spuren deutscher Woerter, die ohne deutsches Sprachpaket gelesen
# wurden:
_OCR_SPUREN = re.compile(
    r"\b(?:fur|fiir|uber|tiber|zuriick|naturlich|moglich|Anderung)\b|\b[Gg]ber\w*"  # Umlaut verloren
    r"|\b\w*[a-z\u00e4\u00f6\u00fc]B(?:[a-z\u00e4\u00f6\u00fc]\w*\b|\b)"            # "regelmaBig", "gemaB"
    r"|\b\w*[a-z]ii[a-z]\w*\b"                                               # "beziiglich", "Priifung"
    r"|\b\w*[A-Za-z][\u00e9\u00e8\u00ea\u00ed\u00f3\u00fa][a-z]\w*\b"                       # "F\u00e9rderung", "Erl\u00e9sen"
    r"|[\u00a2\u2122\u00a9\u00ae]|~~")
_UMLAUTE = re.compile(r"[\u00e4\u00f6\u00fc\u00c4\u00d6\u00dc\u00df]")
_DEUTSCHE_FUELLWOERTER = re.compile(r"\b(?:und|der|die|das|des|den|mit|von|zu|ist|wird|nicht)\b", re.I)
_WORT = re.compile(r"[^\W\d_]{2,}")


def textebene_spuren(text):
    """Zahl der Stellen, die nach einer Texterkennung ohne Deutsch aussehen."""
    return len(_OCR_SPUREN.findall(text or ""))


def textebene_fragwuerdig(text):
    """True, wenn eine vorhandene Textebene wahrscheinlich ohne deutsches
    Sprachpaket erkannt wurde (dann besser selbst neu erkennen).

    Zwei Anzeichen, jedes fuer sich reicht:
    - mehrere typische Fehler (mind. 3 und mind. 1 % der Woerter), oder
    - ein laengerer deutscher Text ganz ohne Umlaute und \u00df: in 150
      Woertern deutschen Vertragstexts kommt praktisch immer eins vor.
    Bewusst grob: ein Fehlalarm kostet nur eine zusaetzliche
    Texterkennung, ein verpasster Fall einen nicht ersetzten Namen."""
    text = text or ""
    woerter = len(_WORT.findall(text))
    if not woerter:
        return False
    spuren = textebene_spuren(text)
    if spuren >= 3 and spuren >= 0.01 * woerter:
        return True
    deutsch = len(_DEUTSCHE_FUELLWOERTER.findall(text)) >= 0.05 * woerter
    return woerter >= 150 and deutsch and not _UMLAUTE.search(text)


# ============================================================
# Regel-Erkennung (ohne Sprachmodell)
# ============================================================

# Abgekuerzte Monate ("Sept. 17, 2015", "3. Okt. 2019") rutschten frueher
# durch (Maggy-Issue #130). Die ausgeschriebenen Namen stehen vorn, damit "Januar"
# nicht als "Jan" + Rest gelesen wird; "Sept" vor "Sep" aus demselben Grund.
_MONATE = (r"(?:(?:Januar|Februar|M\u00e4rz|Maerz|April|Mai|Juni|Juli|August|September|Oktober|"
           r"November|Dezember|January|February|March|May|June|July|October|December)"
           r"|(?:Jan|Feb|M\u00e4r|Mrz|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Okt|Oct|Nov|Dez|Dec)\b\.?)")
_WAEHRUNG = r"(?:\u20ac|EUR|Euro|USD|US\$|\$|CHF|GBP|\u00a3)"
_STRASSE = (r"(?:stra\u00dfe|strasse|str\.|weg|allee|platz|ring|damm|ufer|gasse|chaussee|kai|"
            r"markt|steig|stieg|twiete|redder|kamp|berg|wall)")

# Fuenfstellige Zahl + Wort ist nicht immer Postleitzahl + Ort: "12500 Nutzer",
# "0,85543 Euro". Diese Woerter sind nie ein Ort (Version 1.5).
_KEIN_ORT = (r"(?:Euro|EUR|USD|CHF|GBP|Mio|Mrd|Tsd|Prozent|St\u00fcck|Stk|Nutzer|User|Kund|Mitglied|"
             r"Einwohner|Mitarbeit|Besch\u00e4ftigt|Teilnehm|Download|Follower|Abonnent|Besucher|"
             r"Patient|F\u00e4lle|Stunden|Tage|Monate|Jahre|Exemplare|Einheiten|Haushalt|Betriebe|"
             r"Unternehmen|Praxen|Tiere|Personen|Menschen|Studierende|Sch\u00fcler)")

# (Typ, Muster, Nummer der Gruppe mit dem eigentlichen Treffer)
REGELN = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), 0),
    ("WEB", re.compile(r"(?:https?://|www\.)[^\s<>\"'()\[\]{}]+", re.I), 0),
    # Internetadresse ohne "www." (in Antraegen ueblich: "Website: pulsewear.de",
    # "linkedin.com/in/...") -- nur mit gaengiger Endung, damit "z.B." u.ae.
    # nicht getroffen werden.
    ("WEB", re.compile(
        r"(?<![\w@.-])(?:(?=[a-z0-9-]*[a-z])[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+"
        r"(?:de|com|io|eu|org|net|ai|app|tech|info|biz|co|at|ch|dev|health|bio)"
        r"(?:/[^\s<>\"'()\[\]{}]*)?(?![\w-])", re.I), 0),
    # Social-Media-Name ("@musterapp", "@muster.app"): fuehrt so direkt zum
    # Team wie eine Internetadresse (Version 1.5). Nicht Teil einer E-Mail.
    ("WEB", re.compile(r"(?<![\w.@+-])@(?=[\w.]*[^\W\d_])\w[\w.]{1,28}\w"), 0),
    # DOI einer eigenen Veroeffentlichung fuehrt direkt zu den Autorinnen
    ("WEB", re.compile(r"\b(?:doi:\s?)?10\.\d{4,9}/[-._;()/:A-Za-z0-9]+", re.I), 0),
    # Telefon nur mit eindeutigem Anzeichen (Vorsatz "Tel." o.ae. oder
    # internationale Vorwahl) -- sonst wuerden Betraege, Daten und
    # Paragraphennummern faelschlich als Telefonnummer erkannt.
    ("TELEFON", re.compile(
        r"(?:Tel(?:efon)?|Fax|Telefax|Mobil|Handy|Phone|Fon)\.?\s*:?\s*"
        r"((?:\+|00)?[\d(][\d\s()/.\u2013-]{5,}\d)", re.I), 1),
    ("TELEFON", re.compile(r"(?<![\w+])((?:\+|00)[1-9]\d{0,2}[\s(/-]{0,2}\d[\d\s()/.-]{5,}\d)"), 1),
    ("BANK", re.compile(r"\b[A-Z]{2}\d{2}(?:[ \u00a0]?[A-Z0-9]{4}){2,7}(?:[ \u00a0]?[A-Z0-9]{1,4})?\b"), 0),
    ("BANK", re.compile(r"\b(?:BIC|SWIFT)(?:-Code)?\s*:?\s*([A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b"), 1),
    ("REGISTER", re.compile(r"\bHR\s?[AB]\s?\d{2,7}(?:\s?[A-Z]{1,2}\b)?"), 0),
    ("REGISTER", re.compile(r"\bDE\s?\d{9}\b"), 0),
    ("REGISTER", re.compile(r"\b\d{2,3}\s?/\s?\d{3,4}\s?/\s?\d{4,5}\b"), 0),
    # ORCID (Forscherkennung, haeufig in Lebenslaeufen von EXIST-Teams)
    ("REGISTER", re.compile(r"\b\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b"), 0),
    ("AKTENZEICHEN", re.compile(r"\bIPR[_\s-]?\d{4}[_\s-]?(?:\d{3,5}|XX)\b", re.I), 0),
    # Foerderkennzeichen (frueherer Antrag, Vorprojekt): mit Vorsatz jedes
    # Format, ohne Vorsatz nur das der Bundesfoerderung (03E..., 03...).
    ("AKTENZEICHEN", re.compile(
        r"(?:F\u00f6rderkennzeichen|Foerderkennzeichen|F\u00f6rder-Kennzeichen|FKZ|Grant No\.?|Grant number)"
        r"\s*:?\s*([A-Z0-9][A-Z0-9/.-]{4,18}[A-Z0-9])", re.I), 1),
    ("AKTENZEICHEN", re.compile(r"\b0[1-3][A-Z]{2,6}\d{1,5}[A-Z]?\b"), 0),
    ("AKTENZEICHEN", re.compile(r"\bPCT/[A-Z]{2}\s?\d{2,4}/\d{5,6}\b"), 0),
    ("AKTENZEICHEN", re.compile(r"\bWO\s?\d{2,4}\s?/\s?\d{5,6}(?:\s?A\d)?\b"), 0),
    ("AKTENZEICHEN", re.compile(r"\bEP\s?\d{7,8}(?:\.\d)?(?:\s?[AB]\d)?\b"), 0),
    ("AKTENZEICHEN", re.compile(r"\bDE\s?(?:10|11|20|50|60)\s?\d{4}\s?\d{3}\s?\d{3}(?:\.\d)?(?:\s?[ABCTU]\d)?\b"), 0),
    # Deutsches Aktenzeichen ohne "DE" (z.B. in Tabellen, Maggy-Issue #130). Ohne
    # Laenderkuerzel nur im eindeutigen DPMA-Format: Kennziffer, Jahr
    # 19xx/20xx, 3 + 3 Ziffern UND Pruefziffer -- sonst waeren beliebige
    # lange Zahlen betroffen.
    ("AKTENZEICHEN", re.compile(r"(?<![\w.,])(?:10|11|20|50|60)\s?(?:19|20)\d{2}\s?\d{3}\s?\d{3}\.\d(?![\d])"), 0),
    ("AKTENZEICHEN", re.compile(r"\bUS\s?\d{1,2}[,.]?\d{3}[,.]?\d{3}(?:\s?[AB]\d)?\b"), 0),
    ("ADRESSE", re.compile(
        # Hausnummer, aber keine Jahreszahl: "Bienenmarkt 2030", "Arbeitsmarkt 2025"
        r"\b[A-Z\u00c4\u00d6\u00dc][\w\u00e4\u00f6\u00fc\u00df.-]*" + _STRASSE
        + r"\s+(?!(?:19|20)\d\d(?!\d|\s?[a-zA-Z]\b))\d{1,4}(?:\s?[a-zA-Z]\b)?(?:\s?-\s?\d{1,4})?", re.I), 0),
    ("ADRESSE", re.compile(
        r"(?<![\d.,])\b(?:D-\s?)?\d{5}\s+(?!" + _KEIN_ORT + r")"
        r"[A-Z\u00c4\u00d6\u00dc][\w\u00e4\u00f6\u00fc\u00df]+(?:-[A-Z\u00c4\u00d6\u00dc][\w\u00e4\u00f6\u00fc\u00df]+)?"), 0),
    ("BETRAG", re.compile(
        r"(?<![\w.,])\d{1,3}(?:[.\u00a0 ']\d{3})*(?:,\d{1,2}|,-|,\u2013)?\s?" + _WAEHRUNG + r"(?!\w)"
        r"|(?<![\w.,])\d+(?:,\d{1,2})?\s?" + _WAEHRUNG + r"(?!\w)"
        r"|" + _WAEHRUNG + r"\s?\d{1,3}(?:[.,\u00a0 ']\d{3})*(?:[.,]\d{1,2})?(?!\d)"), 0),
    ("DATUM", re.compile(
        r"\b\d{1,2}\.\s?\d{1,2}\.\s?(?:\d{4}|\d{2})\b"
        r"|\b\d{1,2}\.?\s" + _MONATE + r"\s\d{4}\b"
        r"|\b" + _MONATE + r"\s\d{1,2},\s?\d{4}\b"
        r"|\b\d{4}-\d{2}-\d{2}\b"), 0),
]

# Regeln, die an einer anderen Kategorie haengen als ihr Typ: Ein
# Geburtsdatum im Lebenslauf ist ein Datum, macht aber eine Person
# erkennbar -- es wird mit "Personen" ersetzt, auch wenn "Datumsangaben"
# (fuer Fristen und Zeitplan) aus ist. (Typ, Muster, Gruppe, Kategorie-Typ)
_DATUM_EINZELN = (r"\d{1,2}\.\s?\d{1,2}\.\s?\d{4}|\d{1,2}\.?\s" + _MONATE + r"\s\d{4}"
                  r"|" + _MONATE + r"\s\d{1,2},\s?\d{4}|\d{4}-\d{2}-\d{2}")
REGELN_PERSONENBEZUG = [
    ("DATUM", re.compile(r"(?:\bgeb\.|\bgeboren(?:\s+am)?|\bGeburtsdatum|\bdate of birth|\bborn(?:\s+on)?"
                         r"|\bDOB)\s*:?\s*(" + _DATUM_EINZELN + r")", re.I), 1, "PERSON"),
]

# Vorschlaege, die standardmaessig NICHT angekreuzt sind (Maggy-Issue #130):
# Vertragsnummern ("V123456"), interne Kennungen der Partner
# ("ABC1-14F12345") und Dateinamen in Fusszeilen. Sie koennen ueber ein
# Institutskuerzel auf eine Einrichtung schliessen lassen, treffen aber
# auch Harmloses ("COVID-19", "ISO-9001"); deshalb entscheidet die Nutzerin.
REGELN_VORSCHLAG = [
    ("AKTENZEICHEN", re.compile(r"\b[\w-]+\.(?:docx?|pdf|xlsx?|pptx?)\b", re.I), 0),
    ("AKTENZEICHEN", re.compile(
        r"\b(?=[A-Za-z0-9]*[A-Za-z])(?=[A-Za-z0-9_-]*\d{3})[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)+\b"), 0),
    ("AKTENZEICHEN", re.compile(r"\b[A-Z]{1,3}\d{5,}\b"), 0),
]

_PLZ_ORT = re.compile(r"^(?:D-\s?)?\d{5}\s+(.+)$")


def finde_regel_treffer(text, typen):
    """Findet alles, was sich mit festen Mustern sicher erkennen laesst.
    Gibt eine Liste von Eintrag-Objekten zurueck (noch ohne Platzhalter)."""
    def sammle(regeln, mindestlaenge):
        kandidaten = []  # (start, ende, typ, text)
        for regel in regeln:
            typ, muster, gruppe = regel[:3]
            if (regel[3] if len(regel) > 3 else typ) not in typen:
                continue
            for m in muster.finditer(text):
                treffer = m.group(gruppe)
                start = m.start(gruppe)
                # Satzzeichen am Ende gehoeren nicht zum Begriff ("... info@example.org.")
                gekuerzt = treffer.rstrip(".,;:!?)")
                if len(gekuerzt) < mindestlaenge:
                    continue
                kandidaten.append((start, start + len(gekuerzt), typ, gekuerzt))
        return kandidaten

    # Ueberlappungen aufloesen: der laengere Treffer gewinnt (z.B. eine IBAN
    # gegen eine darin zufaellig "passende" Steuernummer). Die
    # Vorschlagsregeln kommen erst danach und nur, wo nichts Sicheres steht:
    # ein Dateiname "IPR_2099_0001-Vertrag.docx" darf die IPR-Nummer darin
    # nicht verdraengen, sonst bliebe sie unangekreuzt stehen.
    belegt = []
    behalten = []
    for kandidaten, aktiv in ((sammle(REGELN + REGELN_PERSONENBEZUG, 3), True),
                              (sammle(REGELN_VORSCHLAG, 6), False)):
        kandidaten.sort(key=lambda k: (-(k[1] - k[0]), k[0]))
        for start, ende, typ, treffer in kandidaten:
            if any(start < e and ende > s for s, e in belegt):
                continue
            belegt.append((start, ende))
            behalten.append((start, typ, treffer, aktiv))
    behalten.sort()

    eintraege = []
    gesehen = set()
    for _, typ, treffer, aktiv in behalten:
        k = schluessel_fuer(treffer)
        if k in gesehen:
            continue
        gesehen.add(k)
        eintraege.append(Eintrag(treffer, typ, quelle="regel", aktiv=aktiv))
        if not aktiv:
            continue
        # "24118 Kiel" verraet auch den Ort allein ("Gerichtsstand ist Kiel")
        if typ == "ADRESSE" and "ORT" in typen:
            m = _PLZ_ORT.match(treffer)
            if m and schluessel_fuer(m.group(1)) not in gesehen:
                gesehen.add(schluessel_fuer(m.group(1)))
                eintraege.append(Eintrag(m.group(1), "ORT", quelle="abgeleitet"))
    return eintraege


# ============================================================
# Abgeleitete Schreibweisen
# ============================================================

_TITEL = re.compile(
    r"^(?:(?:Herrn?|Frau|Mr\.?|Mrs\.?|Ms\.?|Prof\.?|Professor(?:in)?|Dr\.?|PD|Priv\.-Doz\.|"
    r"Dipl\.-[A-Za-z.]+|Dipl\.|Ing\.|M\.\s?Sc\.|B\.\s?Sc\.|M\.\s?A\.|LL\.\s?M\.|RA(?:in)?|"
    r"h\.\s?c\.|rer\.|nat\.|med\.|jur\.|phil\.|habil\.|mult\.|em\.|apl\.)\s*)+", re.I)
_RECHTSFORM = re.compile(
    r"[\s,]+(?:GmbH\s?&\s?Co\.?\s?KGa?A?|GmbH|gGmbH|mbH|AG|SE|KGaA|KG|OHG|GbR|UG(?:\s?\(haftungsbeschr\u00e4nkt\))?|"
    r"e\.\s?V\.|e\.\s?K\.|eG|Inc\.?|Ltd\.?|LLC|LLP|Corp\.?|Co\.?|B\.\s?V\.|N\.\s?V\.|S\.\s?A\.|"
    r"S\.\s?r\.\s?l\.|S\.\s?p\.\s?A\.|AB|ApS|A/S|Oy|PLC|plc|Pty)\s*$")


def _zaehle(text, begriff, gross_klein_egal=None):
    return len(_muster_fuer_begriffe([begriff], gross_klein_egal).findall(text))


def anzahl_im_text(text, begriff):
    """Wie oft der Begriff im Text steht (so gesucht wie beim Ersetzen)."""
    return _zaehle(text, begriff)


def leite_schreibweisen_ab(eintraege, text):
    """
    Ergaenzt kuerzere Schreibweisen, die im Vertrag EIGENSTAENDIG vorkommen:
    "Prof. Dr. Max Mustermann" -> "Max Mustermann" und "Mustermann";
    "Muster Technologies GmbH" -> "Muster Technologies".

    Das Sprachmodell liefert meist nur die laengste Form. Ohne diese
    Ergaenzung bliebe "Herr Mustermann" spaeter im Text stehen -- genau die
    Art von Luecke, die beim Durchlesen leicht uebersehen wird.
    Nur aufgenommen wird, was tatsaechlich haeufiger vorkommt als die lange
    Form (sonst gaebe es nichts zusaetzlich zu ersetzen).
    """
    vorhanden = {schluessel_fuer(e.text) for e in eintraege}
    neu = []

    def pruefe(kandidat, typ, basis, vorlage=None):
        kandidat = normalisiere_leerraum(kandidat).strip(",;: ")
        k = schluessel_fuer(kandidat)
        if len(kandidat) < 3 or k in vorhanden or k == schluessel_fuer(basis):
            return
        # Abgeleitete Kurzformen immer mit genauer Gross-/Kleinschreibung
        # zaehlen: der Nachname "Lang" soll nicht das Wort "lang" treffen.
        if _zaehle(text, kandidat, False) > _zaehle(text, basis):
            vorhanden.add(k)
            if vorlage is not None and vorlage.quelle in WETTBEWERBER_QUELLEN:
                # Kurzform eines Wettbewerbers bleibt wie dieser stehen
                neu.append(Eintrag(kandidat, typ, quelle=vorlage.quelle, aktiv=vorlage.aktiv))
            else:
                neu.append(Eintrag(kandidat, typ, quelle="abgeleitet"))

    def ergaenze(gefunden, typ, vorlage):
        """Andere Schreibweise, die nicht in der Vorlage steckt
        (Kompaktform, Abkuerzung): aufnehmen, sobald sie vorkommt."""
        gefunden = normalisiere_leerraum(gefunden).strip(",;: ")
        k = schluessel_fuer(gefunden)
        if len(gefunden) < 2 or k in vorhanden:
            return
        vorhanden.add(k)
        if vorlage.quelle in WETTBEWERBER_QUELLEN:
            neu.append(Eintrag(gefunden, typ, quelle=vorlage.quelle, aktiv=vorlage.aktiv))
        else:
            neu.append(Eintrag(gefunden, typ, quelle="abgeleitet"))

    for e in eintraege:
        if e.typ == "PERSON":
            ohne_titel = _TITEL.sub("", e.text)
            pruefe(ohne_titel, "PERSON", e.text)
            teile = ohne_titel.split()
            if len(teile) >= 2:
                pruefe(teile[-1], "PERSON", ohne_titel)
        elif e.typ == "FIRMA":
            ohne_form = _RECHTSFORM.sub("", e.text)
            if ohne_form != e.text:
                pruefe(ohne_form, "FIRMA", e.text, e)
        if e.typ in ("FIRMA", "BEGRIFF"):
            for gefunden in _kompakte_schreibweisen(e.text, text):
                ergaenze(gefunden, e.typ, e)
            for gefunden in _abkuerzung_und_langform(e.text, text):
                ergaenze(gefunden, e.typ, e)
    return eintraege + neu


def _kompakte_schreibweisen(name, text):
    """Wie "Muster-App" ohne Bindestrich und Leerzeichen im Text steht:
    "@musterapp", "#MusterApp", "musterapp.de" (Version 1.5: der
    Instagram-Name verriet das Projekt). Nur fuer Namen aus mehreren Teilen
    und ab 5 Buchstaben, sonst traefe es gewoehnliche Woerter."""
    ohne_form = _RECHTSFORM.sub("", name)
    funde = []
    for basis in {name, ohne_form}:
        kompakt = kompaktform(basis)
        if len(kompakt) < 5 or not re.search(r"\w[\s." + _STRICHE_KLASSE + r"]+\w", basis):
            continue
        m = re.search(r"(?<![^\W_])" + re.escape(kompakt) + r"(?![^\W_])", text, re.I)
        if m and m.group(0) not in funde:
            funde.append(m.group(0))
    return funde


def _initialen(text):
    """Anfangsbuchstaben der gross geschriebenen Wortteile:
    "Zentrum für Gründung Nord-Ost" -> "ZGNO"."""
    return "".join(t[0] for t in re.split(r"[\s/&" + _STRICHE_KLASSE + r"]+", text)
                   if t and t[0].isupper())


def _passt_zur_abkuerzung(abkuerzung, langform):
    """True, wenn die Grossbuchstaben der Abkuerzung der Reihe nach unter
    den Anfangsbuchstaben der Langform stehen ("ZfG" zu "Zentrum für
    Gründung"). Verhindert, dass ein beliebiger Klammerzusatz ("siehe
    Anlage 3") als Langform gilt."""
    buchstaben = [z for z in abkuerzung if z.isupper()]
    if len(buchstaben) < 2:
        return False
    rest = iter(_initialen(langform))
    return all(any(b == i for i in rest) for b in buchstaben)


_ABKUERZUNG = re.compile(r"^[A-Z\u00c4\u00d6\u00dc][A-Za-z\u00c4\u00d6\u00dc\u00e4\u00f6\u00fc&.-]{1,11}$")


def _abkuerzung_und_langform(name, text):
    """Steht hinter einem Namen in Klammern seine Langform oder seine
    Abkuerzung ("ZfG (Zentrum für Gründung)", "Zentrum für Gründung
    (ZfG)"), ist das dieselbe Einrichtung und wird ebenso ersetzt
    (Version 1.5: die ausgeschriebene Foerdereinrichtung blieb stehen)."""
    funde = []
    vorne = r"(?<!\w)" + _kern_muster(name) + r"\s*\(\s*"
    if _ABKUERZUNG.match(name):
        for m in re.finditer(vorne + r"([^()\n]{5,120}?)\s*\)", text):
            lang = m.group(1)
            if len(lang.split()) >= 2 and lang[0].isupper() and _passt_zur_abkuerzung(name, lang):
                funde.append(lang)
    elif len(name.split()) >= 2:
        for m in re.finditer(vorne + r"([^()\s]{2,12})\s*\)", text):
            kurz = m.group(1)
            if _ABKUERZUNG.match(kurz) and _passt_zur_abkuerzung(kurz, name):
                funde.append(kurz)
    return funde


# ============================================================
# Platzhalter vergeben
# ============================================================

_PLATZHALTER_TEILE = re.compile(r"^\[([A-Z]+)_(\d+)([A-Z]?)\]$")


def vergib_platzhalter(eintraege, vorhandene=None, text=None):
    """
    Vergibt Platzhalter an alle aktiven Eintraege ohne Platzhalter.

    Kuerzere Schreibweisen, die als ganzes Wort in einer laengeren desselben
    Typs stecken, bekommen dieselbe Nummer mit Buchstaben ([PERSON_1B]).

    vorhandene: Eintraege aus einem bereits bestehenden Schluessel -- deren
    Platzhalter bleiben unveraendert, damit mehrere Dokumente desselben
    Vorgangs (Vertrag + Anlage) dieselben Platzhalter verwenden.
    text: der Vertragstext; wenn angegeben, wird in der Reihenfolge des
    ersten Auftretens nummeriert ([FIRMA_1] ist die zuerst genannte Firma).
    """
    feste = {}        # typ -> {nummer: [texte]}  (aus vorhandenem Schluessel)
    vergeben = set()
    nach_text = {}
    for e in (vorhandene or []):
        m = _PLATZHALTER_TEILE.match(e.platzhalter or "")
        if not m:
            continue
        feste.setdefault(m.group(1), {}).setdefault(int(m.group(2)), []).append(e.text)
        vergeben.add(e.platzhalter)
        nach_text[(e.typ, schluessel_fuer(e.text))] = e.platzhalter

    offen = []
    for e in eintraege:
        if not e.aktiv:
            e.platzhalter = ""
            continue
        bekannt = nach_text.get((e.typ, schluessel_fuer(e.text)))
        if bekannt:
            e.platzhalter = bekannt
        else:
            e.platzhalter = ""
            offen.append(e)

    text_klein = text.casefold() if text else ""

    def position(e):
        if not text_klein:
            return 0
        p = text_klein.find(e.text.casefold())
        return p if p >= 0 else len(text_klein)

    # 1. Gruppen bilden. Lange Formen zuerst, damit kurze sich anschliessen.
    neue_gruppen = {}  # typ -> Liste von Gruppen (Liste von Eintraegen, laengster zuerst)
    anschluss = []     # (eintrag, feste nummer) fuer Schreibweisen zu vorhandenen Platzhaltern
    for e in sorted(offen, key=lambda x: (-len(x.text), position(x), x.text)):
        nummer = next((nr for nr, texte in sorted(feste.get(e.typ, {}).items())
                       if any(_ist_teil_von(e.text, t) for t in texte)), None)
        if nummer is not None:
            anschluss.append((e, nummer))
            continue
        for gruppe in neue_gruppen.setdefault(e.typ, []):
            if any(_ist_teil_von(e.text, g.text) for g in gruppe):
                gruppe.append(e)
                break
        else:
            neue_gruppen[e.typ].append([e])

    def naechster_buchstabe(typ, nummer):
        for buchstabe in "BCDEFGHIJKLMNOPQRSTUVWXYZ":
            kandidat = f"[{typ}_{nummer}{buchstabe}]"
            if kandidat not in vergeben:
                return kandidat
        return None

    # 2. Schreibweisen zu bereits vorhandenen Platzhaltern
    for e, nummer in anschluss:
        e.platzhalter = naechster_buchstabe(e.typ, nummer) or ""
        if not e.platzhalter:
            neue_gruppen.setdefault(e.typ, []).append([e])
        vergeben.add(e.platzhalter)

    # 3. Neue Gruppen in Lesereihenfolge durchnummerieren
    for typ, gruppen in neue_gruppen.items():
        nummer = max(feste.get(typ, {}), default=0)
        for gruppe in sorted(gruppen, key=lambda g: min(position(e) for e in g)):
            nummer += 1
            for i, e in enumerate(gruppe):
                e.platzhalter = f"[{typ}_{nummer}]" if i == 0 else (naechster_buchstabe(typ, nummer) or "")
                vergeben.add(e.platzhalter)
            # mehr als 25 Schreibweisen: Rest bekommt eigene Nummern
            rest = [e for e in gruppe if not e.platzhalter]
            for e in rest:
                nummer += 1
                e.platzhalter = f"[{typ}_{nummer}]"
                vergeben.add(e.platzhalter)
    return eintraege


def _ist_teil_von(kurz, lang):
    if schluessel_fuer(kurz) == schluessel_fuer(lang) or len(kurz) >= len(lang):
        return False
    if kompaktform(kurz) == kompaktform(lang):      # "musterapp" gehoert zu "Muster-App"
        return True
    return re.search(r"(?<!\w)" + re.escape(schluessel_fuer(kurz)) + r"(?!\w)", schluessel_fuer(lang)) is not None


# ============================================================
# Ersetzen
# ============================================================

_STRICH_IM_MUSTER = "[" + _STRICHE_KLASSE + "\u00ad]\\s*"


def _kern_muster(begriff):
    """Suchmuster fuer einen Begriff ohne Wortgrenzen: Zeilenumbruch oder
    geschuetztes Leerzeichen zwischen den Woertern, jede Art Bindestrich und
    ein Zeilenumbruch hinter dem Bindestrich ("Muster-" / "App")."""
    woerter = []
    for wort in normalisiere_leerraum(str(begriff).replace("\u00ad", "")).split(" "):
        teile = re.split("[" + _STRICHE_KLASSE + "]", wort)
        woerter.append(_STRICH_IM_MUSTER.join(re.escape(t) for t in teile))
    return r"\s+".join(woerter)


def _begriff_als_muster(begriff, gross_klein_egal=None, genitiv=False):
    kern = _kern_muster(begriff)
    if genitiv:
        kern += "s?"              # "Mustermanns", "Kiels"
    if gross_klein_egal is None:
        # Kurze Begriffe nur in genauer Schreibweise: "AG", "Lang", "Kiel"
        # sollen nicht jedes gleich geschriebene Wort treffen.
        gross_klein_egal = len(begriff) >= 5
    return f"(?i:{kern})" if gross_klein_egal else kern


def _muster_fuer_begriffe(begriffe, gross_klein_egal=None, genitiv_typen=None):
    teile = []
    for b in sorted(begriffe, key=lambda x: -len(x[0] if isinstance(x, tuple) else x)):
        text, typ = b if isinstance(b, tuple) else (b, None)
        genitiv = bool(genitiv_typen and typ in genitiv_typen and len(text) >= 4
                       and text[-1].isalpha() and text[-1].lower() not in "s\u00dfxz")
        teile.append(_begriff_als_muster(text, gross_klein_egal, genitiv))
    if not teile:
        return re.compile(r"(?!x)x")  # trifft nie
    # Laengste zuerst + Wortgrenzen: "Kiel" trifft nicht in "Kieler".
    return re.compile(r"(?<!\w)(?:" + "|".join(teile) + r")(?!\w)")


class Ersetzer:
    """Ein Suchmuster plus die Funktion, die fuer einen Treffer den Ersatztext
    liefert. Dieselbe Schnittstelle fuer beide Richtungen, damit die
    Word-/PDF-Module nicht wissen muessen, ob gerade anonymisiert oder
    zurueckuebersetzt wird."""

    def __init__(self, muster, ersatz_fn):
        self.muster = muster
        self.ersatz_fn = ersatz_fn
        self.zaehler = {}        # Ersatztext bzw. Platzhalter -> wie oft ersetzt
        self.unbekannt = {}      # nur Rueckrichtung: Platzhalter ohne Eintrag im Schluessel

    def ersatz(self, treffer):
        return self.ersatz_fn(treffer, self)

    def gesamt(self):
        return sum(self.zaehler.values())

    def auf_text(self, text):
        return self.muster.sub(self.ersatz, text or "")


def _eintrag_zum_treffer(nach_text, gefunden):
    """(eintrag, anhang) zu einem Treffer; anhang ist das Genitiv-s."""
    k = schluessel_fuer(gefunden)
    e = nach_text.get(k)
    if e is None and k.endswith("s"):       # Genitiv: Platzhalter + "s"
        e = nach_text.get(k[:-1])
        if e is not None:
            return e, gefunden[-1]
    return e, ""


def ersatztexte(eintraege):
    """Was im anonymisierten Dokument an Stelle jedes aktiven Eintrags steht:
    der Platzhalter, bei einer Geschaeftsidee mit Umschreibung
    "[IDEE_1: Umschreibung]". Steht in der Umschreibung selbst etwas, das
    ersetzt wird (ein Name, ein Teil der Idee), kommt dort der blosse
    Platzhalter hin -- sonst schmuggelte die Umschreibung es wieder hinein."""
    aktive = [e for e in eintraege if e.aktiv and e.platzhalter]
    nach_text = {schluessel_fuer(e.text): e for e in aktive}
    muster = _muster_fuer_begriffe([(e.text, e.typ) for e in aktive],
                                   genitiv_typen=("PERSON", "ORT", "FIRMA"))

    def innen(m):
        e, anhang = _eintrag_zum_treffer(nach_text, m.group(0))
        return (e.platzhalter + anhang) if e else m.group(0)

    ergebnis = {}
    for e in aktive:
        u = bereinige_umschreibung(e.umschreibung) if e.typ == "IDEE" else ""
        u = muster.sub(innen, u) if u else ""
        ergebnis[e.platzhalter] = f"{e.platzhalter[:-1]}: {u}]" if u else e.platzhalter
    return ergebnis


def baue_anonymisierer(eintraege):
    aktive = [e for e in eintraege if e.aktiv and e.platzhalter]
    nach_text = {schluessel_fuer(e.text): e for e in aktive}
    muster = _muster_fuer_begriffe([(e.text, e.typ) for e in aktive],
                                   genitiv_typen=("PERSON", "ORT", "FIRMA"))
    ersatz = ersatztexte(aktive)

    def ersatz_fn(treffer, ersetzer):
        gefunden = treffer.group(0)
        e, anhang = _eintrag_zum_treffer(nach_text, gefunden)
        if e is None:
            return gefunden
        ersetzer.zaehler[e.platzhalter] = ersetzer.zaehler.get(e.platzhalter, 0) + 1
        return ersatz.get(e.platzhalter, e.platzhalter) + anhang

    return Ersetzer(muster, ersatz_fn)


# Rueckrichtung. Externe KIs geben Platzhalter nicht immer zeichengenau
# zurueck -- typische Abweichungen werden toleriert:
#   \[PERSON\_1\]   (Markdown-Maskierung)      [Person 1]  (Leerzeichen, Kleinschreibung)
#   PERSON_1        (Klammern weggelassen)     [ PERSON_1 ]
# Dazu die Geschaeftsidee mit Umschreibung: "[IDEE_1: tragbares Messgeraet]",
# darin hoechstens eine Ebene weiterer Platzhalter ("... von [PERSON_1]").
_TYP_ALT = "|".join(sorted(TYPEN, key=len, reverse=True))
PLATZHALTER_MUSTER = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    r"\\?\[\s*(?P<t1>" + _TYP_ALT + r")(?:\\?_|\s)\s*(?P<n1>\d{1,4})\s?(?P<b1>[A-Za-z]?)"
    r"(?:\s*:(?:[^\[\]\n]|\\?\[[^\[\]\n]*\\?\])*)?\s*\\?\]"
    r"|(?P<t2>" + _TYP_ALT + r")\\?_(?P<n2>\d{1,4})(?P<b2>[A-Z]?)(?![A-Za-z0-9_])"
    r")", re.I)


def baue_rueckuebersetzer(eintraege):
    nach_platzhalter = {e.platzhalter.upper(): e.text for e in eintraege if e.platzhalter}

    def ersatz_fn(treffer, ersetzer):
        typ = (treffer.group("t1") or treffer.group("t2")).upper()
        nummer = int(treffer.group("n1") or treffer.group("n2"))
        buchstabe = (treffer.group("b1") or treffer.group("b2") or "").upper()
        name = f"[{typ}_{nummer}{buchstabe}]"
        original = nach_platzhalter.get(name)
        if original is None:
            # Platzhalter, den es im Schluessel nicht gibt (von der KI
            # erfunden oder falscher Schluessel gewaehlt): unveraendert
            # stehen lassen und melden -- niemals raten.
            ersetzer.unbekannt[name] = ersetzer.unbekannt.get(name, 0) + 1
            return treffer.group(0)
        ersetzer.zaehler[name] = ersetzer.zaehler.get(name, 0) + 1
        return original

    return Ersetzer(PLATZHALTER_MUSTER, ersatz_fn)


# ---------- Dateinamen (Version 1.5) ----------
#
# "Ideenpapier_Muster-App.pdf" verraet den Projektnamen schon, bevor jemand
# die Datei oeffnet. Der Dateiname bekommt dieselben Platzhalter wie der Text,
# ohne Umschreibung (Doppelpunkt ist in Windows-Dateinamen verboten).
# Unterstriche gelten dabei als Leerzeichen, sonst traefe "Muster" in
# "Antrag_Muster" wegen der Wortgrenze nicht.

_VERBOTEN_IM_DATEINAMEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _ersetze_im_dateinamen(name, muster, ersatz):
    such = name.replace("_", " ")          # gleiche Laenge: Positionen passen
    teile, pos = [], 0
    for m in muster.finditer(such):
        neu = ersatz(m)
        if neu is None:
            continue
        teile += [name[pos:m.start()], _VERBOTEN_IM_DATEINAMEN.sub("-", neu)]
        pos = m.end()
    return "".join(teile) + name[pos:]


def anonymer_dateiname(name, eintraege):
    """Dateiname ohne Endung, ersetzte Begriffe darin als Platzhalter:
    "Ideenpapier_Muster-App" -> "Ideenpapier_[BEGRIFF_1]"."""
    aktive = [e for e in eintraege if e.aktiv and e.platzhalter]
    nach_text = {schluessel_fuer(e.text): e for e in aktive}
    muster = _muster_fuer_begriffe([(e.text, e.typ) for e in aktive],
                                   genitiv_typen=("PERSON", "ORT", "FIRMA"))

    def ersatz(m):
        e, anhang = _eintrag_zum_treffer(nach_text, m.group(0))
        return (e.platzhalter + anhang) if e else None

    return _ersetze_im_dateinamen(name, muster, ersatz)


def dateiname_zurueck(name, rueckuebersetzer):
    """Gegenstueck fuer den Rueckweg: "Ideenpapier_[BEGRIFF_1]" ->
    "Ideenpapier_Muster-App". Zaehlt nicht mit (eigener Zaehler)."""
    eigener = Ersetzer(rueckuebersetzer.muster, rueckuebersetzer.ersatz_fn)

    def ersatz(m):
        original = eigener.ersatz(m)
        return None if original == m.group(0) else original

    return _ersetze_im_dateinamen(name, eigener.muster, ersatz)


def ersetze_in_segmenten(segmente, trenner, ersetzer, weich=None, ersatz_ans_ende=False):
    """
    Ersetzt Treffer in einem Text, der auf mehrere Stuecke verteilt ist --
    in Word auf Formatierungs-Abschnitte ("Max" fett, "Mustermann" normal),
    in PDF auf Zeilen und Schriftwechsel. Ein Name kann ueber solche Grenzen
    laufen; deshalb wird im zusammengesetzten Text gesucht und das Ergebnis
    zurueck auf die Stuecke verteilt (Ersatztext in EIN betroffenes Stueck,
    der Rest des Treffers wird aus den uebrigen entfernt).

    segmente: Liste von Zeichenketten
    trenner:  Liste (Laenge len(segmente)-1) mit dem gedachten Text ZWISCHEN
              zwei Stuecken (z.B. " " fuer einen Zeilenumbruch). Wird nur zum
              Suchen verwendet, nie zurueckgeschrieben.
    weich:    optionale Liste von bool je Segment: True = das Segment endet
              mit einem Trennstrich der Silbentrennung ("Muster-" / "mann").
              Der Strich wird beim Suchen uebersprungen.

    Gibt (neue_segmente, verschluckte_trenner) zurueck; verschluckte_trenner
    ist die Menge der Trenner-Positionen, die mitten in einem Treffer lagen.
    """
    zeichen = []
    karte = []   # je Zeichen des Suchtexts: (segment, position) oder None fuer Trenner
    for i, seg in enumerate(segmente):
        nutzbar = len(seg)
        if weich and weich[i] and seg[-1:] in TRENNSTRICHE:
            nutzbar -= 1
        for j in range(nutzbar):
            zeichen.append(seg[j])
            karte.append((i, j))
        if i < len(segmente) - 1:
            for z in trenner[i]:
                zeichen.append(z)
                karte.append(None)
    suchtext = "".join(zeichen)

    neue = list(segmente)
    verschluckt = set()
    # Von hinten nach vorn, damit fruehere Positionen gueltig bleiben.
    for m in reversed(list(ersetzer.muster.finditer(suchtext))):
        ersatz = ersetzer.ersatz(m)
        if ersatz == m.group(0):
            continue
        belegte = [karte[p] for p in range(m.start(), m.end()) if karte[p] is not None]
        if not belegte:
            continue
        (s0, o0), (s1, o1) = belegte[0], belegte[-1]
        if s0 == s1:
            neue[s0] = neue[s0][:o0] + ersatz + neue[s0][o1 + 1:]
        else:
            for s in range(s0 + 1, s1):
                neue[s] = ""
            davor = neue[s0][:o0]
            danach = neue[s1][o1 + 1:]
            klebt_vorn = bool(davor) and not davor[-1].isspace()
            klebt_hinten = bool(danach) and not danach[0].isspace()
            if ersatz_ans_ende and " " in ersatz.strip():
                # PDF, Ersatz aus mehreren Woertern (Umschreibung einer
                # Geschaeftsidee, Rueckweg zu einem ganzen Satz): auf die
                # Zeilen verteilen, ueber die der Treffer lief. In EINER
                # Zeile liefe er sonst ueber den Seitenrand hinaus.
                anteile = [0] * (s1 - s0 + 1)
                for s, _ in belegte:
                    anteile[s - s0] += 1
                stuecke = _verteile(ersatz, anteile, klebt_vorn, klebt_hinten)
                for k, stueck in enumerate(stuecke[:-1]):
                    t = trenner[s0 + k]
                    if stueck and not (t and t.isspace()):
                        stueck += " "     # Zeilen/Stuecke stossen ohne Leerraum aneinander
                    stuecke[k] = stueck
                neue[s0] = davor + stuecke[0]
                for k in range(1, len(stuecke) - 1):
                    neue[s0 + k] = stuecke[k]
                neue[s1] = stuecke[-1] + danach
            elif ersatz_ans_ende and not (klebt_vorn and not klebt_hinten):
                # PDF: laeuft ein Name ueber einen Zeilenumbruch, kommt der
                # Platzhalter dorthin, wo ein Zeichen direkt an ihm haengt --
                # "[TELEFON_1], siehe" statt "[TELEFON_1] , siehe". Haengt nur
                # vorn etwas dran ("(Prof. ..."), bleibt er vorn.
                neue[s1] = ersatz + danach
                neue[s0] = davor
            else:
                # Word: Ersatz uebernimmt die Formatierung des Namensanfangs.
                neue[s1] = neue[s1][o1 + 1:]
                neue[s0] = neue[s0][:o0] + ersatz
            verschluckt.update(range(s0, s1))
    return neue, verschluckt


def _verteile(text, anteile, erstes_noetig=False, letztes_noetig=False):
    """Teilt text an Leerzeichen in len(anteile) Stuecke, ungefaehr im
    Verhaeltnis der anteile. Woerter bleiben ganz. erstes_/letztes_noetig:
    das erste bzw. letzte Stueck darf nicht leer sein (dort haengt ein
    Zeichen wie "(" oder "," direkt an)."""
    woerter = text.split(" ")
    n = len(anteile)
    summe = sum(anteile) or 1
    grenzen, lauf = [], 0
    for a in anteile:
        lauf += a
        grenzen.append(lauf * len(text) / summe)
    stuecke = [[] for _ in anteile]
    pos, k = 0, 0
    for w in woerter:
        while k < n - 1 and pos + len(w) / 2 > grenzen[k]:
            k += 1
        stuecke[k].append(w)
        pos += len(w) + 1
    if letztes_noetig and not stuecke[-1]:
        quelle = next((i for i in range(n - 2, -1, -1) if len(stuecke[i]) > (1 if i == 0 and erstes_noetig else 0)), None)
        if quelle is not None:
            stuecke[-1].append(stuecke[quelle].pop())
    if erstes_noetig and not stuecke[0]:
        quelle = next((i for i in range(1, n) if len(stuecke[i]) > (1 if i == n - 1 and letztes_noetig else 0)), None)
        if quelle is not None:
            stuecke[0].append(stuecke[quelle].pop(0))
    return [" ".join(st) for st in stuecke]


# ============================================================
# Zusammenfuehren und zaehlen
# ============================================================

def fuehre_zusammen(*listen):
    """Fuehrt Trefferlisten zusammen. Bei gleichem Text gewinnt die erste
    Liste (Reihenfolge beim Aufruf: Regeln vor KI -- eine per Regel erkannte
    E-Mail-Adresse soll nicht vom Modell zur 'Firma' umgedeutet werden)."""
    ergebnis = []
    gesehen = {}
    for liste in listen:
        for e in liste:
            k = schluessel_fuer(e.text)
            if not k:
                continue
            if k in gesehen:
                # Ein nicht angekreuzter Regel-Vorschlag (REGELN_VORSCHLAG)
                # darf einen sicheren Treffer der KI nicht verdraengen.
                alt = gesehen[k]
                if not ergebnis[alt].aktiv and e.aktiv:
                    ergebnis[alt] = e
                continue
            gesehen[k] = len(ergebnis)
            ergebnis.append(e)
    return ergebnis


def zaehle_vorkommen(eintraege, text):
    """Traegt in jeden Eintrag ein, wie oft er im Text ersetzt wuerde -- mit
    genau dem Muster, das spaeter auch ersetzt (laengste Form gewinnt). Was
    hier 0 ergibt, wird vollstaendig von einer laengeren Form abgedeckt."""
    for e in eintraege:
        e.anzahl = 0
    nach_text = {schluessel_fuer(e.text): e for e in eintraege}
    muster = _muster_fuer_begriffe([(e.text, e.typ) for e in eintraege],
                                   genitiv_typen=("PERSON", "ORT", "FIRMA"))
    for m in muster.finditer(text):
        k = schluessel_fuer(m.group(0))
        e = nach_text.get(k) or (nach_text.get(k[:-1]) if k.endswith("s") else None)
        if e:
            e.anzahl += 1
    return eintraege


def sortiere_fuer_anzeige(eintraege):
    reihenfolge = {t: i for i, t in enumerate(TYPEN)}
    return sorted(eintraege, key=lambda e: (reihenfolge.get(e.typ, 99), e.text.casefold()))


# ============================================================
# Kontrollpruefung
# ============================================================

def finde_reste(text, eintraege, max_fundstellen=30):
    """
    Sucht im FERTIGEN anonymisierten Text nach Ueberbleibseln.

    Zwei Stufen, getrennt ausgewiesen (dazu unten die Hausnummer):
      "sicher":   ein Begriff steht noch genau so da -- das darf nicht sein,
                  dann ist beim Ersetzen etwas schiefgegangen.
      "moeglich": ein Begriff steckt in einem laengeren Wort ("Kieler",
                  "Mustermann-Verfahren"). Das ersetzt das Programm bewusst
                  nicht automatisch, ein Mensch sollte es aber sehen.
    """
    aktive = [e for e in eintraege if e.aktiv and e.platzhalter]
    sicher, moeglich = [], []
    if not aktive:
        return sicher, moeglich

    muster = _muster_fuer_begriffe([(e.text, e.typ) for e in aktive],
                                   genitiv_typen=("PERSON", "ORT", "FIRMA"))
    for m in muster.finditer(text):
        sicher.append((normalisiere_leerraum(m.group(0)), _umgebung(text, m.start(), m.end())))
        if len(sicher) >= max_fundstellen:
            break

    # Hausnummer hinter einer ersetzten Adresse ("[ADRESSE_1] 40"): die
    # Strasse war nur ohne Nummer erkannt (z.B. OCR-verstuemmelt, Maggy-Issue #130).
    for m in _HAUSNUMMER_REST.finditer(text):
        moeglich.append((normalisiere_leerraum(m.group(0)), _umgebung(text, m.start(), m.end())))
        if len(moeglich) >= max_fundstellen:
            return sicher, moeglich

    gesehen = set()
    for e in aktive:
        if len(e.text) < 4:
            continue
        for m in re.finditer(r"\w*" + _kern_muster(e.text) + r"\w*", text, re.I):
            wort = normalisiere_leerraum(m.group(0))
            if schluessel_fuer(wort) == schluessel_fuer(e.text) or wort.casefold() in gesehen:
                continue
            # Kurzer Begriff tief in einem ganz anderen Wort ("Lang" in
            # "Verlangen") ist kein sinnvoller Hinweis.
            if len(e.text) < 6 and not wort.casefold().startswith(e.text.casefold()):
                continue
            gesehen.add(wort.casefold())
            moeglich.append((wort, _umgebung(text, m.start(), m.end())))
            if len(moeglich) >= max_fundstellen:
                return sicher, moeglich
    return sicher, moeglich


# ---------- Aehnliche Schreibweisen (Maggy-Issue #130, Punkt 3) ----------
#
# Nach einer Texterkennung steht derselbe Name oft einmal richtig und einmal
# verstuemmelt da ("M\u00fcnchen" / "Munchen" / "Minchen", "Musterstra\u00dfe" /
# "Musterstrage"). Ersetzt wird nur die bekannte Schreibweise; die
# Kontrollpruefung meldet die anderen als "aehnlich". Automatisch ersetzt
# wird bewusst nichts: "Kieler" ist nicht "Kiel", und jede Variante braucht
# fuer den eindeutigen Rueckweg ihren eigenen Platzhalter.

_OCR_GLEICH = str.maketrans({"\u00e4": "a", "\u00e1": "a", "\u00e0": "a", "\u00e2": "a",
                             "\u00f6": "o", "\u00f3": "o", "\u00f2": "o", "\u00f4": "o",
                             "\u00fc": "u", "\u00fa": "u", "\u00f9": "u", "\u00fb": "u",
                             "\u00e9": "e", "\u00e8": "e", "\u00ea": "e", "\u00ed": "i"})
AEHNLICH_MINDESTLAENGE = 5


def _ocr_form(wort):
    """Vereinheitlicht, was die Texterkennung typisch verwechselt."""
    return wort.casefold().replace("\u00df", "ss").translate(_OCR_GLEICH)


def _hoechstens_abstand(a, b, grenze):
    """True, wenn a und b hoechstens `grenze` Einfuege-/Loesch-/Tausch-
    Schritte auseinanderliegen (Levenshtein mit fruehem Abbruch)."""
    if abs(len(a) - len(b)) > grenze:
        return False
    vorher = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        jetzt = [i]
        for j, cb in enumerate(b, 1):
            jetzt.append(min(vorher[j] + 1, jetzt[j - 1] + 1, vorher[j - 1] + (ca != cb)))
        if min(jetzt) > grenze:
            return False
        vorher = jetzt
    return vorher[-1] <= grenze


def finde_aehnliche(text, eintraege, max_fundstellen=30):
    """Woerter im FERTIGEN Text, die einem ersetzten Begriff (bzw. einem
    Wort daraus, ab 5 Buchstaben) aehnlich, aber nicht gleich sind.
    Liste von (wort, begriff, umgebung). Erlaubt: Umlaute/\u00df/Akzente
    vertauscht, dazu 1 Abweichung (bis 8 Buchstaben) bzw. 2 (laenger)."""
    vorlagen = {}   # Wort aus einem Begriff -> Begriff
    for e in eintraege:
        # Textstellen einer Geschaeftsidee bestehen aus gewoehnlichen
        # Woertern; aehnliche Woerter im Rest des Textes sind dort kein
        # Lesefehler, sondern normale Sprache.
        if not (e.aktiv and e.platzhalter) or e.typ == "IDEE":
            continue
        for w in re.findall(r"[^\W\d_]+", e.text):
            if len(w) >= AEHNLICH_MINDESTLAENGE:
                vorlagen.setdefault(w, e.text)
    if not vorlagen:
        return []
    vorlagen_form = [(w, _ocr_form(w), begriff) for w, begriff in vorlagen.items()]
    bekannt = {w.casefold() for w in vorlagen}

    funde, gesehen = [], set()
    for m in re.finditer(r"[^\W\d_]{%d,}" % (AEHNLICH_MINDESTLAENGE - 1), text):
        wort = m.group(0)
        k = wort.casefold()
        if k in gesehen or k in bekannt:
            continue
        form = _ocr_form(wort)
        for vorlage, vorlage_form, begriff in vorlagen_form:
            grenze = 1 if len(vorlage_form) <= 8 else 2
            if form == vorlage_form or _hoechstens_abstand(form, vorlage_form, grenze):
                # Ableitungen ("Kieler" zu "Kiel") sind kein OCR-Fehler; die
                # meldet schon die Stufe "moeglich".
                if form.startswith(vorlage_form) and form != vorlage_form:
                    continue
                gesehen.add(k)
                funde.append((wort, begriff, _umgebung(text, m.start(), m.end())))
                break
        if len(funde) >= max_fundstellen:
            break
    return funde


# ---------- Geschaeftsidee: Fachwoerter, die anderswo stehen geblieben sind ----------
#
# Die KI meldet Textstellen; ein Fachwort daraus ("Chitosan") kann aber an
# anderer Stelle noch einmal vorkommen ("Die Chitosan-Nadeln loesen sich
# auf") und verraet dort die Idee. Gemeldet, nicht ersetzt: ob ein Wort die
# Loesung verraet, entscheidet ein Mensch. Allgemeine Woerter, die in jedem
# Antrag stehen, werden uebergangen.
_IDEE_ALLGEMEIN = {
    "unternehmen", "produkt", "produkte", "produkten", "produkts", "kunden", "kundinnen", "markt",
    "marktes", "loesung", "l\u00f6sung", "l\u00f6sungen", "entwicklung", "entwickelt", "entwickeln",
    "technologie", "technologien", "verfahren", "anwendung", "anwendungen", "nutzer", "nutzerinnen",
    "zielgruppe", "gr\u00fcndung", "gruender", "gr\u00fcnder", "gr\u00fcnderteam", "vorhaben",
    "projekt", "projekts", "ergebnisse", "ergebnis", "innovation", "innovativ", "innovative",
    "innovativen", "bereits", "zwischen", "werden", "wurden", "k\u00f6nnen", "k\u00f6nnte", "sollen",
    "dadurch", "au\u00dferdem", "zus\u00e4tzlich", "deutlich", "besonders", "insbesondere",
    "gegen\u00fcber", "bestehende", "bestehenden", "herk\u00f6mmliche", "herk\u00f6mmlichen",
    "einfach", "einfache", "schnell", "schneller", "g\u00fcnstiger", "kosten", "system", "systems",
    "systeme", "software", "plattform", "hardware", "sensor", "sensoren", "daten", "messung",
    "einsatz", "nutzung", "erm\u00f6glicht", "erm\u00f6glichen", "basiert", "basierend",
    "mithilfe", "welche", "welcher", "welches", "dieser", "dieses", "diesen", "unsere", "unserer",
    "unseren", "unseres", "eigenen", "erste", "ersten", "neuartig", "neuartige", "neuartigen",
    "product", "products", "customers", "market", "solution", "solutions", "development",
    "technology", "technologies", "application", "applications", "between", "through", "already",
    "existing", "conventional", "enables", "allows", "therefore", "however", "because", "should",
}


def finde_idee_reste(text, eintraege, max_woerter=12):
    """Woerter (ab 6 Buchstaben) aus ersetzten Stellen der Geschaeftsidee,
    die im FERTIGEN Text noch stehen. Liste von (wort, umgebung)."""
    ideen = [e for e in eintraege if e.aktiv and e.platzhalter and e.typ == "IDEE"]
    if not ideen:
        return []
    in_umschreibung = set()
    for e in ideen:
        in_umschreibung.update(w.casefold() for w in re.findall(r"[^\W\d_]+", e.umschreibung or ""))
    kandidaten = []
    for e in ideen:
        for w in re.findall(r"[^\W\d_]{6,}", e.text):
            k = w.casefold()
            if k in _IDEE_ALLGEMEIN or k in in_umschreibung or k in (x.casefold() for x in kandidaten):
                continue
            kandidaten.append(w)
    funde = []
    for w in kandidaten:
        m = re.search(r"(?<![^\W\d_])" + re.escape(w) + r"(?![^\W\d_])", text, re.I)
        if m:
            funde.append((w, _umgebung(text, m.start(), m.end())))
            if len(funde) >= max_woerter:
                break
    return funde


def verbinde_ueberlappende_ideen(eintraege, text):
    """Ueberlappen zwei gemeldete Stellen der Geschaeftsidee im Text nur
    teilweise ("A B C" und "B C D"), ersetzt das Muster (laengster Treffer
    zuerst) nur eine davon -- der Rest der anderen bliebe lesbar. Dafuer
    kommt die verbundene Stelle "A B C D" als eigener Eintrag hinzu. Die
    Einzelstellen bleiben fuer ihre uebrigen Vorkommen erhalten."""
    ideen = [e for e in eintraege if e.typ == "IDEE" and e.aktiv]
    if len(ideen) < 2:
        return eintraege
    bereiche = []   # (start, ende, eintrag)
    for e in ideen:
        for m in _muster_fuer_begriffe([e.text]).finditer(text):
            bereiche.append((m.start(), m.end(), e))
    bereiche.sort(key=lambda b: (b[0], -b[1]))
    vorhanden = {schluessel_fuer(e.text) for e in eintraege}
    neu = []
    i = 0
    while i < len(bereiche):
        start, ende, beteiligte = bereiche[i][0], bereiche[i][1], [bereiche[i][2]]
        j = i + 1
        while j < len(bereiche) and bereiche[j][0] < ende:
            if bereiche[j][1] > ende:
                ende = bereiche[j][1]
            if bereiche[j][2] not in beteiligte:
                beteiligte.append(bereiche[j][2])
            j += 1
        verbunden = normalisiere_leerraum(text[start:ende])
        k = schluessel_fuer(verbunden)
        if len(beteiligte) > 1 and k not in vorhanden:
            vorhanden.add(k)
            teile = []
            for e in beteiligte:
                if e.umschreibung and e.umschreibung not in teile:
                    teile.append(e.umschreibung)
            neu.append(Eintrag(verbunden, "IDEE", quelle="abgeleitet", umschreibung=", ".join(teile)))
        i = j
    return eintraege + neu


# ---------- Abschnitte ohne Geschaeftsidee (Version 1.5) ----------
#
# Im ersten echten Antrag meldete das Modell die Haelfte seiner Stellen in
# Team, Markteintritt, Finanz- und Mittelplanung (Teamkultur, Kostenarten,
# Messebesuche). Dort steht selten, wie die Loesung funktioniert; ersetzt
# fehlt der Text aber der Bewertung. Solche Stellen kommen deshalb ohne
# Haekchen in die Liste. Erkannt wird der Abschnitt an nummerierten
# Ueberschriften ("2 Team", "3.3 Finanzplanung"); Unterabschnitte ohne
# eigenes Stichwort erben vom Hauptabschnitt ("2.1 <Name>" gehoert zu Team).

_ABSCHNITT_OHNE_IDEE = re.compile(
    r"\b(?:team\w*|gr(?:\u00fc|ue)nder\w*|gr(?:\u00fc|ue)ndungsteam|lebensl(?:\u00e4|ae)uf\w*|"
    r"qualifikation\w*|finanz\w*|financ\w*|funding|mittelplanung|kostenplan\w*|ausgaben\w*|"
    r"budget\w*|markteintritt\w*|go-to-market|marketing\w*|vertrieb\w*|vermarktung\w*|sales|"
    r"gesellschafts\w*|organisation\w*|organization\w*|rechtsform\w*|coaching\w*|mentoring\w*|"
    r"\w*vorgeschichte|historie)\b",
    re.I)
_ABSCHNITT_WETTBEWERB = re.compile(
    r"\b(?:\w*wettbewerb\w*|konkurren\w*|mitbewerb\w*|marktbegleiter\w*|competit\w*)\b", re.I)
_UEBERSCHRIFT_NR = re.compile(r"^[ \t]*(\d{1,2}(?:\.\d{1,2}){0,3})\.?[ \t]+([^\W\d_][^\n]{1,79})$", re.M)


def _ist_ueberschrift(titel):
    """Nummerierte Zeile, die wie eine Ueberschrift aussieht: kurz, gross
    geschrieben, ohne Satzzeichen am Ende, ohne Ziffern (Fussnoten haben
    meist Jahreszahlen oder Seiten) und ohne Punktreihe (Inhaltsverzeichnis)."""
    titel = titel.strip()
    return (bool(titel) and titel[0].isupper() and len(titel.split()) <= 10
            and not re.search(r"\d|\.\.|\u2026|[.,;:!?]$", titel))


def _folgt_auf(vorige, nummer):
    """Passt die Nummer in die Gliederung? 1, 1.1, 1.2, 2, 2.1, ... -- eine
    Fussnote "7 Studie ..." mitten in Abschnitt 2 passt nicht."""
    if vorige is None:
        return nummer[0] <= 2 and len(nummer) <= 2
    if nummer[0] == vorige[0]:
        return len(nummer) >= 2 and nummer > vorige
    return nummer[0] == vorige[0] + 1 and all(x == 1 for x in nummer[1:])


def abschnitte_ohne_idee(text):
    """Bereiche (start, ende) des Textes, die zu Abschnitten wie Team,
    Markteintritt, Finanz- oder Mittelplanung gehoeren."""
    return _abschnitte(text, _ABSCHNITT_OHNE_IDEE)


def abschnitte_wettbewerb(text):
    """Bereiche (start, ende) der Abschnitte zu Wettbewerb/Konkurrenz."""
    return _abschnitte(text, _ABSCHNITT_WETTBEWERB)


def _abschnitte(text, stichwoerter):
    """Bereiche (start, ende) der nummerierten Abschnitte, deren Ueberschrift
    eines der Stichwoerter enthaelt (Unterabschnitte erben sie)."""
    bereiche, vorige, oben, beginn = [], None, {}, None
    for m in _UEBERSCHRIFT_NR.finditer(text):
        nummer = tuple(int(x) for x in m.group(1).split("."))
        if not _ist_ueberschrift(m.group(2)) or not _folgt_auf(vorige, nummer):
            continue
        vorige = nummer
        eigenes = bool(stichwoerter.search(m.group(2)))
        if len(nummer) == 1:
            oben[nummer[0]] = eigenes
        ohne = eigenes or oben.get(nummer[0], False)
        if ohne and beginn is None:
            beginn = m.start()
        elif not ohne and beginn is not None:
            bereiche.append((beginn, m.start()))
            beginn = None
    if beginn is not None:
        bereiche.append((beginn, len(text)))
    return bereiche


def ideen_ausserhalb_nur_vorschlagen(eintraege, text):
    """Stellen der Geschaeftsidee, die NUR in Abschnitten wie Team oder
    Finanzplanung stehen, ohne Haekchen und als Vorschlag kennzeichnen.
    Steht eine Stelle auch anderswo, bleibt sie angehakt."""
    bereiche = abschnitte_ohne_idee(text)
    if not bereiche:
        return eintraege
    for e in eintraege:
        if e.typ != "IDEE" or not e.aktiv:
            continue
        stellen = [m.start() for m in _muster_fuer_begriffe([e.text]).finditer(text)]
        if stellen and all(any(a <= p < b for a, b in bereiche) for p in stellen):
            e.aktiv = False
            e.quelle = "ki_vorschlag"
    return eintraege


def _steckt_in(teil, ganzes):
    """Ist der Schluessel teil ein ganzes Wort/Wortfolge in ganzes?"""
    return bool(teil) and re.search(r"(?<!\w)" + re.escape(teil) + r"(?!\w)", ganzes) is not None


def wettbewerber_im_vergleich(eintraege, text, hoechstens=None):
    """Firmen, die die KI nur als Firma meldet, die aber im Abschnitt
    Wettbewerb stehen und insgesamt hoechstens ein paarmal vorkommen, sind
    sehr wahrscheinlich Wettbewerber: ohne Haekchen, "bitte prüfen"
    (Version 1.6). Das eigene Vorhaben steht im ganzen Antrag und ist
    damit haeufiger; steckt ein haeufiger, angehakter Name im Namen
    ("Bienen-Box GmbH"), bleibt der Eintrag ebenfalls angehakt."""
    hoechstens = WETTBEWERBER_HOECHSTENS if hoechstens is None else hoechstens
    bereiche = abschnitte_wettbewerb(text)
    if not bereiche:
        return eintraege
    eigene = [schluessel_fuer(e.text) for e in eintraege
              if e.aktiv and e.typ in ("FIRMA", "BEGRIFF") and _zaehle(text, e.text) > hoechstens]
    for e in eintraege:
        if e.typ != "FIRMA" or e.quelle != "ki" or not e.aktiv:
            continue
        k = schluessel_fuer(e.text)
        if any(_steckt_in(x, k) or _steckt_in(k, x) for x in eigene):
            continue
        stellen = [m.start() for m in _muster_fuer_begriffe([e.text]).finditer(text)]
        if 0 < len(stellen) <= hoechstens and any(a <= p < b for p in stellen for a, b in bereiche):
            e.aktiv = False
            e.quelle = "wettbewerber_pruefen"
    return eintraege


def _ist_zwischenueberschrift(zeile):
    """Kurze Zeile ohne Satzzeichen am Ende, gross anfangend und mit einem
    gross geschriebenen Wort endend: "Lösungsansatz", "Strategie zum
    Innovationsschutz". Ein abgebrochener Satz ("Konkret nutzen wir
    folgende neue") endet meist klein und zaehlt nicht, ein Aufzaehlungs-
    punkt ("• Analyse per Sensor") auch nicht: der wird ersetzt."""
    zeile = zeile.strip()
    woerter = zeile.split()
    if not woerter or len(woerter) > 8 or re.search(r"[.!?:;,\-\u2013]$", zeile):
        return False
    letztes = woerter[-1].strip("()[]\u201e\u201c\"'")
    return (zeile[0].isupper() or zeile[0].isdigit()) and bool(letztes) and \
        (letztes[0].isupper() or letztes[0].isdigit())


def _endet_satz(zeile):
    """Steht vor einer Ueberschrift: Leerzeile, Satzende oder Ueberschrift."""
    zeile = zeile.strip()
    return (not zeile or bool(re.search(r"[.!?:;\"\u201c\u201d)\]]$", zeile))
            or _ist_zwischenueberschrift(zeile) or bool(_UEBERSCHRIFT_NR.match(zeile)))


def _beginnt_neu(zeile):
    """Folgt auf eine Ueberschrift: Leerzeile, Satzanfang oder Aufzaehlung."""
    zeile = zeile.strip()
    return not zeile or not zeile[0].isalpha() or zeile[0].isupper()


def _ueberschriften_im_treffer(text, start, ende):
    """Zeilen des Treffers text[start:ende], die ganze Zeilen und
    Zwischenueberschriften sind -- als Liste (zeile, ist_ueberschrift)."""
    vorher = text[:start].split("\n")
    nachher = text[ende:].split("\n")
    zeilen = text[start:ende].split("\n")
    ergebnis = []
    for i, z in enumerate(zeilen):
        ganz = (i > 0 or not vorher[-1].strip()) and (i < len(zeilen) - 1 or not nachher[0].strip())
        davor = zeilen[i - 1] if i > 0 else (vorher[-2] if len(vorher) > 1 else "")
        danach = zeilen[i + 1] if i < len(zeilen) - 1 else (nachher[1] if len(nachher) > 1 else "")
        ergebnis.append((z, ganz and _ist_zwischenueberschrift(z) and _endet_satz(davor)
                         and _beginnt_neu(danach)))
    return ergebnis


def idee_ohne_ueberschriften(eintraege, text):
    """Eine gemeldete Stelle der Geschaeftsidee, die ueber eine
    Zwischenueberschrift hinweg laeuft ("Lösungsansatz" + erster Satz),
    wird an der Ueberschrift geteilt: Die Ueberschrift bleibt lesbar, die
    Teile davor und danach werden ersetzt (Version 1.6: sonst fehlte der
    Bewertung die Gliederung). Die Umschreibung bekommt der laengste Teil."""
    vorhanden = {schluessel_fuer(e.text) for e in eintraege}
    ergebnis = []
    for e in eintraege:
        m = _muster_fuer_begriffe([e.text]).search(text) if e.typ == "IDEE" else None
        zeilen = _ueberschriften_im_treffer(text, m.start(), m.end()) if m and "\n" in m.group(0) else []
        if not any(ueberschrift for _, ueberschrift in zeilen):
            ergebnis.append(e)
            continue
        teile, aktuell = [], []
        for z, ueberschrift in zeilen:
            z = normalisiere_leerraum(z)
            if ueberschrift:
                if aktuell:
                    teile.append(" ".join(aktuell))
                aktuell = []
            elif z:
                aktuell.append(z)
        if aktuell:
            teile.append(" ".join(aktuell))
        teile = [t for t in teile if len(t) >= 3]
        laengster = max(teile, key=len) if teile else None
        for t in teile:
            k = schluessel_fuer(t)
            if k in vorhanden and k != schluessel_fuer(e.text):
                continue
            vorhanden.add(k)
            ergebnis.append(Eintrag(t, "IDEE", quelle=e.quelle, aktiv=e.aktiv,
                                    umschreibung=e.umschreibung if t is laengster else ""))
    return ergebnis


# ---------- Liste "Immer ersetzen" (Version 1.6) ----------
#
# Die lokale KI findet Namen nicht bei jedem Lauf gleich: Im zweiten
# Durchgang desselben Antrags blieben Hochschule und Gruendungszentrum
# stehen, die im ersten ersetzt waren. Begriffe, die in fast jedem Antrag
# aus dem eigenen Haus stehen, ersetzt deshalb eine feste Liste, ganz ohne
# KI. Sie ist in der Oberflaeche aenderbar (Einstellung "immer_ersetzen").

IMMER_ERSETZEN_STANDARD = (
    "# Ein Begriff pro Zeile. Er wird in jedem Dokument ersetzt, in dem er vorkommt.",
    "# Mit \"Ort:\" davor als Ort, mit \"Person:\" als Person, mit \"Begriff:\" als",
    "# Projekt-/Produktname, sonst als Firma/Einrichtung.",
    "Christian-Albrechts-Universität zu Kiel",
    "Christian-Albrechts-Universität",
    "Universität Kiel",
    "Kiel University",
    "CAU",
    "Zentrum für Entrepreneurship",
    "Zentrums für Entrepreneurship",
    "ZfE",
    "Wirtschaftsförderung und Technologietransfer Schleswig-Holstein",
    "WTSH",
    "Ort: Kiel",
)
_LISTE_TYP = {"person": "PERSON", "firma": "FIRMA", "einrichtung": "FIRMA", "ort": "ORT",
              "adresse": "ADRESSE", "begriff": "BEGRIFF", "projekt": "BEGRIFF", "produkt": "BEGRIFF"}


def lies_liste(zeilen):
    """[(begriff, typ)] aus den Zeilen der Liste "Immer ersetzen"."""
    ergebnis, gesehen = [], set()
    for zeile in zeilen or ():
        zeile = normalisiere_leerraum(str(zeile))
        if not zeile or zeile.startswith("#"):
            continue
        typ = "FIRMA"
        m = re.match(r"^([A-Za-z\u00e4\u00f6\u00fc]+)\s*:\s*(.+)$", zeile)
        if m and m.group(1).casefold() in _LISTE_TYP:
            typ, zeile = _LISTE_TYP[m.group(1).casefold()], m.group(2).strip()
        k = schluessel_fuer(zeile)
        if len(zeile) >= 2 and k not in gesehen:
            gesehen.add(k)
            ergebnis.append((zeile, typ))
    return ergebnis


def eintraege_aus_liste(zeilen, text, typen=None):
    """Eintraege fuer die Begriffe der Liste, die im Text vorkommen."""
    return [Eintrag(begriff, typ, quelle="liste") for begriff, typ in lies_liste(zeilen)
            if (typen is None or typ in typen) and _zaehle(text, begriff)]


_HAUSNUMMER_REST = re.compile(r"\[ADRESSE_\d+[A-Z]?\]\s+\d{1,4}(?:\s?[a-zA-Z])?(?!\w|[.,]\d)")


def _umgebung(text, start, ende, breite=40):
    a, b = max(0, start - breite), min(len(text), ende + breite)
    ausschnitt = normalisiere_leerraum(text[a:b])
    return ("\u2026" if a > 0 else "") + ausschnitt + ("\u2026" if b < len(text) else "")


# ============================================================
# Schluesseldatei
# ============================================================

SCHLUESSEL_VERSION = 1


def speichere_schluessel(pfad, eintraege, quelle_datei=""):
    daten = {
        "version": SCHLUESSEL_VERSION,
        "hinweis": ("VERTRAULICH - diese Datei enth\u00e4lt die Originalangaben und darf "
                    "nicht weitergegeben oder in eine KI hochgeladen werden."),
        "erstellt": datetime.datetime.now().isoformat(timespec="seconds"),
        "quelle": os.path.basename(quelle_datei or ""),
        "eintraege": [e.als_dict() for e in eintraege if e.aktiv and e.platzhalter],
    }
    os.makedirs(os.path.dirname(os.path.abspath(pfad)), exist_ok=True)
    # Erst in eine Nachbardatei schreiben, dann umbenennen: bricht das
    # Schreiben ab (Platte voll, Absturz), bleibt ein vorhandener Schluessel
    # unversehrt. Ein kaputter Schluessel waere nicht wiederherstellbar.
    temp = pfad + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(daten, f, ensure_ascii=False, indent=2)
    os.replace(temp, pfad)
    return pfad


def lade_schluessel(pfad):
    """Gibt (eintraege, info) zurueck. Wirft ValueError mit verstaendlicher
    Meldung, wenn die Datei kein Schluessel ist."""
    try:
        with open(pfad, encoding="utf-8") as f:
            daten = json.load(f)
        roh = daten["eintraege"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ValueError(f"Das ist keine g\u00fcltige Schl\u00fcsseldatei ({e}).")
    eintraege = []
    for r in roh:
        if not isinstance(r, dict) or not r.get("platzhalter") or r.get("original") is None:
            continue
        e = Eintrag(r["original"], r.get("typ", "BEGRIFF"), quelle="schluessel",
                    platzhalter=r["platzhalter"], umschreibung=r.get("umschreibung", ""))
        e.text = r["original"]   # Original zeichengenau, ohne Leerraum-Normalisierung
        eintraege.append(e)
    info = {"erstellt": daten.get("erstellt", ""), "quelle": daten.get("quelle", "")}
    return eintraege, info


def liste_schluessel(ordner):
    """Alle Schluesseldateien im Ordner, neueste zuerst: [(pfad, anzeige)]."""
    if not os.path.isdir(ordner):
        return []
    treffer = []
    for name in os.listdir(ordner):
        if not name.lower().endswith(".json"):
            continue
        pfad = os.path.join(ordner, name)
        try:
            _, info = lade_schluessel(pfad)
        except ValueError:
            continue
        try:
            zeit = datetime.datetime.fromisoformat(info["erstellt"])
            zeit_text = zeit.strftime("%d.%m.%Y %H:%M")
        except (ValueError, TypeError):
            zeit, zeit_text = datetime.datetime.fromtimestamp(os.path.getmtime(pfad)), "?"
        titel = os.path.splitext(info["quelle"] or name)[0]
        treffer.append((zeit, pfad, f"{titel}  ({zeit_text})"))
    treffer.sort(reverse=True)
    # Gleiche Anzeigenamen eindeutig machen (Auswahlliste braucht Eindeutigkeit)
    ergebnis, gesehen = [], {}
    for _, pfad, anzeige in treffer:
        gesehen[anzeige] = gesehen.get(anzeige, 0) + 1
        if gesehen[anzeige] > 1:
            anzeige = f"{anzeige} #{gesehen[anzeige]}"
        ergebnis.append((pfad, anzeige))
    return ergebnis


def freier_pfad(pfad):
    """Haengt _2, _3 ... an, falls die Datei schon existiert -- es wird nie
    etwas ueberschrieben."""
    if not os.path.exists(pfad):
        return pfad
    stamm, endung = os.path.splitext(pfad)
    n = 2
    while os.path.exists(f"{stamm}_{n}{endung}"):
        n += 1
    return f"{stamm}_{n}{endung}"


KI_HINWEIS = (
    "Hinweis zum folgenden Dokument: Namen, Firmen, Adressen und \u00e4hnliche Angaben "
    "wurden durch Platzhalter in eckigen Klammern ersetzt, zum Beispiel [PERSON_1] oder "
    "[FIRMA_2]. Bitte \u00fcbernimm diese Platzhalter in deiner Antwort immer exakt und "
    "unver\u00e4ndert (mit eckigen Klammern, Unterstrich und Nummer), \u00fcbersetze sie nicht "
    "und erfinde keine neuen. Platzhalter mit gleicher Nummer und zus\u00e4tzlichem Buchstaben "
    "(z. B. [PERSON_1] und [PERSON_1B]) bezeichnen dieselbe Person oder Firma in anderer "
    "Schreibweise."
)

# Zusatz, wenn Teile einer Geschaeftsidee ersetzt wurden (Antraege).
KI_HINWEIS_IDEE = (
    " Der Kern der Gesch\u00e4ftsidee wurde zum Schutz der Idee bewusst verallgemeinert: "
    "Stellen wie [IDEE_1: tragbares Messger\u00e4t f\u00fcr Sportler] enthalten nur eine "
    "allgemeine Beschreibung statt der genauen L\u00f6sung. Bitte bewerte Markt, Wettbewerb "
    "und Gesch\u00e4ftsmodell auf dieser Grundlage, rate nicht, was genau dahinter steckt, und "
    "nenne die Stelle in deiner Antwort mit ihrem Platzhalter (z. B. [IDEE_1]). Wo f\u00fcr "
    "eine Bewertung die genaue L\u00f6sung fehlt, sag das ausdr\u00fccklich. [IDEE_1B] "
    "bezeichnet einen Teil von [IDEE_1]. Namen bekannter Wettbewerber stehen im Klartext."
)


def ki_hinweis(eintraege=None):
    """Hinweistext fuer die externe KI; mit Zusatz, wenn eine Geschaeftsidee
    ersetzt wurde."""
    if any(e.typ == "IDEE" and e.aktiv and e.platzhalter for e in (eintraege or [])):
        return KI_HINWEIS + KI_HINWEIS_IDEE
    return KI_HINWEIS


# ============================================================
# Anhaenge erkennen (Absichtserklaerungen, Partnerbriefe, Scans)
# ============================================================
# Anhaenge zu einem Antrag (Letter of Intent, Unterstuetzungsschreiben ...)
# tragen Briefkopf, Logo und Unterschrift des Partners. Namen darin werden
# ersetzt, aber Briefkopf und Unterschrift verraten oft trotzdem, wer es
# ist. Deshalb schlaegt das Programm vor, solche Seiten ganz herauszunehmen.
# Erkennung nach festen Regeln (Ueberschrift oben auf der Seite), nicht per KI.

ANHANG_ARTEN = (
    (r"letter\s+of\s+intent|\bLOI\b|absichtserkl", "Absichtserklärung"),
    (r"letter\s+of\s+(support|interest|recommendation)|interessens?bekundung|"
     r"unterst(ü|ue)tzungs(schreiben|erkl)", "Unterstützungsschreiben"),
    (r"kooperations(erkl|vereinbarung|zusage|vertrag|bereitschaft)|"
     r"absichts(vereinbarung|bekundung)|memorandum\s+of\s+understanding", "Kooperationserklärung"),
    (r"empfehlungsschreiben|referenzschreiben|gutachterliche\s+stellungnahme", "Empfehlungsschreiben"),
    (r"^\s*(anlage|anhang)\b\s*[\dIVX]*\s*[:.\-–]?", "Anlage"),
)
_ANREDE = re.compile(r"sehr\s+geehrte|\bdear\b|liebe[rs]?\s", re.IGNORECASE)
_GRUSS = re.compile(r"(mit\s+)?freundliche[nm]?\s+gr(ü|ue)(ß|ss)|beste\s+gr(ü|ue)(ß|ss)|"
                    r"\bregards\b|\bsincerely\b|unterschrift|\bgez\.", re.IGNORECASE)
# So viele Zeilen oben auf der Seite gelten als Ueberschrift/Briefkopf.
ANHANG_KOPF_ZEILEN = 8


# Kleine Woerter, die einen Satz im Fliesstext verraten (keine Ueberschrift)
_SATZ_WOERTER = re.compile(r"\b(liegen|liegt|lagen|werden|wird|wurde|wurden|haben|hat|hatte|sind|ist|"
                           r"war|waren|kann|koennen|können|soll|sollen|we|have|has|is|are|was|were)\b",
                           re.IGNORECASE)
_BETREFF = re.compile(r"^(betreff|betr\.|subject|re|thema)\s*:\s*", re.IGNORECASE)


def _anhang_art(text):
    """Art des Anhangs nach der Ueberschrift oben auf der Seite: Das
    Stichwort muss eine Zeile beginnen (evtl. nach "Betreff:"), und die Zeile
    muss kurz sein -- ein Satz im Fliesstext ("Absichtserklaerungen liegen
    von drei Partnern vor und werden ...") zaehlt nicht."""
    zeilen = [z.strip() for z in text.splitlines() if z.strip()][:ANHANG_KOPF_ZEILEN]
    for muster, art in ANHANG_ARTEN:
        for z in zeilen:
            z = _BETREFF.sub("", z)
            if len(z.split()) <= 10 and not _SATZ_WOERTER.search(z) and re.match(r"\W*(" + muster + ")", z, re.IGNORECASE):
                return art
    if _ANREDE.search(text) and _GRUSS.search(text):
        return "Brief / Partnerzuschrift"
    return None


def erkenne_anhaenge(seiten_texte, scan_seiten=()):
    """Seiten, die wie ein Anhang aussehen. seiten_texte: Text je Seite (ab 0),
    scan_seiten: Nummern eingescannter Seiten. Gibt eine Liste von dicts
    zurueck: {"seiten": [nr, ...], "art": str, "vorschau": str,
    "vorschlag": bool}. vorschlag=True heisst: Haken ist vorab gesetzt
    ("im Zweifel raus"). Nur eine allgemeine Ueberschrift ("Anlage 3") ohne
    Gruss/Unterschrift wird bloss angeboten -- das kann auch der Lebenslauf
    oder der Finanzplan sein."""
    scan_seiten = set(scan_seiten)
    gesamt = len(seiten_texte)
    # Ist die Haelfte oder mehr eingescannt, ist es der Antrag selbst.
    scans_sind_anhang = gesamt > 1 and len(scan_seiten) < gesamt / 2
    ergebnis = []
    for nr, text in enumerate(seiten_texte):
        art = _anhang_art(text)
        if nr == 0 and gesamt > 1 and art in ("Brief / Partnerzuschrift", "Anlage"):
            art = None   # erste Seite: Anschreiben/Deckblatt des Antrags selbst
        vorige = ergebnis[-1] if ergebnis and ergebnis[-1]["seiten"][-1] == nr - 1 else None
        if art is None and nr in scan_seiten and scans_sind_anhang:
            art = "eingescannte Seite"
        if art is None and vorige is not None and vorige["art"] != "Anlage" \
                and _GRUSS.search(text) and not _ANREDE.search(text):
            vorige["seiten"].append(nr)   # zweite Seite eines Briefs
            vorige["vorschlag"] = True
            continue
        if art is None:
            continue
        if vorige is not None and art == vorige["art"] == "eingescannte Seite":
            vorige["seiten"].append(nr)
            continue
        erste = next((z.strip() for z in text.splitlines() if z.strip()), "")
        ergebnis.append({"seiten": [nr], "art": art,
                         "vorschau": erste if len(erste) <= 70 else erste[:68] + "…",
                         "vorschlag": art != "Anlage" or bool(_GRUSS.search(text))})
    return ergebnis


def anhang_vermerk(art, anzahl_seiten=1):
    """Text, der an der Stelle einer herausgenommenen Seite steht. Enthaelt
    nur die Art, nie Inhalt der Seite."""
    seiten = "1 Seite" if anzahl_seiten == 1 else f"{anzahl_seiten} Seiten"
    return f"[Anlage entfernt: {art}, {seiten}]"
