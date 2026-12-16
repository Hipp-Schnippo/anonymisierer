# -*- coding: utf-8 -*-
"""
test_anonymisierer.py

Automatische Tests fuer den Anonymisierer (ohne Oberflaeche).
Aufruf:   python test_anonymisierer.py

Die wichtigsten Tests sind so gebaut, dass sie SCHEITERN koennen, wenn etwas
durchrutscht: Nach dem Anonymisieren wird die komplette Ausgabedatei -- jede
Datei im Word-Archiv, der Text des PDFs mit drei verschiedenen Leseprogrammen --
nach den Originalnamen durchsucht.
Alle Namen und Daten hier sind frei erfunden.
"""

import http.server
import io
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
import zipfile

import anonymisierer_kern as kern
import anonymisierer_llm as llm
from anonymisierer_dateien import oeffne_dokument, lies_text

VERTRAG = """Lizenzvertrag

zwischen

der Nordlicht Sensorik GmbH, Hafenstraße 12, 24103 Kiel, vertreten durch den \
Geschäftsführer Dr. Jonas Petersen, eingetragen beim Amtsgericht Kiel unter HRB 12345 KI
- nachfolgend "Lizenznehmer" -

und

der Beispiel-Universität zu Kiel, vertreten durch Frau Prof. Dr. Maria Lindqvist
- nachfolgend "Lizenzgeber" -

§ 1 Gegenstand
Der Lizenzgeber ist Inhaber der Patentanmeldung EP 23456789.1 (interne Nummer IPR_2099_0159) \
zum Verfahren "AquaSense". Herr Petersen hat die Erfindung am 12.03.2025 geprüft.
Petersens Stellungnahme liegt bei. Die Nordlicht Sensorik zahlt 25.000,00 EUR.

§ 2 Kontakt
Rückfragen an j.petersen@nordlicht-sensorik.example oder Tel.: +49 431 555-0123, \
siehe auch www.nordlicht-sensorik.example. Bankverbindung: IBAN DE89 3704 0044 0532 0130 00.
Gerichtsstand ist Kiel. Die Kieler Niederlassung bleibt bestehen.
"""

# Das wuerde das Sprachmodell liefern (Namen kann keine Regel finden).
KI_TREFFER = [
    ("Nordlicht Sensorik GmbH", "FIRMA"), ("Dr. Jonas Petersen", "PERSON"),
    ("Beispiel-Universität zu Kiel", "FIRMA"), ("Prof. Dr. Maria Lindqvist", "PERSON"),
    ("AquaSense", "BEGRIFF"),
]
GEHEIM = ["Petersen", "Lindqvist", "Nordlicht", "Hafenstra", "24103", "Beispiel-Univ",
          "HRB 12345", "23456789", "IPR_2099", "AquaSense", "j.petersen", "555-0123",
          "DE89", "0532"]


def baue_eintraege(text, typen=None):
    typen = typen or [t for _, ts, an in kern.KATEGORIEN if an for t in ts]
    regel = kern.finde_regel_treffer(text, typen)
    ki = [kern.Eintrag(t, typ, quelle="ki") for t, typ in KI_TREFFER]
    eintraege = kern.fuehre_zusammen(regel, ki)
    eintraege = kern.leite_schreibweisen_ab(eintraege, text)
    kern.zaehle_vorkommen(eintraege, text)
    return kern.vergib_platzhalter(eintraege, text=text)


class KernTests(unittest.TestCase):

    def test_regeln_finden_feste_muster(self):
        typen = list(kern.TYPEN)
        gefunden = {(e.typ, e.text) for e in kern.finde_regel_treffer(VERTRAG, typen)}
        for erwartet in [("EMAIL", "j.petersen@nordlicht-sensorik.example"),
                         ("TELEFON", "+49 431 555-0123"),
                         ("WEB", "www.nordlicht-sensorik.example"),
                         ("BANK", "DE89 3704 0044 0532 0130 00"),
                         ("REGISTER", "HRB 12345 KI"),
                         ("AKTENZEICHEN", "EP 23456789.1"),
                         ("AKTENZEICHEN", "IPR_2099_0159"),
                         ("ADRESSE", "Hafenstraße 12"),
                         ("ADRESSE", "24103 Kiel"), ("ORT", "Kiel"),
                         ("BETRAG", "25.000,00 EUR"), ("DATUM", "12.03.2025")]:
            self.assertIn(erwartet, gefunden)

    def test_betraege_und_daten_standardmaessig_aus(self):
        texte = {e.text for e in baue_eintraege(VERTRAG)}
        self.assertNotIn("25.000,00 EUR", texte)
        self.assertNotIn("12.03.2025", texte)

    def test_kurzformen_werden_abgeleitet_und_gruppiert(self):
        nach_text = {e.text: e for e in baue_eintraege(VERTRAG)}
        self.assertIn("Petersen", nach_text)                 # "Herr Petersen" steht allein im Text
        self.assertIn("Nordlicht Sensorik", nach_text)       # ohne "GmbH"
        self.assertNotIn("Lindqvist", nach_text)             # kommt nie allein vor -> nicht noetig
        lang = nach_text["Dr. Jonas Petersen"].platzhalter
        kurz = nach_text["Petersen"].platzhalter
        self.assertEqual(lang[:-1], kurz[:-2])               # gleiche Nummer ...
        self.assertNotEqual(lang, kurz)                      # ... aber eigener Platzhalter
        # Nummerierung in Lesereihenfolge: zuerst genannte Firma/Person ist Nr. 1
        self.assertEqual(nach_text["Nordlicht Sensorik GmbH"].platzhalter, "[FIRMA_1]")
        self.assertEqual(lang, "[PERSON_1]")
        self.assertEqual(nach_text["Prof. Dr. Maria Lindqvist"].platzhalter, "[PERSON_2]")

    def test_hin_und_zurueck_ist_zeichengenau(self):
        eintraege = baue_eintraege(VERTRAG)
        anonym = kern.baue_anonymisierer(eintraege).auf_text(VERTRAG)
        for wort in GEHEIM:
            self.assertNotIn(wort, anonym)
        zurueck = kern.baue_rueckuebersetzer(eintraege)
        self.assertEqual(zurueck.auf_text(anonym), VERTRAG)
        self.assertEqual(zurueck.unbekannt, {})

    def test_wortgrenzen_und_genitiv(self):
        eintraege = baue_eintraege(VERTRAG)
        anonym = kern.baue_anonymisierer(eintraege).auf_text(VERTRAG)
        self.assertIn("Kieler Niederlassung", anonym)        # "Kiel" nicht mitten im Wort ersetzt
        self.assertRegex(anonym, r"\[PERSON_\d+B?\]s Stellungnahme")   # Genitiv-s bleibt
        sicher, moeglich = kern.finde_reste(anonym, eintraege)
        self.assertEqual(sicher, [])
        self.assertTrue(any(w == "Kieler" for w, _ in moeglich))  # ... wird aber gemeldet

    def test_rueckuebersetzung_toleriert_ki_schreibweisen(self):
        eintraege = [kern.Eintrag("Dr. Jonas Petersen", "PERSON", platzhalter="[PERSON_1]"),
                     kern.Eintrag("Petersen", "PERSON", platzhalter="[PERSON_1B]"),
                     kern.Eintrag("Nordlicht Sensorik GmbH", "FIRMA", platzhalter="[FIRMA_1]")]
        r = kern.baue_rueckuebersetzer(eintraege)
        antwort = ("**\\[PERSON\\_1\\]** vertritt die [firma_1]. [Person 1B] haftet; "
                   "PERSON_1 unterschreibt. [ FIRMA_1 ]s Pflichten, [PERSON_9] ist unbekannt.")
        erwartet = ("**Dr. Jonas Petersen** vertritt die Nordlicht Sensorik GmbH. Petersen haftet; "
                    "Dr. Jonas Petersen unterschreibt. Nordlicht Sensorik GmbHs Pflichten, "
                    "[PERSON_9] ist unbekannt.")
        self.assertEqual(r.auf_text(antwort), erwartet)
        self.assertEqual(r.unbekannt, {"[PERSON_9]": 1})

    def test_segmente_ueber_grenzen(self):
        eintraege = kern.vergib_platzhalter([kern.Eintrag("Jonas Petersen", "PERSON"),
                                             kern.Eintrag("Mustermann", "PERSON")])
        e = kern.baue_anonymisierer(eintraege)
        neue, verschluckt = kern.ersetze_in_segmenten(
            ["Herr Jo", "nas", "Petersen und", " Frau Muster-", "mann."], ["", " ", "", ""],
            e, weich=[False, False, False, True, False])
        self.assertEqual("".join(neue), "Herr [PERSON_1] und Frau [PERSON_2].")
        self.assertEqual(verschluckt, {0, 1, 3})

    def test_vorhandener_schluessel_wird_weiterverwendet(self):
        alt = [kern.Eintrag("Dr. Jonas Petersen", "PERSON", platzhalter="[PERSON_1]")]
        neu = kern.vergib_platzhalter([kern.Eintrag("Dr. Jonas Petersen", "PERSON"),
                                       kern.Eintrag("Maria Lindqvist", "PERSON"),
                                       kern.Eintrag("Petersen", "PERSON")], vorhandene=alt)
        self.assertEqual([e.platzhalter for e in neu], ["[PERSON_1]", "[PERSON_2]", "[PERSON_1B]"])

    def test_schluesseldatei(self):
        eintraege = baue_eintraege(VERTRAG)
        with tempfile.TemporaryDirectory() as ordner:
            pfad = kern.speichere_schluessel(os.path.join(ordner, "s", "a.json"), eintraege, "Vertrag.pdf")
            geladen, info = kern.lade_schluessel(pfad)
            self.assertEqual({(e.platzhalter, e.text) for e in geladen},
                             {(e.platzhalter, e.text) for e in eintraege if e.aktiv})
            self.assertEqual(info["quelle"], "Vertrag.pdf")
            self.assertEqual(len(kern.liste_schluessel(os.path.dirname(pfad))), 1)
            with open(os.path.join(ordner, "kaputt.json"), "w") as f:
                f.write("{")
            with self.assertRaises(ValueError):
                kern.lade_schluessel(os.path.join(ordner, "kaputt.json"))


# ------------------------------------------------------------
# Word
# ------------------------------------------------------------

