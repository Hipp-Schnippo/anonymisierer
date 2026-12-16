# -*- coding: utf-8 -*-
"""
anonymisierer_llm.py

Namenserkennung ueber LM Studio (lokaler, OpenAI-kompatibler Server).
Start, Laden und Herunterladen des Modells: lm_studio.py.

Das Modell hat hier genau EINE Aufgabe: Namen von Personen, Firmen, Orten und
Projekten im Dokument FINDEN und als Liste zurueckgeben. Es schreibt nichts um.
Jeder gemeldete Treffer wird anschliessend im Code geprueft: nur was
zeichengenau im Dokument steht, wird uebernommen (ein erfundener Name kann
also nie in die Liste geraten).

Zweiter, eigener Durchgang fuer Antraege (finde_idee_mit_llm): Das Modell
findet die Textstellen, die den Kern einer Geschaeftsidee verraten, und
schlaegt fuer jede eine allgemeine Umschreibung vor. Auch hier gilt: nur
Stellen, die zeichengenau im Dokument stehen; ersetzt wird im Code.
"""

import ipaddress
import json
import re
from urllib.parse import urlparse

import lm_studio
from anonymisierer_kern import (Eintrag, NAMEN_TYPEN, WETTBEWERBER_HOECHSTENS, anzahl_im_text,
                                bereinige_umschreibung, normalisiere_leerraum, schluessel_fuer)

STANDARD_URL = lm_studio.STANDARD_URL

# Zeichen pro Anfrage. Klein genug fuer das Kontextfenster kleiner lokaler
# Modelle (inkl. Prompt und Antwort), gross genug, dass ein 20-Seiten-Dokument
# in rund zehn Anfragen durch ist.
ABSCHNITT_ZEICHEN = 4000

PROMPT = """Du bist ein Werkzeug, das in Dokumenten (Verträge, Briefe, Berichte, \
Anträge) Angaben findet, die Personen, \
Firmen oder Einrichtungen erkennbar machen. Du bekommst einen Textausschnitt.

Finde ALLE Vorkommen dieser Arten:
- PERSON: Namen natürlicher Personen (mit Titel, so wie sie im Text stehen)
- FIRMA: Unternehmen, Universitäten, Hochschulen, Institute, Lehrstühle, \
Arbeitsgruppen, Behörden, Kanzleien, Vereine -- auch Abkürzungen davon
- ADRESSE: Straße mit Hausnummer, Postfach, Gebäudebezeichnung
- ORT: Städte und Gemeinden
- BEGRIFF: Projektnamen, Produktnamen, Markennamen, Namen von Verfahren oder \
Technologien, Förderkennzeichen

Regeln:
- Gib jeden Treffer ZEICHENGENAU so wieder, wie er im Text steht.
- Gib unterschiedliche Schreibweisen einzeln an (z. B. "Dr. Max Mustermann" und "Mustermann").
- KEINE allgemeinen Rollen oder Begriffe wie "Auftraggeber", "Lizenzgeber", \
"Vertragspartner", "Universität", "Erfinder", "Partei".
- KEINE Gesetze, Paragraphen, Beträge oder Datumsangaben.
- Erfinde nichts.

Antworte AUSSCHLIESSLICH mit JSON in genau dieser Form, ohne Erklärung:
{"treffer": [{"text": "...", "typ": "PERSON"}]}
Wenn nichts zu finden ist: {"treffer": []}

Textausschnitt:
---
%s
---

Antworte NUR mit dem JSON-Objekt."""

# Nur bei Antraegen (Kaestchen "Geschaeftsidee" an): Bekannte Wettbewerber
# muessen fuer eine Wettbewerbsanalyse lesbar bleiben. Das Modell meldet sie
# eigens; sie erscheinen in der Liste, aber ohne Haekchen.
PROMPT_WETTBEWERBER = """\
- WETTBEWERBER: bekannte, am Markt etablierte Unternehmen und deren Produkte, \
die als Wettbewerber, Konkurrenz, Marktbegleiter oder bestehende Alternative \
genannt werden (nicht das eigene Vorhaben, nicht Partner oder Kunden)
"""
_PROMPT_ANKER = "Technologien, Förderkennzeichen\n"

