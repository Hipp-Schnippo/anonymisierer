# -*- coding: utf-8 -*-
"""
anonymisierer_gui.py

Dokument-Anonymisierer -- Oberflaeche im CAU-Design (Herkunft: Maggy, das
IPR-Werkzeug des Technologietransfers; dort hiess er Vertrags-Anonymisierer).

Zweck: Dokumente (PDF, Word) lokal so aufbereiten, dass sie in eine externe
KI gegeben werden koennen: Namen, Firmen, Adressen usw. werden durch
Platzhalter ersetzt ([PERSON_1], [FIRMA_1] ...). Die Antwort der KI wird
anschliessend lokal zurueckuebersetzt. Die Zuordnung Platzhalter <-> Original
("Schluessel") verlaesst diesen Rechner nie.

Diese Datei ist nur die duenne Oberflaeche. Die Logik liegt in:
    anonymisierer_kern.py     Erkennen per Regel, Platzhalter, Schluessel, Kontrolle
    anonymisierer_llm.py      Namen finden ueber LM Studio (lokal)
    anonymisierer_docx.py     Word
    anonymisierer_pdf.py      PDF (inkl. Texterkennung fuer Scans)
    anonymisierer_dateien.py  Auswahl nach Dateiart

Voraussetzungen:
    pip install -r requirements.txt
    LM Studio installiert; Server und Modell startet/laedt das Programm selbst
    optional Tesseract-Sprachdaten (fuer eingescannte PDFs)

Start:
    python anonymisierer_gui.py

Barrierearmut: grosse Grundschrift, Schriftgroesse verstellbar, alle Farben
mit ausreichendem Kontrast (auch im dunklen Modus), nichts wird nur ueber
Farbe mitgeteilt, alle Schaltflaechen per Tastatur erreichbar, Meldungen in
einfacher Sprache. Grenze: CustomTkinter zeichnet seine Elemente selbst und
wird von Bildschirmleseprogrammen (NVDA, JAWS) kaum erkannt.
"""

import datetime
import json
import os
import queue
import subprocess
import sys
import threading
import traceback

# Bewusst KEIN pauschales "customtkinter fehlt" bei jedem ImportError (siehe
# CLAUDE.md, "Irrefuehrende Fehlermeldung"): der echte Fehler wird gezeigt.
try:
    import tkinter as tk
    from tkinter import filedialog, messagebox
except ImportError as fehler:
    print(f"tkinter konnte nicht geladen werden: {fehler}")
    sys.exit(1)
try:
    import customtkinter as ctk
except ImportError as fehler:
    print(f"customtkinter konnte nicht geladen werden: {fehler}\n"
          f"Installation: pip install customtkinter")
    sys.exit(1)

import anonymisierer_kern as kern
import anonymisierer_llm as llm
from anonymisierer_dateien import oeffne_dokument, lies_text, DATEITYPEN_DIALOG

# ============================================================
# CAU-Farbschema (wie in Maggy) -- jeweils (heller Modus, dunkler Modus)
# ============================================================
CAU_MAGENTA = "#9B0A7D"
CAU_MAGENTA_HOVER = "#7A0863"
CAU_MAGENTA_TINT = "#F5DCF1"
CAU_NEAR_BLACK = "#1A1A1A"
CAU_GREY = "#F2F2F2"

# Magenta als Schriftfarbe ist nur auf hellem Grund gut lesbar (7,7:1). Auf
# dunklem Grund faellt es mit 2,3:1 durch -- dort wird eine aufgehellte
# Variante verwendet. Alle Paare unten erfuellen WCAG AA (mind. 4,5:1);
# nachgerechnet in test_anonymisierer.py (KontrastTests).
FARBE_UEBERSCHRIFT = (CAU_MAGENTA, "#F2A6E3")
FARBE_TEXT = ("#1A1A1A", "#F2F2F2")
FARBE_HINWEIS = ("#4A4A4A", "#CFCFCF")
FARBE_RAHMEN = ("#C99BBF", "#8A5A80")
FARBE_GUT = ("#17642A", "#8FE0A2")
FARBE_WARNUNG = ("#8A4B00", "#FFC66B")
FARBE_FEHLER = ("#A3001E", "#FF9AA8")
FARBE_FOKUS = ("#1A1A1A", "#FFFFFF")
FARBE_AUS_FLAECHE = ("#6E6E6E", "#6E6E6E")     # deaktivierte gefuellte Schaltflaeche (weisse Schrift)
FARBE_AUS_RAHMEN = ("#6E6E6E", "#A8A8A8")      # deaktivierte Umriss-Schaltflaeche
SEITENLEISTE_TEXT = "#FFFFFF"
SEITENLEISTE_HINWEIS = "#D0D0D0"

# Versionsnummer: steht im Namen der zip am Release (exe-bauen.yml liest sie hier aus).
VERSION = "1.6"

SCHRIFT = 14          # Grundgroesse; ueber "Schrift groesser/kleiner" skalierbar
SCHRIFT_KLEIN = 13
SCHRIFT_TITEL = 17


def programm_ordner():
    # sys.executable bei eingefrorener exe: __file__ zeigt dort in ein
    # temporaeres Verzeichnis, Einstellungen/Schluessel waeren nach dem
    # Beenden weg.
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def daten_ordner():
    """Wo Schluessel, Einstellungen und Fehlerprotokoll liegen.

    Als exe unter Windows: immer im persoenlichen Ordner
    %LOCALAPPDATA%\\Anonymisierer -- unabhaengig davon, wo die exe liegt.
    Grund: Wird die exe von einem gemeinsamen Netzlaufwerk gestartet, laegen
    sonst die Schluessel ALLER Kolleginnen in einem gemeinsamen Ordner (und
    Schreibrechte fehlen dort oft). Als Python-Skript: neben dem Skript."""
    if getattr(sys, "frozen", False) and sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        ordner = os.path.join(os.environ["LOCALAPPDATA"], "Anonymisierer")
        os.makedirs(ordner, exist_ok=True)
        return ordner
    return programm_ordner()


def ressource(name):
    """Mitgelieferte Datei (Programmsymbol). In der PyInstaller-exe liegen
    solche Dateien im Unterordner _internal (sys._MEIPASS)."""
    basis = getattr(sys, "_MEIPASS", programm_ordner())
    return os.path.join(basis, name)


CONFIG_FILE = os.path.join(daten_ordner(), "anonymisierer_config.json")
SCHLUESSEL_ORDNER = os.path.join(daten_ordner(), "schluessel")


