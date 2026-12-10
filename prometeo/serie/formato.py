"""Dalla CDF del ramo statistico al formato che il bot invia a Metaculus (09/12/2026).

Si passano i 201 punti della CDF come percentili dichiarati. La libreria forecasting-tools li controlla: passo minimo,
nessun bin oltre 0,2, niente valori lontani dai limiti. Poi li uniforma come il sito: 1% di uniforme e 0,1% fuori dai
limiti aperti. Con i limiti chiusi, la massa fuori dall'intervallo si rimette dentro in proporzione.
Domande su scala logaritmica (zero_point non nullo): per ora non gestite, si rifiuta.
"""
import numpy as np
from forecasting_tools.data_models.numeric_report import NumericDistribution, Percentile


def a_metaculus(griglia, cdf, range_min, range_max, aperto_sotto, aperto_sopra, zero_point=None):
    if zero_point is not None:
        raise ValueError("scala logaritmica non ancora gestita: lasciare la domanda al ramo AI")
    cdf = np.asarray(cdf, dtype=float).copy()
    basso = 0.0 if not aperto_sotto else None
    alto = 1.0 if not aperto_sopra else None
    if basso is not None or alto is not None:  # limiti chiusi: niente massa fuori dall'intervallo
        c0 = cdf[0] if basso is not None else 0.0
        c1 = cdf[-1] if alto is not None else 1.0
        cdf = (cdf - c0) / (c1 - c0)
    cdf = np.clip(cdf, 0.0, 1.0)
    punti = [Percentile(value=float(v), percentile=float(p)) for v, p in zip(griglia, cdf)]
    return NumericDistribution(declared_percentiles=punti, open_upper_bound=bool(aperto_sopra),
                               open_lower_bound=bool(aperto_sotto), upper_bound=float(range_max),
                               lower_bound=float(range_min), zero_point=None, cdf_size=len(punti))