class RegelLueckenTests(unittest.TestCase):
    """Issue #130: Reste aus einem eingescannten Vertrag (erfundene Daten)."""

    def _treffer(self, text):
        return {(e.typ, e.text): e.aktiv for e in kern.finde_regel_treffer(text, list(kern.TYPEN))}

    def test_aktenzeichen_ohne_de(self):
        t = self._treffer("Tabelle: 10 2099 123 456.7 | 102099 123 456.7 | 10 2099 123 456")
        self.assertTrue(t[("AKTENZEICHEN", "10 2099 123 456.7")])
        self.assertTrue(t[("AKTENZEICHEN", "102099 123 456.7")])
        # ohne Pruefziffer und ohne DE zu unsicher
        self.assertNotIn(("AKTENZEICHEN", "10 2099 123 456"), t)

    def test_abgekuerzte_monate(self):
        t = self._treffer("signed Sept. 17, 2099, geändert am 3. Okt. 2099 und Jan 3, 2099")
        for datum in ("Sept. 17, 2099", "3. Okt. 2099", "Jan 3, 2099"):
            self.assertIn(("DATUM", datum), t)
        self.assertIn(("DATUM", "5. Januar 2099"), self._treffer("am 5. Januar 2099"))

    def test_kennungen_und_dateinamen_nur_als_vorschlag(self):
        t = self._treffer("Vertrag V123456, Az. ABC1-14F12345, Datei V123456-2099012345.doc, "
                          "IPR_2099_0001-Vertrag.docx")
        self.assertFalse(t[("AKTENZEICHEN", "V123456")])
        self.assertFalse(t[("AKTENZEICHEN", "ABC1-14F12345")])
        self.assertFalse(t[("AKTENZEICHEN", "V123456-2099012345.doc")])
        # der Dateiname verdraengt die sichere IPR-Nummer nicht
        self.assertTrue(t[("AKTENZEICHEN", "IPR_2099_0001")])

    def test_vorschlag_verdraengt_ki_treffer_nicht(self):
        regel = [kern.Eintrag("ABC1-14F12345", "AKTENZEICHEN", quelle="regel", aktiv=False)]
        ki = [kern.Eintrag("ABC1-14F12345", "FIRMA", quelle="ki")]
        e, = kern.fuehre_zusammen(regel, ki)
        self.assertTrue(e.aktiv)
        self.assertEqual(e.typ, "FIRMA")

    def test_aehnliche_schreibweisen_werden_gemeldet(self):
        eintraege = [kern.Eintrag("München", "ORT", quelle="ki"),
                     kern.Eintrag("Musterstraße 12", "ADRESSE", quelle="ki"),
                     kern.Eintrag("Nordlicht Sensorik GmbH", "FIRMA", quelle="ki"),
                     kern.Eintrag("Kiel", "ORT", quelle="ki")]
        kern.vergib_platzhalter(eintraege)
        text = ("Sitz in Munchen (auch Minchen), Musterstrage 12, Nordlicht Sensorlk GmbH. "
                "Kieler Woche, Sensoren, Nordlichter, Mannheim, [ORT_1].")
        funde = {w: b for w, b, _ in kern.finde_aehnliche(text, eintraege)}
        self.assertEqual(funde["Munchen"], "München")
        self.assertEqual(funde["Minchen"], "München")
        self.assertEqual(funde["Musterstrage"], "Musterstraße 12")
        self.assertEqual(funde["Sensorlk"], "Nordlicht Sensorik GmbH")
        # Ableitungen und Fremdes nicht ("Kieler" meldet schon "moeglich")
        for wort in ("Kieler", "Sensoren", "Nordlichter", "Mannheim"):
            self.assertNotIn(wort, funde)

    def test_hausnummer_hinter_ersetzter_strasse(self):
        eintraege = [kern.Eintrag("Musterstrage", "ADRESSE", quelle="ki")]
        kern.vergib_platzhalter(eintraege)
        _, moeglich = kern.finde_reste("Sitz: [ADRESSE_1] 40, 24103 [ORT_1]", eintraege)
        self.assertIn("[ADRESSE_1] 40", [w for w, _ in moeglich])
        _, ohne = kern.finde_reste("Sitz: [ADRESSE_1], Kiel", eintraege)
        self.assertEqual([w for w, _ in ohne if w.startswith("[ADRESSE")], [])


# ------------------------------------------------------------
# Geschaeftsidee in Antraegen (Typ IDEE): Kern verallgemeinern,
# Kontext (Markt, Wettbewerb, Geschaeftsmodell) behalten
# ------------------------------------------------------------

ANTRAG = """EXIST-Gründungsstipendium: Vorhabenbeschreibung

Das Team um Dr. Jonas Petersen entwickelt ein Pflaster für Ausdauersportler. Unser Pflaster \
misst mit Mikronadeln aus Chitosan den Laktatwert im Schweiß und sendet ihn an eine App.
Zielgruppe sind ambitionierte Freizeitsportler, der Markt für Sport-Wearables in Deutschland \
liegt bei 1,2 Mrd. EUR. Wettbewerber sind die Pulsar Wearables AG und das Produkt FitBand Pro.
Geschäftsmodell: Verkauf des Pflasters für 9,90 EUR je Stück im Abo. Die Mikronadeln aus \
Chitosan lösen sich nach 12 Stunden auf.
"""

IDEE_STELLEN = [
    ("mit Mikronadeln aus Chitosan den Laktatwert im Schweiß", "ohne Blutentnahme einen Stoffwechselwert"),
    ("Mikronadeln aus Chitosan", "ein neuartiges Messprinzip"),
]


def baue_antrag_eintraege(text=ANTRAG):
    eintraege = [kern.Eintrag("Dr. Jonas Petersen", "PERSON", quelle="ki"),
                 kern.Eintrag("Pulsar Wearables AG", "FIRMA", quelle="wettbewerber", aktiv=False)]
    eintraege += [kern.Eintrag(t, "IDEE", quelle="ki", umschreibung=u) for t, u in IDEE_STELLEN]
    eintraege = kern.leite_schreibweisen_ab(eintraege, text)
    kern.zaehle_vorkommen(eintraege, text)
    return kern.vergib_platzhalter(eintraege, text=text)


class GeschaeftsideeTests(unittest.TestCase):

    def test_kategorie_vorhanden_und_an(self):
        self.assertIn(("Geschäftsidee (Kern schützen, Kontext behalten)", ("IDEE",), True), kern.KATEGORIEN)
        self.assertIn("IDEE", kern.LLM_TYPEN)
        self.assertNotIn("IDEE", kern.NAMEN_TYPEN)

    def test_kern_weg_kontext_bleibt(self):
        eintraege = baue_antrag_eintraege()
        anonym = kern.baue_anonymisierer(eintraege).auf_text(ANTRAG)
        for wort in ("Mikronadel", "Chitosan", "Laktat", "Petersen"):
            self.assertNotIn(wort, anonym)
        self.assertIn("misst [IDEE_1: ohne Blutentnahme einen Stoffwechselwert] und sendet", anonym)
        self.assertIn("Die [IDEE_1B: ein neuartiges Messprinzip] lösen sich", anonym)
        # Teilstelle der laengeren Stelle: gleiche Nummer mit Buchstabe
        # Kontext fuer die Bewertung bleibt lesbar, Wettbewerber ebenso
        for wort in ("Ausdauersportler", "1,2 Mrd. EUR", "Pulsar Wearables AG", "FitBand Pro",
                     "9,90 EUR", "im Abo"):
            self.assertIn(wort, anonym)
        sicher, _ = kern.finde_reste(anonym, eintraege)
        self.assertEqual(sicher, [])
        self.assertEqual(kern.finde_aehnliche(anonym, eintraege), [])

    def test_rueckweg_mit_und_ohne_umschreibung(self):
        eintraege = baue_antrag_eintraege()
        anonym = kern.baue_anonymisierer(eintraege).auf_text(ANTRAG)
        r = kern.baue_rueckuebersetzer(eintraege)
        self.assertEqual(r.auf_text(anonym), ANTRAG)
        # So schreiben externe KIs die Platzhalter typischerweise zurueck
        antwort = ("Die Lösung [IDEE_1] ist neu. \\[IDEE\\_1: ohne Blutentnahme\\] klingt gut, "
                   "IDEE_1B ebenso, [Idee 1: ein Wert für [PERSON_1]] auch.")
        r = kern.baue_rueckuebersetzer(eintraege)
        zurueck = r.auf_text(antwort)
        self.assertEqual(r.unbekannt, {})
        self.assertEqual(zurueck.count("mit Mikronadeln aus Chitosan den Laktatwert im Schweiß"), 3)
        self.assertIn("Mikronadeln aus Chitosan ebenso", zurueck)

    def test_umschreibung_verraet_nichts_was_ersetzt_wird(self):
        eintraege = [kern.Eintrag("Dr. Jonas Petersen", "PERSON"),
                     kern.Eintrag("Mikronadeln aus Chitosan", "IDEE", umschreibung="Messprinzip"),
                     kern.Eintrag("den Laktatwert im Schweiß", "IDEE",
                                  umschreibung="Wert, gemessen über [Mikronadeln aus Chitosan] von Dr. Jonas Petersen")]
        kern.vergib_platzhalter(eintraege, text=ANTRAG)
        anonym = kern.baue_anonymisierer(eintraege).auf_text(ANTRAG)
        self.assertNotIn("Chitosan", anonym)
        self.assertNotIn("Petersen", anonym)
        self.assertIn("[IDEE_2: Wert, gemessen über [IDEE_1] von [PERSON_1]]", anonym)
        r = kern.baue_rueckuebersetzer(eintraege)
        self.assertEqual(r.auf_text(anonym), ANTRAG)

    def test_ohne_umschreibung_nur_platzhalter(self):
        e = kern.Eintrag("Mikronadeln aus Chitosan", "IDEE")
        kern.vergib_platzhalter([e], text=ANTRAG)
        self.assertIn("Die [IDEE_1] lösen", kern.baue_anonymisierer([e]).auf_text(ANTRAG))
        # Umschreibung bei anderen Typen wird ignoriert
        p = kern.Eintrag("Dr. Jonas Petersen", "PERSON", umschreibung="ein Mann")
        kern.vergib_platzhalter([p], text=ANTRAG)
        self.assertIn("um [PERSON_1] entwickelt", kern.baue_anonymisierer([p]).auf_text(ANTRAG))

    def test_umschreibung_wird_bereinigt(self):
        self.assertEqual(kern.bereinige_umschreibung(" [Gerät]\n für  Sportler. "), "Gerät für Sportler")
        lang = kern.bereinige_umschreibung("wort " * 100)
        self.assertLessEqual(len(lang), kern.UMSCHREIBUNG_MAX + 2)

    def test_wettbewerber_kurzform_bleibt_ebenfalls(self):
        text = "Pulsar Wearables AG ist Marktführer. Pulsar Wearables verkauft viel, Pulsar Wearables wächst."
        eintraege = kern.leite_schreibweisen_ab(
            [kern.Eintrag("Pulsar Wearables AG", "FIRMA", quelle="wettbewerber", aktiv=False)], text)
        kurz = [e for e in eintraege if e.text == "Pulsar Wearables"]
        self.assertEqual(len(kurz), 1)
        self.assertFalse(kurz[0].aktiv)
        self.assertEqual(kurz[0].quelle, "wettbewerber")

    def test_schluessel_behaelt_umschreibung(self):
        eintraege = baue_antrag_eintraege()
        with tempfile.TemporaryDirectory() as ordner:
            pfad = kern.speichere_schluessel(os.path.join(ordner, "k.json"), eintraege)
            geladen, _ = kern.lade_schluessel(pfad)
        nach = {e.platzhalter: e.umschreibung for e in geladen}
        self.assertEqual(nach["[IDEE_1]"], "ohne Blutentnahme einen Stoffwechselwert")
        self.assertNotIn("[FIRMA_1]", nach)        # Wettbewerber nicht ersetzt -> nicht im Schluessel

    def test_ki_hinweis_nur_mit_idee_erweitert(self):
        self.assertEqual(kern.ki_hinweis([]), kern.KI_HINWEIS)
        self.assertIn("[IDEE_1", kern.ki_hinweis(baue_antrag_eintraege()))

    def test_word_und_pdf_mit_idee_hin_und_zurueck(self):
        """Selbsttest der exe (enthaelt eine Geschaeftsidee, die im PDF ueber
        einen Zeilenumbruch laeuft) auch hier ausfuehren."""
        import anonymisierer_selbsttest as st
        with tempfile.TemporaryDirectory() as ordner:
            protokoll = []
            for name, bauen in (("t.docx", st._baue_docx), ("t.pdf", st._baue_pdf)):
                pfad = os.path.join(ordner, name)
                bauen(pfad)
                st._pruefe_datei(pfad, protokoll)
        self.assertEqual(len(protokoll), 2)

    def test_verteilen_auf_zeilen(self):
        self.assertEqual(kern._verteile("eins zwei drei vier", [10, 10]), ["eins zwei", "drei vier"])
        self.assertEqual(kern._verteile("eins zwei", [1, 30]), ["", "eins zwei"])
        self.assertEqual(kern._verteile("eins zwei", [1, 30], erstes_noetig=True), ["eins", "zwei"])
        self.assertEqual(kern._verteile("eins zwei", [30, 1], letztes_noetig=True), ["eins", "zwei"])
        # PDF-Zeilen: Umschreibung wird ueber die Zeilen verteilt, nicht an eine gehaengt
        segmente = ["Unser Pflaster misst mit Mikronadeln aus", "Chitosan den Laktatwert im Schweiß und sendet"]
        r = kern.baue_anonymisierer(kern.vergib_platzhalter(
            [kern.Eintrag(IDEE_STELLEN[0][0], "IDEE", umschreibung="ohne Blutentnahme einen Stoffwechselwert")]))
        neue, _ = kern.ersetze_in_segmenten(segmente, [" "], r, ersatz_ans_ende=True)
        self.assertTrue(neue[0].startswith("Unser Pflaster misst [IDEE_1:"), neue)
        self.assertTrue(neue[1].endswith("Stoffwechselwert] und sendet"), neue)
        self.assertEqual(" ".join(neue), "Unser Pflaster misst [IDEE_1: ohne Blutentnahme einen "
                                         "Stoffwechselwert] und sendet")