def lade_config():
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def speichere_config(aenderungen):
    aktuell = lade_config()
    aktuell.update(aenderungen)
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(aktuell, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def schreibe_fehlerprotokoll(details):
    """Technische Fehlerdetails in eine Datei neben dem Programm. Die exe ist
    ein Fensterprogramm ohne Konsole -- ohne diese Datei waeren die Details
    fuer die Fehlersuche verloren. Enthaelt nur Programmmeldungen, keinen
    Dokumenttext."""
    try:
        with open(os.path.join(daten_ordner(), "anonymisierer_fehler.log"), "a", encoding="utf-8") as f:
            f.write(f"--- {datetime.datetime.now().isoformat(timespec='seconds')} ---\n{details}\n")
    except Exception:
        pass


def oeffne_im_dateimanager(pfad, datei=None):
    """Oeffnet den Ordner ``pfad`` im Dateimanager. Mit ``datei`` wird unter
    Windows die Datei darin markiert. Gibt False zurueck, wenn es nicht ging.

    Der Dateidialog liefert unter Windows Pfade mit "/" (C:/Users/...); damit
    oeffnete os.startfile den Ordner nicht zuverlaessig. Deshalb erst
    normalisieren (Backslashes) und den Explorer direkt aufrufen."""
    pfad = os.path.normpath(os.path.abspath(pfad))
    try:
        if sys.platform == "win32":
            if datei and os.path.exists(datei):
                ziel = os.path.normpath(os.path.abspath(datei))
                # explorer.exe meldet auch bei Erfolg Rueckgabewert 1: nicht pruefen
                subprocess.Popen(f'explorer /select,"{ziel}"')
            else:
                os.startfile(pfad)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", pfad])
        else:
            subprocess.Popen(["xdg-open", pfad])
        return True
    except Exception:
        schreibe_fehlerprotokoll(traceback.format_exc())
        return False


HILFE_TEXT = """\
WOZU DIENT DIESES PROGRAMM?

Sie möchten ein Dokument (Antrag, Finanzplan, Vertrag, Brief …) von einer KI im Internet \
prüfen oder zusammenfassen lassen. Das Dokument enthält aber Namen, Firmen und Adressen, \
die nicht nach außen dürfen.

Dieses Programm ersetzt solche Angaben durch Platzhalter, zum Beispiel:
    Dr. Max Mustermann  →  [PERSON_1]
    Muster GmbH         →  [FIRMA_1]

Die Liste, welcher Platzhalter für welche Angabe steht, heißt „Schlüssel“. \
Der Schlüssel bleibt auf diesem Rechner. Mit ihm setzt das Programm später die \
echten Angaben wieder in die Antwort der KI ein.


SO GEHT ES

1. Reiter „Anonymisieren“: Dokument auswählen (PDF, Word oder Excel).
2. „Dokument prüfen“ anklicken. Das Programm sucht nach Namen und anderen Angaben. \
Das kann einige Minuten dauern, bei einem langen Antrag mit Häkchen „Geschäftsidee“ \
deutlich länger (die lokale KI liest ihn dann zweimal).
3. Die Liste durchsehen. Häkchen entfernen, wenn etwas stehen bleiben soll. \
Fehlt etwas? Unten eintragen und „Hinzufügen“ anklicken. Ganz oben stehen \
Seiten, die wie ein Anhang aussehen (Absichtserklärung, Letter of Intent, \
Partnerbrief, eingescannte Seite). Mit Häkchen wird die ganze Seite \
herausgenommen, weil Briefkopf, Logo und Unterschrift den Partner auch ohne \
Namen verraten.
4. „Anonymisierte Datei erstellen“ anklicken. Die neue Datei liegt neben dem \
Original und hat „_anonym“ im Namen. Steht ein ersetzter Name im Dateinamen, \
steht dort auch der Platzhalter. Namen, die nur im Dateinamen vorkommen, \
findet das Programm nicht: Datei im Zweifel vorher umbenennen.
5. Die anonymisierte Datei in die KI geben. Tipp: mit „Hinweis für die KI kopieren“ \
einen kurzen Text holen und der KI mitgeben. Dann lässt sie die Platzhalter unverändert.
6. Reiter „Zurückübersetzen“: Antwort der KI einfügen und „Zurückübersetzen“ \
anklicken. Die Platzhalter werden wieder zu den echten Angaben.


WICHTIG ZU WISSEN

• Bitte immer selbst kontrollieren. Das Programm und die lokale KI finden nicht \
jede Angabe. Schauen Sie die anonymisierte Datei durch, bevor Sie sie weitergeben.

• Der Inhalt des Dokuments bleibt lesbar. Ersetzt werden Namen und Kennungen. \
Für Anträge (z. B. EXIST, Gründungsstipendium) gibt es zusätzlich das Häkchen \
„Geschäftsidee“, siehe unten.

• Der Schlüssel ist genauso vertraulich wie das Dokument. Niemals hochladen oder \
weitergeben. Ohne Schlüssel kann die Antwort nicht zurückübersetzt werden.

• Bilder (Logos, Unterschriften, Stempel) werden entfernt, wenn das Häkchen \
„Bilder und Unterschriften entfernen“ gesetzt ist. Im PDF gilt das auch für \
Unterschriften und Logos, die als Zeichnung in der Datei stehen. Tabellen \
bleiben, ihr Text wird wie der übrige Text anonymisiert. Eingescannte Seiten werden per Texterkennung gelesen; das Scan-Bild \
wird immer entfernt.

• In PDF-Dateien wird die Schrift durch eine Standardschrift ersetzt. \
Der Aufbau der Seiten bleibt erhalten.

• Alte Word-Dateien (.doc) bitte zuerst in Word als .docx speichern, alte \
Excel-Dateien (.xls) als .xlsx.

• Liste „Immer ersetzen“ (links in der Seitenleiste): Begriffe, die in fast \
jedem Dokument vorkommen, z. B. die eigene Hochschule oder das Gründungszentrum. \
Sie werden immer ersetzt, auch wenn die lokale KI sie übersieht (das kommt vor: \
die KI findet nicht bei jedem Durchgang dasselbe). Vorbelegt mit CAU, ZfE und \
WTSH, änderbar unter „Liste bearbeiten …“.

• Mehrere Dateien zu einem Antrag (Vorhabenbeschreibung, Lebensläufe, \
Finanzplan): bei der zweiten und jeder weiteren Datei unter „Gehört das \
Dokument zu einem früheren?“ die erste auswählen. Dann haben gleiche Namen \
in allen Dateien den gleichen Platzhalter.


GESCHÄFTSIDEE IN ANTRÄGEN SCHÜTZEN

Mit dem Häkchen „Geschäftsidee“ sucht die lokale KI die Stellen, die verraten, \
wie Ihre Lösung genau funktioniert. Jede Stelle wird durch eine allgemeine \
Beschreibung ersetzt, zum Beispiel:
    mit Mikronadeln aus Chitosan den Laktatwert im Schweiß
    →  [IDEE_1: ohne Blutentnahme einen Stoffwechselwert]

So kann die KI im Internet Markt, Wettbewerb und Geschäftsmodell bewerten, \
erfährt aber nicht die eigentliche Idee. Branche, Zielgruppe, Preise und \
Marktzahlen bleiben lesbar. Bekannte Wettbewerber stehen in der Liste ohne \
Häkchen und bleiben deshalb lesbar. Selten genannte Firmen im Abschnitt \
Wettbewerb, oder die die KI mal als Wettbewerber, mal als Firma meldet, stehen \
ohne Häkchen da („Wettbewerber? bitte prüfen“). Zwischenüberschriften bleiben \
lesbar.

Wie viel verallgemeinert wird, wählen Sie unter „Schutz der Geschäftsidee“:
    vorsichtig   nur die Technik, viel Kontext bleibt
    ausgewogen   Technik und Alleinstellungsmerkmal (empfohlen)
    streng       auch die Produktbeschreibung, wenig Kontext

Stellen, die die lokale KI nur in Abschnitten wie Team, Markteintritt, \
Finanz- oder Mittelplanung findet, stehen ohne Häkchen in der Liste („nur \
Vorschlag“): Dort beschreibt ein Antrag selten, wie die Lösung funktioniert, \
und die Bewertung braucht diesen Text. Häkchen setzen, wenn eine solche Stelle \
doch etwas verrät.

In der Liste können Sie jede Beschreibung ändern. Bitte lesen Sie sie: Sie geht \
an die KI im Internet und darf selbst nichts verraten. Fehlt eine Stelle, \
markieren Sie sie im Dokument, kopieren Sie sie unten in das Feld und wählen Sie \
„Geschäftsidee (Kern)“. Nutzen Sie „Hinweis für die KI kopieren“: Dann weiß die \
KI, dass sie mit einer verallgemeinerten Idee arbeitet.


TASTATUR

Tab / Umschalt+Tab     zum nächsten / vorigen Feld
Eingabe oder Leertaste Schaltfläche auslösen, Häkchen setzen
Strg+1, Strg+2, Strg+3 Reiter wechseln
Strg+O                 Dokument auswählen
Strg+Plus / Strg+Minus Schrift größer / kleiner


TECHNIK

Alles läuft auf diesem Rechner. Die Namenserkennung nutzt LM Studio \
(Einstellung links). Beim Start lädt das Programm das Modell selbst; \
fehlt es noch, fragt es einmal, ob es heruntergeladen werden soll. Ersetzt und zurückübersetzt wird nach festen Regeln, \
nicht von einer KI – deshalb ist das Zurückübersetzen zuverlässig.
"""


class _AnonymisiererOberflaeche:
    """
    Die eigentliche Oberflaeche, als Mixin fuer das Hauptfenster
    (AnonymisiererApp). In Maggy lief sie zusaetzlich als Fenster innerhalb
    des Programms; dieses Repository enthaelt nur das eigenstaendige Programm.
    """

    def _binde(self, folge, funktion):
        self.bind_all(folge, funktion)

    def _init_oberflaeche(self):
        ctk.set_appearance_mode("light")   # immer hell, wie Maggy
        ctk.set_default_color_theme("blue")   # wird je Element auf CAU-Magenta ueberschrieben

        self._config = lade_config()
        # Einmal bestaetigte, nicht lokale KI-Adresse
        llm.lm_studio.gib_frei(self._config.get("lm_studio_freigabe"))
        self._skalierung = float(self._config.get("anonymisierer_skalierung", 1.0))
        ctk.set_widget_scaling(self._skalierung)

        self.title("Dokument-Anonymisierer – CAU")
        symbol = ressource("anonymisierer.ico")
        if sys.platform == "win32" and os.path.exists(symbol):
            try:
                self.iconbitmap(symbol)
            except tk.TclError:
                pass
        self.geometry("1240x800")
        self.minsize(1040, 640)

        self._aufgaben = queue.Queue()   # Arbeits-Threads -> Oberflaeche
        self._abbruch = threading.Event()
        self._beschaeftigt = False

        self._dokument = None            # geoeffnetes Dokument
        self._eintraege = []             # Vorschlagsliste
        self._zeilen = []                # Widgets der Vorschlagsliste
        self._ausgabe_pfad = None
        self._schluessel_liste = []      # [(pfad, anzeige)]
        self._rueck_schluessel_pfad = None

        self.f_normal = ctk.CTkFont(size=SCHRIFT)
        self.f_fett = ctk.CTkFont(size=SCHRIFT, weight="bold")
        self.f_klein = ctk.CTkFont(size=SCHRIFT_KLEIN)
        self.f_titel = ctk.CTkFont(size=SCHRIFT_TITEL, weight="bold")
        self.f_fest = ctk.CTkFont(family="Consolas", size=SCHRIFT)

        self._baue_seitenleiste()
        self._baue_statuszeile()
        self._baue_reiter()
        self._lade_schluessel_liste()

        self._binde("<Control-Key-1>", lambda e: self.reiter.set(self.REITER[0]))
        self._binde("<Control-Key-2>", lambda e: self.reiter.set(self.REITER[1]))
        self._binde("<Control-Key-3>", lambda e: self.reiter.set(self.REITER[2]))
        self._binde("<Control-o>", lambda e: self._datei_waehlen())
        self._binde("<Control-plus>", lambda e: self._schrift_aendern(+0.1))
        self._binde("<Control-minus>", lambda e: self._schrift_aendern(-0.1))

        self.after(100, self._arbeite_aufgaben_ab)
        self.after(300, self._passe_fenster_an)
        self.after(500, self._modell_beim_start_laden)

    def _passe_fenster_an(self):
        """Auf kleinen Bildschirmen oder bei hoher Windows-Skalierung (150 %)
        waere das Fenster groesser als der Bildschirm -- dann maximieren."""
        try:
            if (self.winfo_height() > self.winfo_screenheight() - 80
                    or self.winfo_width() > self.winfo_screenwidth() - 20):
                self.state("zoomed")
        except tk.TclError:
            pass

    # ============================================================
    # Bausteine
    # ============================================================

    def _knopf(self, eltern, text, befehl, art="haupt", state="normal", **kw):
        """Schaltflaeche in einer von vier Arten -- ueberall gleich, damit
        man die wichtigste Aktion eines Schritts sofort erkennt."""
        if art == "haupt":
            farben = dict(fg_color=CAU_MAGENTA, hover_color=CAU_MAGENTA_HOVER, text_color="#FFFFFF",
                          border_color=CAU_MAGENTA)
        elif art == "stopp":
            farben = dict(fg_color="#A3001E", hover_color="#7A0016", text_color="#FFFFFF",
                          border_color="#A3001E")
        elif art == "leiste":      # auf der dunklen Seitenleiste
            farben = dict(fg_color="transparent", hover_color="#3A3A3A", text_color="#FFFFFF",
                          border_color="#FFFFFF")
        else:
            farben = dict(fg_color="transparent", hover_color=(CAU_MAGENTA_TINT, "#4A2A44"),
                          text_color=FARBE_UEBERSCHRIFT, border_color=FARBE_UEBERSCHRIFT)
        kw.setdefault("height", 38)
        knopf = ctk.CTkButton(eltern, text=text, command=befehl, font=self.f_fett,
                              border_width=2, **farben, **kw)
        # Deaktiviert = grau statt Magenta. CustomTkinter aendert von sich aus
        # nur die Schriftfarbe; grauer Text auf Magenta waere kaum lesbar und
        # der Zustand nur an der Farbe der Schrift zu erkennen.
        gefuellt = art in ("haupt", "stopp")
        knopf._stil_normal = farben
        knopf._stil_aus = (dict(fg_color=FARBE_AUS_FLAECHE, border_color=FARBE_AUS_FLAECHE,
                                text_color_disabled="#FFFFFF") if gefuellt else
                           dict(fg_color="transparent", border_color=FARBE_AUS_RAHMEN,
                                text_color_disabled=FARBE_AUS_RAHMEN))
        self._tastaturbedienbar(knopf, knopf.invoke, rahmen=lambda: (
            knopf._stil_normal if str(knopf.cget("state")) != "disabled" else knopf._stil_aus)["border_color"],
            fokus_rahmen="#FFFFFF" if art == "leiste" else FARBE_FOKUS)
        if state != "normal":
            self._aktiv(knopf, False)
        return knopf

    def _aktiv(self, knopf, an):
        """Schaltflaeche ein-/ausschalten (statt knopf.configure(state=...))."""
        stil = knopf._stil_normal if an else knopf._stil_aus
        knopf.configure(state="normal" if an else "disabled",
                        **{k: v for k, v in stil.items() if k != "hover_color"})

    def _tastaturbedienbar(self, widget, ausloesen, rahmen=None, fokus_rahmen=FARBE_FOKUS):
        """CustomTkinter-Schaltflaechen sind von Haus aus nicht per Tabulator
        erreichbar. Hier nachgeruestet: Fokus annehmen, Eingabe/Leertaste
        loest aus, sichtbarer Fokusrahmen. Greift auf ein internes Attribut
        (_canvas) zu -- deshalb abgesichert: schlaegt es in einer kuenftigen
        Version fehl, funktioniert alles weiter, nur ohne Tastaturfokus.

        rahmen: Funktion, die die Rahmenfarbe im Ruhezustand liefert (None =
        kein Fokusrahmen moeglich, z.B. Auswahlmenue)."""
        try:
            flaeche = widget._canvas
            flaeche.configure(takefocus=1)

            def taste(_):
                if str(widget.cget("state")) != "disabled":
                    ausloesen()
                return "break"

            flaeche.bind("<Return>", taste)
            flaeche.bind("<space>", taste)
            if rahmen is not None:
                flaeche.bind("<FocusIn>", lambda e: widget.configure(border_color=fokus_rahmen), add="+")
                flaeche.bind("<FocusOut>", lambda e: widget.configure(border_color=rahmen()), add="+")
        except Exception:
            pass

    def _haken(self, eltern, text, wert=True, befehl=None, **kw):
        var = ctk.BooleanVar(value=wert)
        haken = ctk.CTkCheckBox(eltern, text=text, variable=var, font=self.f_normal, command=befehl,
                                fg_color=CAU_MAGENTA, hover_color=CAU_MAGENTA_HOVER,
                                border_color=("#4A4A4A", "#CFCFCF"), text_color=FARBE_TEXT,
                                checkmark_color="#FFFFFF", **kw)
        self._tastaturbedienbar(haken, haken.toggle, rahmen=lambda: ("#4A4A4A", "#CFCFCF"))
        return haken, var

    def _auswahl(self, eltern, werte, befehl=None, breite=220):
        menue = ctk.CTkOptionMenu(eltern, values=werte, command=befehl, width=breite, height=34,
                                  font=self.f_normal, dropdown_font=self.f_normal,
                                  fg_color=CAU_MAGENTA, button_color=CAU_MAGENTA_HOVER,
                                  button_hover_color="#5C064A", text_color="#FFFFFF",
                                  dynamic_resizing=False)
        oeffnen = getattr(menue, "_open_dropdown_menu", None)
        if oeffnen:
            self._tastaturbedienbar(menue, oeffnen)
        return menue

    def _kasten(self, eltern, titel, erklaerung=None, **pack):
        kasten = ctk.CTkFrame(eltern, border_width=2, border_color=FARBE_RAHMEN)
        kasten.pack(fill="x", pady=(0, 10), **pack)
        ctk.CTkLabel(kasten, text=titel, font=self.f_titel, text_color=FARBE_UEBERSCHRIFT,
                     anchor="w").pack(fill="x", padx=14, pady=(10, 2))
        if erklaerung:
            self._umbruch(ctk.CTkLabel(kasten, text=erklaerung, font=self.f_klein, text_color=FARBE_HINWEIS,
                                       anchor="w", justify="left")).pack(fill="x", padx=14, pady=(0, 6))
        return kasten

    def _umbruch(self, label, abzug=40):
        """Laesst einen Text immer an der tatsaechlichen Breite umbrechen --
        auch bei vergroesserter Schrift oder schmalem Fenster. (Eine feste
        Umbruchbreite wuerde den Text dann am Rand abschneiden.)

        Gemessen wird der UMGEBENDE Rahmen, nicht der Text selbst: dessen
        Breite haengt vom Umbruch ab, das ergaebe eine Endlosschleife.
        abzug: Platz fuer Raender und Nachbarelemente in derselben Zeile."""
        def anpassen(ereignis):
            try:
                faktor = label._get_widget_scaling()   # Schriftgroesse x Windows-Skalierung
            except Exception:
                faktor = self._skalierung
            breite = max(120, int(ereignis.width / faktor) - abzug)
            if abs(breite - getattr(label, "_umbruch_breite", 0)) > 10:
                label._umbruch_breite = breite
                label.configure(wraplength=breite)
        label.master.bind("<Configure>", anpassen, add="+")
        return label

    def _zeile(self, eltern, **pack):
        zeile = ctk.CTkFrame(eltern, fg_color="transparent")
        pack.setdefault("pady", (0, 10))
        zeile.pack(fill="x", padx=14, **pack)
        return zeile

    # ============================================================
    # Seitenleiste
    # ============================================================

    def _baue_seitenleiste(self):
        leiste = ctk.CTkFrame(self, width=290, corner_radius=0, fg_color=CAU_NEAR_BLACK)
        leiste.pack(side="left", fill="y")
        leiste.pack_propagate(False)

        # Titel weiss auf Magenta (7,7:1) statt Magenta auf Schwarz (2,3:1).
        kopf = ctk.CTkFrame(leiste, corner_radius=0, fg_color=CAU_MAGENTA)
        kopf.pack(fill="x")
        ctk.CTkLabel(kopf, text="Anonymisierer", font=ctk.CTkFont(size=26, weight="bold"),
                     text_color="#FFFFFF").pack(pady=(20, 0), padx=20, anchor="w")
        ctk.CTkLabel(kopf, text="Dokumente für KI vorbereiten\nCAU Kiel",
                     font=self.f_klein, text_color="#FFFFFF", justify="left").pack(pady=(0, 18), padx=20, anchor="w")

        def abschnitt(text):
            ctk.CTkLabel(leiste, text=text, font=ctk.CTkFont(size=SCHRIFT_KLEIN, weight="bold"),
                         text_color=SEITENLEISTE_TEXT).pack(padx=20, pady=(18, 2), anchor="w")

        abschnitt("LM STUDIO (lokale KI)")
        ctk.CTkLabel(leiste, text="Findet Namen im Dokument.\nLäuft auf diesem Rechner.",
                     font=self.f_klein, text_color=SEITENLEISTE_HINWEIS, justify="left").pack(padx=20, anchor="w")
        self.lm_url = ctk.CTkEntry(leiste, font=self.f_klein, height=34, placeholder_text=llm.STANDARD_URL)
        self.lm_url.pack(padx=20, pady=(6, 4), fill="x")
        self.lm_url.insert(0, self._config.get("lm_studio_url", llm.STANDARD_URL))
        self.lm_modell = ctk.CTkEntry(leiste, font=self.f_klein, height=34,
                                      placeholder_text=f"leer = {llm.lm_studio.STANDARD_MODELL}")
        self.lm_modell.pack(padx=20, pady=(0, 6), fill="x")
        # Modellname sichtbar vorbelegt (statt leerem Feld mit Platzhalter),
        # damit klar ist, welches Modell beim Start geladen wird.
        self.lm_modell.insert(0, self._config.get("lm_studio_model") or llm.lm_studio.STANDARD_MODELL)
        self._knopf(leiste, "Verbindung prüfen", self._verbindung_pruefen, art="leiste").pack(padx=20, fill="x")
        self.lm_status = self._umbruch(ctk.CTkLabel(leiste, text="", font=self.f_klein,
                                                    text_color=SEITENLEISTE_TEXT, justify="left", anchor="w"))
        self.lm_status.pack(padx=20, pady=(6, 0), fill="x")

        abschnitt("IMMER ERSETZEN")
        ctk.CTkLabel(leiste, text="Begriffe, die in jedem Dokument\nersetzt werden (z. B. Hochschule).",
                     font=self.f_klein, text_color=SEITENLEISTE_HINWEIS, justify="left").pack(padx=20, anchor="w")
        self._knopf(leiste, "Liste bearbeiten …", self._liste_bearbeiten,
                    art="leiste").pack(padx=20, pady=(6, 0), fill="x")

        abschnitt("SCHRIFTGRÖSSE")
        zeile = ctk.CTkFrame(leiste, fg_color="transparent")
        zeile.pack(padx=20, fill="x")
        self._knopf(zeile, "A −  kleiner", lambda: self._schrift_aendern(-0.1), art="leiste",
                    width=118).pack(side="left")
        self._knopf(zeile, "A +  größer", lambda: self._schrift_aendern(+0.1), art="leiste",
                    width=118).pack(side="right")

        abschnitt("SCHLÜSSEL")
        ctk.CTkLabel(leiste, text="Die Schlüssel liegen nur auf\ndiesem Rechner.",
                     font=self.f_klein, text_color=SEITENLEISTE_HINWEIS, justify="left").pack(padx=20, anchor="w")
        self._knopf(leiste, "Schlüssel-Ordner öffnen", self._schluessel_ordner_oeffnen,
                    art="leiste").pack(padx=20, pady=(6, 0), fill="x")

        ctk.CTkLabel(leiste, text="Läuft komplett lokal.\nNichts verlässt diesen Rechner.",
                     font=self.f_klein, text_color=SEITENLEISTE_HINWEIS,
                     justify="left").pack(side="bottom", pady=20, padx=20, anchor="w")

    def _baue_statuszeile(self):
        """Immer sichtbare Zeile am unteren Rand: was gerade passiert bzw.
        was als Naechstes zu tun ist. Symbol + Text, nie nur Farbe."""
        rahmen = ctk.CTkFrame(self, corner_radius=0, fg_color=("#E6E6E6", "#333333"))
        rahmen.pack(side="bottom", fill="x")
        self.status = self._umbruch(ctk.CTkLabel(rahmen, text="", font=self.f_fett, text_color=FARBE_TEXT,
                                                 anchor="w", justify="left"))
        self.status.pack(fill="x", padx=16, pady=10)
        self._melde("Bereit. Bitte zuerst ein Dokument auswählen.")

    def _melde(self, text, art="info"):
        symbol, farbe = {"info": ("ℹ", FARBE_TEXT), "gut": ("✓", FARBE_GUT),
                         "warnung": ("⚠", FARBE_WARNUNG), "fehler": ("✖", FARBE_FEHLER),
                         "arbeit": ("⏳", FARBE_TEXT)}[art]
        self.status.configure(text=f"{symbol}  {text}", text_color=farbe)

    # ============================================================
    # Reiter
    # ============================================================

    REITER = ("1 · Anonymisieren", "2 · Zurückübersetzen", "Hilfe")

    def _baue_reiter(self):
        self.reiter = ctk.CTkTabview(self, fg_color="transparent",
                                     segmented_button_selected_color=CAU_MAGENTA,
                                     segmented_button_selected_hover_color=CAU_MAGENTA_HOVER,
                                     segmented_button_unselected_color=("#5A5A5A", "#4A4A4A"),
                                     segmented_button_unselected_hover_color=("#3F3F3F", "#606060"),
                                     text_color="#FFFFFF")
        self.reiter.pack(side="left", fill="both", expand=True, padx=16, pady=(8, 8))
        try:
            self.reiter._segmented_button.configure(font=self.f_fett, height=38)
        except Exception:
            pass
        for name in self.REITER:
            self.reiter.add(name)
        self._baue_reiter_anonymisieren(self.reiter.tab(self.REITER[0]))
        self._baue_reiter_zurueck(self.reiter.tab(self.REITER[1]))
        self._baue_reiter_hilfe(self.reiter.tab(self.REITER[2]))

    # ---------- Reiter 1: Anonymisieren ----------

    def _baue_reiter_anonymisieren(self, flaeche):
        """Drei Seiten nacheinander statt alles auf einmal: (1) Dokument und
        Auswahl, (2) Vorschlagsliste, (3) Ergebnis. So bleibt jede Seite
        uebersichtlich, die Liste bekommt die ganze Flaeche, und alles passt
        auch auf kleine Bildschirme oder bei vergroesserter Schrift."""
        self.lbl_schritt = ctk.CTkLabel(flaeche, text="", font=self.f_fett, text_color=FARBE_TEXT, anchor="w")
        self.lbl_schritt.pack(fill="x", pady=(0, 6))
        self._seiten = [ctk.CTkFrame(flaeche, fg_color="transparent") for _ in range(3)]
        self._baue_seite_auswahl(self._seiten[0])
        self._baue_seite_liste(self._seiten[1])
        self._baue_seite_ergebnis(self._seiten[2])
        self._zeige_seite(0)

    KEINE_DATEI = "Noch keine Datei ausgewählt (PDF oder Word)."
    SEITEN_TITEL = ("Dokument auswählen", "Vorschläge prüfen", "Fertig")

    def _zeige_seite(self, nr):
        for seite in self._seiten:
            seite.pack_forget()
        self._seiten[nr].pack(fill="both", expand=True)
        self._seite = nr
        self.lbl_schritt.configure(text=f"Schritt {nr + 1} von 3  ·  {self.SEITEN_TITEL[nr]}")

    def _baue_seite_auswahl(self, seite):
        # Aktionszeile zuerst an den unteren Rand: bleibt auch bei kleinem
        # Fenster oder grosser Schrift immer vollstaendig sichtbar (wie auf
        # den beiden anderen Seiten).
        z = ctk.CTkFrame(seite, fg_color="transparent")
        z.pack(side="bottom", fill="x", pady=(10, 0))
        self.btn_pruefen = self._knopf(z, "Dokument prüfen  ›", self._pruefen, width=220, height=44)
        self.btn_pruefen.pack(side="left")
        self.btn_abbruch = self._knopf(z, "Abbrechen", self._abbrechen, art="stopp", width=130,
                                       height=44, state="disabled")
        self.btn_abbruch.pack(side="left", padx=10)
        self.fortschritt = ctk.CTkProgressBar(z, progress_color=CAU_MAGENTA, height=14,
                                              fg_color=("#C8C8C8", "#555555"))
        self.fortschritt.set(0)
        self.btn_zur_liste = self._knopf(z, "Zur Liste  ›", lambda: self._zeige_seite(1),
                                         art="neben", width=140, height=44, state="disabled")
        self.btn_zur_liste.pack(side="right", padx=(10, 0))
        self.fortschritt.pack(side="left", fill="x", expand=True, padx=(6, 0))

        k1 = self._kasten(seite, "Welches Dokument?")
        z = self._zeile(k1)
        self.btn_datei = self._knopf(z, "Datei auswählen …", self._datei_waehlen, width=200)
        self.btn_datei.pack(side="left")
        self.lbl_datei = self._umbruch(ctk.CTkLabel(z, text=self.KEINE_DATEI, font=self.f_normal,
                                                    text_color=FARBE_TEXT, anchor="w", justify="left"),
                                       abzug=240)
        self.lbl_datei.pack(side="left", padx=12, fill="x", expand=True)

        k2 = self._kasten(seite, "Was soll ersetzt werden?")
        gitter = ctk.CTkFrame(k2, fg_color="transparent")
        gitter.pack(fill="x", padx=14, pady=(0, 12))
        self._kategorien = []
        for i, (name, typen, an) in enumerate(kern.KATEGORIEN):
            haken, var = self._haken(gitter, name, an)
            haken.grid(row=i // 2, column=i % 2, sticky="w", padx=(0, 30), pady=5)
            self._kategorien.append((typen, var))
        # Zwei Spalten statt drei: passt auch bei vergroesserter Schrift.
        haken, self.var_bilder = self._haken(gitter, "Bilder und Unterschriften entfernen (Logos, Stempel)", True)
        haken.grid(row=len(kern.KATEGORIEN) // 2, column=len(kern.KATEGORIEN) % 2, sticky="w",
                   padx=(0, 30), pady=5)

        # Schutzstufe fuer die Geschaeftsidee (Antraege): wie viel der Idee
        # verallgemeinert wird. Abwaegung Schutz gegen Kontext fuer die Bewertung.
        z = self._zeile(k2, pady=(0, 12))
        ctk.CTkLabel(z, text="Schutz der Geschäftsidee:", font=self.f_normal,
                     text_color=FARBE_TEXT).pack(side="left")
        stufe = self._config.get("idee_stufe", llm.IDEE_STANDARD_STUFE)
        self.menue_idee_stufe = self._auswahl(z, list(self.IDEE_STUFEN_ANZEIGE.values()),
                                              befehl=self._idee_stufe_gewaehlt, breite=200)
        self.menue_idee_stufe.set(self.IDEE_STUFEN_ANZEIGE.get(stufe, self.IDEE_STUFEN_ANZEIGE["ausgewogen"]))
        self.menue_idee_stufe.pack(side="left", padx=10)
        self.lbl_idee_stufe = self._umbruch(ctk.CTkLabel(z, text="", font=self.f_klein,
                                                         text_color=FARBE_HINWEIS, anchor="w",
                                                         justify="left"), abzug=480)
        self.lbl_idee_stufe.pack(side="left", fill="x", expand=True)
        self._idee_stufe_gewaehlt(self.menue_idee_stufe.get())

        k3 = self._kasten(seite, "Gehört das Dokument zu einem früheren?",
                          "Nur nötig bei mehreren Dateien zum selben Vorgang (z. B. Antrag und Anlage): "
                          "Dann bekommen gleiche Namen die gleichen Platzhalter.")
        z = self._zeile(k3)
        self.menue_vorgang = self._auswahl(z, [self.NEUER_SCHLUESSEL], breite=460)
        self.menue_vorgang.pack(side="left")

    def _baue_seite_liste(self, seite):
        self.lbl_liste = self._umbruch(ctk.CTkLabel(seite, text="", font=self.f_normal, text_color=FARBE_HINWEIS,
                                                    anchor="w", justify="left"))
        self.lbl_liste.pack(fill="x", pady=(0, 6))

        unten = ctk.CTkFrame(seite, fg_color="transparent")
        unten.pack(side="bottom", fill="x", pady=(10, 0))
        self._knopf(unten, "‹  Zurück", lambda: self._zeige_seite(0), art="neben",
                    width=130, height=44).pack(side="left")
        self.btn_erstellen = self._knopf(unten, "Anonymisierte Datei erstellen  ›", self._erstellen,
                                         width=320, height=44, state="disabled")
        self.btn_erstellen.pack(side="right")

        z = ctk.CTkFrame(seite, fg_color="transparent")
        z.pack(side="bottom", fill="x", pady=(8, 0))
        ctk.CTkLabel(z, text="Fehlt etwas?", font=self.f_fett, text_color=FARBE_TEXT).pack(side="left")
        self._knopf(z, "Keine", lambda: self._alle_setzen(False), art="neben", width=90).pack(side="right")
        self._knopf(z, "Alle", lambda: self._alle_setzen(True), art="neben", width=90).pack(side="right", padx=8)
        self._knopf(z, "Hinzufügen", self._begriff_hinzufuegen, art="neben", width=130).pack(side="right", padx=(0, 30))
        self.menue_neu_typ = self._auswahl(z, list(kern.TYPEN.values()), breite=230)
        self.menue_neu_typ.pack(side="right", padx=8)
        self.eingabe_neu = ctk.CTkEntry(z, font=self.f_normal, height=38,
                                        placeholder_text="Begriff genau wie im Dokument")
        self.eingabe_neu.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.eingabe_neu.bind("<Return>", lambda e: self._begriff_hinzufuegen())

        self.liste = ctk.CTkScrollableFrame(seite, fg_color=("#FFFFFF", "#1F1F1F"),
                                            border_width=2, border_color=FARBE_RAHMEN)
        self.liste.pack(fill="both", expand=True)

    def _baue_seite_ergebnis(self, seite):
        unten = ctk.CTkFrame(seite, fg_color="transparent")
        unten.pack(side="bottom", fill="x", pady=(10, 0))
        self._knopf(unten, "‹  Zurück zur Liste", lambda: self._zeige_seite(1), art="neben",
                    width=210, height=44).pack(side="left")
        self._knopf(unten, "Nächstes Dokument", self._naechstes_dokument, width=210, height=44).pack(side="right")

        z = ctk.CTkFrame(seite, fg_color="transparent")
        z.pack(side="bottom", fill="x", pady=(10, 0))
        self.btn_ordner = self._knopf(z, "Ordner mit der Datei öffnen", self._ausgabe_ordner_oeffnen,
                                      art="neben", width=260)
        self.btn_ordner.pack(side="left")
        self.btn_ki_hinweis = self._knopf(z, "Hinweis für die KI kopieren", self._ki_hinweis_kopieren,
                                          art="neben", width=260)
        self.btn_ki_hinweis.pack(side="left", padx=10)
        self.btn_text_kopieren = self._knopf(z, "Anonymisierten Text kopieren", self._anonymen_text_kopieren,
                                             art="neben", width=270)
        self.btn_text_kopieren.pack(side="left")

        self.ergebnis = ctk.CTkTextbox(seite, font=self.f_normal, wrap="word", border_width=2,
                                       border_color=FARBE_RAHMEN, text_color=FARBE_TEXT)
        self.ergebnis.pack(fill="both", expand=True)

    def _naechstes_dokument(self):
        self._datei_pfad = None
        self._dokument = None
        self._leere_liste()
        self.lbl_datei.configure(text=self.KEINE_DATEI)
        self._zeige_seite(0)
        self._melde("Bereit. Bitte ein Dokument auswählen.")

    NEUER_SCHLUESSEL = "– keinem (neues Dokument) –"

    # Schutzstufe Geschaeftsidee: interner Name -> Anzeige, dazu Erklaerung
    IDEE_STUFEN_ANZEIGE = {"vorsichtig": "vorsichtig", "ausgewogen": "ausgewogen", "streng": "streng"}
    IDEE_STUFEN_ERKLAERUNG = {
        "vorsichtig": "Nur die Technik (wie es funktioniert) wird verallgemeinert. Viel Kontext bleibt.",
        "ausgewogen": "Technik und Alleinstellungsmerkmal werden verallgemeinert. Markt, Zielgruppe "
                      "und Geschäftsmodell bleiben lesbar.",
        "streng": "Auch die Produktbeschreibung wird verallgemeinert. Bester Schutz, aber weniger "
                  "Kontext für die Bewertung.",
    }

    def _idee_stufe(self):
        anzeige = self.menue_idee_stufe.get()
        return next((k for k, v in self.IDEE_STUFEN_ANZEIGE.items() if v == anzeige),
                    llm.IDEE_STANDARD_STUFE)

    def _idee_stufe_gewaehlt(self, _anzeige=None):
        stufe = self._idee_stufe()
        self.lbl_idee_stufe.configure(text=self.IDEE_STUFEN_ERKLAERUNG.get(stufe, ""))
        speichere_config({"idee_stufe": stufe})

    # ---------- Reiter 2: Zurueckuebersetzen ----------

    def _baue_reiter_zurueck(self, flaeche):
        k1 = self._kasten(flaeche, "Schritt 1 · Zu welchem Dokument gehört die Antwort?",
                          "Das zuletzt anonymisierte Dokument ist vorausgewählt.")
        z = self._zeile(k1)
        self.menue_schluessel = self._auswahl(z, ["(noch kein Schlüssel vorhanden)"],
                                              befehl=self._rueck_schluessel_gewaehlt, breite=460)
        self.menue_schluessel.pack(side="left")
        self._knopf(z, "Andere Schlüsseldatei …", self._schluessel_datei_waehlen, art="neben",
                    width=220).pack(side="left", padx=10)

        # unten: Datei-Variante
        k3 = ctk.CTkFrame(flaeche, border_width=2, border_color=FARBE_RAHMEN)
        k3.pack(side="bottom", fill="x")
        ctk.CTkLabel(k3, text="Oder: eine ganze Datei zurückübersetzen", font=self.f_titel,
                     text_color=FARBE_UEBERSCHRIFT, anchor="w").pack(fill="x", padx=14, pady=(10, 2))
        self._umbruch(ctk.CTkLabel(k3, text="Für Word, PDF und Textdateien. Die neue Datei liegt neben der "
                                            "ausgewählten und hat „_original“ im Namen.",
                                   font=self.f_klein, text_color=FARBE_HINWEIS, anchor="w",
                                   justify="left")).pack(fill="x", padx=14, pady=(0, 6))
        z = self._zeile(k3, pady=(0, 12))
        self.btn_rueck_datei = self._knopf(z, "Datei auswählen und zurückübersetzen …",
                                           self._rueck_datei, art="neben", width=360)
        self.btn_rueck_datei.pack(side="left")

        k2 = ctk.CTkFrame(flaeche, border_width=2, border_color=FARBE_RAHMEN)
        k2.pack(fill="both", expand=True, pady=(0, 10))
        ctk.CTkLabel(k2, text="Schritt 2 · Antwort der KI einfügen und zurückübersetzen",
                     font=self.f_titel, text_color=FARBE_UEBERSCHRIFT, anchor="w").pack(fill="x", padx=14, pady=(10, 4))
        innen = ctk.CTkFrame(k2, fg_color="transparent")
        innen.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        innen.grid_columnconfigure(0, weight=1)
        innen.grid_columnconfigure(1, weight=1)
        innen.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(innen, text="Antwort der KI (mit Platzhaltern)", font=self.f_fett,
                     text_color=FARBE_TEXT, anchor="w").grid(row=0, column=0, sticky="w", pady=(0, 4))
        ctk.CTkLabel(innen, text="Ergebnis (mit echten Angaben)", font=self.f_fett,
                     text_color=FARBE_TEXT, anchor="w").grid(row=0, column=1, sticky="w", padx=(10, 0), pady=(0, 4))
        self.rueck_eingabe = ctk.CTkTextbox(innen, font=self.f_normal, wrap="word", border_width=1,
                                            border_color=FARBE_RAHMEN, text_color=FARBE_TEXT)
        self.rueck_eingabe.grid(row=1, column=0, sticky="nsew")
        self.rueck_ausgabe = ctk.CTkTextbox(innen, font=self.f_normal, wrap="word", border_width=1,
                                            border_color=FARBE_RAHMEN, text_color=FARBE_TEXT)
        self.rueck_ausgabe.grid(row=1, column=1, sticky="nsew", padx=(10, 0))
        self.rueck_ausgabe.configure(state="disabled")
        links = ctk.CTkFrame(innen, fg_color="transparent")
        links.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self._knopf(links, "Aus Zwischenablage einfügen", self._rueck_einfuegen, art="neben",
                    width=250).pack(side="left")
        self._knopf(links, "Zurückübersetzen", self._rueck_text, width=190).pack(side="left", padx=10)
        rechts = ctk.CTkFrame(innen, fg_color="transparent")
        rechts.grid(row=2, column=1, sticky="ew", padx=(10, 0), pady=(8, 0))
        self._knopf(rechts, "Ergebnis kopieren", self._rueck_kopieren, art="neben", width=180).pack(side="left")
        self._knopf(rechts, "Als Textdatei speichern …", self._rueck_speichern, art="neben",
                    width=240).pack(side="left", padx=10)

    def _baue_reiter_hilfe(self, flaeche):
        box = ctk.CTkTextbox(flaeche, font=self.f_normal, wrap="word", text_color=FARBE_TEXT,
                             border_width=2, border_color=FARBE_RAHMEN)
        box.pack(fill="both", expand=True)
        self._setze_text(box, HILFE_TEXT)

    # ============================================================
    # Hilfsfunktionen Oberflaeche
    # ============================================================

    def _setze_text(self, box, text):
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("1.0", text)
        box.configure(state="disabled")   # lesbar und markierbar, aber nicht versehentlich aenderbar

    def _in_zwischenablage(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)
        self.update()

    def _schrift_aendern(self, schritt):
        neu = round(min(1.6, max(0.8, self._skalierung + schritt)), 1)
        if neu == self._skalierung:
            return
        self._skalierung = neu
        ctk.set_widget_scaling(neu)
        speichere_config({"anonymisierer_skalierung": neu})
        self._melde(f"Schriftgröße: {int(round(neu * 100))} %")

    def _speichere_lm_einstellungen(self):
        speichere_config({"lm_studio_url": self.lm_url.get().strip(),
                          "lm_studio_model": self.lm_modell.get().strip()})

    def _liste_immer_ersetzen(self):
        """Zeilen der Liste "Immer ersetzen" (Standard: Hochschule, ZfE, WTSH)."""
        zeilen = self._config.get("immer_ersetzen")
        return list(zeilen) if isinstance(zeilen, list) else list(kern.IMMER_ERSETZEN_STANDARD)

    def _liste_bearbeiten(self):
        fenster = ctk.CTkToplevel(self)
        fenster.title("Immer ersetzen")
        fenster.geometry("620x520")
        fenster.transient(self)
        ctk.CTkLabel(fenster, text="Diese Begriffe werden in jedem Dokument ersetzt, in dem sie vorkommen – "
                                   "auch wenn die lokale KI sie übersieht. Ein Begriff pro Zeile; "
                                   "„Ort:“ oder „Person:“ davor legt die Art fest.",
                     font=self.f_klein, text_color=FARBE_TEXT, justify="left", wraplength=580,
                     anchor="w").pack(fill="x", padx=16, pady=(14, 6))
        feld = ctk.CTkTextbox(fenster, font=self.f_normal, wrap="none", border_width=1)
        feld.pack(fill="both", expand=True, padx=16)
        feld.insert("1.0", "\n".join(self._liste_immer_ersetzen()))
        unten = ctk.CTkFrame(fenster, fg_color="transparent")
        unten.pack(fill="x", padx=16, pady=12)

        def speichern():
            zeilen = [z.rstrip() for z in feld.get("1.0", "end-1c").split("\n")]
            self._config["immer_ersetzen"] = zeilen
            speichere_config({"immer_ersetzen": zeilen})
            self._melde(f"Liste „Immer ersetzen“ gespeichert ({len(kern.lies_liste(zeilen))} Begriffe). "
                        f"Gilt ab dem nächsten „Dokument prüfen“.", "gut")
            fenster.destroy()

        def standard():
            feld.delete("1.0", "end")
            feld.insert("1.0", "\n".join(kern.IMMER_ERSETZEN_STANDARD))

        self._knopf(unten, "Speichern", speichern).pack(side="right")
        self._knopf(unten, "Abbrechen", fenster.destroy, art="neben").pack(side="right", padx=8)
        self._knopf(unten, "Standard wiederherstellen", standard, art="neben").pack(side="left")
        fenster.after(100, fenster.grab_set)
        feld.focus_set()
        self._liste_fenster = fenster

    def _schluessel_ordner_oeffnen(self):
        os.makedirs(SCHLUESSEL_ORDNER, exist_ok=True)
        if not oeffne_im_dateimanager(SCHLUESSEL_ORDNER):
            self._in_zwischenablage(os.path.normpath(SCHLUESSEL_ORDNER))
            self._melde("Der Ordner ließ sich nicht öffnen. Der Pfad ist kopiert (Strg+V im Explorer).",
                        "warnung")

    # ---------- Hintergrundarbeit ----------

    def _starte(self, arbeit, sperren=True):
        """Fuehrt 'arbeit' in einem eigenen Thread aus, damit das Fenster
        bedienbar bleibt. Die Arbeit darf die Oberflaeche NICHT direkt
        anfassen, sondern schickt Aenderungen ueber self._ui(...)."""
        if sperren:
            if self._beschaeftigt:
                return
            self._beschaeftigt = True
            self._abbruch.clear()
            self._sperre(True)

        def lauf():
            try:
                arbeit()
            except Exception as fehler:
                # Meldung VOR dem Lambda binden: Python loescht 'fehler' am Ende
                # des except-Blocks, das Lambda laeuft erst spaeter im
                # Hauptthread -- sonst NameError und die Meldung erscheint nie
                # (dieselbe Falle wie frueher in Maggy, siehe CLAUDE.md).
                meldung = str(fehler)
                details = traceback.format_exc()
                self._ui(lambda: self._zeige_fehler(meldung, details))
            finally:
                if sperren:
                    self._ui(self._entsperren)

        threading.Thread(target=lauf, daemon=True).start()

    def _ui(self, funktion):
        self._aufgaben.put(funktion)

    def _arbeite_aufgaben_ab(self):
        try:
            while True:
                self._aufgaben.get_nowait()()
        except queue.Empty:
            pass
        self.after(100, self._arbeite_aufgaben_ab)

    def _frage_aus_thread(self, titel, frage):
        """Ja/Nein-Frage aus einem Arbeits-Thread: Dialog im Hauptthread
        zeigen, Thread wartet auf die Antwort."""
        antwort, fertig = [], threading.Event()

        def zeigen():
            antwort.append(messagebox.askyesno(titel, frage, parent=self))
            fertig.set()

        self._ui(zeigen)
        fertig.wait()
        return antwort[0]

    def _sperre(self, an):
        for knopf in (self.btn_datei, self.btn_pruefen, self.btn_rueck_datei):
            self._aktiv(knopf, not an)
        self._aktiv(self.btn_abbruch, an)
        if an:
            self._aktiv(self.btn_erstellen, False)

    def _entsperren(self):
        self._beschaeftigt = False
        self._sperre(False)
        self._aktiv(self.btn_erstellen, bool(self._zeilen))
        self._aktiv(self.btn_zur_liste, bool(self._zeilen))
        self.fortschritt.set(0)

    def _abbrechen(self):
        self._abbruch.set()
        self._melde("Abbruch angefordert – wird nach dem laufenden Abschnitt beendet …", "arbeit")

    def _zeige_fehler(self, meldung, details=""):
        self._melde(meldung.split("\n")[0][:160], "fehler")
        messagebox.showerror("Das hat nicht geklappt", meldung, parent=self)
        if details:
            schreibe_fehlerprotokoll(details)

    # ============================================================
    # Seitenleiste: Aktionen
    # ============================================================

    def _frage_download(self, modell):
        """Fehlt das Modell in LM Studio: einmal fragen, ob es
        heruntergeladen werden soll (laeuft im Arbeits-Thread)."""
        return self._frage_aus_thread(
            "KI-Modell herunterladen?",
            f"Das KI-Modell „{modell}“ ist in LM Studio noch nicht vorhanden.\n\n"
            f"Jetzt herunterladen? Das Modell ist einige Gigabyte groß; der Download "
            f"dauert je nach Verbindung einige Minuten und läuft nur einmal.\n\n"
            f"Dabei werden keine Dokumente übertragen.")

    def _modell_beim_start_laden(self):
        """Beim Start im Hintergrund LM Studio starten und das Modell laden
        (Standard: google/gemma-3n-e4b), damit es beim ersten „Dokument
        prüfen“ schon bereitsteht. Nur fuer eine Adresse auf diesem Rechner
        oder eine schon bestaetigte: Ohne Freigabe wird nichts angefragt, die
        Rueckfrage kommt dann wie bisher beim Pruefen. Scheitert es, steht
        der Grund in der Seitenleiste; ein Dialog beim Start waere lästig,
        wenn jemand nur zurueckuebersetzen will."""
        url = self.lm_url.get().strip() or llm.STANDARD_URL
        if not llm.lm_studio.ist_freigegeben(url):
            return
        modell = self.lm_modell.get().strip()
        self.lm_status.configure(text="⏳  KI-Modell wird vorbereitet …")

        def melde(text):
            self._ui(lambda: self.lm_status.configure(text=f"⏳  {text}"))

        def arbeit():
            ok, meldung, _ = llm.bereitstellen(url, modell, melde=melde,
                                               herunterladen=self._frage_download)
            symbol = "✓" if ok else "⚠"
            self._ui(lambda: self.lm_status.configure(text=f"{symbol}  {meldung}"))

        self._starte(arbeit, sperren=False)

    def _verbindung_pruefen(self):
        url = self.lm_url.get().strip() or llm.STANDARD_URL
        self._speichere_lm_einstellungen()
        self.lm_status.configure(text="⏳  Prüfe …")

        def arbeit():
            ok, meldung, _ = llm.bereitstellen(
                url, self.lm_modell.get().strip(),
                melde=lambda t: self._ui(lambda: self.lm_status.configure(text=f"⏳  {t}")),
                herunterladen=self._frage_download)
            if ok and not llm.ist_lokale_adresse(url):
                ok, meldung = False, "Achtung: Diese Adresse liegt nicht auf diesem Rechner oder im internen Netz."
            symbol = "✓" if ok else "⚠"
            self._ui(lambda: self.lm_status.configure(text=f"{symbol}  {meldung}"))

        self._starte(arbeit, sperren=False)

    # ============================================================
    # Reiter 1: Aktionen
    # ============================================================

    def _datei_waehlen(self):
        if self._beschaeftigt:
            return
        start = self._config.get("anonymisierer_letzter_ordner", "")
        pfad = filedialog.askopenfilename(title="Dokument auswählen", filetypes=DATEITYPEN_DIALOG,
                                          initialdir=start if os.path.isdir(start) else None, parent=self)
        if not pfad:
            return
        self._config["anonymisierer_letzter_ordner"] = os.path.dirname(pfad)
        speichere_config({"anonymisierer_letzter_ordner": os.path.dirname(pfad)})
        self._datei_pfad = pfad
        self._dokument = None
        self._leere_liste()
        self.lbl_datei.configure(text=os.path.basename(pfad))
        self._ausgabe_pfad = None
        self._zeige_seite(0)
        self.reiter.set(self.REITER[0])
        self._melde("Dokument ausgewählt. Weiter mit „Dokument prüfen“.")

    _datei_pfad = None

    def _gewaehlte_typen(self):
        return [t for typen, var in self._kategorien if var.get() for t in typen]

    def _pruefen(self):
        if not self._datei_pfad:
            self._melde("Bitte zuerst ein Dokument auswählen.", "warnung")
            return
        typen = self._gewaehlte_typen()
        if not typen:
            self._melde("Bitte mindestens ein Häkchen setzen.", "warnung")
            return
        url = self.lm_url.get().strip() or llm.STANDARD_URL
        modell = self.lm_modell.get().strip()
        self._speichere_lm_einstellungen()
        braucht_ki = any(t in kern.LLM_TYPEN for t in typen)

        if braucht_ki and not llm.lm_studio.ist_freigegeben(url):
            netz = ("im internen Netz" if llm.ist_lokale_adresse(url)
                    else "NICHT im internen Netz")
            if not messagebox.askyesno(
                    "Adresse ist nicht lokal",
                    f"Die eingestellte KI-Adresse\n\n{url}\n\nliegt nicht auf diesem Rechner, sondern "
                    f"{netz}. Der Dokumenttext würde unverschlüsselt dorthin gesendet.\n\n"
                    f"Diese Adresse dauerhaft erlauben und fortfahren?",
                    icon="warning", default="no", parent=self):
                return
            llm.lm_studio.gib_frei(url)
            speichere_config({"lm_studio_freigabe": llm.lm_studio.basis_url(url)})

        pfad = self._datei_pfad
        immer_ersetzen = self._liste_immer_ersetzen()
        mit_idee = "IDEE" in typen
        mit_namen = any(t in kern.NAMEN_TYPEN for t in typen)
        idee_stufe = self._idee_stufe()
        self._leere_liste()
        self._melde("Dokument wird gelesen …", "arbeit")

        def arbeit():
            def lese_fortschritt(nr, gesamt):
                self._ui(lambda: (self.fortschritt.set(0.3 * nr / max(gesamt, 1)),
                                  self._melde(f"Dokument wird gelesen … Seite {nr} von {gesamt}", "arbeit")))

            dokument = oeffne_dokument(pfad, melde=lese_fortschritt)
            text = dokument.text
            if len(text.strip()) < 20:
                raise ValueError("In dieser Datei wurde kein lesbarer Text gefunden. Ist es ein Scan "
                                 "und die Texterkennung (Tesseract) fehlt?")
            regel = kern.finde_regel_treffer(text, typen)

            ki, hinweise = [], list(dokument.hinweise)
            if braucht_ki:
                ok, meldung, modell_name = llm.bereitstellen(
                    url, modell, melde=lambda t: self._ui(lambda: self._melde(t, "arbeit")),
                    herunterladen=self._frage_download)
                if not ok:
                    weiter = self._frage_aus_thread(
                        "Lokale KI nicht erreichbar",
                        f"{meldung}\n\nOhne die lokale KI werden Namen von Personen, Firmen und Orten "
                        f"NICHT automatisch gefunden"
                        f"{' und die Geschäftsidee NICHT geschützt' if mit_idee else ''}. "
                        f"Sie müssten diese von Hand eintragen.\n\n"
                        f"Ohne KI fortfahren?")
                    if not weiter:
                        self._ui(lambda: self._melde("Abgebrochen. Bitte LM Studio starten und erneut prüfen.", "warnung"))
                        return
                    hinweise.append("Die lokale KI war nicht erreichbar. Namen von Personen, Firmen "
                                    "und Orten wurden NICHT automatisch gesucht"
                                    + (", die Geschäftsidee wurde NICHT geschützt." if mit_idee else "."))
                else:
                    # Fortschritt: Lesen bis 30 %, dann Namen und Idee je zur Haelfte
                    anteil = 0.7 / (int(mit_namen) + int(mit_idee))

                    def fortschritt(start, was):
                        def melde(nr, gesamt):
                            self._ui(lambda: (self.fortschritt.set(start + anteil * (nr - 1) / max(gesamt, 1)),
                                              self._melde(f"Die lokale KI sucht {was} … Abschnitt {nr} von {gesamt}",
                                                          "arbeit")))
                        return melde

                    if mit_namen:
                        ki, fehlgeschlagen, anzahl = llm.finde_namen_mit_llm(
                            text, url, modell_name, typen, melde=fortschritt(0.3, "nach Namen"),
                            abbruch=self._abbruch, wettbewerber_behalten=mit_idee)
                        if fehlgeschlagen:
                            nummern = ", ".join(str(nr) for nr, _ in fehlgeschlagen)
                            hinweise.append(f"{len(fehlgeschlagen)} von {anzahl} Abschnitt(en) konnte die lokale KI "
                                            f"nicht prüfen (Abschnitt {nummern}). Dort wurden Namen evtl. "
                                            f"nicht gefunden – bitte besonders genau kontrollieren.")
                    if mit_idee and not self._abbruch.is_set():
                        idee, fehlgeschlagen, anzahl, verworfen = llm.finde_idee_mit_llm(
                            text, url, modell_name, idee_stufe,
                            melde=fortschritt(0.3 + anteil * int(mit_namen), "den Kern der Geschäftsidee"),
                            abbruch=self._abbruch)
                        ki = ki + idee
                        if fehlgeschlagen:
                            nummern = ", ".join(str(nr) for nr, _ in fehlgeschlagen)
                            hinweise.append(f"{len(fehlgeschlagen)} von {anzahl} Abschnitt(en) konnte die lokale KI "
                                            f"nicht auf die Geschäftsidee prüfen (Abschnitt {nummern}). Bitte dort "
                                            f"selbst nach Beschreibungen der Lösung suchen.")
                        if verworfen:
                            hinweise.append(f"{verworfen} Stelle(n), die die KI zur Geschäftsidee meldete, standen so "
                                            f"nicht im Text und wurden verworfen. Bitte prüfen, ob die Lösung "
                                            f"irgendwo noch genau beschrieben ist, und solche Stellen von Hand "
                                            f"als „Geschäftsidee (Kern)“ hinzufügen.")
                    if self._abbruch.is_set():
                        hinweise.append("Die Suche wurde abgebrochen. Die Liste ist unvollständig.")

            # Liste "Immer ersetzen" vor der KI: ihr Typ gewinnt
            liste = kern.eintraege_aus_liste(immer_ersetzen, text, typen)
            eintraege = kern.fuehre_zusammen(regel, liste, ki)
            if mit_idee:
                # Selten genannte Firmen im Abschnitt Wettbewerb: bleiben lesbar
                eintraege = kern.wettbewerber_im_vergleich(eintraege, text)
            eintraege = kern.leite_schreibweisen_ab(eintraege, text)
            # Zwischenueberschriften bleiben lesbar, auch wenn eine Stelle sie einschliesst
            eintraege = kern.idee_ohne_ueberschriften(eintraege, text)
            eintraege = kern.verbinde_ueberlappende_ideen(eintraege, text)
            # Geschaeftsidee nur in Team/Finanzen/Markteintritt: ohne Haekchen
            eintraege = kern.ideen_ausserhalb_nur_vorschlagen(eintraege, text)
            kern.zaehle_vorkommen(eintraege, text)
            # Was vollstaendig in einer laengeren Schreibweise aufgeht, muss
            # nicht eigens in der Liste stehen.
            eintraege = kern.sortiere_fuer_anzeige([e for e in eintraege if e.anzahl > 0])
            self._ui(lambda: self._zeige_vorschlaege(dokument, eintraege, hinweise))

        self._starte(arbeit)

    def _leere_liste(self):
        for kind in self.liste.winfo_children():
            kind.destroy()
        self._zeilen = []
        self._eintraege = []
        self._anhang_zeilen = []
        self._aktiv(self.btn_erstellen, False)
        self._aktiv(self.btn_zur_liste, False)

    def _zeige_vorschlaege(self, dokument, eintraege, hinweise):
        self._dokument = dokument
        self._pruef_hinweise = hinweise
        self._leere_liste()
        anhaenge = getattr(dokument, "anhaenge", [])
        if anhaenge:
            self._anhaenge_zeigen(anhaenge)
        for e in eintraege:
            self._zeile_hinzufuegen(e)
        text = (f"{len(eintraege)} Vorschläge. Alles mit Häkchen wird ersetzt. Bitte durchsehen – "
                f"das Programm findet nicht immer alles.")
        if anhaenge:
            text += (f" Oben: {len(anhaenge)} Seite(n), die wie ein Anhang aussehen (z. B. "
                     f"Absichtserklärung). Mit Häkchen wird die ganze Seite herausgenommen.")
        if hinweise:
            text += "\n⚠  " + "\n⚠  ".join(hinweise)
        self.lbl_liste.configure(text=text, text_color=FARBE_WARNUNG if hinweise else FARBE_HINWEIS)
        self._aktiv(self.btn_erstellen, bool(self._zeilen or self._anhang_zeilen))
        self._aktiv(self.btn_zur_liste, True)
        self._zeige_seite(1)
        if hinweise:
            self._melde("Prüfung mit Hinweisen beendet – bitte den Hinweis über der Liste lesen.", "warnung")
        elif eintraege:
            self._melde("Prüfung fertig. Bitte die Liste durchsehen, dann „Anonymisierte Datei erstellen“.", "gut")
        else:
            self._melde("Nichts gefunden. Sie können Begriffe von Hand hinzufügen.", "warnung")

    def _anhaenge_zeigen(self, anhaenge):
        """Oben in der Liste: Seiten, die wie ein Anhang aussehen
        (Absichtserklaerung, Partnerbrief, Scan). Briefkopf, Logo und
        Unterschrift verraten den Partner auch ohne Namen -- deshalb ist
        "ganze Seite herausnehmen" bei Briefen vorab angehakt."""
        ctk.CTkLabel(self.liste, text="Anhänge und Briefe – ganze Seite herausnehmen?",
                     font=self.f_fett, text_color=FARBE_TEXT, anchor="w").pack(fill="x", padx=6, pady=(4, 2))
        for anhang in anhaenge:
            nummern = [n + 1 for n in anhang["seiten"]]
            seiten = (f"Seite {nummern[0]}" if len(nummern) == 1
                      else f"Seiten {nummern[0]}–{nummern[-1]}")
            zeile = ctk.CTkFrame(self.liste, fg_color="transparent")
            zeile.pack(fill="x", padx=6, pady=2)
            haken, var = self._haken(zeile, f"{seiten} herausnehmen", anhang["vorschlag"])
            haken.pack(side="left", padx=(4, 8))
            vorschau = f"{anhang['art']}  ·  „{anhang['vorschau']}“" if anhang["vorschau"] else anhang["art"]
            ctk.CTkLabel(zeile, text=vorschau, font=self.f_klein, text_color=FARBE_HINWEIS,
                         anchor="w").pack(side="left", fill="x", expand=True)
            self._anhang_zeilen.append((anhang, var))
        ctk.CTkFrame(self.liste, height=2, fg_color=FARBE_RAHMEN).pack(fill="x", padx=6, pady=(6, 6))
        ctk.CTkLabel(self.liste, text="Begriffe", font=self.f_fett, text_color=FARBE_TEXT,
                     anchor="w").pack(fill="x", padx=6, pady=(0, 2))

    def _seiten_entfernen(self):
        """{Seitennummer: Art} aller angehakten Anhaenge."""
        return {nr: anhang["art"] for anhang, var in self._anhang_zeilen if var.get()
                for nr in anhang["seiten"]}

    def _zeile_hinzufuegen(self, eintrag):
        zeile = ctk.CTkFrame(self.liste, fg_color="transparent")
        zeile.pack(fill="x", padx=6, pady=2)
        herkunft = kern.QUELLE_ANZEIGE.get(eintrag.quelle, eintrag.quelle)
        ctk.CTkLabel(zeile, text=f"{eintrag.anzahl}× im Dokument  ·  {herkunft}", font=self.f_klein,
                     text_color=FARBE_HINWEIS, width=250, anchor="w").pack(side="right", padx=(10, 4))
        menue = self._auswahl(zeile, list(kern.TYPEN.values()), breite=230)
        menue.set(kern.TYPEN[eintrag.typ])
        menue.pack(side="right")
        anzeige = eintrag.text if len(eintrag.text) <= 48 else eintrag.text[:46] + "…"
        haken, var = self._haken(zeile, anzeige, eintrag.aktiv)
        haken.pack(side="left", padx=(4, 8))
        feld = None
        if eintrag.typ == "IDEE":
            # Geschaeftsidee: ganze Textstelle zeigen und die Umschreibung
            # aenderbar machen -- sie geht an die externe KI.
            unter = ctk.CTkFrame(self.liste, fg_color="transparent")
            unter.pack(fill="x", padx=(40, 6), pady=(0, 6))
            if len(eintrag.text) > 48:
                self._umbruch(ctk.CTkLabel(unter, text=f"„{eintrag.text}“", font=self.f_klein,
                                           text_color=FARBE_HINWEIS, anchor="w", justify="left"),
                              abzug=120).pack(fill="x")
            z = ctk.CTkFrame(unter, fg_color="transparent")
            z.pack(fill="x")
            ctk.CTkLabel(z, text="Ersetzen durch:", font=self.f_klein,
                         text_color=FARBE_TEXT).pack(side="left")
            feld = ctk.CTkEntry(z, font=self.f_klein, height=32,
                                placeholder_text="allgemeine Beschreibung (leer = nur Platzhalter)")
            if eintrag.umschreibung:
                feld.insert(0, eintrag.umschreibung)
            feld.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self._eintraege.append(eintrag)
        self._zeilen.append((eintrag, var, menue, feld))

    def _alle_setzen(self, wert):
        for _, var, _, _ in self._zeilen:
            var.set(wert)

    def _begriff_hinzufuegen(self):
        begriff = kern.normalisiere_leerraum(self.eingabe_neu.get())
        if not begriff:
            return
        if self._dokument is None:
            self._melde("Bitte zuerst „Dokument prüfen“ anklicken.", "warnung")
            return
        if any(kern.schluessel_fuer(e.text) == kern.schluessel_fuer(begriff) for e in self._eintraege):
            self._melde(f"„{begriff}“ steht schon in der Liste.", "warnung")
            return
        typ = next(k for k, v in kern.TYPEN.items() if v == self.menue_neu_typ.get())
        eintrag = kern.Eintrag(begriff, typ, quelle="manuell")
        kern.zaehle_vorkommen([eintrag], self._dokument.text)
        if eintrag.anzahl == 0:
            self._melde(f"„{begriff}“ kommt so im Dokument nicht vor. Bitte Schreibweise prüfen.", "warnung")
            return
        self._zeile_hinzufuegen(eintrag)
        self.eingabe_neu.delete(0, "end")
        self._aktiv(self.btn_erstellen, True)
        self._melde(f"„{begriff}“ hinzugefügt ({eintrag.anzahl}× im Dokument).", "gut")

    def _erstellen(self):
        if self._dokument is None or not (self._zeilen or self._anhang_zeilen):
            return
        nach_anzeige = {v: k for k, v in kern.TYPEN.items()}
        for eintrag, var, menue, feld in self._zeilen:
            eintrag.aktiv = bool(var.get())
            eintrag.typ = nach_anzeige.get(menue.get(), eintrag.typ)
            eintrag.platzhalter = ""
            if feld is not None:
                eintrag.umschreibung = kern.bereinige_umschreibung(feld.get())
        seiten_weg = self._seiten_entfernen()
        if not any(e.aktiv for e in self._eintraege) and not seiten_weg:
            self._melde("Es ist nichts angehakt. Bitte mindestens einen Begriff auswählen.", "warnung")
            return

        dokument, eintraege = self._dokument, list(self._eintraege)
        bilder_weg = bool(self.var_bilder.get())
        vorgang = self.menue_vorgang.get()
        vorgang_pfad = next((p for p, a in self._schluessel_liste if a == vorgang), None)
        hinweise = list(getattr(self, "_pruef_hinweise", []))
        self._melde("Anonymisierte Datei wird erstellt …", "arbeit")

        def arbeit():
            vorhandene = []
            if vorgang_pfad:
                vorhandene, _ = kern.lade_schluessel(vorgang_pfad)
            kern.vergib_platzhalter(eintraege, vorhandene=vorhandene, text=dokument.text)
            ersetzer = kern.baue_anonymisierer(eintraege)

            stamm, endung = os.path.splitext(dokument.pfad)
            # Auch der Dateiname kann den Projektnamen verraten
            # ("Ideenpapier_Muster-App.pdf"): dieselben Platzhalter wie im Text.
            name = kern.anonymer_dateiname(os.path.basename(stamm), eintraege)
            ziel = kern.freier_pfad(os.path.join(os.path.dirname(stamm), f"{name}_anonym{endung}"))

            # Schluessel ZUERST sichern: gaebe es die anonymisierte Datei ohne
            # Schluessel, liesse sich die Antwort nie zurueckuebersetzen.
            if vorgang_pfad:
                bekannte = {e.platzhalter for e in vorhandene}
                alle = vorhandene + [e for e in eintraege if e.aktiv and e.platzhalter not in bekannte]
                schluessel_pfad = kern.speichere_schluessel(vorgang_pfad, alle, dokument.pfad)
            else:
                zeit = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
                name = f"{os.path.basename(stamm)}_{zeit}.json"
                schluessel_pfad = kern.speichere_schluessel(os.path.join(SCHLUESSEL_ORDNER, name),
                                                            eintraege, dokument.pfad)

            statistik = dokument.schreibe(ziel, ersetzer, bereinigen=True, bilder_entfernen=bilder_weg,
                                          seiten_entfernen=seiten_weg)

            # Kontrolle an der FERTIGEN Datei: neu einlesen und nach den
            # Originalbegriffen suchen.
            fertig_text = lies_text(ziel)
            sicher, moeglich = kern.finde_reste(fertig_text, eintraege)
            # Aehnliche Schreibweisen (OCR) als eigener Hinweis, Issue #130
            aehnlich = kern.finde_aehnliche(fertig_text, eintraege)
            alle_hinweise = list(hinweise)
            # Geschaeftsidee: Fachwoerter aus ersetzten Stellen, die anderswo
            # noch stehen, und Abbildungen, die die Loesung zeigen koennen
            reste_idee = kern.finde_idee_reste(fertig_text, eintraege)
            if reste_idee:
                woerter = ", ".join(f"„{w}“" for w, _ in reste_idee)
                alle_hinweise.insert(0, f"Diese Wörter aus den ersetzten Stellen der Geschäftsidee stehen noch "
                                        f"an anderer Stelle im Text: {woerter}. Falls eines davon die Lösung "
                                        f"verrät, es als „Geschäftsidee (Kern)“ zur Liste hinzufügen und neu "
                                        f"erstellen.")
            mit_idee = any(e.aktiv and e.typ == "IDEE" for e in eintraege)
            if mit_idee and not bilder_weg and dokument.bilder:
                alle_hinweise.append("Die Abbildungen sind noch in der Datei. Skizzen, Fotos des Prototyps "
                                     "oder Diagramme können die Geschäftsidee zeigen. Im Zweifel mit Häkchen "
                                     "„Bilder und Unterschriften entfernen“ neu erstellen.")
            if aehnlich:
                woerter = ", ".join(f"„{w}“ (wie „{b}“)" for w, b, _ in aehnlich[:8])
                alle_hinweise.insert(0, f"Ähnliche Schreibweise eines ersetzten Begriffs gefunden, "
                                        f"oft ein Lesefehler der Texterkennung: {woerter}. Falls es "
                                        f"derselbe Name ist, zur Liste hinzufügen und neu erstellen.")
            self._ui(lambda: self._zeige_ergebnis(ziel, schluessel_pfad, ersetzer, statistik,
                                                  sicher, moeglich, alle_hinweise, dokument, bilder_weg))

        self._starte(arbeit)

    def _zeige_ergebnis(self, ziel, schluessel_pfad, ersetzer, statistik, sicher, moeglich,
                        hinweise, dokument, bilder_weg):
        self._ausgabe_pfad = ziel
        zeilen = []
        if sicher:
            zeilen.append("✖  ACHTUNG: In der fertigen Datei stehen noch Begriffe, die ersetzt werden sollten. "
                          "Bitte diese Datei NICHT weitergeben.")
            zeilen += [f"      „{wort}“  in:  {umgebung}" for wort, umgebung in sicher[:8]]
        else:
            zeilen.append(f"✓  Fertig. {ersetzer.gesamt()} Stellen ersetzt, {len(ersetzer.zaehler)} verschiedene Platzhalter.")
            zeilen.append("✓  Kontrolle: Kein angehakter Begriff steht mehr in der fertigen Datei.")
        zeilen.append(f"Datei:  {ziel}")
        zeilen.append(f"Schlüssel (bleibt auf diesem Rechner):  {os.path.basename(schluessel_pfad)}")
        if statistik.get("seiten_entfernt"):
            zeilen.append(f"{statistik['seiten_entfernt']} Seite(n) mit Anhängen herausgenommen "
                          f"(dort steht jetzt „[Anlage entfernt: …]“).")
        if statistik.get("zeichnungen_entfernt"):
            zeilen.append(f"{statistik['zeichnungen_entfernt']} gezeichnete Form(en) entfernt "
                          f"(z. B. Unterschrift oder Logo als Zeichnung).")
        if statistik.get("bilder_entfernt"):
            zeilen.append(f"{statistik['bilder_entfernt']} Bild(er) entfernt.")
        elif dokument.bilder and not bilder_weg:
            zeilen.append(f"⚠  Die Datei enthält {dokument.bilder} Bild(er), z. B. Logos oder Unterschriften. "
                          f"Sie wurden nicht entfernt.")
        if statistik.get("objekte_entfernt"):
            zeilen.append(f"{statistik['objekte_entfernt']} eingebettete(s) Objekt(e) entfernt (z. B. eine "
                          f"Excel-Tabelle als Objekt oder die Daten hinter einem Diagramm). Ihr Inhalt lässt "
                          f"sich nicht prüfen. Diagramme bleiben sichtbar.")
        if statistik.get("zeichen_nicht_darstellbar"):
            zeilen.append(f"⚠  {statistik['zeichen_nicht_darstellbar']} Sonderzeichen konnten im PDF nicht "
                          f"dargestellt werden und stehen als „?“.")
        if moeglich:
            woerter = ", ".join(f"„{w}“" for w, _ in moeglich[:10])
            zeilen.append(f"⚠  Bitte ansehen – diese Wörter enthalten einen ersetzten Begriff und stehen "
                          f"noch im Text: {woerter}. Falls nötig, zur Liste hinzufügen und neu erstellen.")
        zeilen += [f"⚠  {h}" for h in hinweise]
        zeilen.append("Bitte die Datei vor dem Weitergeben einmal durchsehen.")
        self._setze_text(self.ergebnis, "\n\n".join(zeilen))
        self._zeige_seite(2)
        self._aktiv(self.btn_text_kopieren, not sicher)
        self._lade_schluessel_liste(auswahl=schluessel_pfad)
        if sicher:
            self._melde("Achtung: Die Datei enthält noch Originalangaben. Nicht weitergeben.", "fehler")
        elif moeglich or hinweise:
            self._melde("Datei erstellt – bitte die Hinweise oben lesen.", "warnung")
        else:
            self._melde("Anonymisierte Datei erstellt. Sie liegt neben dem Original.", "gut")

    def _ausgabe_ordner_oeffnen(self):
        if not self._ausgabe_pfad:
            return
        ordner = os.path.dirname(os.path.abspath(self._ausgabe_pfad))
        if oeffne_im_dateimanager(ordner, datei=self._ausgabe_pfad):
            self._melde(f"Ordner geöffnet: {os.path.normpath(ordner)}", "gut")
        else:
            self._in_zwischenablage(os.path.normpath(ordner))
            self._melde("Der Ordner ließ sich nicht öffnen. Der Pfad ist kopiert: im Explorer oben "
                        "in die Adresszeile klicken und mit Strg+V einfügen.", "warnung")

    def _ki_hinweis_kopieren(self):
        self._in_zwischenablage(kern.ki_hinweis(self._eintraege))
        self._melde("Hinweis für die KI kopiert. In der KI mit Strg+V einfügen.", "gut")

    def _anonymen_text_kopieren(self):
        if not self._ausgabe_pfad:
            return
        try:
            self._in_zwischenablage(lies_text(self._ausgabe_pfad))
            self._melde("Anonymisierter Text kopiert. In der KI mit Strg+V einfügen.", "gut")
        except Exception as fehler:
            self._zeige_fehler(f"Der Text konnte nicht kopiert werden: {fehler}")

    # ============================================================
    # Schluessel-Auswahl
    # ============================================================

    def _lade_schluessel_liste(self, auswahl=None):
        self._schluessel_liste = kern.liste_schluessel(SCHLUESSEL_ORDNER)
        anzeigen = [a for _, a in self._schluessel_liste]
        self.menue_vorgang.configure(values=[self.NEUER_SCHLUESSEL] + anzeigen)
        if self.menue_vorgang.get() not in anzeigen:
            self.menue_vorgang.set(self.NEUER_SCHLUESSEL)
        if not anzeigen:
            self.menue_schluessel.configure(values=["(noch kein Schlüssel vorhanden)"])
            self.menue_schluessel.set("(noch kein Schlüssel vorhanden)")
            self._rueck_schluessel_pfad = None
            return
        self.menue_schluessel.configure(values=anzeigen)
        ziel = next((a for p, a in self._schluessel_liste if p == auswahl), anzeigen[0])
        self.menue_schluessel.set(ziel)
        self._rueck_schluessel_gewaehlt(ziel)

    def _rueck_schluessel_gewaehlt(self, anzeige):
        self._rueck_schluessel_pfad = next((p for p, a in self._schluessel_liste if a == anzeige), None)

    def _schluessel_datei_waehlen(self):
        pfad = filedialog.askopenfilename(title="Schlüsseldatei auswählen",
                                          filetypes=[("Schlüsseldateien", "*.json")],
                                          initialdir=SCHLUESSEL_ORDNER if os.path.isdir(SCHLUESSEL_ORDNER) else None,
                                          parent=self)
        if not pfad:
            return
        try:
            kern.lade_schluessel(pfad)
        except ValueError as fehler:
            self._zeige_fehler(str(fehler))
            return
        self._rueck_schluessel_pfad = pfad
        self.menue_schluessel.set(os.path.basename(pfad))
        self._melde("Schlüsseldatei ausgewählt.", "gut")

    def _hole_rueckuebersetzer(self):
        if not self._rueck_schluessel_pfad:
            self._melde("Es gibt noch keinen Schlüssel. Bitte zuerst ein Dokument anonymisieren.", "warnung")
            return None
        try:
            eintraege, _ = kern.lade_schluessel(self._rueck_schluessel_pfad)
        except ValueError as fehler:
            self._zeige_fehler(str(fehler))
            return None
        return kern.baue_rueckuebersetzer(eintraege)

    def _rueck_meldung(self, ersetzer, zusatz=""):
        if ersetzer.unbekannt:
            namen = ", ".join(sorted(ersetzer.unbekannt))
            self._melde(f"{ersetzer.gesamt()} Platzhalter ersetzt. Nicht im Schlüssel gefunden und unverändert "
                        f"gelassen: {namen}. Richtiges Dokument gewählt?{zusatz}", "warnung")
        elif ersetzer.gesamt() == 0:
            self._melde("Im Text wurden keine Platzhalter gefunden." + zusatz, "warnung")
        else:
            self._melde(f"{ersetzer.gesamt()} Platzhalter durch die echten Angaben ersetzt.{zusatz}", "gut")

    # ============================================================
    # Reiter 2: Aktionen
    # ============================================================

    def _rueck_einfuegen(self):
        try:
            text = self.clipboard_get()
        except tk.TclError:
            self._melde("Die Zwischenablage enthält keinen Text.", "warnung")
            return
        self.rueck_eingabe.delete("1.0", "end")
        self.rueck_eingabe.insert("1.0", text)
        self._melde("Text eingefügt. Weiter mit „Zurückübersetzen“.")

    def _rueck_text(self):
        text = self.rueck_eingabe.get("1.0", "end-1c")
        if not text.strip():
            self._melde("Bitte zuerst die Antwort der KI in das linke Feld einfügen.", "warnung")
            return
        ersetzer = self._hole_rueckuebersetzer()
        if ersetzer is None:
            return
        self._setze_text(self.rueck_ausgabe, ersetzer.auf_text(text))
        self._rueck_meldung(ersetzer)

    def _rueck_kopieren(self):
        text = self.rueck_ausgabe.get("1.0", "end-1c")
        if text.strip():
            self._in_zwischenablage(text)
            self._melde("Ergebnis kopiert.", "gut")

    def _rueck_speichern(self):
        text = self.rueck_ausgabe.get("1.0", "end-1c")
        if not text.strip():
            self._melde("Es gibt noch kein Ergebnis zum Speichern.", "warnung")
            return
        pfad = filedialog.asksaveasfilename(title="Ergebnis speichern", defaultextension=".txt",
                                            filetypes=[("Textdatei", "*.txt")], parent=self)
        if pfad:
            with open(pfad, "w", encoding="utf-8") as f:
                f.write(text)
            self._melde(f"Gespeichert: {pfad}", "gut")

    def _rueck_datei(self):
        if self._beschaeftigt:
            return
        ersetzer = self._hole_rueckuebersetzer()
        if ersetzer is None:
            return
        pfad = filedialog.askopenfilename(title="Datei mit Platzhaltern auswählen",
                                          filetypes=DATEITYPEN_DIALOG, parent=self)
        if not pfad:
            return
        self._melde("Datei wird zurückübersetzt …", "arbeit")

        def arbeit():
            dokument = oeffne_dokument(pfad)
            stamm, endung = os.path.splitext(pfad)
            if stamm.endswith("_anonym"):
                stamm = stamm[:-len("_anonym")]
            name = kern.dateiname_zurueck(os.path.basename(stamm), ersetzer)
            ziel = kern.freier_pfad(os.path.join(os.path.dirname(stamm), f"{name}_original{endung}"))
            dokument.schreibe(ziel, ersetzer, bereinigen=False, bilder_entfernen=False)
            self._ui(lambda: self._rueck_meldung(ersetzer, f"  Datei: {os.path.basename(ziel)}"))

        self._starte(arbeit)


class AnonymisiererApp(_AnonymisiererOberflaeche, ctk.CTk):
    """Der Anonymisierer als eigenes Programm."""

    def __init__(self):
        super().__init__()
        self._init_oberflaeche()


def main():
    if "--selbsttest" in sys.argv:
        import anonymisierer_selbsttest
        sys.exit(anonymisierer_selbsttest.selbsttest(programm_ordner()))
    try:
        app = AnonymisiererApp()
    except Exception:
        schreibe_fehlerprotokoll(traceback.format_exc())
        raise
    app.mainloop()


if __name__ == "__main__":
    main()
