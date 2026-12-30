"""Lettura dei numeri finali con una regola scritta, prima del lettore AI (10/12/2026 sera).

- **Perche'.** Il lettore AI gratuito (gemini-3.5-flash-lite) a volte risponde "<<REQUESTED TYPE WAS NOT FOUND IN TEXT>>"
  anche quando i numeri ci sono. Il 10/12:
  - domanda di date 43324: 2 volte su 3;
  - domanda discreta 45517: 3 volte su 3, e la domanda e' saltata.
- **Cosa legge.** Solo i formati chiesti dal bot di esempio:
  - "Probability: ZZ%";
  - "Percentile N: valore";
  - "Opzione: probabilita'".
- **Nel dubbio restituisce None,** e decide il lettore AI con le sue protezioni (unita' di misura, domanda gia' risolta).
  Dubbi:
  - il testo dice che la domanda e' gia' risolta;
  - manca un numero, o non sono in ordine crescente;
  - un numero ha unita', suffissi o testo (per esempio "$5B" o "12k"), tranne l'unita' identica a quella della domanda;
  - domanda in scala logaritmica;
  - valori fuori dai limiti della domanda allargati di meta' (probabile errore di unita').
"""
import csv
import os
import re
from datetime import datetime, timezone

from forecasting_tools import BinaryPrediction, DatePercentile, Percentile, PredictedOptionList

try:
    from forecasting_tools import PredictedOption
except ImportError:  # in alcune versioni non e' esportata in cima
    from forecasting_tools.data_models.multiple_choice_report import PredictedOption

REGISTRO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dati", "letture_bot.csv")
PERCENTILI = (10, 20, 40, 60, 80, 90)
GIA_RISOLTA = re.compile(r"already\s+(been\s+)?(resolved|happened|occurred|taken\s+place|took\s+place)|has\s+resolved"
                         r"|question\s+(is|was|has)\s+(already\s+)?(closed|resolved)", re.I)
NUMERO = re.compile(r"[-+−]?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?")


def _pulisci(s):
    return re.sub(r"\s*\([^)]*\)\s*$", "", s.strip()).strip().rstrip(".").strip()


def _numero(s, unita=""):
    s, u = _pulisci(s), (unita or "").strip()
    if u and s.endswith(u):  # si toglie solo l'unita' identica a quella della domanda (es. "-32.0%" con unita' "%")
        s = s[:-len(u)].strip()
    return float(s.replace(",", "").replace("−", "-")) if NUMERO.fullmatch(s) else None


def _data(s):
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", _pulisci(s))
    return datetime(int(m[1]), int(m[2]), int(m[3]), tzinfo=timezone.utc) if m else None


def _percentili(testo, converti):
    ultimi, prima = {}, 0
    for p, v in re.findall(r"Percentile\s+(\d{1,2})\s*:\s*([^\n]*)", testo):
        if int(p) <= prima:  # i percentili ricominciano: e' un altro elenco. Vale l'ultimo, da solo: mescolarlo con quello prima inventerebbe una fascia (30/12/2026)
            ultimi = {}
        ultimi[int(p)], prima = v, int(p)
    if not all(p in ultimi for p in PERCENTILI):
        return None
    valori = [converti(ultimi[p]) for p in PERCENTILI]
    if any(v is None for v in valori) or any(b <= a for a, b in zip(valori, valori[1:])):
        return None
    return valori


def nome_tipo(tipo):
    if tipo is BinaryPrediction:
        return "si_no"
    if tipo is PredictedOptionList:
        return "scelta"
    if tipo == list[Percentile]:
        return "numero"
    if tipo == list[DatePercentile]:
        return "data"
    return str(tipo)[:40]


def leggi(testo, tipo, domanda):
    """Il valore letto con la regola, oppure None se c'e' un dubbio."""
    if not testo:
        return None
    t = testo.replace("*", "")
    if GIA_RISOLTA.search(t):
        return None
    n = nome_tipo(tipo)
    if n == "si_no":
        m = re.findall(r"Probability:\s*([0-9]+(?:\.[0-9]+)?)\s*%", t)
        p = float(m[-1]) / 100 if m else -1
        return BinaryPrediction(prediction_in_decimal=p) if 0 <= p <= 1 else None
    if n == "data":
        v = _percentili(t, _data)
        return None if v is None else [DatePercentile(percentile=p / 100, value=x) for p, x in zip(PERCENTILI, v)]
    if n == "numero":
        if domanda is None or getattr(domanda, "zero_point", None) is not None:
            return None
        v = _percentili(t, lambda s: _numero(s, getattr(domanda, "unit_of_measure", "")))
        if v is None:
            return None
        lo, hi = float(domanda.lower_bound), float(domanda.upper_bound)
        if hi <= lo or v[0] < lo - (hi - lo) / 2 or v[-1] > hi + (hi - lo) / 2:
            return None
        return [Percentile(percentile=p / 100, value=x) for p, x in zip(PERCENTILI, v)]
    if n == "scelta":
        opzioni = list(getattr(domanda, "options", None) or [])
        valori = []
        # solo la risposta finale (revisione R3): le ultime righe non vuote, non un elenco piu' in alto nel ragionamento
        righe = [r for r in t.splitlines() if r.strip()]
        coda = "\n".join(righe[-(len(opzioni) + 3):])
        for o in opzioni:
            # solo a inizio riga (revisione R2, D5): "Smith" non deve leggere la riga di "John Smith"; ammessi elenchi
            # puntati o numerati ("- ", "1. ", "2) ", "#") e il prefisso "Option"
            m = re.findall(r"(?m)^[ \t\-–—\*\"'•>#]*(?:\d+[.)][ \t]*)?(?:Option[_ ]*)?" + re.escape(o)
                           + r"[\*\"']*\s*:\s*([0-9]+(?:\.[0-9]+)?)", coda)
            if not m:
                return None
            valori.append(float(m[-1]))
        s = sum(valori)
        if not opzioni or not (0.9 <= s <= 1.1 or 90 <= s <= 110):
            return None
        return PredictedOptionList(predicted_options=[PredictedOption(option_name=o, probability=x / s)
                                                      for o, x in zip(opzioni, valori)])
    return None


def registra(domanda, tipo, via):
    nuovo = not os.path.exists(REGISTRO)
    os.makedirs(os.path.dirname(REGISTRO), exist_ok=True)
    with open(REGISTRO, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if nuovo:
            w.writerow(["ora_utc", "post", "tipo", "via"])
        w.writerow([datetime.now(timezone.utc).isoformat(timespec="seconds"), getattr(domanda, "id_of_post", ""),
                    nome_tipo(tipo), via])