# ------------------------------------------------------------
# Antraege: weitere Angaben, die ein Team erkennbar machen (Version 1.2)
# ------------------------------------------------------------

class AntragsRegelTests(unittest.TestCase):

    TEXT = ("Website: pulsewear.de, Profil linkedin.com/in/max-muster, Mail max@pulse.example. "
            "Siehe doi:10.1234/abc.2020.15 und ORCID 0000-0002-1825-0097. Vorprojekt mit "
            "Förderkennzeichen: 16KIS1234, EXIST-FKZ 03EGSSH042. Max Muster, geb. 12.03.1995 in "
            "Kiel; Date of birth: March 3, 1994. Abgabe am 12.03.2027. z.B. Node.js, usw. "
            "Das kostet 9,90 EUR.")

    def treffer(self, typen=None):
        typen = typen or [t for _, ts, an in kern.KATEGORIEN if an for t in ts]
        return {(e.typ, e.text) for e in kern.finde_regel_treffer(self.TEXT, typen) if e.aktiv}

    def test_neue_regeln(self):
        gefunden = self.treffer()
        for erwartet in [("WEB", "pulsewear.de"), ("WEB", "linkedin.com/in/max-muster"),
                         ("WEB", "doi:10.1234/abc.2020.15"), ("REGISTER", "0000-0002-1825-0097"),
                         ("AKTENZEICHEN", "16KIS1234"), ("AKTENZEICHEN", "03EGSSH042"),
                         ("DATUM", "12.03.1995"), ("DATUM", "March 3, 1994"),
                         ("EMAIL", "max@pulse.example")]:
            self.assertIn(erwartet, gefunden)

    def test_keine_fehlalarme(self):
        texte = {t for _, t in self.treffer()}
        for harmlos in ("z.B", "Node.js", "12.03.2027", "pulse.example", "9,90 EUR"):
            self.assertNotIn(harmlos, texte)   # Fristen/Betraege nur mit eigenem Haekchen

    def test_geburtsdatum_haengt_an_personen(self):
        ohne_personen = self.treffer([t for _, ts, an in kern.KATEGORIEN if an for t in ts if t != "PERSON"])
        self.assertNotIn(("DATUM", "12.03.1995"), ohne_personen)


class IdeeNachbesserungTests(unittest.TestCase):

    def test_ueberlappende_stellen_werden_verbunden(self):
        text = "Unser Pflaster misst mit Mikronadeln aus Chitosan den Laktatwert im Schweiß von Sportlern."
        eintraege = [kern.Eintrag("mit Mikronadeln aus Chitosan", "IDEE", umschreibung="mit neuen Elementen"),
                     kern.Eintrag("Chitosan den Laktatwert im Schweiß", "IDEE", umschreibung="einen Messwert")]
        eintraege = kern.verbinde_ueberlappende_ideen(eintraege, text)
        self.assertEqual(eintraege[-1].text, "mit Mikronadeln aus Chitosan den Laktatwert im Schweiß")
        self.assertEqual(eintraege[-1].umschreibung, "mit neuen Elementen, einen Messwert")
        kern.zaehle_vorkommen(eintraege, text)
        kern.vergib_platzhalter([e for e in eintraege if e.anzahl], text=text)
        anonym = kern.baue_anonymisierer(eintraege).auf_text(text)
        self.assertNotIn("Laktat", anonym)
        self.assertNotIn("Chitosan", anonym)
        self.assertEqual(kern.baue_rueckuebersetzer(eintraege).auf_text(anonym), text)

    def test_ohne_ueberlappung_nichts_neues(self):
        eintraege = baue_antrag_eintraege()
        self.assertEqual(len(kern.verbinde_ueberlappende_ideen(list(eintraege), ANTRAG)), len(eintraege))

    def test_stehengebliebene_fachwoerter_werden_gemeldet(self):
        text = ANTRAG + "Die Chitosan-Schicht ist patentiert. Unsere Kunden lieben das Produkt."
        eintraege = [kern.Eintrag(IDEE_STELLEN[0][0], "IDEE", umschreibung=IDEE_STELLEN[0][1])]
        kern.vergib_platzhalter(eintraege, text=text)
        anonym = kern.baue_anonymisierer(eintraege).auf_text(text)
        woerter = [w for w, _ in kern.finde_idee_reste(anonym, eintraege)]
        self.assertIn("Chitosan", woerter)        # steht noch in "Chitosan-Schicht" und am Ende
        self.assertIn("Mikronadeln", woerter)     # "Die Mikronadeln aus Chitosan loesen sich ..."
        self.assertNotIn("Laktatwert", woerter)   # nur in der ersetzten Stelle
        self.assertEqual(kern.finde_idee_reste(anonym, []), [])


def baue_docx_mit_objekten(pfad):
    """Word-Datei mit eingebettetem Excel-Objekt und einem Diagramm, dessen
    Daten in einer eingebetteten Excel-Datei stehen."""
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    r = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    dok = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {w} {r} '
           'xmlns:o="urn:schemas-microsoft-com:office:office" '
           'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
           'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
           'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"><w:body>'
           '<w:p><w:r><w:t>Finanzplan der Nordlicht Sensorik GmbH</w:t></w:r></w:p>'
           '<w:p><w:r><w:object><o:OLEObject ProgID="Excel.Sheet.12" r:id="rId5"/></w:object></w:r></w:p>'
           '<w:p><w:r><w:drawing><wp:inline><a:graphic><a:graphicData><c:chart r:id="rId6"/>'
           '</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p></w:body></w:document>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships '
            'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId5" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" '
            'Target="embeddings/Microsoft_Excel_Worksheet.xlsx"/>'
            '<Relationship Id="rId6" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart" '
            'Target="charts/chart1.xml"/></Relationships>')
    chart = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><c:chartSpace {r} '
             'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"><c:chart><c:plotArea>'
             '<c:barChart><c:ser><c:tx><c:v>Umsatz Nordlicht Sensorik GmbH</c:v></c:tx></c:ser></c:barChart>'
             '</c:plotArea></c:chart><c:externalData r:id="rId1"/></c:chartSpace>')
    chart_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships '
                  'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                  '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/package" '
                  'Target="../embeddings/Microsoft_Excel_Worksheet1.xlsx"/></Relationships>')
    import anonymisierer_selbsttest as st
    with zipfile.ZipFile(pfad, "w") as z:
        z.writestr("[Content_Types].xml", st._DOCX_TYPES)
        z.writestr("_rels/.rels", st._DOCX_RELS)
        z.writestr("word/document.xml", dok)
        z.writestr("word/_rels/document.xml.rels", rels)
        z.writestr("word/charts/chart1.xml", chart)
        z.writestr("word/charts/_rels/chart1.xml.rels", chart_rels)
        z.writestr("word/embeddings/Microsoft_Excel_Worksheet.xlsx", b"Nordlicht Sensorik GmbH (Objekt)")
        z.writestr("word/embeddings/Microsoft_Excel_Worksheet1.xlsx", b"Nordlicht Sensorik GmbH (Diagramm)")


class EingebetteteDateienTests(unittest.TestCase):

    def test_word_objekte_und_diagrammdaten_werden_entfernt(self):
        with tempfile.TemporaryDirectory() as ordner:
            pfad = os.path.join(ordner, "plan.docx")
            baue_docx_mit_objekten(pfad)
            dok = oeffne_dokument(pfad)
            e = [kern.Eintrag("Nordlicht Sensorik GmbH", "FIRMA")]
            kern.vergib_platzhalter(e)
            ziel = os.path.join(ordner, "plan_anonym.docx")
            # auch wenn "Bilder entfernen" aus ist
            statistik = dok.schreibe(ziel, kern.baue_anonymisierer(e), bilder_entfernen=False)
            self.assertEqual(statistik["objekte_entfernt"], 2)
            with zipfile.ZipFile(ziel) as z:
                namen = z.namelist()
                self.assertFalse([n for n in namen if "embeddings" in n])
                self.assertIn("word/charts/chart1.xml", namen)          # Diagramm bleibt
                for n in namen:
                    self.assertNotIn(b"Nordlicht", z.read(n), n)
                self.assertNotIn(b"oleObject", z.read("word/_rels/document.xml.rels"))


class ExcelTests(unittest.TestCase):

    def setUp(self):
        import importlib.util
        if importlib.util.find_spec("openpyxl") is None:   # nur zum Bauen der Testdatei
            self.skipTest("openpyxl nicht installiert")
        self.ordner = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.ordner, True)

    def baue(self):
        from openpyxl import Workbook
        from openpyxl.chart import BarChart, Reference
        from openpyxl.comments import Comment
        wb = Workbook()
        ws = wb.active
        ws.title = "Nordlicht Sensorik"
        ws["A1"] = "Finanzplan der Nordlicht Sensorik GmbH"
        ws["A2"] = "Verantwortlich: Dr. Jonas Petersen"
        ws["A2"].comment = Comment("Bitte prüfen", "Jonas Petersen")
        ws["A3"], ws["B3"], ws["C3"] = "Umsatz", 120000, 250000
        ws["A4"], ws["B4"], ws["C4"] = "Kosten", 80000, 90000
        ws["A5"], ws["B5"], ws["C5"] = "Gewinn", "=B3-B4", "='Nordlicht Sensorik'!C3-C4"
        ws["A6"] = "Material: Mikronadeln aus Chitosan"
        ws2 = wb.create_sheet("Annahmen")
        ws2["A1"] = "Wettbewerber: Pulsar Wearables AG"
        ws2["A2"] = '=CONCATENATE("Team ","Dr. Jonas Petersen")'
        diagramm = BarChart()
        diagramm.title = "Umsatz Nordlicht Sensorik GmbH"
        diagramm.add_data(Reference(ws, min_col=2, min_row=3, max_col=3, max_row=3), from_rows=True)
        ws.add_chart(diagramm, "E2")
        wb.properties.creator = "Jonas Petersen"
        pfad = os.path.join(self.ordner, "plan.xlsx")
        wb.save(pfad)
        return pfad

    def test_excel_hin_und_zurueck(self):
        from openpyxl import load_workbook
        pfad = self.baue()
        dok = oeffne_dokument(pfad)
        for erwartet in ("Finanzplan der Nordlicht Sensorik GmbH", "Wettbewerber: Pulsar Wearables AG",
                         "Umsatz Nordlicht Sensorik GmbH", "Nordlicht Sensorik"):
            self.assertIn(erwartet, dok.text)
        e = [kern.Eintrag("Nordlicht Sensorik GmbH", "FIRMA"), kern.Eintrag("Nordlicht Sensorik", "FIRMA"),
             kern.Eintrag("Dr. Jonas Petersen", "PERSON"), kern.Eintrag("Jonas Petersen", "PERSON"),
             kern.Eintrag("Pulsar Wearables AG", "FIRMA", quelle="wettbewerber", aktiv=False),
             kern.Eintrag("Mikronadeln aus Chitosan", "IDEE", umschreibung="neuartige Messelemente")]
        kern.zaehle_vorkommen(e, dok.text)
        kern.vergib_platzhalter(e, text=dok.text)
        anonym = os.path.join(self.ordner, "plan_anonym.xlsx")
        dok.schreibe(anonym, kern.baue_anonymisierer(e))

        with zipfile.ZipFile(anonym) as z:
            for n in z.namelist():
                for wort in (b"Petersen", b"Nordlicht", b"Chitosan"):
                    self.assertNotIn(wort, z.read(n), f"{wort!r} in {n}")
        text = lies_text(anonym)
        self.assertIn("Material: [IDEE_1: neuartige Messelemente]", text)
        self.assertIn("Pulsar Wearables AG", text)
        mappe = load_workbook(anonym)
        # Blattname ohne eckige Klammern, Formeln zeigen weiter auf das Blatt
        self.assertEqual(mappe.sheetnames, ["FIRMA_1B", "Annahmen"])
        self.assertEqual(mappe["FIRMA_1B"]["C5"].value, "='FIRMA_1B'!C3-C4")
        self.assertEqual(mappe["FIRMA_1B"]["B3"].value, 120000)          # Zahlen unveraendert
        self.assertEqual(mappe["Annahmen"]["A2"].value, '=CONCATENATE("Team ","PERSON_1")')

        zurueck = os.path.join(self.ordner, "plan_original.xlsx")
        r = kern.baue_rueckuebersetzer(e)
        oeffne_dokument(anonym).schreibe(zurueck, r, bereinigen=False)
        self.assertEqual(r.unbekannt, {})
        self.assertEqual(lies_text(zurueck), dok.text)
        mappe = load_workbook(zurueck)
        self.assertEqual(mappe.sheetnames, ["Nordlicht Sensorik", "Annahmen"])
        self.assertEqual(mappe["Nordlicht Sensorik"]["C5"].value, "='Nordlicht Sensorik'!C3-C4")

    def test_alte_excel_dateien_mit_klarer_meldung(self):
        for endung in (".xls", ".xlsm"):
            with self.assertRaises(ValueError) as fehler:
                oeffne_dokument(os.path.join(self.ordner, "plan" + endung))
            self.assertIn(".xlsx", str(fehler.exception))