# Schutzstufen fuer die Geschaeftsidee: (was finden, wie allgemein umschreiben).
# Jede Stufe schliesst die vorige ein.
_IDEE_TECHNIK = ("- das technische Geheimnis: genaue Funktionsweise, Verfahrensschritte, "
                 "Materialien, Rezepturen, Algorithmen, Konstruktionsdetails\n"
                 "- bei Software und KI: welche Verfahren, Datenquellen, Schnittstellen und "
                 "Bausteine wofür eingesetzt werden, auch in Aufzählungen und Tabellen")
_IDEE_USP = ("- das konkrete Alleinstellungsmerkmal: was die Lösung genau anders oder besser "
             "macht als bestehende Angebote, auch Listen solcher Merkmale und Zeilen einer "
             "Vergleichstabelle mit Wettbewerbern\n"
             "- eigene Messergebnisse, Leistungswerte, Forschungsergebnisse und Details des "
             "Prototyps")
_IDEE_PRODUKT = ("- konkrete Beschreibungen des eigenen Produkts, eigene Fachbegriffe für die "
                 "Lösung, besondere Anwendungsfälle und Kombinationen, die zusammen auf die "
                 "Idee schließen lassen")
IDEE_STUFEN = {
    "vorsichtig": (_IDEE_TECHNIK,
                   "die Art der Lösung und ihren Nutzen noch recht konkret nennt "
                   "(Produktart, Anwendungsfeld, Vorteil)"),
    "ausgewogen": (_IDEE_TECHNIK + "\n" + _IDEE_USP,
                   "Produktart, Anwendungsfeld und Nutzen allgemein nennt, aber nicht, wie "
                   "die Lösung funktioniert oder was genau sie besonders macht"),
    "streng": (_IDEE_TECHNIK + "\n" + _IDEE_USP + "\n" + _IDEE_PRODUKT,
               "nur noch Branche, grobe Produktkategorie und den Nutzen für die Kunden nennt"),
}
IDEE_STANDARD_STUFE = "ausgewogen"

# Kleinere Abschnitte als bei der Namenssuche: Je Abschnitt sind viele lange
# Stellen samt Umschreibung zu melden; kleine Modelle uebersehen in langen
# Abschnitten sonst einen Teil davon (Version 1.5: im ersten echten Antrag
# blieben aufgezaehlte KI-Verfahren stehen).
IDEE_ABSCHNITT_ZEICHEN = 3000

# Laengste Textstelle, die als Teil der Idee uebernommen wird. Laengere
# Stellen naehmen der Bewertung zu viel Kontext; das Modell soll Satzteile
# melden, nicht Absaetze.
IDEE_MAX_ZEICHEN = 400

