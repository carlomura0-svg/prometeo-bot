"""Confronto 3 del banco di prova: finte domande su tutta la storia (09/12/2026).

Regole scritte prima in BANCO_DI_PROVA.md:
- 4 famiglie: massimo del VIX; NQ-ES, GC-ES, CL-ES;
- periodi di 10 giorni di borsa che cominciano 10 giorni dopo la previsione, una domanda ogni 10 giorni;
- 3 anni di riscaldamento; ricerca solo sui periodi che finiscono prima del 01/08/2025;
- versioni A (storia a peso uguale), B (condizionata), M (meta' e meta').
Poi, solo come controllo, le stesse tre versioni sulle domande vere.
Uso: python storia.py candidate_serie.json uscita.txt
"""
import json
import re
import sys
from datetime import date
from math import sqrt

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import dati  # noqa: E402
import motore  # noqa: E402
from vix import periodo  # noqa: E402

G, L, PASSO, RISCALDO, RODAGGIO = 10, 10, 10, 756, 60
FINE_RICERCA = date(2025, 8, 1)
COPPIE = {"NQ-ES": ("NQ=F", (-5, 5)), "GC-ES": ("GC=F", (-10, 10)), "CL-ES": ("CL=F", (-20, 20))}
TITOLI = {"Nasdaq-100 Futures": "NQ-ES", "Gold Futures": "GC-ES", "Crude Oil Futures": "CL-ES"}
RIGHE = []


def scrivi(x=""):
    print(x)
    RIGHE.append(x)


def var_esp(x, meta=20):
    """v[k] usa x[0..k]. Media esponenziale dei quadrati, dimezzamento 'meta' giorni."""
    lam = 0.5 ** (1 / meta)
    v, s = np.empty_like(x), float(np.mean(x[:20] ** 2))
    for k, xk in enumerate(x):
        s = lam * s + (1 - lam) * xk * xk
        v[k] = s
    return v


def tre_versioni(yA, wA, yB, wB, rmin, rmax, esito, log):
    """{versione: (punteggio, PIT)} per A, B e M (M = media delle due CDF)."""
    grA, cA = motore.cdf_metaculus(yA, wA, rmin, rmax, log=log)
    _, cB = motore.cdf_metaculus(yB, wB, rmin, rmax, log=log)
    pA = motore.cdf_in(yA, wA, rmin, rmax, esito, log=log)
    pB = motore.cdf_in(yB, wB, rmin, rmax, esito, log=log)
    return {v: (motore.punteggio_relativo(grA, c, esito)[0], p)
            for v, c, p in (("A", cA, pA), ("B", cB, pB), ("M", 0.5 * (cA + cB), 0.5 * (pA + pB)))}


# ---------- VIX ----------
def carica_vix():
    v = dati.cboe_vix()
    d = np.array(sorted(v))
    return d, np.array([v[g][1] for g in d]), np.array([v[g][3] for g in d])


def vix_domanda(hi, cl, t, g, lq, esito, rmin=10, rmax=70):
    """Previsione alla chiusura t del massimo di hi[t+g+1 : t+g+1+lq], coi soli dati fino a t."""
    n = t + 1
    massimi = sliding_window_view(hi[:n], lq).max(axis=1)  # massimi[j] = max(hi[j:j+lq])
    idx = np.arange(0, n - g - lq)
    y = np.log(massimi[idx + g + 1] / cl[idx] * cl[t])
    wB = np.exp(-0.5 * (np.log(cl[idx] / cl[t]) / 0.15) ** 2)
    return tre_versioni(y, np.ones_like(y), y, wB, rmin, rmax, esito, log=True)


def famiglia_vix():
    d, hi, cl = carica_vix()
    out = []
    for t in range(RISCALDO, len(d) - G - L, PASSO):
        if d[t + G + L] >= FINE_RICERCA:
            break
        out.append((d[t], vix_domanda(hi, cl, t, G, L, float(hi[t + G + 1:t + G + 1 + L].max()))))
    return out


# ---------- differenze di rendimento ----------
def carica_coppia(simbolo):
    a, b = dati.yahoo(simbolo), dati.yahoo("ES=F")
    d = np.array(sorted(set(a) & set(b)))
    return d, np.array([a[g][3] for g in d]), np.array([b[g][3] for g in d])


def prepara(a, b):
    ra = np.clip(a[1:] / a[:-1] - 1, -0.2, 0.2)
    rb = np.clip(b[1:] / b[:-1] - 1, -0.2, 0.2)
    return var_esp(100 * (ra - rb))  # v[k]: noto alla chiusura del giorno k+1


def spread_domanda(a, b, v, t, lq, esito, rmin, rmax):
    """Previsione alla chiusura t della differenza di rendimento su lq giorni, coi soli dati fino a t."""
    s = 100 * (a[lq:] / a[:-lq] - 1) - 100 * (b[lq:] / b[:-lq] - 1)  # s[i]: dal giorno i al giorno i+lq
    ok = (a[lq:] > 0) & (a[:-lq] > 0) & (b[lq:] > 0) & (b[:-lq] > 0)
    i = np.arange(RODAGGIO, t - lq + 1)  # i + lq <= t
    i = i[ok[i]]
    yB = s[i] / np.sqrt(v[i - 1]) * sqrt(v[t - 1])
    uno = np.ones(len(i))
    return tre_versioni(s[i], uno, yB, uno, rmin, rmax, esito, log=False)