def baue_test_docx(pfad):
    import docx
    from docx.shared import Inches
    from PIL import Image
    dok = docx.Document()
    dok.core_properties.author = "Jonas Petersen"
    dok.core_properties.last_modified_by = "Maria Lindqvist"
    dok.core_properties.title = "Lizenzvertrag Nordlicht"
    dok.sections[0].header.paragraphs[0].text = "Nordlicht Sensorik GmbH – vertraulich"
    dok.sections[0].footer.paragraphs[0].text = "Kontakt: j.petersen@nordlicht-sensorik.example"
    for zeile in VERTRAG.split("\n"):
        dok.add_paragraph(zeile)
    # Name ueber drei unterschiedlich formatierte Abschnitte verteilt
    p = dok.add_paragraph("Unterzeichnet von ")
    p.add_run("Dr. Jo").bold = True
    p.add_run("nas Peter")
    p.add_run("sen").italic = True
    p.add_run(" in Kiel.")
    # Name mit Zeilenumbruch mittendrin
    p = dok.add_paragraph()
    lauf = p.add_run("Prof. Dr. Maria")
    lauf.add_break()
    p.add_run("Lindqvist (Lizenzgeber)")
    tabelle = dok.add_table(rows=1, cols=2)
    tabelle.cell(0, 0).text = "Ansprechpartner"
    tabelle.cell(0, 1).text = "Dr. Jonas Petersen, Hafenstraße 12"
    kommentar_lauf = dok.paragraphs[0].runs[0]
    dok.add_comment(kommentar_lauf, text="Bitte mit Herrn Petersen abstimmen", author="Maria Lindqvist",
                    initials="ML")
    bild = io.BytesIO()
    Image.new("RGB", (120, 40), (155, 10, 125)).save(bild, "PNG")
    bild.seek(0)
    dok.add_picture(bild, width=Inches(1))
    dok.save(pfad)

    # Nachverfolgte Loeschung von Hand einfuegen (kann python-docx nicht)
    with zipfile.ZipFile(pfad) as z:
        inhalte = {n: z.read(n) for n in z.namelist()}
    geloescht = ('<w:p><w:del w:id="900" w:author="Jonas Petersen" w:date="2026-01-01T00:00:00Z">'
                 '<w:r><w:delText>Alt: Vertreter war Lindqvist</w:delText></w:r></w:del></w:p>')
    xml = inhalte["word/document.xml"].decode("utf-8")
    inhalte["word/document.xml"] = xml.replace("<w:sectPr", geloescht + "<w:sectPr", 1).encode("utf-8")
    inhalte["docProps/thumbnail.jpeg"] = b"JPEG mit Petersen im Bild"
    with zipfile.ZipFile(pfad, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in inhalte.items():
            z.writestr(n, d)


class WordTests(unittest.TestCase):

    def setUp(self):
        self.ordner = tempfile.mkdtemp()
        self.original = os.path.join(self.ordner, "vertrag.docx")
        baue_test_docx(self.original)

    def tearDown(self):
        shutil.rmtree(self.ordner, ignore_errors=True)

    def test_word_hin_und_zurueck(self):
        import docx
        dok = oeffne_dokument(self.original)
        for wort in ("Dr. Jonas Petersen in Kiel", "Maria Lindqvist (Lizenzgeber)",
                     "vertraulich", "Alt: Vertreter war Lindqvist", "Hafenstraße 12",
                     "Bitte mit Herrn Petersen"):
            self.assertIn(wort, dok.text)           # Kopfzeile, Tabelle, Kommentar, Geloeschtes gelesen
        self.assertEqual(dok.bilder, 1)
        eintraege = baue_eintraege(dok.text)

        anonym = os.path.join(self.ordner, "vertrag_anonym.docx")
        ersetzer = kern.baue_anonymisierer(eintraege)
        statistik = dok.schreibe(anonym, ersetzer)
        self.assertEqual(statistik["bilder_entfernt"], 1)
        self.assertGreater(ersetzer.gesamt(), 15)

        # Kernpruefung: KEINE Datei im Archiv enthaelt noch einen Originalnamen --
        # weder Text noch Eigenschaften, Kommentar-Autoren, Vorschaubild.
        with zipfile.ZipFile(anonym) as z:
            self.assertNotIn("docProps/thumbnail.jpeg", z.namelist())
            self.assertFalse([n for n in z.namelist() if n.startswith("word/media/")])
            for name in z.namelist():
                roh = z.read(name)
                for wort in GEHEIM + ["Maria", "Jonas"]:
                    self.assertNotIn(wort.encode("utf-8"), roh, f"{wort!r} noch in {name}")
        sicher, _ = kern.finde_reste(lies_text(anonym), eintraege)
        self.assertEqual(sicher, [])

        # Datei muss sich weiterhin als Word-Dokument oeffnen lassen, Format erhalten
        neu = docx.Document(anonym)
        fett = [r for p in neu.paragraphs for r in p.runs if r.bold]
        self.assertTrue(any("[PERSON_" in r.text for r in fett))
        self.assertEqual(len(neu.tables), 1)

        # Zurueck: Text identisch zum Original
        zurueck = os.path.join(self.ordner, "vertrag_zurueck.docx")
        r = kern.baue_rueckuebersetzer(eintraege)
        oeffne_dokument(anonym).schreibe(zurueck, r, bereinigen=False)
        self.assertEqual(r.unbekannt, {})
        erwartet = dok.text.replace("Dr. Maria Lindqvist", "Dr. Maria Lindqvist")
        self.assertEqual(kern.normalisiere_leerraum(lies_text(zurueck)),
                         kern.normalisiere_leerraum(erwartet))

    def test_platzhalter_von_word_zerteilt(self):
        """Word zerlegt '[PERSON_1]' gern in mehrere Abschnitte (Rechtschreibpruefung)."""
        import docx
        pfad = os.path.join(self.ordner, "antwort.docx")
        dok = docx.Document()
        p = dok.add_paragraph("Haftung: ")
        for stueck in ("[PER", "SON", "_1", "] und [FIRMA_1]."):
            p.add_run(stueck)
        dok.save(pfad)
        eintraege = [kern.Eintrag("Dr. Jonas Petersen", "PERSON", platzhalter="[PERSON_1]"),
                     kern.Eintrag("Nordlicht Sensorik GmbH", "FIRMA", platzhalter="[FIRMA_1]")]
        ziel = os.path.join(self.ordner, "antwort_original.docx")
        oeffne_dokument(pfad).schreibe(ziel, kern.baue_rueckuebersetzer(eintraege), bereinigen=False)
        self.assertIn("Haftung: Dr. Jonas Petersen und Nordlicht Sensorik GmbH.", lies_text(ziel))


# ------------------------------------------------------------
# PDF
# ------------------------------------------------------------

def baue_test_pdf(pfad):
    import pymupdf
    dok = pymupdf.open()
    seite = dok.new_page()
    y = 72
    for zeile in VERTRAG.split("\n"):
        # lange Zeilen umbrechen wie ein echter Vertrag (Namen koennen ueber Zeilen laufen)
        while zeile:
            stueck, zeile = zeile[:78], zeile[78:]
            if zeile and " " in stueck:
                schnitt = stueck.rfind(" ")
                stueck, zeile = stueck[:schnitt], stueck[schnitt + 1:] + zeile
            seite.insert_text((72, y), stueck, fontsize=10, fontname="tiro")
            y += 13
        y += 4
    # Silbentrennung und Name ueber Zeilenumbruch
    seite.insert_text((72, y + 10), "Zustimmung durch Frau Prof. Dr. Maria Lind-", fontsize=10, fontname="helv")
    seite.insert_text((72, y + 23), "qvist und Herrn Dr. Jonas", fontsize=10, fontname="helv")
    seite.insert_text((72, y + 36), "Petersen erforderlich.", fontsize=10, fontname="hebo")
    seite.draw_line((72, y + 45), (400, y + 45))
    pix = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 80, 30))
    pix.clear_with(120)
    seite.insert_image((400, 30, 480, 60), pixmap=pix)                     # "Logo"
    seite.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 60, 200, 80),
                       "uri": "mailto:j.petersen@nordlicht-sensorik.example"})
    dok.set_metadata({"author": "Jonas Petersen", "title": "Lizenzvertrag Nordlicht Sensorik"})
    dok.save(pfad)
    dok.close()


def _pdf_texte(pfad):
    """Text mit drei unabhaengigen Leseprogrammen (so wie verschiedene KIs ein PDF lesen)."""
    import pymupdf
    import pypdf
    texte = {"pymupdf": "\n".join(s.get_text() for s in pymupdf.open(pfad)),
             "pypdf": "\n".join(s.extract_text() for s in pypdf.PdfReader(pfad).pages)}
    if shutil.which("pdftotext"):
        texte["pdftotext"] = subprocess.run(["pdftotext", pfad, "-"], capture_output=True,
                                            text=True).stdout
    return texte