PROMPT_IDEE = """Du hilfst, einen Gründungs- oder Förderantrag (z. B. EXIST, \
Gründungsstipendium) zu schützen, bevor eine externe KI ihn bewertet. Die externe \
KI soll Markt, Wettbewerb und Geschäftsmodell prüfen können, darf aber den KERN \
der Geschäftsidee nicht erfahren.

Finde im Textausschnitt die Stellen, die den Kern verraten:
%s

NICHT melden (bleibt lesbar, wird für die Bewertung gebraucht):
- Branche, Zielgruppe, Kundengruppen, das Problem oder der Bedarf der Kunden
- der Nutzen für die Kunden (z. B. Zeit- oder Kostenersparnis, bessere Qualität), \
solange nicht dabei steht, wie er erreicht wird
- Geschäftsmodell (z. B. Abo, Lizenz, Verkauf), Preise, Umsätze, Kosten, Marktgrößen, Marktzahlen
- Namen von Wettbewerbern und deren Produkten, Beschreibungen bestehender Lösungen
- Team (Ausbildung, Erfahrung, Aufgaben), Unternehmenskultur, Zeitplan, Finanz- und \
Kostenplanung, Marketing und Vertrieb -- außer dort steht, wie die Lösung funktioniert
- allgemeine Fachwörter wie "Sensor", "App", "Software", "Plattform", "KI"
- Namen von Personen, Firmen und Orten (werden anders behandelt)

Schreibe für jede Stelle eine neutrale Umschreibung, die %s. Die Umschreibung \
enthält keine Wörter der Stelle, die die Lösung verraten, ist höchstens so lang \
wie die Stelle und passt grammatisch an ihren Platz im Satz. Ist der Text \
englisch, schreibe die Umschreibung auf Englisch.

Regeln:
- Gib jede Stelle ZEICHENGENAU so wieder, wie sie im Text steht: ein \
zusammenhängender Satzteil oder höchstens ein Satz, kein ganzer Absatz.
- Wähle die Stelle so, dass der Satz mit der Umschreibung an ihrer Stelle \
vollständig und verständlich bleibt.
- Prüfe in Aufzählungen jeden Punkt und melde jeden betroffenen Punkt einzeln.
- Melde einen Fachbegriff, der die Lösung verrät, zusätzlich einzeln, wenn er \
auch an anderen Stellen vorkommt.
- Erfinde nichts. Wenn der Ausschnitt nichts über die Lösung verrät, melde nichts.

Beispiele (erfunden):
Text: "Unser Pflaster misst mit Mikronadeln aus Chitosan den Laktatwert im Schweiß."
Antwort: {"stellen": [{"text": "mit Mikronadeln aus Chitosan den Laktatwert im Schweiß", \
"umschreibung": "ohne Blutentnahme einen Stoffwechselwert"}]}
Text: "• Bilderkennung prüft Fotos der Fahrradkette auf Verschleiß. • Über eine Schnittstelle \
zum Warenwirtschaftssystem der Händler wird Ersatz bestellt. Der Kunde spart Zeit."
Antwort: {"stellen": [{"text": "Bilderkennung prüft Fotos der Fahrradkette auf Verschleiß", \
"umschreibung": "Eine Software erkennt den Wartungsbedarf"}, {"text": "Über eine Schnittstelle \
zum Warenwirtschaftssystem der Händler wird Ersatz bestellt", "umschreibung": "Ersatz wird \
automatisch besorgt"}]}

Antworte AUSSCHLIESSLICH mit JSON in genau dieser Form, ohne Erklärung:
{"stellen": [{"text": "...", "umschreibung": "..."}]}
Wenn nichts zu finden ist: {"stellen": []}

Textausschnitt:
---
%s
---

Antworte NUR mit dem JSON-Objekt."""

# Allgemeine Woerter, die kleine Modelle trotz Anweisung gern melden. Wuerden
# sie ersetzt, waere das Dokument fuer die externe KI nicht mehr lesbar.
STOPPWOERTER = {
    "auftraggeber", "auftragnehmer", "auftraggeberin", "auftragnehmerin", "lizenzgeber",
    "lizenzgeberin", "lizenznehmer", "lizenznehmerin", "vertragspartner", "vertragspartei",
    "vertragsparteien", "partei", "parteien", "partner", "universität", "hochschule",
    "unternehmen", "gesellschaft", "firma", "institut", "erfinder", "erfinderin", "erfinder*in",
    "erfinder*innen", "arbeitgeber", "arbeitnehmer", "dritte", "dritter", "vertrag",
    "vereinbarung", "anlage", "projekt", "erfindung", "patent", "schutzrecht", "kunde",
    "lieferant", "käufer", "verkäufer", "deutschland", "bundesrepublik deutschland",
    "europa", "eu", "licensor", "licensee", "party", "parties", "university", "company",
    "agreement", "contract", "germany",
    # Antraege (Version 1.5): Rollen im Team und allgemeine Begriffe, die das
    # Modell als Name meldete. Ersetzt fehlen sie der Bewertung.
    "ceo", "cto", "cmo", "coo", "cfo", "cpo", "cso", "cio", "gr\u00fcnder", "gr\u00fcnderin",
    "gr\u00fcnderinnen", "gr\u00fcndungsteam", "mitgr\u00fcnder", "mitgr\u00fcnderin", "founder",
    "co-founder", "gesch\u00e4ftsf\u00fchrer", "gesch\u00e4ftsf\u00fchrerin",
    "gesch\u00e4ftsf\u00fchrung", "mentor", "mentorin", "team", "start-up", "startup",
    "mvp", "api", "apis", "app", "apps", "beta", "saas", "ki", "ai", "crud", "b2b", "b2c",
    "prototyp", "plattform", "software", "cloud", "pilot", "dsgvo", "exist",
    "exist-gr\u00fcndungsstipendium", "exist-forschungstransfer", "gr\u00fcndungsstipendium",
}

