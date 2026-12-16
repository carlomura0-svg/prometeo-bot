"""Ricette del ramo statistico per le forme di domanda gia' provate sul banco (09/12/2026).

Ogni ricetta riceve titolo, intervallo e limiti della domanda e il giorno della previsione. Restituisce la CDF in 201
punti piu' un commento breve, oppure None se la domanda non e' sua. Usa solo i dati con data precedente a 'oggi': la
barra del giorno e' ancora aperta (C1).
- VIX, massimo nel periodo: versione B, nucleo sul livello di oggi (confronto 3, 4,5 errori standard sulle 4 famiglie).
- Future contro ES, differenza di rendimento in due settimane: versione B, riscalata sulla volatilita' di oggi.
"""
import re
from datetime import date
from math import sqrt

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

import dati
import motore
from storia import COPPIE, RODAGGIO, TITOLI, var_esp
from vix import periodo


def _fino_a(diz, oggi):
    d = np.array(sorted(g for g in diz if g < oggi))
    return d, np.array([diz[g] for g in d], dtype=float)


def _riassunto(gr, cdf):
    return (f"median {motore.quantile(gr, cdf, .5):.2f}, 5-95% "
            f"[{motore.quantile(gr, cdf, .05):.2f}, {motore.quantile(gr, cdf, .95):.2f}]")


def vix_massimo(titolo, rmin, rmax, oggi: date):
    if not re.search(r"\bVIX\b", titolo) or not re.search(r"highest|maximum", titolo, re.I):
        return None
    per = periodo(titolo, oggi)
    if per is None:
        return None
    inizio, fine = per
    d, v = _fino_a(dati.cboe_vix(), oggi)
    hi, cl = v[:, 1], v[:, 3]
    t = len(d) - 1
    g = int(np.busday_count(np.datetime64(d[t]) + np.timedelta64(1, "D"), np.datetime64(max(inizio, oggi))))
    lq = int(np.busday_count(np.datetime64(max(inizio, oggi)), np.datetime64(fine) + np.timedelta64(1, "D")))
    n = t + 1
    massimi = sliding_window_view(hi, lq).max(axis=1)
    idx = np.arange(0, n - g - lq)
    y = np.log(massimi[idx + g + 1] / cl[idx] * cl[t])
    gia = hi[d >= inizio]  # parte del periodo gia' passata: il massimo non puo' scendere sotto quello visto
    if len(gia):
        y = np.maximum(y, np.log(gia.max()))
    w = np.exp(-0.5 * (np.log(cl[idx] / cl[t]) / 0.15) ** 2)
    gr, cdf = motore.cdf_metaculus(y, w, rmin, rmax)
    nota = (f"Statistical model (no AI): historical ratio of the VIX {lq}-day maximum to the close {g + 1} trading days "
            f"earlier, CBOE data 1990-{d[t]}, weighted toward days with a VIX level similar to today's close "
            f"{cl[t]:.2f}; 5% uniform mixture. Result: {_riassunto(gr, cdf)}.")
    return gr, cdf, nota


def spread_future(titolo, rmin, rmax, oggi: date):
    m = re.match(r"How much will (.+?) total price returns exceed S&P 500 Futures", titolo)
    if not m or m.group(1) not in TITOLI:
        return None
    per = periodo(titolo, oggi)
    if per is None:
        return None
    inizio, fine = per
    nome = TITOLI[m.group(1)]
    sa, sb = dati.yahoo(COPPIE[nome][0]), dati.yahoo("ES=F")
    d = np.array(sorted(g for g in set(sa) & set(sb) if g < oggi))
    a = np.array([sa[g][3] for g in d])
    b = np.array([sb[g][3] for g in d])
    t = len(d) - 1
    lq = int(np.busday_count(np.datetime64(inizio), np.datetime64(fine) + np.timedelta64(1, "D")))
    ra = np.clip(a[1:] / a[:-1] - 1, -0.2, 0.2)
    rb = np.clip(b[1:] / b[:-1] - 1, -0.2, 0.2)
    v = var_esp(100 * (ra - rb))
    s = 100 * (a[lq:] / a[:-lq] - 1) - 100 * (b[lq:] / b[:-lq] - 1)
    ok = (a[lq:] > 0) & (a[:-lq] > 0) & (b[lq:] > 0) & (b[:-lq] > 0)
    i = np.arange(RODAGGIO, t - lq + 1)
    i = i[ok[i]]
    y = s[i] / np.sqrt(v[i - 1]) * sqrt(v[t - 1])
    gr, cdf = motore.cdf_metaculus(y, np.ones(len(y)), rmin, rmax, log=False)
    nota = (f"Statistical model (no AI): historical {lq}-day return differences {nome} (Yahoo, {d[0]} to {d[t]}), each "
            f"rescaled from the volatility of its time to today's (EWMA, 20-day half-life: {sqrt(v[t - 1]):.2f} pp/day); "
            f"5% uniform mixture. Result: {_riassunto(gr, cdf)} pp.")
    return gr, cdf, nota


# Spente il 16/12/2026. Le condizioni d'uso di CBOE e di Yahoo non permettono questo uso dei loro dati senza un consenso
# scritto. Finche' non c'e' una fonte permessa, anche queste domande le fa il modello. Per riaccendere una ricetta serve
# prima una fonte che lo permetta: vix_massimo usa dati.cboe_vix, spread_future usa dati.yahoo.
RICETTE = ()


def prevedi(titolo, rmin, rmax, oggi: date):
    for r in RICETTE:
        out = r(titolo, rmin, rmax, oggi)
        if out is not None:
            return out
    return None