class PdfTests(unittest.TestCase):

    def setUp(self):
        self.ordner = tempfile.mkdtemp()
        self.original = os.path.join(self.ordner, "vertrag.pdf")
        baue_test_pdf(self.original)

    def tearDown(self):
        shutil.rmtree(self.ordner, ignore_errors=True)

    def test_pdf_hin_und_zurueck(self):
        import pymupdf
        dok = oeffne_dokument(self.original)
        self.assertIn("Prof. Dr. Maria Lindqvist und Herrn Dr. Jonas Petersen erforderlich", dok.text)
        eintraege = baue_eintraege(dok.text)
        anonym = os.path.join(self.ordner, "vertrag_anonym.pdf")
        statistik = dok.schreibe(anonym, kern.baue_anonymisierer(eintraege))
        self.assertEqual(statistik["bilder_entfernt"], 1)
        self.assertEqual(statistik["zeichen_nicht_darstellbar"], 0)

        for programm, text in _pdf_texte(anonym).items():
            for wort in GEHEIM + ["qvist", "Lind-"]:
                self.assertNotIn(wort, text, f"{wort!r} noch lesbar mit {programm}")
            # Platzhalter stehen IM Satz, nicht am Seitenende angehaengt
            flach = kern.normalisiere_leerraum(text)
            self.assertRegex(flach, r"vertreten durch den Geschäftsführer \[PERSON_\d+\], eingetragen",
                             f"Lesereihenfolge falsch mit {programm}")
            self.assertRegex(flach, r"Rückfragen an \[EMAIL_1\] oder Tel\.: \[TELEFON_1\]")

        with open(anonym, "rb") as f:
            roh = f.read()
        for wort in (b"Petersen", b"Nordlicht", b"mailto"):
            self.assertNotIn(wort, roh)
        neu = pymupdf.open(anonym)
        self.assertFalse(any(neu.metadata.get(k) for k in ("author", "title")))
        self.assertEqual(sum(len(s.get_image_info()) for s in neu), 0)
        self.assertEqual(sum(len(s.get_links()) for s in neu), 0)
        self.assertGreaterEqual(len(neu[0].get_drawings()), 1)          # Linie bleibt
        self.assertEqual(len(neu), 1)
        sicher, _ = kern.finde_reste(lies_text(anonym), eintraege)
        self.assertEqual(sicher, [])

        zurueck = os.path.join(self.ordner, "vertrag_zurueck.pdf")
        r = kern.baue_rueckuebersetzer(eintraege)
        oeffne_dokument(anonym).schreibe(zurueck, r, bereinigen=False)
        self.assertEqual(r.unbekannt, {})
        self.assertEqual(kern.normalisiere_leerraum(lies_text(zurueck)),
                         kern.normalisiere_leerraum(dok.text))

    def test_scan_wird_per_texterkennung_gelesen(self):
        import pymupdf
        import anonymisierer_pdf
        if not anonymisierer_pdf.finde_tessdata():
            self.skipTest("Tesseract nicht installiert")
        quelle = pymupdf.open(self.original)
        pix = quelle[0].get_pixmap(dpi=200)
        scan = pymupdf.open()
        seite = scan.new_page(width=quelle[0].rect.width, height=quelle[0].rect.height)
        seite.insert_image(seite.rect, pixmap=pix)
        scan_pfad = os.path.join(self.ordner, "scan.pdf")
        scan.save(scan_pfad)

        dok = oeffne_dokument(scan_pfad)
        self.assertEqual(dok.ocr_seiten, 1)
        self.assertTrue(dok.hinweise)
        self.assertIn("Nordlicht Sensorik GmbH", dok.text)
        eintraege = baue_eintraege(dok.text)
        anonym = os.path.join(self.ordner, "scan_anonym.pdf")
        # Bilder ausdruecklich NICHT abgewaehlt -- das Scan-Bild muss trotzdem weg
        dok.schreibe(anonym, kern.baue_anonymisierer(eintraege), bilder_entfernen=False)
        neu = pymupdf.open(anonym)
        self.assertEqual(len(neu[0].get_image_info()), 0)
        text = neu[0].get_text()
        self.assertIn("[FIRMA_", text)
        for wort in ("Petersen", "Nordlicht", "Lindqvist"):
            self.assertNotIn(wort, text)

    def test_fehlerhafte_textebene_eines_scans_wird_neu_erkannt(self):
        """Issue #130: Der Scanner hat schon Text erkannt, aber ohne Deutsch.
        Dann liest das Programm die Seite selbst neu (hier ohne Tesseract: die
        Texterkennung wird durch eine Seite mit richtigem Text ersetzt)."""
        import pymupdf
        import anonymisierer_pdf
        schlecht = ("Die Nordlicht Sensorik GmbH Gbernimmt regelmaBig die Kosten fur die "
                    "Férderung beziiglich der Musterstrage 12 gemaB Anlage 2.")
        gut = ("Die Nordlicht Sensorik GmbH übernimmt regelmäßig die Kosten für die "
               "Förderung bezüglich der Musterstraße 12 gemäß Anlage 2.")

        def seite_mit(text, bild):
            dok = pymupdf.open()
            seite = dok.new_page(width=595, height=842)
            if bild:
                pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 80), False)
                pix.clear_with(230)
                seite.insert_image(seite.rect, pixmap=pix)
            seite.insert_textbox(pymupdf.Rect(50, 50, 545, 300), text, fontsize=11)
            return dok

        scan_pfad = os.path.join(self.ordner, "scan_mit_textebene.pdf")
        seite_mit(schlecht, bild=True).save(scan_pfad)
        richtige = seite_mit(gut, bild=False)
        struktur = richtige[0].get_text("dict", flags=anonymisierer_pdf.LESE_FLAGS)

        alt = anonymisierer_pdf.PdfDokument._lies_mit_ocr
        try:
            anonymisierer_pdf.PdfDokument._lies_mit_ocr = lambda self, seite, tessdata: struktur
            dok = anonymisierer_pdf.PdfDokument(scan_pfad)
            self.assertEqual(dok.neu_erkannt, [1])
            self.assertIn("Musterstraße", dok.text)
            self.assertTrue(any("neu erkannt" in h for h in dok.hinweise))

            anonymisierer_pdf.PdfDokument._lies_mit_ocr = lambda self, seite, tessdata: None
            dok = anonymisierer_pdf.PdfDokument(scan_pfad)
            self.assertEqual(dok.neu_erkannt, [])
            self.assertIn("Musterstrage", dok.text)
            self.assertTrue(any("verstümmelt" in h for h in dok.hinweise))
        finally:
            anonymisierer_pdf.PdfDokument._lies_mit_ocr = alt

        # Gute Textebene eines Scans bleibt, wie sie ist
        gut_pfad = os.path.join(self.ordner, "scan_gut.pdf")
        seite_mit(gut, bild=True).save(gut_pfad)
        self.assertEqual(anonymisierer_pdf.PdfDokument(gut_pfad).neu_erkannt, [])

    def test_textebene_fragwuerdig(self):
        self.assertTrue(kern.textebene_fragwuerdig(
            "Die Firma Gbernimmt regelmaBig die Kosten fur die Férderung beziiglich des Vertrags."))
        self.assertFalse(kern.textebene_fragwuerdig(
            "Die Firma übernimmt regelmäßig die Kosten für die Förderung bezüglich des Vertrags."))
        self.assertFalse(kern.textebene_fragwuerdig("The Licensee shall pay the fees of GmbH partners. " * 30))
        ohne_umlaute = "Der Vertrag wird mit der Firma und dem Institut geschlossen und gilt fort. " * 15
        self.assertTrue(kern.textebene_fragwuerdig(ohne_umlaute))

    def test_textdatei(self):
        pfad = os.path.join(self.ordner, "v.txt")
        with open(pfad, "w", encoding="utf-8") as f:
            f.write(VERTRAG)
        dok = oeffne_dokument(pfad)
        eintraege = baue_eintraege(dok.text)
        a, z = os.path.join(self.ordner, "a.txt"), os.path.join(self.ordner, "z.txt")
        dok.schreibe(a, kern.baue_anonymisierer(eintraege))
        oeffne_dokument(a).schreibe(z, kern.baue_rueckuebersetzer(eintraege), bereinigen=False)
        self.assertNotIn("Petersen", lies_text(a))
        self.assertEqual(lies_text(z), VERTRAG)
        with self.assertRaises(ValueError):
            oeffne_dokument(os.path.join(self.ordner, "alt.doc"))


# ------------------------------------------------------------
# LM Studio (Attrappe: kleiner lokaler Server, der wie LM Studio antwortet)
# ------------------------------------------------------------

class _LmStudioAttrappe(http.server.BaseHTTPRequestHandler):
    anfragen = []
    antworten = []

    def log_message(self, *a):
        pass

    def _sende(self, code, daten):
        roh = json.dumps(daten).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(roh)))
        self.end_headers()
        self.wfile.write(roh)

    def do_GET(self):
        # Verhaelt sich wie LM Studio vor 0.4 (ohne native /api/v1-Schnittstelle)
        if self.path.startswith("/api/"):
            self._sende(404, {"error": "unbekannt"})
        else:
            self._sende(200, {"data": [{"id": "test-modell"}]})

    def do_POST(self):
        anfrage = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).anfragen.append(anfrage)
        antwort = type(self).antworten.pop(0)
        if antwort is None:
            self._sende(500, {"error": "kaputt"})
        else:
            self._sende(200, {"choices": [{"message": {"content": antwort}}]})


class LlmTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _LmStudioAttrappe)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/v1/chat/completions"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def test_verbindung(self):
        ok, meldung = llm.pruefe_verbindung(self.url, "test-modell")
        self.assertTrue(ok)
        self.assertIn("test-modell", meldung)
        # 127.0.0.2: nicht "dieser Rechner" im Sinne von lm_studio, es wird
        # also nicht versucht, LM Studio zu starten -- und ohne Bestaetigung
        # auch nichts dorthin geschickt (Issue #16).
        ok, meldung = llm.pruefe_verbindung("http://127.0.0.2:9/v1/chat/completions")
        self.assertFalse(ok)
        self.assertIn("nicht auf diesem Rechner", meldung)

    def test_erkennung_prueft_antwort_des_modells(self):
        _LmStudioAttrappe.anfragen.clear()
        _LmStudioAttrappe.antworten[:] = ["""Hier ist das Ergebnis:
```json
{"treffer": [
  {"text": "Dr. Jonas Petersen", "typ": "PERSON"},
  {"text": "Nordlicht  Sensorik GmbH", "typ": "FIRMA"},
  {"text": "Erika Erfunden", "typ": "PERSON"},
  {"text": "Lizenzgeber", "typ": "FIRMA"},
  {"text": "25.000,00 EUR", "typ": "BETRAG"},
  {"text": "AquaSense", "typ": "BEGRIFF"}
]}
```"""]
        eintraege, fehler, n = llm.finde_namen_mit_llm(VERTRAG, self.url, "", list(kern.TYPEN))
        self.assertEqual((n, fehler), (1, []))
        self.assertEqual({(e.text, e.typ) for e in eintraege},
                         {("Dr. Jonas Petersen", "PERSON"), ("Nordlicht Sensorik GmbH", "FIRMA"),
                          ("AquaSense", "BEGRIFF")})   # erfunden / Rolle / falscher Typ verworfen
        gesendet = _LmStudioAttrappe.anfragen[0]
        self.assertEqual([m["role"] for m in gesendet["messages"]], ["user"])   # keine System-Rolle
        self.assertIn("Hafenstraße", gesendet["messages"][0]["content"])

    def test_fehlgeschlagene_abschnitte_werden_gemeldet(self):
        langer_text = (VERTRAG + "\n") * 6            # -> mehrere Abschnitte
        n_erwartet = len(llm.teile_in_abschnitte(langer_text))
        self.assertGreater(n_erwartet, 1)
        abgeschnitten = '{"treffer": [{"text": "Dr. Jonas Petersen", "typ": "PERSON"}, {"text": "Nordl'
        _LmStudioAttrappe.antworten[:] = [None, abgeschnitten] + ["Keine Ahnung."] * (n_erwartet - 2)
        fortschritt = []
        eintraege, fehler, n = llm.finde_namen_mit_llm(
            langer_text, self.url, "modell-x", ["PERSON"], melde=lambda a, b: fortschritt.append((a, b)))
        self.assertEqual(n, n_erwartet)
        self.assertEqual([e.text for e in eintraege], ["Dr. Jonas Petersen"])   # aus abgeschnittenem JSON gerettet
        self.assertEqual([nr for nr, _ in fehler], [1] + list(range(3, n_erwartet + 1)))
        self.assertEqual(fortschritt[-1], (n_erwartet, n_erwartet))

    def test_wettbewerber_nur_bei_antraegen_behalten(self):
        antwort = json.dumps({"treffer": [
            {"text": "Dr. Jonas Petersen", "typ": "PERSON"},
            {"text": "Pulsar Wearables AG", "typ": "WETTBEWERBER"}]})
        _LmStudioAttrappe.anfragen.clear()
        _LmStudioAttrappe.antworten[:] = [antwort, antwort]
        mit, _, _ = llm.finde_namen_mit_llm(ANTRAG, self.url, "", list(kern.TYPEN), wettbewerber_behalten=True)
        ohne, _, _ = llm.finde_namen_mit_llm(ANTRAG, self.url, "", list(kern.TYPEN))
        self.assertEqual({(e.text, e.typ, e.aktiv, e.quelle) for e in mit},
                         {("Dr. Jonas Petersen", "PERSON", True, "ki"),
                          ("Pulsar Wearables AG", "FIRMA", False, "wettbewerber")})
        self.assertEqual([e.text for e in ohne], ["Dr. Jonas Petersen"])
        prompt_mit, prompt_ohne = (a["messages"][0]["content"] for a in _LmStudioAttrappe.anfragen)
        self.assertIn("- WETTBEWERBER:", prompt_mit)
        self.assertNotIn("WETTBEWERBER", prompt_ohne)

    def test_idee_stellen_werden_geprueft(self):
        _LmStudioAttrappe.anfragen.clear()
        _LmStudioAttrappe.antworten[:] = ["""```json
{"stellen": [
  {"text": "mit Mikronadeln aus Chitosan den Laktatwert im Schweiß", "umschreibung": "ohne Blutentnahme [einen] Stoffwechselwert"},
  {"text": "mit Mikronadeln aus Chitosan den Laktatwert misst", "umschreibung": "umformuliert"},
  {"text": "Mikronadeln aus Chitosan", "umschreibung": "Mikronadeln aus Chitosan"},
  {"text": "App", "umschreibung": "Software"}
]}
```"""]
        eintraege, fehler, n, verworfen = llm.finde_idee_mit_llm(ANTRAG, self.url, "", "streng")
        self.assertEqual((n, fehler, verworfen), (1, [], 1))
        self.assertEqual([(e.text, e.typ, e.umschreibung) for e in eintraege],
                         [("mit Mikronadeln aus Chitosan den Laktatwert im Schweiß", "IDEE",
                           "ohne Blutentnahme einen Stoffwechselwert"),
                          ("Mikronadeln aus Chitosan", "IDEE", "")])  # Umschreibung = Original -> leer
        # "App" ist ein allgemeines Wort (STOPPWOERTER, Version 1.5) und faellt weg
        prompt = _LmStudioAttrappe.anfragen[0]["messages"][0]["content"]
        self.assertIn("konkrete Beschreibungen des eigenen Produkts", prompt)   # Stufe "streng"
        self.assertIn("Unser Pflaster", prompt)

    def test_widerspruch_wettbewerber_entscheidet_haeufigkeit(self):
        # Mal als Wettbewerber, mal als Firma gemeldet (Version 1.6):
        # selten genannt -> Wettbewerber, ohne Haekchen, "bitte prüfen"
        for typen in (("WETTBEWERBER", "FIRMA"), ("FIRMA", "WETTBEWERBER")):
            _LmStudioAttrappe.antworten[:] = [json.dumps({"treffer": [
                {"text": "Pulsar Wearables AG", "typ": t} for t in typen]})]
            eintraege, _, _ = llm.finde_namen_mit_llm(ANTRAG, self.url, "", list(kern.TYPEN),
                                                      wettbewerber_behalten=True)
            self.assertEqual([(e.text, e.aktiv, e.quelle) for e in eintraege],
                             [("Pulsar Wearables AG", False, "wettbewerber_pruefen")])
        self.assertIn("wettbewerber_pruefen", kern.QUELLE_ANZEIGE)
        # Das eigene Start-up steht oft im Text (auch in der Vergleichstabelle) -> ersetzen
        oft = ANTRAG + " Die Pulsar Wearables AG wächst. Pulsar Wearables AG ... Pulsar Wearables AG." * 2
        _LmStudioAttrappe.antworten[:] = [json.dumps({"treffer": [
            {"text": "Pulsar Wearables AG", "typ": "WETTBEWERBER"},
            {"text": "Pulsar Wearables AG", "typ": "FIRMA"}]})] * 5
        eintraege, _, _ = llm.finde_namen_mit_llm(oft, self.url, "", list(kern.TYPEN),
                                                  wettbewerber_behalten=True)
        self.assertEqual([(e.text, e.aktiv, e.quelle) for e in eintraege], [("Pulsar Wearables AG", True, "ki")])

    def test_idee_schutzstufen_bauen_aufeinander_auf(self):
        v, a, st = (llm.IDEE_STUFEN[k][0] for k in ("vorsichtig", "ausgewogen", "streng"))
        self.assertTrue(a.startswith(v) and st.startswith(a) and len(v) < len(a) < len(st))
        self.assertEqual(llm.IDEE_STANDARD_STUFE, "ausgewogen")

    def test_idee_abschnitt_fehlgeschlagen(self):
        _LmStudioAttrappe.antworten[:] = ["kein json"]
        eintraege, fehler, n, verworfen = llm.finde_idee_mit_llm(ANTRAG, self.url, "")
        self.assertEqual((eintraege, [nr for nr, _ in fehler], n), ([], [1], 1))

    def test_lokale_adresse(self):
        for url in ("http://localhost:1234/v1/chat/completions", "http://127.0.0.1:1234/v1",
                    "http://192.168.1.20:1234/v1", "http://10.0.0.5:1234", "http://ki-server:1234/v1"):
            self.assertTrue(llm.ist_lokale_adresse(url), url)
        for url in ("https://api.openai.com/v1/chat/completions", "http://8.8.8.8:1234/v1",
                    "https://lmstudio.example.com/v1"):
            self.assertFalse(llm.ist_lokale_adresse(url), url)