# Gegenderte Mehrzahl ("Imker:innen", "Dienstleister*innen",
# "PartnerInnen") ist eine Gruppe, kein Name (Version 1.5).
_GRUPPE = re.compile(r"(?:[:*_/\u00b7]in(?:nen)?|Innen)$")


def ist_lokale_adresse(url):
    """True, wenn die Adresse auf diesen Rechner oder ins interne Netz zeigt
    (localhost, 127.x, 10.x, 192.168.x, ...). Die Oberflaeche warnt, bevor
    Dokumenttext an irgendeine ANDERE Adresse geschickt wird -- ein
    Tippfehler in der Einstellung soll nicht reichen, um die
    'alles bleibt lokal'-Zusage zu brechen."""
    try:
        host = urlparse(url if "://" in url else "http://" + url).hostname or ""
    except ValueError:
        return False
    if host.lower() in ("localhost", "") or host.lower().endswith(".localhost"):
        return bool(host)
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private
    except ValueError:
        # Rechnername ohne Punkt = Geraet im eigenen Netz (z.B. "ki-server")
        return "." not in host


def bereitstellen(url, modell=None, melde=None, herunterladen=None):
    """Startet LM Studio bei Bedarf, laedt das Modell (auf Wunsch vorher
    herunter, siehe lm_studio.stelle_bereit). Gibt (ok, meldung, modellname)
    zurueck -- Meldung in einfacher Sprache."""
    try:
        name = lm_studio.stelle_bereit(url, modell, log=melde or (lambda t: None),
                                       herunterladen=herunterladen)
    except Exception as e:
        return False, str(e), modell
    return True, f"Verbindung in Ordnung. Modell: {name}", name


def pruefe_verbindung(url, modell=None):
    """Gibt (ok, meldung) zurueck. Laedt das Modell bei Bedarf."""
    ok, meldung, _ = bereitstellen(url, modell)
    return ok, meldung


def teile_in_abschnitte(text, groesse=ABSCHNITT_ZEICHEN):
    """Teilt an Absatzgrenzen, damit kein Name mitten durchgeschnitten wird."""
    abschnitte, aktuell = [], ""
    for absatz in text.split("\n"):
        while len(absatz) > groesse:          # einzelner Riesenabsatz
            schnitt = absatz.rfind(" ", 0, groesse)
            schnitt = schnitt if schnitt > groesse // 2 else groesse
            if aktuell.strip():
                abschnitte.append(aktuell)
                aktuell = ""
            abschnitte.append(absatz[:schnitt])
            absatz = absatz[schnitt:]
        if len(aktuell) + len(absatz) + 1 > groesse and aktuell.strip():
            abschnitte.append(aktuell)
            aktuell = ""
        aktuell += absatz + "\n"
    if aktuell.strip():
        abschnitte.append(aktuell)
    return abschnitte


def _lese_json(antwort_text):
    """(daten, bereinigter_text) aus der Modellantwort -- tolerant gegenueber
    Markdown-Codebloecken und Vor-/Nachtext. daten ist None, wenn nichts
    Lesbares drinsteht."""
    bereinigt = re.sub(r"^```(?:json)?|```$", "", antwort_text.strip(), flags=re.MULTILINE).strip()
    daten = None
    try:
        daten = json.loads(bereinigt)
    except ValueError:
        m = re.search(r"\{.*\}", bereinigt, re.DOTALL)
        if m:
            try:
                daten = json.loads(m.group(0))
            except ValueError:
                daten = None
    return daten, bereinigt


def _lese_treffer(antwort_text):
    """Holt die Trefferliste aus der Modellantwort -- tolerant gegenueber
    Markdown-Codebloecken, Vor-/Nachtext und abgeschnittenem JSON."""
    daten, bereinigt = _lese_json(antwort_text)
    if isinstance(daten, dict):
        daten = daten.get("treffer", daten.get("entities", []))
    if isinstance(daten, list):
        return [(d.get("text"), d.get("typ") or d.get("type")) for d in daten if isinstance(d, dict)]
    # Letzter Rettungsversuch: einzelne Objekte herausfischen (z.B. wenn die
    # Antwort wegen max_tokens mitten in der Liste endet).
    paare = re.findall(r'\{\s*"text"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"typ"\s*:\s*"([A-Za-z]+)"', bereinigt)
    if paare:
        return [(json.loads(f'"{t}"'), typ) for t, typ in paare]
    return None


