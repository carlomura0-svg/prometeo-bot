"""Medie di sondaggi (22/12/2026): due aiuti per le domande sul gradimento di Trump e sulle medie nazionali di sondaggi.

1. La legge del movimento: di quanto si sposta una media di sondaggi in 1-6 settimane. Numeri fissi, calcolati una volta sola sulla
   media giornaliera di FiveThirtyEight per Trump dal 2017 al 2021 (dati CC BY 4.0). Controllo su dati mai usati: la fascia da 80 casi
   su 100 ne contiene 82-89 (Biden), 80-91 (Harris), 79-85 (voto generico 2017-19), 82-83 da 2 a 4 settimane e 71 a una settimana
   (Trump 2025-26). La direzione non si prevede, nemmeno guardando le ultime due settimane.
2. Il valore di partenza: la tabella delle medie nella voce di Wikipedia in inglese (CC BY-SA 4.0), letta dall'API pubblica, una richiesta
   a domanda. Ogni media ha la sua data, a volte vecchia di settimane: i giorni si contano da quella.
Entra nel testo di ricerca, come le notizie: la previsione la fa il modello. Se Wikipedia non risponde resta la sola legge."""
import gzip
import json
import re
import ssl
import urllib.parse
import urllib.request
from datetime import date

import certifi

VOCE = "Opinion polling on the second Trump presidency"
API = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(dict(
    action="query", prop="revisions", titles=VOCE, rvprop="content", rvslots="main", format="json", formatversion=2, maxlag=5))
CTX = ssl.create_default_context(cafile=certifi.where())
AGENTE = "metaculus-tournament-bot/1.0 (automated forecasting, low volume) python-urllib"  # lo stesso nome che il bot da' a tutti i siti
PAGINA = "https://en.wikipedia.org/wiki/" + VOCE.replace(" ", "_")

TRUMP = re.compile(r"\bTrump\b", re.IGNORECASE)
GRADIMENTO = re.compile(r"\b(net (job )?approval|(job )?approval rating|disapproval|approval (be|at|on|above|below|fall|reach|exceed))\b", re.IGNORECASE)
FAVORE = re.compile(r"\b(net favorab\w+|favorability|favou?rable rating)\b", re.IGNORECASE)
GENERICO = re.compile(r"\bgeneric (congressional )?ballot\b|\bcongressional generic ballot\b", re.IGNORECASE)
NETTO = re.compile(r"\bnet\b|\blead\b|\bmargin\b", re.IGNORECASE)

# giorni: percentile 60, 80, 90 (gli altri sono opposti) e 98 casi su 100, in punti percentuali
QUOTA = {7: (0.1, 0.5, 0.8, 1.7), 14: (0.3, 0.8, 1.2, 2.6), 21: (0.3, 0.9, 1.5, 3.1), 28: (0.3, 1.1, 1.7, 3.2), 42: (0.3, 1.2, 1.9, 3.5)}
DIFFERENZA = {7: (0.3, 1.1, 1.6, 3.7), 14: (0.5, 1.5, 2.5, 5.8), 21: (0.6, 1.8, 3.0, 6.4), 28: (0.6, 2.1, 3.3, 6.6), 42: (0.6, 2.4, 3.9, 7.2)}

# Su Wikipedia puo' scrivere chiunque: si accettano solo fonti conosciute, con il nome scritto da noi, e si scartano i valori lontani dagli altri.
FONTI = (("Silver Bulletin", r"silver bulletin"), ("RealClearPolitics", r"real ?clear"), ("The New York Times", r"new york times"),
         ("Decision Desk HQ", r"decision desk"), ("The Economist", r"economist"), ("FiftyPlusOne", r"fiftyplusone|strength in numbers"),
         ("Race to the WH", r"race ?to ?the ?wh"), ("Ballotpedia", r"ballotpedia"), ("VoteHub", r"votehub"), ("CNN", r"\bcnn\b"),
         ("NBC News", r"nbc news"), ("Washington Post", r"washington post"), ("Newsweek", r"newsweek"), ("Quantus Insights", r"quantus"))

# La legge vale per una media: un sondaggio solo se ne scosta di 2-4 punti. Fuori i singoli istituti, i sottogruppi e i temi (revisore R27, 28/12/2026).
MEDIA = re.compile(r"\b(averages?|aggregat\w+|poll of polls|silver bulletin|real ?clear\w*|rcp|votehub|decision desk|ddhq|fiftyplusone|race to the wh)\b", re.IGNORECASE)
SINGOLO = re.compile(r"\b(polls?|polling|surveys?|tracker|gallup|quinnipiac|ipsos|yougov|siena|marist|marquette|monmouth|emerson|rasmussen|morning consult|pew|norc|harris|atlas ?intel"
                     r"|american research group|echelon|cygnal|civiqs|suffolk|fox news|cnbc)\b", re.IGNORECASE)
PARTE = re.compile(r"\b(among|handling|independents?|republicans|democrats|hispanics?|latinos?|on (the )?(economy|border|immigration|inflation|trade|tariffs|foreign policy|health ?care|crime|iran|ukraine|prices"
                   r"|cost of living))\b", re.IGNORECASE)

MESI = "January February March April May June July August September October November December".split()


def tipo(titolo):
    """'approvazione', 'favore' (di Trump, con la tabella), 'quota', 'differenza' (solo la legge), oppure None."""
    t = (titolo or "").replace(chr(0x2019), "'")
    if PARTE.search(t) or (SINGOLO.search(t) and not MEDIA.search(t)):
        return None
    if TRUMP.search(t) and GRADIMENTO.search(t):
        return "approvazione"
    if FAVORE.search(t):
        return "favore" if TRUMP.search(t) else "quota"
    if GENERICO.search(t):
        return "differenza"
    return None


