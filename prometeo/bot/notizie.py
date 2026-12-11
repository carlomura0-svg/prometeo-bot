"""Notizie per il bot da gara: titoli di Google News fino a un certo istante (10/12/2026).

Copia di `leggi` e `notizie_google` di banco_avanti.py, fatta perche' il bot da gara non dipenda dal codice del banco:
quel codice resta fermo per non cambiare la misura, e nel repo pubblico ci va solo il bot.
"""
import datetime as dt
import email.utils
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import certifi

CTX = ssl.create_default_context(cafile=certifi.where())


def leggi(url, tentativi=4):
    for k in range(tentativi):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, context=CTX, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404):
                raise
            time.sleep(3 * (k + 1))
        except (urllib.error.URLError, TimeoutError):
            time.sleep(3 * (k + 1))
    raise RuntimeError("rete non raggiungibile: " + url[:90])


def notizie_google(domanda, quando):
    url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(domanda[:150])
           + "&hl=en-US&gl=US&ceid=US:en")
    radice = ET.fromstring(leggi(url))
    voci = []
    for it in radice.iter("item"):
        try:
            d = email.utils.parsedate_to_datetime(it.findtext("pubDate") or "")
        except (TypeError, ValueError):
            d = None
        if d is not None and d > quando:
            continue
        voci.append((d, it.findtext("source") or "", it.findtext("title") or ""))
    voci.sort(key=lambda v: v[0] or dt.datetime.min.replace(tzinfo=dt.timezone.utc), reverse=True)
    voci = voci[:20]
    testo = "\n".join(f"- {v[0].strftime('%Y-%m-%d') if v[0] else '?'} | {v[1]} | {v[2]}" for v in voci)
    return {"testo": testo or "(nessuna notizia trovata)", "n_articoli": len(voci)}


# Pagine citate nella domanda, di solito la fonte di risoluzione (10/12 sera). L'idea viene da nostreambot e Pirohuni:
# vedi kairos/biblioteca/studi_claude/bot_altrui_su_github.md. Solo HTTP, niente modelli.
import gzip  # noqa: E402
import html.parser  # noqa: E402
import re  # noqa: E402
import threading  # noqa: E402
import zlib  # noqa: E402

URL = re.compile(r"https?://[^\s)\]>\"'<]+")
SALTA = ("script", "style", "noscript", "svg", "head", "nav", "header", "footer", "aside", "form")
PRINCIPALE = ("main", "article")


class _Testo(html.parser.HTMLParser):
    """Testo visibile della pagina; a parte, quello dentro <main> o <article> (senza menu e piedi di pagina)."""

    def __init__(self):
        super().__init__()
        self.parti, self.principale, self._salta, self._dentro = [], [], 0, 0

    def handle_starttag(self, tag, attrs):
        self._salta += tag in SALTA
        self._dentro += tag in PRINCIPALE

    def handle_endtag(self, tag):
        if tag in SALTA and self._salta:
            self._salta -= 1
        if tag in PRINCIPALE and self._dentro:
            self._dentro -= 1

    def handle_data(self, d):
        if not self._salta and d.strip():
            self.parti.append(d.strip())
            if self._dentro:
                self.principale.append(d.strip())


def testo_pagina(url, max_byte=1_500_000):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, context=CTX, timeout=15) as r:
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


def pagine_della_domanda(*testi, max_pagine=3, max_caratteri=2500, tempo_max=30):
    """Testo delle prime pagine citate nei testi della domanda (esclusa Metaculus), lette in parallelo.

    Al massimo max_caratteri a pagina e tempo_max secondi in tutto: una pagina che non risponde non ferma il bot.
    """
    indirizzi = []
    for t in testi:
        for u in URL.findall(t or ""):
            u = u.rstrip(".,;:#")
            if "metaculus.com" not in u and u not in indirizzi:
                indirizzi.append(u)
    indirizzi = indirizzi[:max_pagine]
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
    return "\n\n".join(f"[{u}]\n{risultati[u][:max_caratteri]}" for u in indirizzi if risultati.get(u))