def _lese_stellen(antwort_text):
    """Wie _lese_treffer, fuer den Durchgang Geschaeftsidee: Liste von
    (text, umschreibung) oder None."""
    daten, bereinigt = _lese_json(antwort_text)
    if isinstance(daten, dict):
        daten = daten.get("stellen", daten.get("treffer", []))
    if isinstance(daten, list):
        return [(d.get("text"), d.get("umschreibung") or d.get("ersatz") or "")
                for d in daten if isinstance(d, dict)]
    paare = re.findall(r'\{\s*"text"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"umschreibung"\s*:\s*"((?:[^"\\]|\\.)*)"',
                       bereinigt)
    if paare:
        return [(json.loads(f'"{t}"'), json.loads(f'"{u}"')) for t, u in paare]
    return None


def _frage_modell(url, model, inhalt, timeout, max_tokens):
    """Eine Anfrage an LM Studio; gibt den Antworttext zurueck."""
    # Systemanweisung bewusst in der Nutzernachricht: manche lokalen
    # Modelle (z.B. Mistral 7B) lehnen eine eigene System-Rolle ab.
    payload = {
        "messages": [{"role": "user", "content": inhalt}],
        "max_tokens": max_tokens,
        "temperature": 0.0,
    }
    if model:
        payload["model"] = model
    antwort = lm_studio.post(url, payload, timeout)  # ohne Proxy
    antwort.raise_for_status()
    return antwort.json()["choices"][0]["message"]["content"]


def finde_namen_mit_llm(text, url, model, typen, melde=None, abbruch=None, timeout=300,
                        wettbewerber_behalten=False):
    """
    Laesst das lokale Modell das Dokument abschnittsweise nach Namen absuchen.

    Gibt (eintraege, fehlgeschlagene_abschnitte, anzahl_abschnitte) zurueck.
    fehlgeschlagene_abschnitte ist WICHTIG: konnte ein Abschnitt nicht
    geprueft werden, darf das nicht still untergehen -- sonst sieht die
    Trefferliste vollstaendig aus, obwohl ein Teil des Dokuments ungeprueft ist.

    wettbewerber_behalten: bekannte Wettbewerber werden eigens gesucht und
    als FIRMA ohne Haekchen geliefert (quelle "wettbewerber").
    """

    gewuenscht = [t for t in NAMEN_TYPEN if t in typen]
    if not gewuenscht:
        return [], [], 0
    wettbewerber_behalten = wettbewerber_behalten and "FIRMA" in gewuenscht
    vorlage = PROMPT
    if wettbewerber_behalten:
        vorlage = PROMPT.replace(_PROMPT_ANKER, _PROMPT_ANKER + PROMPT_WETTBEWERBER)

    abschnitte = teile_in_abschnitte(text)
    text_norm = schluessel_fuer(text)
    eintraege, gesehen, fehlgeschlagen, widerspruch = [], {}, [], set()

    lm_studio.pruefe_adresse(url)  # nie Dokumenttext an fremde Adressen
    for nr, abschnitt in enumerate(abschnitte, start=1):
        if abbruch is not None and abbruch.is_set():
            break
        if melde:
            melde(nr, len(abschnitte))
        try:
            inhalt = _frage_modell(url, model, vorlage % abschnitt, timeout, 1500)
            treffer = _lese_treffer(inhalt)
        except Exception as e:
            fehlgeschlagen.append((nr, str(e)))
            continue
        if treffer is None:
            fehlgeschlagen.append((nr, "Antwort des Modells nicht lesbar"))
            continue

        for roh_text, roh_typ in treffer:
            if not isinstance(roh_text, str):
                continue
            begriff = normalisiere_leerraum(roh_text).strip(" ,;:\"'„“")
            typ = str(roh_typ or "").upper()
            wettbewerber = typ == "WETTBEWERBER"
            if wettbewerber:
                if not wettbewerber_behalten:
                    continue
                typ = "FIRMA"
            k = schluessel_fuer(begriff)
            if typ not in gewuenscht or len(begriff) < 2:
                continue
            if k in gesehen:
                # Einmal als Wettbewerber, anderswo als Firma/Produkt gemeldet:
                # am Ende nach Haeufigkeit entscheiden (siehe unten).
                if (eintraege[gesehen[k]].quelle == "wettbewerber") != wettbewerber:
                    widerspruch.add(k)
                continue
            if k in STOPPWOERTER or not any(z.isalpha() for z in begriff) or _GRUPPE.search(begriff):
                continue
            if k not in text_norm:      # steht so nicht im Dokument -> erfunden/umformuliert
                continue
            gesehen[k] = len(eintraege)
            if wettbewerber:
                eintraege.append(Eintrag(begriff, typ, quelle="wettbewerber", aktiv=False))
            else:
                eintraege.append(Eintrag(begriff, typ, quelle="ki"))

    # Widerspruch: Das eigene Start-up steht oft in einer Vergleichstabelle
    # und wird dort als Wettbewerber gemeldet -- es kommt aber im ganzen
    # Antrag vor und wird ersetzt. Ein Wettbewerber wird nur ein paarmal
    # genannt; das Modell meldet ihn mal so, mal so (Version 1.6: so wurden
    # alle Wettbewerber ersetzt). Er bleibt dann ohne Haekchen, gekennzeichnet.
    for k in widerspruch:
        e = eintraege[gesehen[k]]
        if anzahl_im_text(text, e.text) <= WETTBEWERBER_HOECHSTENS:
            eintraege[gesehen[k]] = Eintrag(e.text, e.typ, quelle="wettbewerber_pruefen", aktiv=False)
        else:
            eintraege[gesehen[k]] = Eintrag(e.text, e.typ, quelle="ki")
    return eintraege, fehlgeschlagen, len(abschnitte)