def _data(s):
    m = re.search(r"([A-Z][a-z]{2,8})\.? (\d{1,2}), (20\d\d)", s)
    k = [i + 1 for i, n in enumerate(MESI) if m and n.startswith(m.group(1)[:3])]
    try:
        return date(int(m.group(3)), k[0], int(m.group(2))) if k else None
    except ValueError:
        return None


def tabella(testo, colonna, oggi):
    """Righe (chi, data, si', no) della prima tabella 'Aggregator' con quella colonna ('Approve' o 'Favorable')."""
    for m in re.finditer(r"\{\|(.*?)\n\|\}", testo, re.S):
        x = re.sub(r"<ref[^>/]*/>|<ref.*?</ref>|<!--.*?-->", "", m.group(1), flags=re.S)
        teste = [re.sub(r".*\|", "", z).strip() for z in re.findall(r"^!(.*)$", x, re.M)]
        teste = [z.strip() for y in teste for z in y.split("!!")]
        if not teste or "ggregat" not in teste[0] or colonna not in teste:
            continue
        i, j, righe = teste.index(colonna), teste.index(colonna) + 1, []
        for riga in re.split(r"\n\|-[^\n]*", x)[1:]:
            celle = [z.strip() for z in re.split(r"\n\||\|\|", "\n" + riga.strip("\n"))[1:]]
            if len(celle) <= j:
                continue
            nome = next((n for n, p in FONTI if re.search(p, re.sub(r"https?://\S+", "", celle[0]), re.IGNORECASE)), None)
            v = [re.search(r"(\d{1,2}(?:\.\d+)?)\s*%?\s*$", re.sub(r"[\x27}]+$", "", celle[k])) for k in (i, j)]
            quando = _data(celle[1])
            if not nome or nome in {r[0] for r in righe} or not all(v) or not quando or not 0 <= (oggi - quando).days <= 60:
                continue
            si, no = float(v[0].group(1)), float(v[1].group(1))
            if 20 <= si <= 70 and 20 <= no <= 75 and 80 <= si + no <= 100.5:
                righe.append((nome, quando, si, no))
        meta = sorted(r[2] for r in righe)[len(righe) // 2] if len(righe) >= 3 else None
        return [r for r in righe if meta is None or abs(r[2] - meta) <= 8]
    return []


def leggi(oggi=None):
    """Testo della voce di Wikipedia: una richiesta, 15 secondi al massimo."""
    r = urllib.request.Request(API, headers={"User-Agent": AGENTE, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(r, context=CTX, timeout=15) as f:
        b = f.read(3_000_000)
        b = gzip.decompress(b) if f.headers.get("Content-Encoding") == "gzip" else b
    return json.loads(b)["query"]["pages"][0]["revisions"][0]["slots"]["main"]["content"]


def legge(nome):
    che, righe = (("a share (approve, disapprove, favorable)", QUOTA) if nome == "quota" else
                  ("a net value or a margin (approve minus disapprove, or the lead of one party over the other)", DIFFERENZA))
    return (f"For {che}, in percentage points, the change from a known value of the average was about:\n" + "\n".join(
        f"- {g} days later: percentile 10: -{c}, 20: -{b}, 40: -{a}, 60: +{a}, 80: +{b}, 90: +{c}; in 98 cases out of 100 between -{d} and +{d}"
        for g, (a, b, c, d) in righe.items()))


def blocco(titolo, oggi=None, scarica=leggi):
    """Testo per il modello, oppure stringa vuota se la domanda non riguarda una media di sondaggi di questo tipo."""
    che = tipo(titolo)
    if che is None:
        return ""
    oggi, righe = oggi or date.today(), []
    if che in ("approvazione", "favore"):
        try:
            righe = tabella(scarica(), "Approve" if che == "approvazione" else "Favorable", oggi)
        except Exception:  # senza Wikipedia resta la legge
            righe = []
    si, no = ("approve", "disapprove") if che == "approvazione" else ("favorable", "unfavorable")
    testo = ""
    if righe:
        testo = (f"Polling averages of Donald Trump ({si} / {no}), read now from the table of the English Wikipedia article \"{VOCE}\":\n"
                 + "\n".join(f"- {n}: {si} {a:.1f}%, {no} {b:.1f}%, net {a - b:+.1f} (value of {MESI[d.month - 1]} {d.day}, {d.year})" for n, d, a, b in righe)
                 + "\nEvery source has its own level: if the question names a source, start from that row. Mind the date of the value: if the "
                 "question or the news give a more recent value of the same source, use that one.\n\n")
    netto = che == "differenza" or bool(NETTO.search(titolo))
    return (testo + "Typical movement of a national polling average, calculated once from a daily average of all polls over four years (2017-2021). "
            + legge("differenza" if netto else "quota")
            + "\nCount the days from the date of the value you start from, not from today. Averages move slowly because each new poll is only a small "
            "part of them, and the direction cannot be predicted, not even from the last two weeks. A single new poll far from the average moves it "
            "very little. Use a clearly wider distribution only if the latest value is unknown or if the average includes very few polls.")


def per_la_nota(testo):
    """La riga per la nota su Metaculus: solo il collegamento alla tabella letta, con la sua licenza. "" se non e' stata letta."""
    return f"- page: {PAGINA} (table of polling averages, CC BY-SA 4.0)" if "read now from the table of the English Wikipedia" in (testo or "") else ""
