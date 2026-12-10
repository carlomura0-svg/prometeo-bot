"""VIX: massimo intraday in un periodo futuro. Confronto 1 del banco di prova (09/12/2026).

Uso: python vix.py ../dati/candidate_serie.json ../dati/cache/VIX_History.csv
Per ogni domanda: previsione con i soli dati fino all'ultima chiusura prima del giorno di apertura; esito = massimo
dei massimi giornalieri CBOE nel periodo. Versioni A (giorni a peso uguale) e B (giorni con VIX a livello simile).
"""
import calendar
import json
import re
import sys
from datetime import date

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import motore  # noqa: E402

MESI = {m: i for i, m in enumerate(calendar.month_abbr) if m}


def carica_vix(percorso):
    righe = [r.strip().split(",") for r in open(percorso, encoding="utf-8").read().splitlines()[1:] if r.strip()]
    d = np.array([date(int(r[0][6:10]), int(r[0][0:2]), int(r[0][3:5])) for r in righe])
    return d, np.array([float(r[2]) for r in righe]), np.array([float(r[4]) for r in righe])


def periodo(titolo, apre):
    """(inizio, fine) dal titolo: '(Jun 15 - Jun 26)' oppure 'in August 2026'."""
    m = re.search(r"\((\w{3})\w* (\d+) - (\w{3})\w* (\d+)\)", titolo)
    if m:  # primo periodo non ancora finito alla data 'apre' (corretto il 10/12: '(Dec 28 - Jan 8)' letto il 2 gennaio
        #        finiva un anno dopo; revisione del codice, riga 8)
        m1, m2 = MESI[m.group(1)], MESI[m.group(3)]
        for y1 in (apre.year - 1, apre.year, apre.year + 1):
            y2 = y1 if m2 >= m1 else y1 + 1
            try:
                inizio, fine = date(y1, m1, int(m.group(2))), date(y2, m2, int(m.group(4)))
            except ValueError:  # 29 febbraio in un anno non bisestile
                continue
            if fine >= apre:
                return inizio, fine
        return None
    m = re.search(r"in (January|February|March|April|May|June|July|August|September|October|November|December) (\d{4})",
                  titolo)
    if m:
        mm = list(calendar.month_name).index(m.group(1))
        y = int(m.group(2))
        return date(y, mm, 1), date(y, mm, calendar.monthrange(y, mm)[1])
    return None


def campioni(d, high, close, t0, inizio, fine, versione):
    """Log del massimo futuro, da tutti i giorni storici fino a t0 compreso."""
    n = int(np.searchsorted(d, t0, side="right"))  # giorni <= t0
    hi, cl = high[:n], close[:n]
    c0 = cl[-1]
    g = int(np.busday_count(np.datetime64(d[n - 1]) + np.timedelta64(1, "D"), np.datetime64(inizio)))   # giorni di borsa prima del periodo
    L = int(np.busday_count(np.datetime64(inizio), np.datetime64(fine) + np.timedelta64(1, "D")))     # giorni di borsa nel periodo
    massimi = sliding_window_view(hi, L).max(axis=1)        # massimi[j] = max(hi[j:j+L])
    idx = np.arange(0, n - g - L)                          # serve j = i+g+1 <= n-L
    rapporto = massimi[idx + g + 1] / cl[idx]
    y = np.log(rapporto * c0)
    if versione == "A":
        w = np.ones_like(y)
    else:
        w = np.exp(-0.5 * (np.log(cl[idx] / c0) / 0.15) ** 2)
    return y, w, c0, g, L


def main(cand, csv):
    d, high, close = carica_vix(csv)
    righe, ris = [], {"A": [], "B": []}
    for q in json.load(open(cand, encoding="utf-8")):
        if q["famiglia"] != "vix" or q["tipo"] != "NumericQuestion":
            continue
        apre = date.fromisoformat(q["apre"][:10])
        per = periodo(q["titolo"], apre)
        if per is None:
            print("periodo non letto:", q["titolo"][:80]); continue
        inizio, fine = per
        t0 = d[d < apre][-1]                                   # ultima chiusura prima del giorno di apertura
        nel = (d >= inizio) & (d <= fine)
        verita = float(high[nel].max())
        riga = {"periodo": f"{inizio}..{fine}", "t0": str(t0), "intervallo": f"{q['range_min']}-{q['range_max']}",
                "esito": verita}
        for v in ("A", "B"):
            y, w, c0, g, L = campioni(d, high, close, t0, inizio, fine, v)
            gr, cdf = motore.cdf_metaculus(y, w, q["range_min"], q["range_max"])
            s, dove = motore.punteggio_relativo(gr, cdf, verita)
            p = motore.cdf_in(y, w, q["range_min"], q["range_max"], verita)
            riga.update({"c0": round(float(c0), 2), f"{v}_q05": motore.quantile(gr, cdf, 0.05),
                         f"{v}_med": motore.quantile(gr, cdf, 0.5), f"{v}_q95": motore.quantile(gr, cdf, 0.95),
                         f"{v}_punti": round(s, 3), f"{v}_pit": round(p, 3), "dove": dove})
            ris[v].append(s)
        righe.append(riga)
    for r in righe:
        print(f"{r['periodo']} t0 {r['t0']} VIX0 {r['c0']:5.2f} | esito {r['esito']:5.2f} ({r['dove']}) | "
              f"A med {r['A_med']:5.2f} [{r['A_q05']:5.2f}-{r['A_q95']:5.2f}] pit {r['A_pit']:.2f} punti {r['A_punti']:+.2f} | "
              f"B med {r['B_med']:5.2f} pit {r['B_pit']:.2f} punti {r['B_punti']:+.2f}")
    a, b = np.array(ris["A"]), np.array(ris["B"])
    diff = b - a
    se = diff.std(ddof=1) / np.sqrt(len(diff)) if len(diff) > 1 else float("nan")
    print(f"\ndomande {len(a)} | punteggio medio A {a.mean():+.3f} | B {b.mean():+.3f} | B-A {diff.mean():+.3f} "
          f"(errore standard {se:.3f}, rapporto {diff.mean() / se:+.2f})")
    print("regola: B sostituisce A solo se il rapporto e' almeno 2")
    json.dump(righe, open(cand.replace("candidate_serie.json", "risultati_vix.json"), "w"), indent=0)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
