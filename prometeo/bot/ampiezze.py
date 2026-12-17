"""Ampiezze tipiche per cinque domande ricorrenti: di quanto il rendimento di una cosa supera quello di un'altra in due settimane (17/12/2026).

Sono numeri fissi, calcolati una volta sola da noi su prezzi giornalieri fino a maggio 2026: il modulo non legge niente da internet.
Come: scarto tipo giornaliero della differenza dei rendimenti su tutta la storia, per la radice di 10 giorni, con code di Student a 5 gradi.
Controllo: 426 periodi di due settimane dal 2023 al 2026, ognuno previsto con dati vecchi di almeno 160 giorni di borsa. Le fasce da
50, 80, 90 e 98 casi su 100 ne contenevano 51, 79, 89 e 98 (quella da 80, per singola coppia, fra 70 e 90). La direzione non si prevede:
il centro e' zero.
Entra nel testo di ricerca, come le notizie: la previsione la fa il modello."""
import re

# titolo (inizio esatto), nome, inizio dei dati, e in punti percentuali: percentile 90, 80, 60 (gli altri sono opposti) e 98 casi su 100
COPPIE = (
    (re.compile(r"How much will Gold Futures total price returns? exceed (?:the )?S&P 500 Futures\b", re.IGNORECASE), "gold minus S&P 500", "December 2020", (5.1, 3.1, 0.9, 11.5)),
    (re.compile(r"How much will Crude Oil Futures total price returns? exceed (?:the )?S&P 500 Futures\b", re.IGNORECASE), "crude oil minus S&P 500", "December 2020", (9.1, 5.7, 1.7, 20.8)),
    (re.compile(r"How much will Nasdaq-100 Futures total price returns? exceed (?:the )?S&P 500 Futures\b", re.IGNORECASE), "Nasdaq-100 minus S&P 500", "January 2018", (2.0, 1.3, 0.4, 4.6)),
    (re.compile(r"How much will Nvidia's stock price returns? exceed Apple's\b", re.IGNORECASE), "Nvidia minus Apple", "December 2020", (10.0, 6.2, 1.8, 22.7)),
    (re.compile(r"How much will Nvidia's stock price returns? exceed Microsoft's\b", re.IGNORECASE), "Nvidia minus Microsoft", "December 2020", (9.3, 5.8, 1.7, 21.1)),
)


def blocco(titolo):
    """Testo per il modello, oppure stringa vuota se la domanda non e' una delle cinque."""
    t = (titolo or "").strip().replace(chr(0x2019), "'")  # apostrofo tipografico
    for regola, nome, inizio, (p90, p80, p60, largo) in COPPIE:
        if regola.match(t) and re.search(r"bi-?weekly period", t, re.IGNORECASE):
            return (f"Typical size of this quantity ({nome}), calculated once from daily prices from {inizio} to May 2026. Over 10 trading days the "
                    f"difference between the two returns, in percentage points, had about this distribution around zero: percentile 10: -{p90}, "
                    f"20: -{p80}, 40: -{p60}, 60: +{p60}, 80: +{p80}, 90: +{p90}; in 98 cases out of 100 it was between -{largo} and +{largo}. "
                    "For n trading days multiply these numbers by the square root of n/10 (8 days: 0.89, 9 days: 0.95). Past prices do not tell "
                    "which of the two will do better. Use a clearly wider or narrower distribution only if recent news shows that these markets "
                    "are now much more agitated or much calmer than usual. If part of the period has already passed, add the move so far: only the "
                    "remaining days are uncertain.")
    return ""