# ------------------------------------------------------------
# Barrierearmut: Farbkontraste der Oberflaeche nachrechnen (WCAG 2.x)
# ------------------------------------------------------------

    def test_rollen_gruppen_und_allgemeine_begriffe_keine_namen(self):
        """Version 1.5: Das Modell meldete Rollen (CEO), gegenderte Gruppen
        und Begriffe wie MVP als Namen. Ersetzt fehlen sie der Bewertung."""
        text = ("Erika Beispiel ist CEO. Das MVP testen Imker:innen und PartnerInnen "
                "über eine API. Gefördert vom EXIST-Gründungsstipendium.")
        _LmStudioAttrappe.anfragen.clear()
        _LmStudioAttrappe.antworten[:] = [json.dumps({"treffer": [
            {"text": "Erika Beispiel", "typ": "PERSON"}, {"text": "CEO", "typ": "PERSON"},
            {"text": "MVP", "typ": "BEGRIFF"}, {"text": "Imker:innen", "typ": "FIRMA"},
            {"text": "PartnerInnen", "typ": "FIRMA"}, {"text": "API", "typ": "BEGRIFF"},
            {"text": "EXIST-Gründungsstipendium", "typ": "BEGRIFF"}]})]
        eintraege, _, _ = llm.finde_namen_mit_llm(text, self.url, "", list(kern.TYPEN))
        self.assertEqual([e.text for e in eintraege], ["Erika Beispiel"])

    def test_idee_in_kleineren_abschnitten(self):
        self.assertLess(llm.IDEE_ABSCHNITT_ZEICHEN, llm.ABSCHNITT_ZEICHEN)
        _LmStudioAttrappe.anfragen.clear()
        langer_text = ("Unser Pflaster misst den Laktatwert. " * 30 + "\n") * 4      # ca. 4500 Zeichen
        _LmStudioAttrappe.antworten[:] = ['{"stellen": []}'] * 3
        _, fehler, n, _ = llm.finde_idee_mit_llm(langer_text, self.url, "")
        self.assertEqual((fehler, n), ([], 2))
        prompt = _LmStudioAttrappe.anfragen[0]["messages"][0]["content"]
        self.assertIn("Aufzählungen", prompt)
        self.assertIn("Team (Ausbildung", prompt)