def finde_idee_mit_llm(text, url, model, stufe=IDEE_STANDARD_STUFE, melde=None, abbruch=None,
                       timeout=300):
    """
    Laesst das lokale Modell die Textstellen finden, die den Kern einer
    Geschaeftsidee verraten, und je eine allgemeine Umschreibung vorschlagen.

    Gibt (eintraege, fehlgeschlagene_abschnitte, anzahl_abschnitte,
    verworfen) zurueck. verworfen zaehlt Stellen, die das Modell meldete,
    die aber so nicht im Dokument stehen (umformuliert) oder zu lang sind --
    die Oberflaeche weist darauf hin, damit niemand sich auf eine
    vollstaendige Liste verlaesst.
    """
    kriterien, umschreibung = IDEE_STUFEN.get(stufe, IDEE_STUFEN[IDEE_STANDARD_STUFE])
    abschnitte = teile_in_abschnitte(text, IDEE_ABSCHNITT_ZEICHEN)
    text_norm = schluessel_fuer(text)
    eintraege, gesehen, fehlgeschlagen, verworfen = [], set(), [], 0

    lm_studio.pruefe_adresse(url)  # nie Dokumenttext an fremde Adressen
    for nr, abschnitt in enumerate(abschnitte, start=1):
        if abbruch is not None and abbruch.is_set():
            break
        if melde:
            melde(nr, len(abschnitte))
        try:
            inhalt = _frage_modell(url, model, PROMPT_IDEE % (kriterien, umschreibung, abschnitt),
                                   timeout, 2000)
            stellen = _lese_stellen(inhalt)
        except Exception as e:
            fehlgeschlagen.append((nr, str(e)))
            continue
        if stellen is None:
            fehlgeschlagen.append((nr, "Antwort des Modells nicht lesbar"))
            continue

        for roh_text, roh_umschreibung in stellen:
            if not isinstance(roh_text, str):
                continue
            begriff = normalisiere_leerraum(roh_text).strip(" ,;:\"'„“")
            k = schluessel_fuer(begriff)
            if len(begriff) < 3 or k in gesehen or k in STOPPWOERTER:
                continue
            if not any(z.isalpha() for z in begriff):
                continue
            if k not in text_norm or len(begriff) > IDEE_MAX_ZEICHEN:
                verworfen += 1
                continue
            u = bereinige_umschreibung(roh_umschreibung if isinstance(roh_umschreibung, str) else "")
            if k in schluessel_fuer(u):
                u = ""          # Umschreibung wiederholt das Original -> nur Platzhalter
            gesehen.add(k)
            eintraege.append(Eintrag(begriff, "IDEE", quelle="ki", umschreibung=u))

    return eintraege, fehlgeschlagen, len(abschnitte), verworfen
