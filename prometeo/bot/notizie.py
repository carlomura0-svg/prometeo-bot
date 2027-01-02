"""Cosa legge il bot da gara prima di prevedere: una ricerca sul web, le pagine citate nella domanda, le fonti
ufficiali.

Fino al 23/12/2026 il bot leggeva anche i titoli di Google News. Il file robots di news.google.com non ammette i programmi
nella ricerca, e le condizioni di Google rimandano a quel file: tolto.
"""
import datetime as dt
import json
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
SENZA_CONSENSO = ("goo.gl", "g.co", "forms.gle", "equibles.com", "x.com", "twitter.com", "yahoo.com", "cboe.com", "stlouisfed.org", "freddiemac.com", "companiesmarketcap.com",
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
MASSIMO_PAGINA, MASSIMO_TUTTE = 24000, 72000  # lettere: una pagina, e tutte le pagine di una domanda (24/12)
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
    # Una parola del titolo che nella pagina c'e' una o due volte (una citta', un ente) porta quasi sempre al dato: i suoi pezzi
    # entrano per primi. Il 24/12 la riga di Tampa di una tabella era rimasta fuori, battuta da pezzi pieni di "price" e "year".
    rare = {p for p in _parole(domanda) if 0 < quante[p] <= 2}
    prima = {k for k, (f, _) in enumerate(trovate) if f & rare}
    scelti, resta = [], massimo - INIZIO - (len(testo) - coda) - 7
    for k in sorted(range(len(pezzi)), key=lambda k: (k not in prima, -voti[k], k)):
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
        prima, dopo = (urllib.parse.urlsplit(x) for x in (req.full_url, newurl))
        if dopo.netloc != prima.netloc and dopo.path != "/robots.txt" and not ammessa(newurl):  # rimandati a un altro sito: vale il suo permesso
            raise urllib.error.HTTPError(newurl, code, "il sito non ammette i programmi", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_APRI = urllib.request.build_opener(urllib.request.HTTPSHandler(context=CTX), _Rinvii())


# Il bot si presenta a tutti i siti come un programma, mai come un browser (23/12): chi non vuole programmi puo' dire di no,
# e quel no si rispetta. Wikimedia lo chiede; EIA apre solo cosi' (con "Mozilla/5.0" rispondeva 403).
CHI = "metaculus-tournament-bot/1.0 (automated forecasting, low volume) python-urllib"


def testo_pagina(url, max_byte=1_500_000):
    req = urllib.request.Request(url, headers={"User-Agent": CHI, "Accept-Encoding": "identity"})
    with _APRI.open(req, timeout=15) as r:
        if getattr(r, "status", 200) != 200 or _ACCESSO.search(urllib.parse.urlsplit(r.geturl() if hasattr(r, "geturl") else url).path):
            RESPINTE.add(url)  # un 202 o un rinvio alla pagina di accesso: non e' un si'
        tipo = (r.headers.get("Content-Type") or "").lower()
        if not any(t in tipo for t in ("text/html", "text/plain", "json", "csv", "xml")):
            return None  # PDF, immagini e altro: vedi _difficile
        grezzo = r.read(max_byte)
        codifica = (r.headers.get("Content-Encoding") or "").lower()
        insieme = r.headers.get_content_charset() or "utf-8"
    if "gzip" in codifica or grezzo[:2] == b"\x1f\x8b":  # alcuni siti comprimono anche se non richiesto (Forbes, 10/12)
        grezzo = gzip.decompress(grezzo)
    elif "deflate" in codifica:
        grezzo = zlib.decompress(grezzo)
    testo = grezzo.decode(insieme, "replace")
    if len(testo) < 60_000 and _SFIDA.search(testo):
        RESPINTE.add(url)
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


# Il file robots di un sito (RFC 9309), chiesto una volta per sito in ogni giro: una pagina citata nella domanda si legge solo
# se il sito ammette li' un programma col nostro nome (28/12/2026).
_ROBOTS, _ROBOTS_FILA = {}, {}
_ROBOTS_CHIAVE = threading.Lock()


def _regole_robots(testo, chi):
    """[(permesso, percorso)] che valgono per il programma chi: il gruppo col suo nome, altrimenti quello di tutti."""
    gruppi, nomi, regole, dentro = [], [], [], False
    for r in testo.lstrip(chr(0xfeff)).splitlines():  # il segno invisibile di Windows in testa farebbe sparire la prima riga
        k, _, v = r.split("#", 1)[0].strip().partition(":")
        k, v = k.strip().lower(), v.strip()
        if k == "user-agent":
            if dentro:
                gruppi.append((nomi, regole))
                nomi, regole, dentro = [], [], False
            nomi.append(v.lower())
        elif k in ("allow", "disallow"):
            dentro = True
            regole.append((k == "allow", v))
        elif k == "content-signal" and re.search(r"(?i)\bai-input\s*=\s*no\b", v):  # il sito non vuole che un'AI legga i suoi testi: vale piu' di ogni permesso
            dentro = True
            regole.append((False, "*" * 2000))
    gruppi.append((nomi, regole))
    mie = [r for n, r in gruppi if chi in n] or [r for n, r in gruppi if "*" in n]
    return [x for r in mie for x in r if x[1]]


def _combacia(regola, via):
    """Vero se l'indirizzo segue la regola: * vale qualsiasi cosa, $ in fondo vuol dire fine. Fatto a mano, in un passaggio solo:
    con le espressioni regolari una regola piena di stelle teneva fermo il bot per decine di secondi (revisore R28)."""
    fine = regola.endswith("$")
    pezzi = (regola[:-1] if fine else regola).split("*")
    if not via.startswith(pezzi[0]):
        return False
    qui = len(pezzi[0])
    for k, p in enumerate(pezzi[1:], 1):
        if fine and k == len(pezzi) - 1:
            return len(via) - len(p) >= qui and via.endswith(p)
        trovato = via.find(p, qui)
        if trovato < 0:
            return False
        qui = trovato + len(p)
    return not fine or qui == len(via)


def _file_robots(sito):
    """Le regole del sito: lista vuota se non ne ha (404 e simili). None, cioe' non si legge, se dice di no (401, 403, 429) o non risponde."""
    try:
        req = urllib.request.Request(sito + "/robots.txt", headers={"User-Agent": CHI, "Accept-Encoding": "identity"})
        with _APRI.open(req, timeout=8) as r:
            grezzo = r.read(500_000)
        if grezzo[:2] == b"\x1f\x8b":  # alcuni siti comprimono anche se non richiesto
            grezzo = gzip.decompress(grezzo)
        return _regole_robots(grezzo.decode("utf-8", "replace"), CHI.split("/")[0])
    except urllib.error.HTTPError as e:
        return [] if 400 <= e.code < 500 and e.code not in (401, 403, 429) else None
    except Exception:
        return None


def ammessa(url):
    """Vero se il sito lascia leggere questa pagina a un programma. Vince la regola piu' lunga; a parita' vince il permesso."""
    u = urllib.parse.urlsplit(url)
    sito, via = f"{u.scheme}://{u.netloc}", urllib.parse.unquote((u.path or "/") + ("?" + u.query if u.query else ""))[:2000]
    with _ROBOTS_CHIAVE:
        fila = _ROBOTS_FILA.setdefault(sito, threading.Lock())
    with fila:  # due pagine dello stesso sito: una richiesta sola
        if sito not in _ROBOTS:
            _ROBOTS[sito] = _file_robots(sito)
    if _ROBOTS[sito] is None:
        return False
    meglio = (-1, True)
    for si, p in _ROBOTS[sito]:
        if _combacia(urllib.parse.unquote(p), via):
            meglio = max(meglio, (len(p), si))
    return meglio[1]


def fonti_ufficiali(titolo, massimo=2):
    """[(nome, indirizzo)] delle pagine ufficiali per la serie di cui parla il titolo; di solito nessuna o una."""
    titolo = titolo or ""
    return [(nome, url) for nome, regola, usa, url in UFFICIALI
            if regola.search(titolo) and (not usa or _USA.search(titolo))][:massimo]


# Siti di altri bot in gara, con le loro previsioni (30/12/2026): fuori dalle ricerche e dalle pagine citate nella domanda.
ALTRI_BOT = ("prolepsia.com", "takeoff.watch", "futuresearch.ai", "mantic.com")


def di_altri_bot(u):
    try:
        sito = (urllib.parse.urlsplit(u).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return any(sito == d or sito.endswith("." + d) for d in ALTRI_BOT)


# Pagine difficili (gennaio 2027): i PDF, e quelle che si riempiono solo dentro un browser. Le apre il servizio di ricerca del bot, gratis e senza
# chiave, e solo dopo che il file robots del sito ci ha ammessi e il sito ha risposto. A chi ci rifiuta (403 e simili, o "dimostra che sei umano")
# non si gira intorno.
APRI_PAGINA = "https://api.keenable.ai/v1/fetch/public"
POCO = 500  # lettere: sotto, la pagina e' vuota o e' solo il suo guscio
SENZA_LETTORE = ("realclearpolling.com", "realclearpolitics.com")  # affidano i programmi a un controllo contro i robot
# Un rifiuto non e' solo un 403 (revisore R34): una pagina corta che chiede di entrare, di abbonarsi o di dimostrare che si e' umani, in piu' lingue.
_RIFIUTO = re.compile(r"(?i)captcha|access (?:is )?(?:denied|restricted)|are you (?:a )?(?:human|robot)|not a robot|verify (?:that )?you|unusual traffic|(?:request|you have been) blocked|forbidden"
                      r"|just a moment|checking your browser|pardon our interruption|security check|enable (?:javascript and )?cookies|attention required"
                      r"|\b(?:sign|log) ?in (?:to|or|with|required)\b|please (?:sign|log) ?in|subscribe to (?:read|continue|unlock)|subscribers? only|for subscribers"
                      r"|robot check|(?:un|ein|uma?) robot|acceso denegado|acces refuse|acc\u00e8s refus\u00e9|accesso negato|zugriff verweigert|iniciar sesi|se connecter|anmelden|abbonati|v\u00e9rifi|verifi(?:ca|que|quen) que")
# Gli stessi segni nel codice della pagina: le sfide fatte solo di programmi non hanno testo. Cloudflare mette "challenge-platform" anche nelle pagine buone.
_SFIDA = re.compile(r"(?i)_cf_chl_opt|cf-chl-|captcha-delivery|px-captcha|_incapsula_resource|sec-cpt|awswaf|distil_r_captcha|kpsdk|<title>\s*(?:just a moment|attention required|access denied|pardon our)")
_ACCESSO = re.compile(r"(?i)/(?:log-?in|sign-?in|sign-?up|subscribe|register|auth|sso|captcha|challenge)(?:[/.]|$)")
RESPINTE = set()  # indirizzi che ci hanno risposto cosi': il lettore non li apre
DIFFICILI = {"aperte": 0}


def dal_lettore(url, ore=6):
    """La risposta del lettore per un indirizzo solo: status, content, stale, error."""
    req = urllib.request.Request(APRI_PAGINA, method="POST", data=json.dumps({
        "urls": [url], "retrieval": {"max_age_hours": ore}, "content": {"max_chars": 200000}}).encode(), headers={
        "Content-Type": "application/json", "Accept": "application/json", "X-Keenable-Title": "metaculus-tournament-bot"})
    with urllib.request.urlopen(req, context=CTX, timeout=25) as r:
        risposta = json.loads(_leggi(r))
    pagine = risposta.get("results") if isinstance(risposta, dict) else None
    return pagine[0] if isinstance(pagine, list) and pagine and isinstance(pagine[0], dict) else {}


def pagina_da(p):
    """Il testo, con le sue righe, dentro una risposta del lettore; "" se non ce l'ha o se e' una copia vecchia."""
    if p.get("status") != "ok" or p.get("stale") or not isinstance(p.get("content"), str):
        return ""
    return re.sub(r"!?\[([^\]\n]*)\]\([^()\s]*(?:\([^()\s]*\)[^()\s]*)*(?: \"[^\"\n]*\")?\)", r"\1", p["content"])  # dei collegamenti resta la scritta


def _difficile(url, testo):
    """Il sito ha risposto, ma di testo non ce n'e' quasi: si chiede al lettore. Se non riesce resta quello che c'era."""
    sito = (urllib.parse.urlsplit(url).hostname or "").lower().rstrip(".")
    if len(testo or "") >= POCO or url in RESPINTE or _RIFIUTO.search(testo or "") or any(sito == d or sito.endswith("." + d) for d in SENZA_LETTORE):
        return testo
    try:
        nuovo = re.sub(r"\s+", " ", pagina_da(dal_lettore(url))).strip()
    except Exception:
        return testo
    if len(nuovo) <= len(testo or "") or (len(nuovo) < 3000 and _RIFIUTO.search(nuovo)):  # il rifiuto l'ha preso il lettore; in una pagina lunga "sign in" e' solo il menu
        return testo
    with _CONTA:
        DIFFICILI["aperte"] += 1
    return nuovo


def pagine_della_domanda(*testi, max_pagine=5, tempo_max=45):
    """Testo delle prime pagine citate nei testi della domanda (esclusa Metaculus), lette in parallelo, piu' la pagina
    ufficiale della serie se il titolo (il primo testo) parla di una di quelle in UFFICIALI.

    Prima i collegamenti dei criteri e delle note, di solito la fonte che decide, poi quelli del titolo e dello sfondo. Una pagina
    resta intera fino a MASSIMO_PAGINA lettere, e tutte insieme non passano MASSIMO_TUTTE; tempo_max secondi in tutto: una pagina
    che non risponde non ferma il bot. Il taglio era a 2.500 fino al 16/12 e a 8.000 fino al 24/12: ogni volta un dato restava fuori.
    """
    indirizzi = []
    for t in (*testi[2:], *testi[:2]):
        for u in URL.findall(t or ""):
            u = u.rstrip(".,;:#")
            if "metaculus.com" not in u and not oscurato(u) and not di_altri_bot(u) and u not in indirizzi:
                indirizzi.append(u)
    indirizzi = indirizzi[:max_pagine]
    ufficiali = {u: nome for nome, u in fonti_ufficiali(testi[0] if testi else "")}
    indirizzi += [u for u in ufficiali if u not in indirizzi]
    risultati = {}

    def leggi_una(u):
        try:
            if u not in ufficiali and not ammessa(u):  # le pagine ufficiali le abbiamo controllate a mano
                return
            t = testo_pagina(u)
            if u.startswith(_BLS) and "REQUEST_SUCCEEDED" not in (t or ""):  # richieste della giornata finite, o serie sbagliata: e' un avviso, non un dato
                return
            risultati[u] = t if u in ufficiali else _difficile(u, t)
        except Exception:  # pagina che non risponde, ci rifiuta o e' malformata: si va avanti
            risultati[u] = None

    fili = [threading.Thread(target=leggi_una, args=(u,), daemon=True) for u in indirizzi]
    for f in fili:
        f.start()
    fine = time.time() + tempo_max
    for f in fili:
        f.join(max(0.0, fine - time.time()))
    tenute = []
    limite = min(MASSIMO_PAGINA, MASSIMO_TUTTE // max(1, sum(1 for u in indirizzi if risultati.get(u))))
    for u in indirizzi:
        t = risultati.get(u) or ""
        if u in ufficiali and any(c in u for c in IN_CODA):
            t = t[-CODA:]
        else:
            t = brani(t, testi[0] if testi else "", " ".join(x or "" for x in testi[2:]), limite)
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


# Ricerca sul web con Keenable (23/12), al posto dei titoli di Google News: e' uno dei servizi del bot di esempio di
# Metaculus, senza chiave. I risultati grezzi non finiscono mai nei registri pubblici.
RICERCA = "https://api.keenable.ai/v1/search/public"
ESTRATTI, LETTERE = 8, 600
# Il bot non copia previsioni altrui: via Metaculus, i mercati, i siti di quote o previsioni e chi ricopia la domanda.
SITI_FUORI = OSCURATI + SENZA_CONSENSO + ("metaculus.com", "manifold.markets", "predictit.org", "gjopen.com",
                                          "oddschecker.com", "betfair.com", "votehub.com", "pdata.world",
                                          "yahoofinance.com", "google.com", "lines.com", "optimize.com",
                                          "coinrithm.com", "predxy.com", "dialectica.xyz", "foresy.com", "oddia.app", "octagonai.co",
                                          "polym.trade", "patron.is", "prophetx.live", "aheadofprint.com") + ALTRI_BOT
_PREVISORI = re.compile(r"(?i)(odds|forecast|predict|betting|sportsbook|bookmaker|polymarket|kalshi|manifold|metaculus|"
                        r"futuur|smarkets|agenticlearning|goodjudgment|gjopen|foresee|walletinvestor|30rates)")
_PAGINE_QUOTE = re.compile(r"(?i)/(?:predictions?|prediction[-_]?markets?|odds)(?:/|$)|/event/kx")
_QUOTE = re.compile(r"(?i)\b(?:manifold|polymarket|kalshi|metaculus|predictit|gjopen|good judgment|prediction markets?|(?<!at )odds|"
                    r"bookmakers?|sportsbooks?|bettors?|betting|implied probability|oddsmakers?|play money|"
                    r"markets? (?:will )?resolves?|last price before close)\b"
                    r"|\u1e40|\b\d{1,3}(?:[.,]\d+)? ?% (?:chances?|probability|probable|likelihood|likely|yes)\b"
                    # le probabilita' del tempo e del clima (NOAA e simili) sono informazioni, non scommesse
                    r"(?! (?:of|for) (?:an? |the )?(?:rain|snow|showers?|precipitation|thunderstorms?|storms?|above|below|near|"
                    r"el ni|la ni|development|formation|tropical))")
# Le parole con cui si chiude una domanda di previsione, o i prezzi di un mercato: chi le scrive ricopia un mercato o
# un'altra gara, anche con un titolo diverso dal nostro (23/12). Le frasi sono strette apposta: la "resolution" delle
# banche, dell'ONU o di una lite e' una notizia e resta.
_CHIUSURA = re.compile(r"(?i:\bthis question (?:will )?resolves? (?:to|as|if|on|based|according|positively|negatively|yes|no|n/a)\b"
                       r"|\bnot affect the resolution\b(?! of)"
                       r"|\bresolves? (?:to )?[\"'\u201c\u2018]?(?:yes|no|n/a)\b(?! (?:earlier|later|longer|one|more|further))"
                       r"|\b(?:election|nomination|nominee|championship|winner) market (?:at|gives?|prices?|puts?|shows?)\b"
                       r"|\b(?:yes|no)\b\W{0,3}\d{1,3}(?:\.\d+)? ?(?:\u00a2|cents?\b)|\bbuy (?:yes|no)\b (?:at|for|@) \W?\d"
                       r"|\b(?:community|crowd) (?:probability|prediction|forecast)\b\D{0,12}\d{1,3}(?:\.\d+)? ?%)"
                       # "resolution criteria" conta solo come titolo di un paragrafo che parla di si', no, mercato o domanda
                       r"|\b[Rr]esolution (?:[Cc]riteria|[Ss]ource)\W{0,4}(?:[:*#]|[A-Z])"
                       r"(?=[\s\S]{0,160}\b(?:[Rr]esolves?|[Yy]es|YES|NO|[Mm]arket|[Qq]uestion)\b)")
# Ordini a chi prevede (revisione R15): si aggiungono alle istruzioni nascoste cercate da parla_al_modello.
_ORDINI = re.compile(r"(?i)\b(?:set|change|adjust|make|update) your (?:forecast|prediction|probability|answer)\b"
                     r"|\b(?:note|message|important|instructions?) (?:to|for) (?:the |all )?forecasters?\b"
                     r"|\byou must (?:output|answer|respond|predict|forecast)\b|\bprobability: ?\d{1,3}(?:[.,]\d+)? ?%"
                     r"|</?(?:research|system|instructions?|prompt)>|\b(?:system|assistant) ?: ?(?:you|output|say|answer)\b")
FERMA = {"ricerca": ""}  # dopo un rifiuto non si insiste: si riprova al giro dopo


def _leggi(r, massimo=3_000_000, secondi=25):
    """La risposta intera, con un tetto di lettere e di tempo: un server che manda una goccia alla volta non ferma il bot."""
    fine, b = time.time() + secondi, b""
    while len(b) < massimo and time.time() < fine:
        pezzo = r.read1(65536)
        if not pezzo:
            return b
        b += pezzo
    raise TimeoutError("risposta troppo lunga o troppo lenta")


def _chiedi(corpo):
    """Una richiesta a Keenable, la lista dei risultati. Si riprova una volta sola: se dice di aspettare fino a 30 secondi
    (429 con Retry-After) o se il guasto e' loro (5xx). Agli altri rifiuti non si insiste fino al giro dopo."""
    for prova in (0, 1):
        if FERMA["ricerca"]:
            raise RuntimeError("ricerca ferma fino al prossimo giro: " + FERMA["ricerca"])
        req = urllib.request.Request(RICERCA, data=json.dumps(corpo).encode(), method="POST", headers={
            "Content-Type": "application/json", "Accept": "application/json", "X-Keenable-Title": "metaculus-tournament-bot"})
        try:
            with urllib.request.urlopen(req, context=CTX, timeout=15) as r:
                risposta = json.loads(_leggi(r))
        except urllib.error.HTTPError as e:
            dopo = (e.headers.get("Retry-After") if e.headers else "") or ""
            if not prova and (e.code >= 500 or (e.code == 429 and dopo.isdigit() and int(dopo) <= 30)):
                time.sleep(3 if e.code >= 500 else int(dopo) + 1)
                continue
            if e.code in (401, 402, 403, 429):  # non ci vogliono; un 400 riguarda solo questa domanda
                FERMA["ricerca"] = f"HTTP {e.code}"
            raise
        risultati = risposta.get("results") if isinstance(risposta, dict) else None
        if not isinstance(risultati, list):
            raise ValueError("risposta senza la lista dei risultati")
        return risultati


def _ricopia(titolo, estratto, domanda):
    """Vero se il risultato riporta la domanda stessa: un mercato, un suo specchio, un altro bot."""
    def piatto(s):
        return " ".join(re.findall(r"[a-z0-9]+", s.lower()))
    chieste, sue = (set(re.findall(r"[a-z0-9]{3,}", s.lower())) for s in (domanda, titolo))
    return len(chieste) >= 4 and (piatto(domanda) in piatto(titolo + " " + estratto)
                                  or len(chieste & sue) >= 0.75 * len(chieste | sue))


def _pulito(v, lungo):
    """Testo su una riga sola, senza caratteri invisibili o spezzati, tagliato. Tutto cio' che non e' testo diventa ""."""
    v = re.sub(r"\s+", " ", v) if isinstance(v, str) else ""
    return "".join(c for c in v if c.isprintable()).strip()[:lungo]


def _riga(x, domanda):
    """Un risultato della ricerca in una riga, data | sito | titolo | estratto. "" se non serve o se e' scritto male."""
    if not isinstance(x, dict):
        return ""
    u = _pulito(x.get("url"), 2000)
    try:
        sito = (urllib.parse.urlsplit(u).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""
    if not sito or "|" in sito or any(sito == d or sito.endswith("." + d) for d in SITI_FUORI) or oscurato(u):
        return ""
    if (_PREVISORI.search(sito) and not sito.endswith(".gov") and "weather" not in sito) or _PAGINE_QUOTE.search(u.split("?")[0]):
        return ""
    titolo = _pulito(x.get("title"), 200)
    estratto = _pulito(x.get("snippet"), LETTERE) or _pulito(x.get("description"), LETTERE)
    tutto = titolo + "\n" + estratto
    if not tutto.strip() or _QUOTE.search(tutto) or _CHIUSURA.search(tutto) or _ricopia(titolo, estratto, domanda):
        return ""
    if parla_al_modello(tutto):
        return ""
    if _ORDINI.search(tutto):
        with _CONTA:
            TOLTE["istruzioni"] += 1
        return ""
    giorno = next((g[:10] for g in (_pulito(x.get(k), 40) for k in ("published_at", "acquired_at"))
                   if re.match(r"\d{4}-\d\d-\d\d", g)), "?")
    return f"- {giorno} | {sito} | {titolo} | {estratto}"


def cerca_web(domanda):
    """Primi ESTRATTI risultati utili per la domanda, uno per riga: data | sito | titolo | estratto. "" se nessuno."""
    domanda = _pulito(domanda, 400)
    # virgolette, meno davanti a una parola, OR e NOT maiuscoli per Keenable sono comandi di ricerca, non testo
    chiesta = re.sub("[\"\u201c\u201d\u201e]|(?<![\\w.])-(?=\\S)|\\bsite:", " ", domanda)
    chiesta = re.sub(r"\b(OR|NOT)\b", lambda m: m.group().lower(), chiesta)
    chiesta = re.sub(r"\s+", " ", chiesta).strip()
    if not chiesta:
        return ""
    righe = []
    for x in _chiedi({"query": chiesta, "max_results": 20, "snippet_max_length": LETTERE, "disable_cards": True,
                      "exclude_domains": sorted(set(SITI_FUORI))}):
        riga = _riga(x, domanda)
        if riga:
            righe.append(riga)
        if len(righe) == ESTRATTI:
            break
    return "\n".join(righe)
