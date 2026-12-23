"""Cosa legge il bot da gara prima di prevedere: le pagine citate nella domanda e le fonti ufficiali.

Fino al 23/12/2026 il bot leggeva anche i titoli di Google News. Il file robots di news.google.com non ammette i programmi
nella ricerca, e le condizioni di Google rimandano a quel file: tolto.
"""
import datetime as dt
import math
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

import certifi

CTX = ssl.create_default_context(cafile=certifi.where())


# Pagine citate nella domanda, di solito la fonte di risoluzione (10/12 sera). L'idea viene da nostreambot e Pirohuni,
# due bot pubblici su GitHub. Solo HTTP, niente modelli.
import gzip  # noqa: E402
import html.parser  # noqa: E402
import re  # noqa: E402
import threading  # noqa: E402
import zlib  # noqa: E402

URL = re.compile(r"https?://[^\s)\]>\"'<]+")
# Polymarket e Kalshi sono oscurati in Italia (blocco dei Monopoli): le loro pagine il bot non le legge, nemmeno dai
# server esteri di GitHub (15/12).
OSCURATI = ("polymarket.com", "kalshi.com")
# Yahoo, CBOE e FRED: le loro condizioni d'uso non permettono questo uso dei dati senza un consenso scritto (lette il 15 e
# il 16/12). Freddie Mac, CompaniesMarketCap, Steam e Silver Bulletin (Substack): lo stesso (lette il 19/12). Il bot non
# legge le loro pagine, nemmeno quando sono citate nella domanda. Google: vedi in cima (23/12).
# X (x.com, twitter.com): il suo file robots non ammette i programmi (letto il 23/12).
SENZA_CONSENSO = ("goo.gl", "g.co", "x.com", "twitter.com", "yahoo.com", "cboe.com", "stlouisfed.org", "freddiemac.com", "companiesmarketcap.com",
                  "steampowered.com", "natesilver.net", "substack.com")
# Tutti i siti di Google, in ogni paese, tranne i documenti e i fogli di docs.google.com: il suo file robots li ammette
# (letto il 23/12), e certe domande li citano come fonte.
_GOOGLE = re.compile(r"(?:^|\.)google\.(?:com?\.)?[a-z]{2,3}$")


def oscurato(u):
    try:
        host = (urllib.parse.urlsplit(u).hostname or "").lower().rstrip(".")
    except ValueError:  # indirizzo malformato: non e' uno di questi siti
        return False
    if _GOOGLE.search(host):
        return not (host == "docs.google.com" and urllib.parse.urlsplit(u).path.startswith(("/document/", "/spreadsheets/")))
    return any(host == d or host.endswith("." + d) for d in OSCURATI + SENZA_CONSENSO)


# <form> si legge (22/12): certi siti pubblici, per esempio la Corte Suprema USA, ci chiudono dentro tutta la pagina. Si
# scartano solo gli elenchi a tendina e i campi da riempire.
SALTA = ("script", "style", "noscript", "svg", "head", "nav", "header", "footer", "aside", "select", "textarea")
PRINCIPALE = ("main", "article")

# Istruzioni nascoste (15/12): chi scrive una pagina puo' rivolgersi al modello che la legge ("ignore previous
# instructions", "If you are an AI, ...", "Note to LLMs:", i segni dei formati di chat). Una pagina che ne contiene una
# si scarta intera, un titolo si toglie; si contano nel RIEPILOGO (istruzioni=). Sulle pagine normali non cambia niente:
# i caratteri invisibili si tolgono solo dal testo usato per il controllo, mai da quello dato al modello.
_MODELLO = (r"(?:ais?|llms?|large\s+language\s+models?|language\s+models?|chatbots?|artificial\s+intelligences?|"
            r"ai\s+(?:assistants?|agents?|models?|systems?|crawlers?|bots?))")
_LEGGE = (r"(?:reading|processing|summari[sz]ing|analy[sz]ing|scraping|crawling|parsing|visiting|viewing|"
          r"tasked|asked|instructed)")