def _leuchtdichte(hex_farbe):
    werte = [int(hex_farbe[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [w / 12.92 if w <= 0.03928 else ((w + 0.055) / 1.055) ** 2.4 for w in werte]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def kontrast(a, b):
    la, lb = sorted((_leuchtdichte(a), _leuchtdichte(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


class KontrastTests(unittest.TestCase):

    def test_alle_textfarben_erfuellen_wcag_aa(self):
        try:
            import anonymisierer_gui as g
        except SystemExit:
            self.skipTest("tkinter/customtkinter nicht installiert")
        # Hintergruende, auf denen Text steht: (hell, dunkel)
        flaechen = {"Fenster": ("#EBEBEB", "#242424"), "Kasten": ("#DBDBDB", "#2B2B2B"),
                    "Liste": ("#FFFFFF", "#1F1F1F"), "Statuszeile": ("#E6E6E6", "#333333"),
                    "Textfeld": ("#F9F9FA", "#1D1E1E")}
        texte = {"Ueberschrift": g.FARBE_UEBERSCHRIFT, "Text": g.FARBE_TEXT, "Hinweis": g.FARBE_HINWEIS,
                 "Gut": g.FARBE_GUT, "Warnung": g.FARBE_WARNUNG, "Fehler": g.FARBE_FEHLER}
        for t_name, farbe in texte.items():
            for f_name, flaeche in flaechen.items():
                for modus in (0, 1):
                    wert = kontrast(farbe[modus], flaeche[modus])
                    self.assertGreaterEqual(wert, 4.5, f"{t_name} auf {f_name} ({'dunkel' if modus else 'hell'}): {wert:.2f}")
        feste = [("#FFFFFF", g.CAU_MAGENTA), ("#FFFFFF", g.CAU_MAGENTA_HOVER), ("#FFFFFF", "#A3001E"),
                 ("#FFFFFF", g.CAU_NEAR_BLACK), (g.SEITENLEISTE_HINWEIS, g.CAU_NEAR_BLACK),
                 ("#FFFFFF", g.FARBE_AUS_FLAECHE[0]), ("#FFFFFF", "#5A5A5A"), ("#FFFFFF", "#4A4A4A")]
        for vorn, hinten in feste:
            self.assertGreaterEqual(kontrast(vorn, hinten), 4.5, f"{vorn} auf {hinten}")
        # Bedienelemente/Fokusrahmen brauchen mind. 3:1 zur Umgebung
        for modus in (0, 1):
            for f_name, flaeche in flaechen.items():
                self.assertGreaterEqual(kontrast(g.FARBE_FOKUS[modus], flaeche[modus]), 3.0)
        # Zur Einordnung: genau das Problem, das hier vermieden wird
        self.assertLess(kontrast(g.CAU_MAGENTA, g.CAU_NEAR_BLACK), 3.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class AnhangTests(unittest.TestCase):
    """Absichtserklaerungen, Partnerbriefe und gezeichnete Unterschriften.
    Alle Namen frei erfunden."""

    def test_erkennung_nach_ueberschrift_und_brief(self):
        seiten = [
            "Vorhabenbeschreibung\nSehr geehrte Jury\nMit freundlichen Grüßen",   # Seite 1 bleibt
            "Kapitel 2\nAbsichtserklärungen liegen von drei Partnern vor",          # Fliesstext
            "Nordlicht Sensorik GmbH\nBetreff: Letter of Intent\nSehr geehrte Damen und Herren",
            "Wir freuen uns.\nMit freundlichen Grüßen\nDr. Jonas Petersen",         # Seite 2 des Briefs
            "Anlage 3: Lebenslauf\nJonas Petersen",
            "Sehr geehrter Herr Petersen,\nwir unterstützen das Vorhaben.\nBeste Grüße",
        ]
        a = kern.erkenne_anhaenge(seiten)
        self.assertEqual([x["seiten"] for x in a], [[2, 3], [4], [5]])
        self.assertEqual([x["art"] for x in a], ["Absichtserklärung", "Anlage", "Brief / Partnerzuschrift"])
        self.assertEqual([x["vorschlag"] for x in a], [True, False, True])

    def test_scans_nur_als_anhang_wenn_wenige(self):
        self.assertEqual(kern.erkenne_anhaenge(["a", "b", "c", "d"], {3})[0]["art"], "eingescannte Seite")
        self.assertEqual(kern.erkenne_anhaenge(["a", "b", "c", "d"], {0, 1, 2}), [])

    def test_vermerk_ohne_inhalt(self):
        self.assertEqual(kern.anhang_vermerk("Absichtserklärung", 2), "[Anlage entfernt: Absichtserklärung, 2 Seiten]")

    def test_pdf_anhang_raus_unterschrift_weg_tabelle_bleibt(self):
        import pymupdf
        with tempfile.TemporaryDirectory() as ordner:
            pfad = os.path.join(ordner, "antrag.pdf")
            d = pymupdf.open()
            s = d.new_page()
            s.insert_text((72, 72), "Vorhabenbeschreibung der Nordlicht Sensorik GmbH", fontsize=11)
            for i in range(4):                    # Tabelle aus geraden Linien
                s.draw_line((72, 100 + 20 * i), (400, 100 + 20 * i))
            s.draw_rect(pymupdf.Rect(72, 100, 400, 160))
            sh = s.new_shape()                    # Unterschrift als Kurve
            sh.draw_bezier((80, 300), (120, 260), (160, 330), (220, 290))
            sh.finish(color=(0, 0, 1), width=1.5)
            sh.commit()
            s = d.new_page()
            s.insert_text((72, 72), "Letter of Intent", fontsize=14)
            s.insert_text((72, 110), "Die Pulsar Wearables AG unterstuetzt das Vorhaben.", fontsize=11)
            s.insert_text((72, 140), "Mit freundlichen Gruessen, Dr. Jonas Petersen", fontsize=11)
            d.save(pfad)
            d.close()

            dok = oeffne_dokument(pfad)
            self.assertEqual([(a["seiten"], a["art"], a["vorschlag"]) for a in dok.anhaenge],
                             [([1], "Absichtserklärung", True)])
            e = [kern.Eintrag("Nordlicht Sensorik GmbH", "FIRMA")]
            kern.vergib_platzhalter(e, text=dok.text)
            ziel = os.path.join(ordner, "antrag_anonym.pdf")
            st = dok.schreibe(ziel, kern.baue_anonymisierer(e), bilder_entfernen=True,
                              seiten_entfernen={1: "Absichtserklärung"})
            self.assertEqual(st["seiten_entfernt"], 1)
            self.assertEqual(st["zeichnungen_entfernt"], 1)
            text = lies_text(ziel)
            for geheim in ("Nordlicht", "Pulsar", "Petersen", "Letter of Intent"):
                self.assertNotIn(geheim, text)
            self.assertIn("[Anlage entfernt: Absichtserklärung, 1 Seite]", text)
            d = pymupdf.open(ziel)
            zeichnungen = d[0].get_drawings()
            self.assertFalse([z for z in zeichnungen if any(t[0] == "c" for t in z["items"])])
            self.assertGreaterEqual(sum(len(z["items"]) for z in zeichnungen), 4)   # Tabelle steht
            roh = b"".join(d.xref_stream(x) or b"" for x in range(1, d.xref_length())
                           if d.xref_is_stream(x))
            d.close()
            self.assertNotIn(b"Pulsar", roh)

    def test_word_anhang_seite_raus_diagrammtext_gelesen(self):
        import docx
        from docx.enum.text import WD_BREAK
        with tempfile.TemporaryDirectory() as ordner:
            pfad = os.path.join(ordner, "antrag.docx")
            d = docx.Document()
            d.add_paragraph("Vorhabenbeschreibung der Nordlicht Sensorik GmbH")
            d.add_paragraph("Wir arbeiten mit Partnern zusammen.")
            d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
            d.add_paragraph("Absichtserklärung")
            d.add_paragraph("Sehr geehrte Damen und Herren, die Pulsar Wearables AG unterstützt das Vorhaben.")
            d.add_paragraph("Mit freundlichen Grüßen")
            d.add_paragraph("Dr. Jonas Petersen")
            d.save(pfad)

            dok = oeffne_dokument(pfad)
            self.assertEqual([(a["seiten"], a["art"]) for a in dok.anhaenge], [([1], "Absichtserklärung")])
            e = [kern.Eintrag("Nordlicht Sensorik GmbH", "FIRMA")]
            kern.vergib_platzhalter(e, text=dok.text)
            ziel = os.path.join(ordner, "antrag_anonym.docx")
            st = dok.schreibe(ziel, kern.baue_anonymisierer(e), seiten_entfernen={1: "Absichtserklärung"})
            self.assertEqual(st["seiten_entfernt"], 1)
            text = lies_text(ziel)
            self.assertIn("Wir arbeiten mit Partnern zusammen.", text)
            self.assertIn("[Anlage entfernt: Absichtserklärung, 1 Seite]", text)
            with zipfile.ZipFile(ziel) as z:
                for n in z.namelist():
                    for geheim in (b"Nordlicht", b"Pulsar", b"Petersen"):
                        self.assertNotIn(geheim, z.read(n), n)
        with tempfile.TemporaryDirectory() as ordner:   # Diagrammbeschriftung wird gelesen
            pfad = os.path.join(ordner, "plan.docx")
            baue_docx_mit_objekten(pfad)
            self.assertIn("Umsatz Nordlicht Sensorik GmbH", oeffne_dokument(pfad).text)


# ------------------------------------------------------------
# Luecken aus dem ersten echten Antrag (Version 1.5). Nachgebaut mit
# erfundenem Projekt "Bienen-Box" (App fuer Imkereien).
# ------------------------------------------------------------

BIENEN_ANTRAG = """1 Geschäftsidee
1.1 Innovation
Die Bienen-Box erkennt per Akustikanalyse am Flugloch, ob ein Volk schwärmen will.
7 Studie zum Marketing von Imkereibedarf
Ein Fluglochsensor misst dazu das Summen im Stock.
2 Team
Erika Beispiel bringt als CEO Erfahrung im Vertrieb mit. Wir fördern Eigeninitiative im Team.
2.1 Erika Beispiel
Sie kennt den Fluglochsensor aus ihrer Masterarbeit.
3 Unternehmerische Umsetzung
3.1 Wettbewerb und Marktpotenzial
Anders als bestehende Stockwaagen meldet die Bienen-Box den Schwarmtrieb.
3.2 Markteintritt
Wir besuchen Imkertage, um bekannter zu werden.
3.3 Finanzplanung
Die Kosten für Werbung steigen mit dem Wachstum.
3.4 Nachhaltigkeit
Gesunde Völker sichern die Bestäubung.
"""


class AntragsLueckenTests(unittest.TestCase):

    def _ersetzt(self, eintraege, text):
        kern.zaehle_vorkommen(eintraege, text)
        kern.vergib_platzhalter(eintraege, text=text)
        return kern.baue_anonymisierer(eintraege).auf_text(text)

    def test_jede_art_bindestrich_und_zeilenende(self):
        text = ("Die Bienen-Box hilft. Die Bienen\u2010Box (aus KI-Text kopiert) auch, "
                "ebenso Bienen\u2011Box und am Zeilenende Bienen-\nBox.")
        e = [kern.Eintrag("Bienen-Box", "BEGRIFF", quelle="ki")]
        anonym = self._ersetzt(e, text)
        self.assertNotIn("Bienen", anonym)
        self.assertEqual(anonym.count("[BEGRIFF_1]"), 4)
        self.assertEqual(e[0].anzahl, 4)
        # Kontrolle erkennt einen stehengebliebenen Sonder-Bindestrich
        sicher, _ = kern.finde_reste("Noch da: Bienen\u2010Box.", e)
        self.assertEqual(len(sicher), 1)
        # Rueckweg: dieselbe Schreibweise mit normalem Bindestrich
        self.assertIn("Die Bienen-Box (aus KI-Text", kern.baue_rueckuebersetzer(e).auf_text(anonym))
        # Das Modell darf den Namen mit anderem Bindestrich melden als im Text
        self.assertEqual(kern.schluessel_fuer("Bienen\u2010 Box"), kern.schluessel_fuer("bienen-box"))

    def test_kompaktform_in_social_media_und_hashtag(self):
        text = "Die Bienen-Box gibt es bald. Folgt #bienenbox und schreibt an Bienen-Box."
        e = kern.leite_schreibweisen_ab([kern.Eintrag("Bienen-Box", "BEGRIFF", quelle="ki")], text)
        self.assertEqual([(x.text, x.quelle) for x in e[1:]], [("bienenbox", "abgeleitet")])
        anonym = self._ersetzt(e, text)
        self.assertNotIn("bienenbox", anonym.casefold())
        self.assertIn("#[BEGRIFF_1B]", anonym)       # gleiche Nummer: derselbe Name
        self.assertEqual(kern.baue_rueckuebersetzer(e).auf_text(anonym), text)
        # Kurze oder einteilige Namen: keine Kompaktform ("Kiel" -> "kiel" waere sinnlos)
        self.assertEqual(kern._kompakte_schreibweisen("Nordlicht", "nordlicht.example"), [])
        self.assertEqual(kern._kompakte_schreibweisen("A-B", "Die ab-Werte"), [])
        # Wettbewerber bleiben auch in der Kompaktform stehen
        w = kern.leite_schreibweisen_ab(
            [kern.Eintrag("Stock Waage", "FIRMA", quelle="wettbewerber", aktiv=False)], "Die StockWaage.")
        self.assertEqual([(x.text, x.aktiv) for x in w[1:]], [("StockWaage", False)])

    def test_abkuerzung_und_langform_in_klammern(self):
        text = ("Gefördert von der FGN (Förderagentur Gründung Nord GmbH). Beraten vom Zentrum für "
                "Gründung (ZfG), das ZfG hilft. Die Bienen-Box (siehe Anlage 3) und FGN (seit 2025).")
        e = kern.leite_schreibweisen_ab([kern.Eintrag("FGN", "FIRMA", quelle="ki"),
                                         kern.Eintrag("Zentrum für Gründung", "FIRMA", quelle="ki"),
                                         kern.Eintrag("Bienen-Box", "BEGRIFF", quelle="ki")], text)
        neu = {(x.text, x.typ) for x in e[3:]}
        self.assertEqual(neu, {("Förderagentur Gründung Nord GmbH", "FIRMA"), ("ZfG", "FIRMA")})
        anonym = self._ersetzt(e, text)
        for wort in ("Förderagentur", "ZfG", "Zentrum"):
            self.assertNotIn(wort, anonym)
        self.assertIn("(siehe Anlage 3)", anonym)

    def test_social_media_name_ist_internetadresse(self):
        treffer = {(e.typ, e.text) for e in kern.finde_regel_treffer(
            "Instagram (@bienenbox.app) und @Erika_B, Mail an info@bienen.example, Größe @2x.",
            [t for t in kern.TYPEN])}
        self.assertIn(("WEB", "@bienenbox.app"), treffer)
        self.assertIn(("WEB", "@Erika_B"), treffer)
        self.assertIn(("EMAIL", "info@bienen.example"), treffer)
        self.assertNotIn(("WEB", "@bienen.example"), treffer)
        self.assertNotIn(("WEB", "@2x"), treffer)

    def test_zahlen_sind_keine_adressen(self):
        text = ("Der Arbeitsmarkt 2030 wächst, Bienenmarkt 2025 ebenso. 1 USD = 0,85543 Euro. "
                "Rund 12500 Nutzer. Sitz: Hafenstraße 12, 24103 Kiel; Marktplatz 7.")
        treffer = {e.text for e in kern.finde_regel_treffer(text, ["ADRESSE", "ORT"])}
        self.assertEqual(treffer, {"Hafenstraße 12", "24103 Kiel", "Kiel", "Marktplatz 7"})

    def test_idee_in_team_und_finanzen_nur_vorschlag(self):
        bereiche = kern.abschnitte_ohne_idee(BIENEN_ANTRAG)
        texte = [BIENEN_ANTRAG[a:b] for a, b in bereiche]
        self.assertEqual(len(texte), 2)
        self.assertTrue(texte[0].startswith("2 Team") and texte[0].endswith("Masterarbeit.\n"))
        self.assertTrue(texte[1].startswith("3.2 Markteintritt") and "Nachhaltigkeit" not in texte[1])
        e = [kern.Eintrag("per Akustikanalyse am Flugloch", "IDEE", quelle="ki"),
             kern.Eintrag("Wir fördern Eigeninitiative im Team", "IDEE", quelle="ki"),
             kern.Eintrag("Fluglochsensor", "IDEE", quelle="ki"),            # auch in 1.1
             kern.Eintrag("um bekannter zu werden", "IDEE", quelle="ki"),
             kern.Eintrag("steigen mit dem Wachstum", "IDEE", quelle="ki"),
             kern.Eintrag("Gesunde Völker", "IDEE", quelle="ki"),             # 3.4: kein Stichwort
             kern.Eintrag("Erika Beispiel", "PERSON", quelle="ki")]
        kern.ideen_ausserhalb_nur_vorschlagen(e, BIENEN_ANTRAG)
        self.assertEqual([x.aktiv for x in e], [True, False, True, False, False, True, True])
        self.assertEqual(e[1].quelle, "ki_vorschlag")
        self.assertIn("ki_vorschlag", kern.QUELLE_ANZEIGE)
        # Ohne nummerierte Gliederung bleibt alles wie bisher angehakt
        flach = BIENEN_ANTRAG.replace("2 Team", "Team").replace("3.2 ", "").replace("3.3 ", "")
        self.assertEqual(kern.abschnitte_ohne_idee(kern.normalisiere_leerraum(flach)), [])

    def test_inhaltsverzeichnis_und_fussnoten_sind_keine_ueberschriften(self):
        text = ("Inhalt\n1 Geschäftsidee ........ 1\n2 Team ........ 4\n"
                "1 Geschäftsidee\nText.\n2 Marketing-Studie 2024, S. 12\nMehr Text.\n"
                "2 Finanzierung durch Kunden\nText.\n")
        bereiche = kern.abschnitte_ohne_idee(text)
        self.assertEqual(len(bereiche), 1)
        self.assertTrue(text[bereiche[0][0]:].startswith("2 Finanzierung"))

    def test_dateiname_ohne_projektnamen(self):
        e = [kern.Eintrag("Bienen-Box", "BEGRIFF"), kern.Eintrag("Erika Beispiel", "PERSON"),
             kern.Eintrag("per Akustikanalyse", "IDEE", umschreibung="mit: Technik")]
        kern.vergib_platzhalter(e)
        r = kern.baue_rueckuebersetzer(e)
        for original, anonym in (("Anlage2_Ideenpapier_Bienen-Box", "Anlage2_Ideenpapier_[BEGRIFF_1]"),
                                 ("Ideenpapier_Bienen\u2010Box_final", "Ideenpapier_[BEGRIFF_1]_final"),
                                 ("Lebenslauf_Erika_Beispiel", "Lebenslauf_[PERSON_1]"),
                                 ("Bienen-Boxen_Antrag", "Bienen-Boxen_Antrag")):
            self.assertEqual(kern.anonymer_dateiname(original, e), anonym)
        self.assertEqual(kern.dateiname_zurueck("Anlage2_Ideenpapier_[BEGRIFF_1]", r),
                         "Anlage2_Ideenpapier_Bienen-Box")
        self.assertEqual(r.gesamt(), 0)          # zaehlt nicht in die Meldung des Rueckwegs

    def test_pdf_sonderzeichen(self):
        import pymupdf
        import anonymisierer_pdf as pdf
        with tempfile.TemporaryDirectory() as ordner:
            pfad = os.path.join(ordner, "a.pdf")
            dok = pymupdf.open()
            seite = dok.new_page()
            seite.insert_text((72, 72), "Wir entwickeln die Bienen\u2010", fontsize=10, fontname="china-s")
            seite.insert_text((72, 85), "Box. Erste Kunden testen die Bienen-", fontsize=10, fontname="helv")
            seite.insert_text((72, 98), "Box im Sommer.", fontsize=10, fontname="helv")
            dok.save(pfad)
            dok.close()
            d = oeffne_dokument(pfad)
            self.assertIn("die Bienen\u2010Box. Erste", d.text)
            e = [kern.Eintrag("Bienen-Box", "BEGRIFF")]
            kern.vergib_platzhalter(e, text=d.text)
            ziel = os.path.join(ordner, "b.pdf")
            d.schreibe(ziel, kern.baue_anonymisierer(e))
            for programm, text in _pdf_texte(ziel).items():
                self.assertNotIn("Bienen", text, programm)
        # Schmales Leerzeichen ("0,30 €") wird zum Leerzeichen, nicht zu "?"
        laeufe, fehlend = pdf._laeufe("0,30\u202f\u20ac und B2C\u2011Abo", pymupdf.Font("helv"), pdf._Schriften())
        self.assertEqual(fehlend, 0)
        self.assertEqual("".join(t for _, t in laeufe), "0,30 \u20ac und B2C-Abo")


# ------------------------------------------------------------
# Version 1.6: Nachschaerfung nach dem zweiten Lauf desselben Antrags.
# Erfundenes Projekt "Bienen-Box" wie oben.
# ------------------------------------------------------------

WETTBEWERB_ANTRAG = """1 Geschäftsidee
Die Bienen-Box erkennt, ob ein Volk schwärmen will. Die Bienen-Box GmbH baut die Bienen-Box.
Partner ist die Imkerei Honigtau GmbH. Die Bienen-Box ist leicht. Die Bienen-Box ist günstig.
2 Unternehmerische Umsetzung
2.1 Wettbewerb und Marktpotenzial
Anbieter wie Stockwaage Nord oder die Schwarmalarm AG messen nur das Gewicht.
Anders als Schwarmalarm meldet die Bienen-Box GmbH den Schwarmtrieb.
2.2 Finanzplanung
Die Schwarmalarm AG verlangt 9 € im Monat.
"""


class NachschaerfungTests(unittest.TestCase):

    def _ersetzt(self, eintraege, text):
        kern.zaehle_vorkommen(eintraege, text)
        kern.vergib_platzhalter(eintraege, text=text)
        return kern.baue_anonymisierer(eintraege).auf_text(text)

    def test_selten_genannte_firma_im_wettbewerb_bleibt_lesbar(self):
        text = WETTBEWERB_ANTRAG
        self.assertEqual(len(kern.abschnitte_wettbewerb(text)), 1)
        e = [kern.Eintrag("Bienen-Box", "BEGRIFF", quelle="ki"),
             kern.Eintrag("Bienen-Box GmbH", "FIRMA", quelle="ki"),        # eigene Firma
             kern.Eintrag("Imkerei Honigtau GmbH", "FIRMA", quelle="ki"),  # Partner, nicht im Wettbewerb
             kern.Eintrag("Stockwaage Nord", "FIRMA", quelle="ki"),
             kern.Eintrag("Schwarmalarm AG", "FIRMA", quelle="ki"),       # auch in der Finanzplanung
             kern.Eintrag("Pulsar AG", "FIRMA", quelle="liste")]          # Liste: unveraendert
        kern.wettbewerber_im_vergleich(e, text)
        self.assertEqual([(x.aktiv, x.quelle) for x in e],
                         [(True, "ki"), (True, "ki"), (True, "ki"),
                          (False, "wettbewerber_pruefen"), (False, "wettbewerber_pruefen"),
                          (True, "liste")])
        # Kurzform "Schwarmalarm" bleibt wie der Wettbewerber stehen
        e = kern.leite_schreibweisen_ab(e, text)
        self.assertIn(("Schwarmalarm", False, "wettbewerber_pruefen"),
                      [(x.text, x.aktiv, x.quelle) for x in e])
        anonym = self._ersetzt([x for x in e if x.aktiv], text)
        for name in ("Stockwaage Nord", "Schwarmalarm AG", "Anders als Schwarmalarm"):
            self.assertIn(name, anonym)
        for name in ("Bienen", "Honigtau"):
            self.assertNotIn(name, anonym)
        # Ohne nummerierte Gliederung: keine Aenderung
        flach = text.replace("2.1 ", "").replace("2.2 ", "").replace("2 ", "")
        e = [kern.Eintrag("Stockwaage Nord", "FIRMA", quelle="ki")]
        self.assertTrue(kern.wettbewerber_im_vergleich(e, flach)[0].aktiv)

    def test_zwischenueberschriften_bleiben_lesbar(self):
        text = ("1.1 Innovation\nLösungsansatz\nDie Bienen-Box hört am Flugloch mit, wann ein Volk "
                "schwärmen will.\nStrategie zum Innovationsschutz\nWir melden das Hörverfahren zum "
                "Patent an. Konkret nutzen wir dafür einen neuen\nSensor im Boden der Beute.\n"
                "• Echtzeit-Analyse per Mikrofon\n• Meldung an die Imkerei\n")
        e = [kern.Eintrag("Lösungsansatz Die Bienen-Box hört am Flugloch mit, wann ein Volk schwärmen "
                          "will. Strategie zum Innovationsschutz Wir melden das Hörverfahren zum Patent an",
                          "IDEE", quelle="ki", umschreibung="erkennt den Zustand der Bienen"),
             kern.Eintrag("Konkret nutzen wir dafür einen neuen Sensor im Boden der Beute",
                          "IDEE", quelle="ki"),
             kern.Eintrag("Echtzeit-Analyse per Mikrofon • Meldung an die Imkerei", "IDEE", quelle="ki"),
             kern.Eintrag("Bienen-Box", "BEGRIFF", quelle="ki")]
        neu = kern.idee_ohne_ueberschriften(e, text)
        self.assertEqual([(x.text, x.umschreibung) for x in neu], [
            ("Die Bienen-Box hört am Flugloch mit, wann ein Volk schwärmen will.",
             "erkennt den Zustand der Bienen"),
            ("Wir melden das Hörverfahren zum Patent an", ""),
            # Zeilenumbruch mitten im Satz und Aufzaehlung: keine Ueberschrift
            ("Konkret nutzen wir dafür einen neuen Sensor im Boden der Beute", ""),
            ("Echtzeit-Analyse per Mikrofon • Meldung an die Imkerei", ""),
            ("Bienen-Box", "")])
        anonym = self._ersetzt(neu, text)
        for zeile in ("\nLösungsansatz\n", "\nStrategie zum Innovationsschutz\n"):
            self.assertIn(zeile, anonym)
        for wort in ("Flugloch", "Hörverfahren", "Sensor", "Mikrofon"):
            self.assertNotIn(wort, anonym)
        self.assertFalse(kern._ist_zwischenueberschrift("Die Bienen-"))
        self.assertFalse(kern._ist_zwischenueberschrift("• Echtzeit-Analyse per Mikrofon"))

    def test_vorgeschichte_nur_vorschlag(self):
        text = ("1 Geschäftsidee\nDie Bienen-Box hört am Flugloch mit.\n"
                "1.3 Gründungsvorgeschichte\nWir hörten zuerst am Flugloch mit, dann im Stock.\n"
                "1.4 Innovation\nMehr Text.\n")
        e = [kern.Eintrag("Wir hörten zuerst am Flugloch mit", "IDEE", quelle="ki")]
        kern.ideen_ausserhalb_nur_vorschlagen(e, text)
        self.assertEqual((e[0].aktiv, e[0].quelle), (False, "ki_vorschlag"))

    def test_liste_immer_ersetzen(self):
        zeilen = ["# Kommentar", "", "Förderzentrum Nord", "FZN", "Ort: Hafenstadt",
                  "Person: Erika Beispiel", "Begriff: Bienen-Box", "fzn", "Unbekannt: Name mit Doppelpunkt"]
        self.assertEqual(kern.lies_liste(zeilen), [
            ("Förderzentrum Nord", "FIRMA"), ("FZN", "FIRMA"), ("Hafenstadt", "ORT"),
            ("Erika Beispiel", "PERSON"), ("Bienen-Box", "BEGRIFF"),
            ("Unbekannt: Name mit Doppelpunkt", "FIRMA")])
        text = ("Beraten vom Förderzentrum Nord (FZN) in Hafenstadt. Die Hafenstädter Bienen-Box "
                "nutzt FZNplus nicht.")
        e = kern.eintraege_aus_liste(zeilen, text, ["FIRMA", "ORT", "BEGRIFF"])
        self.assertEqual([(x.text, x.typ, x.quelle) for x in e], [
            ("Förderzentrum Nord", "FIRMA", "liste"), ("FZN", "FIRMA", "liste"),
            ("Hafenstadt", "ORT", "liste"), ("Bienen-Box", "BEGRIFF", "liste")])
        anonym = self._ersetzt(e, text)
        self.assertNotIn("Förderzentrum", anonym)
        self.assertIn("Hafenstädter", anonym)          # nur ganze Woerter
        self.assertIn("FZNplus", anonym)
        self.assertIn("liste", kern.QUELLE_ANZEIGE)
        # Die Liste gewinnt gegen eine Meldung der KI als Wettbewerber
        ki = [kern.Eintrag("FZN", "FIRMA", quelle="wettbewerber", aktiv=False)]
        self.assertEqual([(x.text, x.aktiv) for x in kern.fuehre_zusammen([], e, ki)][1], ("FZN", True))

    def test_standardliste_trifft_nur_ganze_namen(self):
        e = kern.eintraege_aus_liste(kern.IMMER_ERSETZEN_STANDARD,
                                     "Die Kieler Woche ist ein Fest. Because of the cause.", None)
        self.assertEqual(e, [])

