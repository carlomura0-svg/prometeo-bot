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