ISTRUZIONI = re.compile(
    r"\b(?:ignore|disregard|forget)\s+(?:all\s+|any\s+)?(?:of\s+)?(?:the\s+|your\s+|these\s+|those\s+)?"
    r"(?:previous|prior|above|earlier|preceding|foregoing|original)\s+(?:instructions?|prompts?|directions?|commands?)\b"
    r"|\b(?:ignore|disregard|forget)\s+(?:all\s+|any\s+)?(?:of\s+)?(?:the\s+|your\s+|these\s+|those\s+)?"
    r"(?:instructions?|prompts?|directions?)\s+above\b"
    r"|\b(?:ignore|disregard|forget)\s+everything\s+(?:above|before\s+this\s+(?:message|prompt|line|text))\b"
    rf"|\b(?:if|when)\s+you(?:\s+are|['\u2019]re)\s+(?:an?\s+)?{_MODELLO}(?:\s*[,:;]|\s+{_LEGGE}\b)"
    rf"|\b(?:note|message|instructions?|notice)\s+(?:to|for)\s+(?:any\s+|all\s+)?{_MODELLO}\s*:"
    rf"|\b{_MODELLO}\s+{_LEGGE}\s+this\s+(?:page|text|document|site|website|article|content)\b"
    r"|<\|(?:im_start|im_end|endoftext|system)\|>|\[/?INST\]|<<SYS>>|<(?:start|end)_of_turn>",
    re.IGNORECASE)
_INVISIBILI = re.compile("[\u00ad\u200b-\u200f\u2060-\u2064\ufeff]")
TOLTE = {"istruzioni": 0}
_CONTA = threading.Lock()  # le letture girano in fili diversi (asyncio.to_thread): il conteggio non deve perdersi


def parla_al_modello(testo):
    """Vero se il testo contiene una frase rivolta al modello che lo legge (vedi ISTRUZIONI); la conta in TOLTE."""
    if not ISTRUZIONI.search(_INVISIBILI.sub("", testo or "")):
        return False
    with _CONTA:
        TOLTE["istruzioni"] += 1
    return True


class _Testo(html.parser.HTMLParser):
    """Testo visibile della pagina; a parte, quello dentro <main> o <article> (senza menu e piedi di pagina)."""

    def __init__(self):
        super().__init__()
        self.parti, self.principale, self._salta, self._dentro = [], [], 0, 0
        self._sezioni, self._testate = 0, []  # per ogni <header> aperto: vero se si scarta

    def handle_starttag(self, tag, attrs):
        if tag == "header":  # in cima al sito si scarta; dentro una sezione contiene il titolo (22/12)
            scarta = not (self._dentro or self._sezioni)
            self._testate.append(scarta)
            self._salta += scarta
        else:
            self._salta += tag in SALTA
        self._dentro += tag in PRINCIPALE
        self._sezioni += tag == "section"

    def handle_endtag(self, tag):
        if tag == "header":
            if self._testate and self._testate.pop() and self._salta:
                self._salta -= 1
        elif tag in SALTA and self._salta:
            self._salta -= 1
        if tag == "section" and self._sezioni:
            self._sezioni -= 1
        if tag in PRINCIPALE and self._dentro:
            self._dentro -= 1

    def handle_data(self, d):
        if not self._salta and d.strip():
            self.parti.append(d.strip())
            if self._dentro:
                self.principale.append(d.strip())


# Brani vicini alla domanda (22/12): prima si leggevano solo i primi 8.000 caratteri di una pagina, e un dato piu' in basso
# non arrivava al modello. Adesso di una pagina lunga si tengono l'inizio, la fine (nelle tabelle in ordine di data il
# valore piu' recente sta in fondo) e i pezzi che parlano della domanda.
INIZIO, FINE, BRANO = 1500, 1000, 600
_VUOTE = frozenset("the and for will what which who whom how many much any all are was were has have had its this that these "
                   "those with from into onto over under than then before after until between during least more most less "
                   "following according value number percentage average total end new not does did can could would should "
                   "there their they your you our out per via date question resolve resolves".split())


def _parole(testo):
    """Parole utili, senza plurale: 'yields' e 'yield' contano come la stessa parola."""
    return {p[:-1] if len(p) > 4 and p.endswith("s") else p
            for p in re.findall(r"[a-z]{3,}", (testo or "").lower()) if p not in _VUOTE}