def famiglia_spread(nome):
    simbolo, (rmin, rmax) = COPPIE[nome]
    d, a, b = carica_coppia(simbolo)
    v = prepara(a, b)
    out, saltate = [], 0
    for t in range(RISCALDO, len(d) - G - L, PASSO):
        i0, i1 = t + G, t + G + L
        if d[i1] >= FINE_RICERCA:
            break
        if min(a[i0], a[i1], b[i0], b[i1]) <= 0:
            saltate += 1
            continue
        esito = 100 * (a[i1] / a[i0] - 1) - 100 * (b[i1] / b[i0] - 1)
        out.append((d[t], spread_domanda(a, b, v, t, L, esito, rmin, rmax)))
    if saltate:
        scrivi(f"  {nome}: {saltate} finte domande saltate per un prezzo <= 0")
    return out


# ---------- statistica ----------
def nw_se(x, lag):
    x = np.asarray(x, dtype=float) - np.mean(x)
    n = len(x)
    s = x @ x / n + 2 * sum((1 - k / (lag + 1)) * (x[k:] @ x[:-k] / n) for k in range(1, lag + 1))
    return sqrt(max(s, 0.0) / n)


def riassunto(nome, righe, lag=5):
    pt = {v: np.array([r[1][v][0] for r in righe]) for v in "ABM"}
    pit = {v: np.array([r[1][v][1] for r in righe]) for v in "ABM"}
    fuori = {v: np.mean((pit[v] < 0.05) | (pit[v] > 0.95)) for v in "ABM"}
    tB, tM = pt["B"] - pt["A"], pt["M"] - pt["A"]
    scrivi(f"{nome:6} n {len(righe):4} | punti A {pt['A'].mean():+.3f} B {pt['B'].mean():+.3f} M {pt['M'].mean():+.3f} | "
           f"B-A {tB.mean():+.3f} ({tB.mean() / nw_se(tB, lag):+.1f} es) M-A {tM.mean():+.3f} ({tM.mean() / nw_se(tM, lag):+.1f} es) | "
           f"fuori 5-95%: A {fuori['A']:.0%} B {fuori['B']:.0%} M {fuori['M']:.0%} | PIT medio A {pit['A'].mean():.2f}")
    return tB, tM


def main(cand, uscita):
    scrivi("CONFRONTO 3 - insieme di ricerca (periodi finiti prima del 01/08/2025)")
    fam = {"VIX": famiglia_vix()}
    for nome in COPPIE:
        fam[nome] = famiglia_spread(nome)
    diff, per_data = {"B": [], "M": []}, []
    medie = {}
    for nome, righe in fam.items():
        tB, tM = riassunto(nome, righe)
        diff["B"] += list(tB)
        diff["M"] += list(tM)
        medie[nome] = (tB.mean(), tM.mean())
        per_data += [(r[0], b, m) for r, b, m in zip(righe, tB, tM)]
    per_data.sort(key=lambda x: x[0])
    scelta = None
    for k, v in (("B", 1), ("M", 2)):
        x = np.array(diff[k])
        xd = np.array([p[v] for p in per_data])
        rap, rap_prud = x.mean() / nw_se(x, 5), xd.mean() / nw_se(xd, 20)
        nessuna_peggio = all(medie[f][v - 1] >= 0 for f in medie)
        passa = rap >= 2 and nessuna_peggio
        scrivi(f"tutte insieme {k}-A {x.mean():+.4f}: {rap:+.2f} errori standard (regola scritta); "
               f"{rap_prud:+.2f} col conto prudente (per data, 20 ritardi); nessuna famiglia peggiore: {nessuna_peggio}"
               f" -> {'PASSA' if passa else 'non passa'}")
        if passa and (scelta is None or x.mean() > np.mean(diff[scelta])):
            scelta = k
    scrivi(f"DECISIONE: {'resta A' if scelta is None else scelta + ' sostituisce A'}")

    scrivi("\nCONTROLLO sulle domande vere (non decide nulla)")
    vere = {"VIX": []} | {n: [] for n in COPPIE}
    dv, hi, cl = carica_vix()
    coppie = {n: carica_coppia(COPPIE[n][0]) for n in COPPIE}
    prep = {n: prepara(c[1], c[2]) for n, c in coppie.items()}
    for q in json.load(open(cand, encoding="utf-8")):
        apre = date.fromisoformat(q["apre"][:10])
        per = periodo(q["titolo"], apre)
        if per is None or q["tipo"] != "NumericQuestion":
            continue
        inizio, fine = per
        if q["famiglia"] == "vix":
            t = int(np.searchsorted(dv, apre)) - 1
            s0, s1 = int(np.searchsorted(dv, inizio)), int(np.searchsorted(dv, fine, side="right")) - 1
            vere["VIX"].append((dv[t], vix_domanda(hi, cl, t, s0 - t - 1, s1 - s0 + 1, float(hi[s0:s1 + 1].max()),
                                                    q["range_min"], q["range_max"])))
            continue
        m = re.match(r"How much will (.+?) total price returns exceed S&P 500 Futures", q["titolo"])
        if not m or m.group(1) not in TITOLI:
            continue
        nome = TITOLI[m.group(1)]
        d, a, b = coppie[nome]
        t = int(np.searchsorted(d, apre)) - 1
        i0, i1 = int(np.searchsorted(d, inizio)) - 1, int(np.searchsorted(d, fine, side="right")) - 1
        esito = 100 * (a[i1] / a[i0] - 1) - 100 * (b[i1] / b[i0] - 1)
        vere[nome].append((d[t], spread_domanda(a, b, prep[nome], t, i1 - i0, esito, q["range_min"], q["range_max"])))
    for nome, righe in vere.items():
        if len(righe) > 2:
            riassunto(nome, righe, lag=1)
    open(uscita, "w", encoding="utf-8").write("\n".join(RIGHE) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
