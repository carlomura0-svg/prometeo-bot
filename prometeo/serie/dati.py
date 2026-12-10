"""Dati pubblici gratuiti, senza chiavi, per il ramo statistico di Prometeo (09/12/2026).

Yahoo e' la fonte con cui Metaculus risolve le domande sui future: controllato il 09/12, NQ-ES 15-26/06/2026 = -0,543
pp, identico all'esito ufficiale, e l'esempio del regolamento (NQ 21789,50 e 21889,89) torna al centesimo.
Regola causale: la barra del giorno in corso non si usa mai (e' ancora aperta).
"""
import json
import os
import time
import urllib.request
import zoneinfo
from datetime import date, datetime

CARTELLA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dati", "cache")
AGENTE = {"User-Agent": "Mozilla/5.0"}


def _scarica(url, percorso, max_ore=12):
    if os.path.exists(percorso) and time.time() - os.path.getmtime(percorso) < max_ore * 3600:
        return
    try:
        import certifi, ssl
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ctx = None
    with urllib.request.urlopen(urllib.request.Request(url, headers=AGENTE), timeout=60, context=ctx) as r:
        dati = r.read()
    os.makedirs(os.path.dirname(percorso), exist_ok=True)  # sui server di GitHub la cartella non esiste ancora
    with open(percorso, "wb") as f:
        f.write(dati)


def yahoo(simbolo, max_ore=12):
    """{data: (apertura, massimo, minimo, chiusura)} giornaliero dal 2000, date nel fuso della borsa."""
    nome = simbolo.replace("=", "_").replace("^", "idx_")
    percorso = os.path.join(CARTELLA, f"yahoo_{nome}.json")
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.request.quote(simbolo)}"
           f"?period1=946684800&period2={int(time.time())}&interval=1d")
    _scarica(url, percorso, max_ore)
    j = json.load(open(percorso))["chart"]["result"][0]
    fuso = zoneinfo.ZoneInfo(j["meta"]["exchangeTimezoneName"])
    oggi = datetime.now(fuso).date()
    q = j["indicators"]["quote"][0]
    out = {}
    for i, t in enumerate(j["timestamp"]):
        g = datetime.fromtimestamp(t, fuso).date()
        riga = (q["open"][i], q["high"][i], q["low"][i], q["close"][i])
        if g < oggi and None not in riga:
            out[g] = riga
    return out


def fred(serie, max_ore=12):
    """{data: valore} da FRED (fredgraph.csv, senza chiave)."""
    percorso = os.path.join(CARTELLA, f"fred_{serie}.csv")
    _scarica(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={serie}", percorso, max_ore)
    righe = [r.split(",") for r in open(percorso, encoding="utf-8").read().splitlines()[1:]]
    return {date.fromisoformat(a): float(b) for a, b in righe if b not in (".", "")}


def cboe_vix(max_ore=12):
    """{data: (apertura, massimo, minimo, chiusura)} del VIX dalla CBOE, dal 1990."""
    percorso = os.path.join(CARTELLA, "VIX_History.csv")
    _scarica("https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv", percorso, max_ore)
    out = {}
    for r in open(percorso, encoding="utf-8").read().splitlines()[1:]:
        c = r.split(",")
        out[date(int(c[0][6:10]), int(c[0][0:2]), int(c[0][3:5]))] = tuple(float(x) for x in c[1:5])
    return out