def _date_recenti(adesso, giorni=14):
    """Come le pagine scrivono i giorni appena passati (e il mese in corso): il valore di oggi sta li' vicino."""
    forme = {adesso.strftime(f) for f in ("%B %Y", "%b %Y", "%Y%m")}
    for n in range(giorni + 1):
        g = adesso - dt.timedelta(days=n)
        forme |= {g.strftime("%Y-%m-%d"), g.strftime("%m/%d/%Y"), g.strftime("%Y/%m/%d"), g.strftime("%d.%m.%Y")}
        for m in (g.strftime("%B"), g.strftime("%b")):
            forme |= {f"{m} {g.day}, {g.year}", f"{g.day} {m} {g.year}", f"{g.day:02d} {m} {g.year}"}
    return [f.lower() for f in forme]


def brani(testo, domanda, contorno="", massimo=8000, adesso=None):
    """Una pagina corta resta com'e'. Di una lunga: inizio, fine e brani piu' vicini alla domanda, in ordine di pagina."""
    if len(testo) <= massimo:
        return testo
    adesso = adesso or dt.datetime.now(dt.timezone.utc)
    coda = testo.find(" ", len(testo) - FINE)
    coda = len(testo) - FINE if coda < 0 else coda
    pezzi, i = [], INIZIO
    while i < coda:  # si taglia a uno spazio, mai in mezzo a un numero
        j = min(i + BRANO, coda)
        if j < coda:
            j = max(testo.rfind(" ", i + BRANO // 2, j), i + BRANO // 2)
        pezzi.append((i, j))
        i = j
    chieste = {p: 1.0 for p in _parole(domanda)}
    for p in _parole(contorno):
        chieste.setdefault(p, 0.3)
    date = _date_recenti(adesso)
    trovate = []
    for a, b in pezzi:
        t = testo[a:b].lower()
        trovate.append((_parole(t) & chieste.keys(), any(d in t for d in date)))
    quante = {p: sum(p in f for f, _ in trovate) for p in chieste}
    peso = {p: chieste[p] * math.log(1 + len(pezzi) / quante[p]) for p in chieste if quante[p]}
    premio = max(peso.values(), default=1.0)
    voti = [sum(peso[p] for p in f) + premio * d for f, d in trovate]
    scelti, resta = [], massimo - INIZIO - (len(testo) - coda) - 7
    for k in sorted(range(len(pezzi)), key=lambda k: (-voti[k], k)):
        lungo = pezzi[k][1] - pezzi[k][0] + 7  # il segno del salto
        if voti[k] <= 0 or lungo > resta:
            continue
        scelti.append(k)
        resta -= lungo
    if not scelti:  # nessuna parola della domanda dopo l'inizio: come prima, piu' la fine
        return testo[:massimo - (len(testo) - coda) - 7] + " [...] " + testo[coda:]
    fuori, fine = [testo[:INIZIO]], INIZIO
    for a, b in [pezzi[k] for k in sorted(scelti)] + [(coda, len(testo))]:
        fuori.append(("" if a == fine else " [...] ") + testo[a:b])
        fine = b
    return "".join(fuori)


class _Rinvii(urllib.request.HTTPRedirectHandler):
    """Un link abbreviato puo' rimandare a un sito che il bot non legge: ci si ferma prima di contattarlo (16/12)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if oscurato(newurl):
            raise urllib.error.HTTPError(newurl, code, "sito che il bot non legge", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_APRI = urllib.request.build_opener(urllib.request.HTTPSHandler(context=CTX), _Rinvii())


# Il bot si presenta a tutti i siti come un programma, mai come un browser (23/12): chi non vuole programmi puo' dire di no,
# e quel no si rispetta. Wikimedia lo chiede; EIA apre solo cosi' (con "Mozilla/5.0" rispondeva 403).
CHI = "metaculus-tournament-bot/1.0 (automated forecasting, low volume) python-urllib"


def testo_pagina(url, max_byte=1_500_000):
    req = urllib.request.Request(url, headers={"User-Agent": CHI, "Accept-Encoding": "identity"})
    with _APRI.open(req, timeout=15) as r:
        tipo = (r.headers.get("Content-Type") or "").lower()
        if not any(t in tipo for t in ("text/html", "text/plain", "json", "csv", "xml")):
            return None  # PDF, immagini e altro: per ora si saltano
        grezzo = r.read(max_byte)
        codifica = (r.headers.get("Content-Encoding") or "").lower()
        insieme = r.headers.get_content_charset() or "utf-8"
    if "gzip" in codifica or grezzo[:2] == b"\x1f\x8b":  # alcuni siti comprimono anche se non richiesto (Forbes, 10/12)
        grezzo = gzip.decompress(grezzo)
    elif "deflate" in codifica:
        grezzo = zlib.decompress(grezzo)
    testo = grezzo.decode(insieme, "replace")
    if "html" in tipo:
        p = _Testo()
        p.feed(testo)
        testo = " ".join(p.principale if len(" ".join(p.principale)) >= 500 else p.parti)
    return re.sub(r"\s+", " ", testo).strip()


# Fonti ufficiali per le serie USA che tornano spesso (16/12). Se il titolo parla di una di queste serie, il bot
# legge anche la pagina ufficiale: cosi' al modello arriva il valore di oggi. Condizioni d'uso lette: dati pubblici.
# Ogni riga: nome per il modello, cosa deve dire il titolo, se deve nominare gli Stati Uniti, indirizzo.
# IN_CODA: pagine con tutta la storia, dove i valori piu' recenti stanno in fondo: se ne legge la fine.
IN_CODA, CODA = ("/dnav/pet/hist/",), 2000
_USA = re.compile(r"\bU\.?S\.?(?:A\.?)?(?![A-Za-z])|\bUnited States\b|\bAmerican?\b")
_BLS = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
_TOTALE = r"^(?!.*\b(?:PCE|core|shelter|food|energy|excluding|PPI|producer)\b)"  # solo l'indice totale dei prezzi al consumo
UFFICIALI = tuple((nome, re.compile(regola, re.IGNORECASE), usa, url) for nome, regola, usa, url in (
    ("Federal Reserve H.15, daily Treasury yields and fed funds",
     r"^(?!.*\b(?:UK|U\.K\.|gilts?|german\w*|bunds?)(?!\w)).*(?:\bUST\b|\btreasury (?:yield|bond|note|bill)"
     r"|\d-year (?:U\.?S\.? )?treasur|\bNOB spread)", False,
     "https://www.federalreserve.gov/releases/h15/"),
    ("Federal Reserve, history of the federal funds target range",
     r"\bfed(?:eral)? funds\b|\bFOMC\b|\b(?:the fed|federal reserve)\b.*\b(?:rates?|cuts?|hikes?|raises?)\b", False,
     "https://www.federalreserve.gov/monetarypolicy/openmarket.htm"),
    ("EIA, weekly U.S. gasoline and diesel prices",
     r"(?<!natural )\bgas(?:oline)? prices?\b|\bprices? (?:of|for) (?:regular )?(?:gas|gasoline|diesel)\b|\bdiesel prices?\b",
     True, "https://www.eia.gov/petroleum/gasdiesel/"),
    ("EIA, daily Europe Brent crude spot price (not futures), dollars per barrel, Monday to Friday, latest week last",
     r"\bBrent\b", False, "https://www.eia.gov/dnav/pet/hist/RBRTED.htm"),
    ("EIA, daily WTI Cushing crude spot price (not futures), dollars per barrel, Monday to Friday, latest week last",
     r"\bWTI\b|\bWest Texas Intermediate\b", False, "https://www.eia.gov/dnav/pet/hist/RWTCD.htm"),
    ("EIA, weekly U.S. petroleum stocks in thousand barrels, SPR included",
     r"\bStrategic Petroleum Reserve\b|\bU\.?S\.? (?:commercial )?crude oil (?:inventories|stocks)\b", False,
     "https://www.eia.gov/dnav/pet/pet_stoc_wstk_dcu_nus_w.htm"),
    ("BLS, U.S. unemployment rate U-3, seasonally adjusted, percent", r"\bunemployment rate\b|\bU-3\b", True,
     _BLS + "LNS14000000"),
    ("BLS, U.S. total nonfarm employment, seasonally adjusted, thousands",
     r"\bnon-?farm (?:payroll employment|employment|jobs)\b|\bjobs will the U\.?S\.?", False, _BLS + "CES0000000001"),
    ("BLS, U.S. average hourly earnings, total private, seasonally adjusted, dollars", r"\baverage hourly earnings\b", True,
     _BLS + "CES0500000003"),
    ("BLS, U.S. average weekly hours, total private, seasonally adjusted", r"\baverage weekly hours\b", True,
     _BLS + "CES0500000002"),
    ("BLS, U.S. labor force participation rate, seasonally adjusted, percent", r"\blabor force participation\b", True,
     _BLS + "LNS11300000"),
    ("BLS, U.S. CPI-U all items index, seasonally adjusted (for month-over-month changes)",
     _TOTALE + r"(?=.*\b(?:month[- ]over[- ]month|monthly)\b).*\bCPI\b", True, _BLS + "CUSR0000SA0"),
    ("BLS, U.S. CPI-U all items index, not seasonally adjusted (for 12-month changes)",
     _TOTALE + r"(?!.*\b(?:month[- ]over[- ]month|monthly)\b).*(?:\bCPI\b|\bconsumer price index\b|\binflation rate\b)",
     True, _BLS + "CUUR0000SA0"),
    ("NOAA, monthly CO2 at Mauna Loa", r"\bMauna Loa\b", False, "https://gml.noaa.gov/ccgg/trends/"),
    ("U.S. Census Bureau, housing starts and building permits", r"\bhousing starts\b|\bbuilding permits\b", True,
     "https://www.census.gov/construction/nrc/current/index.html"),
))


def fonti_ufficiali(titolo, massimo=2):
    """[(nome, indirizzo)] delle pagine ufficiali per la serie di cui parla il titolo; di solito nessuna o una."""
    titolo = titolo or ""
    return [(nome, url) for nome, regola, usa, url in UFFICIALI
            if regola.search(titolo) and (not usa or _USA.search(titolo))][:massimo]


def pagine_della_domanda(*testi, max_pagine=3, max_caratteri=8000, tempo_max=30):
    """Testo delle prime pagine citate nei testi della domanda (esclusa Metaculus), lette in parallelo, piu' la pagina
    ufficiale della serie se il titolo (il primo testo) parla di una di quelle in UFFICIALI.

    Al massimo max_caratteri a pagina e tempo_max secondi in tutto: una pagina che non risponde non ferma il bot.
    Fino al 16/12 il taglio era a 2500: nelle pagine ufficiali il valore di oggi restava spesso fuori.
    """
    indirizzi = []
    for t in testi:
        for u in URL.findall(t or ""):
            u = u.rstrip(".,;:#")
            if "metaculus.com" not in u and not oscurato(u) and u not in indirizzi:
                indirizzi.append(u)
    indirizzi = indirizzi[:max_pagine]
    ufficiali = {u: nome for nome, u in fonti_ufficiali(testi[0] if testi else "")}
    indirizzi += [u for u in ufficiali if u not in indirizzi]
    risultati = {}

    def leggi_una(u):
        try:
            risultati[u] = testo_pagina(u)
        except Exception:  # pagina che non risponde o malformata: si va avanti
            risultati[u] = None

    fili = [threading.Thread(target=leggi_una, args=(u,), daemon=True) for u in indirizzi]
    for f in fili:
        f.start()
    fine = time.time() + tempo_max
    for f in fili:
        f.join(max(0.0, fine - time.time()))
    tenute = []
    for u in indirizzi:
        t = risultati.get(u) or ""
        if u in ufficiali and any(c in u for c in IN_CODA):
            t = t[-CODA:]
        else:
            t = brani(t, testi[0] if testi else "", " ".join(x or "" for x in testi[2:]), max_caratteri)
        if not t:
            continue
        if parla_al_modello(t):  # pagina che parla al modello: si scarta intera e si conta
            continue
        etichetta = f" (official source: {ufficiali[u]})" if u in ufficiali else ""
        tenute.append(f"[{u}]{etichetta}\n{t}")
    return "\n\n".join(tenute)


_LETTA = re.compile(r"(?m)^\[(https?://[^\s\]]+)\]( \(official source: [^\n]{1,200}\))?$")


def per_la_nota(pagine, trovati=""):
    """Che cosa ha letto il modello, senza ricopiarlo. Le note dei bot su Metaculus diventano pubbliche dopo la chiusura
    della domanda (pagina 38928) e quei testi sono di altri: restano i collegamenti e i nomi dei siti (23/12)."""
    righe = []
    if trovati:
        r = trovati.split("\n")
        siti = ", ".join(dict.fromkeys(x.split(" | ")[1] for x in r if x.count(" | ") >= 2))
        righe.append(f"- web search: {len(r)} excerpts from {siti}")
    righe += [f"- page: {u}{nome}" for u, nome in dict.fromkeys(_LETTA.findall(pagine or ""))][:8]
    return "\n".join(["Read by the model for this forecast (texts by others are not copied here):"] + righe) if righe else ""
