"""Motore del ramo statistico di Prometeo (09/12/2026).

Da campioni pesati del logaritmo del valore futuro ricava una distribuzione nel formato di Metaculus per le domande
numeriche su scala lineare: la CDF in 201 punti fra range_min e range_max. Con gli intervalli aperti, la massa fuori
dall'intervallo resta nelle code.
Niente qui guarda il futuro: i campioni arrivano gia' costruiti coi soli dati fino al momento della previsione.
"""
from math import sqrt

import numpy as np

PUNTI = 201  # Metaculus: CDF in 201 punti, cioe' 200 bin interni


def _phi(z):
    """CDF normale con l'erf di Abramowitz-Stegun 7.1.26 (errore < 1,5e-7), vettoriale e senza scipy."""
    z = np.asarray(z, dtype=float)
    x = np.abs(z) / sqrt(2.0)
    t = 1.0 / (1.0 + 0.3275911 * x)
    poli = t * (0.254829592 + t * (-0.284496736 + t * (1.421413741 + t * (-1.453152027 + t * 1.061405429))))
    erf_x = 1.0 - poli * np.exp(-x * x)
    return 0.5 * (1.0 + np.sign(z) * erf_x)


def _quantile_pesato(y, w, q):
    o = np.argsort(y)
    c = np.cumsum(w[o]) / w.sum()
    return float(y[o][min(int(np.searchsorted(c, q)), len(y) - 1)])


def banda_silverman(y, w, robusta=True):
    """Larghezza del nucleo. v2 (robusta, dal confronto 3): 0,9*min(sd, IQR/1,34)*n^-1/5; v1: 1,06*sd*n^-1/5."""
    w = w / w.sum()
    media = np.sum(w * y)
    sd = sqrt(max(np.sum(w * (y - media) ** 2), 1e-12))
    n_eff = 1.0 / np.sum(w ** 2)
    if not robusta:
        return 1.06 * sd * n_eff ** (-0.2)
    iqr = _quantile_pesato(y, w, 0.75) - _quantile_pesato(y, w, 0.25)
    return 0.9 * max(min(sd, iqr / 1.34), 1e-9) * n_eff ** (-0.2)


def cdf_nucleo(y, w, x, log=True):
    """CDF in x di una mistura di normali, un nucleo per campione: sul logaritmo (valori positivi) o sui valori."""
    h = banda_silverman(y, w)
    w = w / w.sum()
    lx = np.log(np.asarray(x, dtype=float)) if log else np.asarray(x, dtype=float)
    out = np.empty(len(lx))
    for k in range(0, len(lx), 64):  # a blocchi: matrice punti x campioni senza esagerare con la memoria
        out[k:k + 64] = _phi((lx[k:k + 64, None] - y[None, :]) / h) @ w
    return out


def cdf_metaculus(y, w, rmin, rmax, peso_largo=0.05, log=True):
    """CDF sui 201 punti della domanda: mistura fra il nucleo (1 - peso_largo) e un'uniforme sull'intervallo."""
    griglia = np.linspace(rmin, rmax, PUNTI)
    larga = (griglia - rmin) / (rmax - rmin)
    cdf = (1 - peso_largo) * cdf_nucleo(y, w, griglia, log) + peso_largo * larga
    # Gli arrotondamenti possono dare 1,0000000000000002: Metaculus rifiuta valori fuori da [0, 1].
    return griglia, np.maximum.accumulate(np.clip(cdf, 0.0, 1.0))


def cdf_in(y, w, rmin, rmax, v, peso_largo=0.05, log=True):
    """CDF della stessa mistura in un punto qualsiasi, anche fuori dall'intervallo (serve per il PIT)."""
    larga = min(max((v - rmin) / (rmax - rmin), 0.0), 1.0)
    return float((1 - peso_largo) * cdf_nucleo(y, w, [v], log)[0] + peso_largo * larga)


def punteggio_relativo(griglia, cdf, v):
    """Log della probabilita' del bin dell'esito diviso quella di un'uniforme su 200 bin.

    Positivo = meglio del caso. Fuori dall'intervallo si usa la massa della coda, e il risultato si segnala a parte.
    """
    rmin, rmax = griglia[0], griglia[-1]
    if v < rmin:
        return float(np.log(max(cdf[0], 1e-9) * (PUNTI - 1))), "sotto"
    if v > rmax:
        return float(np.log(max(1 - cdf[-1], 1e-9) * (PUNTI - 1))), "sopra"
    k = min(int((v - rmin) / (rmax - rmin) * (PUNTI - 1)), PUNTI - 2)
    return float(np.log(max(cdf[k + 1] - cdf[k], 1e-9) * (PUNTI - 1))), "dentro"


def quantile(griglia, cdf, q):
    """Quantile letto sulla griglia (approssimato: solo dentro l'intervallo)."""
    i = int(np.searchsorted(cdf, q))
    return float(griglia[min(max(i, 0), len(griglia) - 1)])
