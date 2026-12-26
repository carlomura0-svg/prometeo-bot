"""Una seconda testa in ombra (24/12/2026): Gemini Decision 2 risponde alla stessa domanda, con lo stesso testo della previsione vera.

- Decisions API di Google: non scrive testo, restituisce probabilita'. Gratis: 200 richieste e 50.000 token al minuto, 10.000
  richieste al giorno, separate da quelle dei modelli che fanno la previsione.
- La risposta finisce solo nella nota della domanda, con scritto che non conta. Serve a sapere, sugli esiti veri, se vale la pena
  di darle un peso. La previsione pubblicata non cambia.
- Non deve mai fermare o rallentare il bot: al massimo due tentativi e meno di un minuto, poi si lascia perdere.
"""
import json
import math
import time
import urllib.error
import urllib.request

import gemini_api

MODELLO = "gemini-decision-2"
URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
LETTERE = 60000  # testo di ricerca, circa 20.000 token: il limite e' 50.000 al minuto
FETTE = 10  # gradini fra i limiti di una domanda col numero
COME = ("Give the probability a careful forecaster would give: start from the current situation and from how often things like "
        "this happen in the time that is left, then use the excerpts.")
VERO = "The event described in the question happens within the stated time, so the question resolves Yes."
FALSO = "The event does not happen within the stated time, so the question resolves No."


def _chiedi(testo, domanda, secondi=20):
    corpo = json.dumps({"model": MODELLO, "input": testo, "questions": {"r": domanda}}).encode()
    for n in (1, 2):
        req = urllib.request.Request(URL, data=corpo, headers={"x-goog-api-key": gemini_api._chiave(), "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, context=gemini_api._ctx, timeout=secondi) as r:
                return json.loads(r.read())["answers"]["r"]
        except urllib.error.HTTPError as e:
            if n == 2 or e.code not in (429, 500, 503):
                raise
            time.sleep(10)


def _testo(q, ricerca, oggi):
    parti = [f"Today is {oggi}.", f"Question: {q.question_text}"]
    for nome, campo in (("Background", "background_info"), ("Resolution criteria", "resolution_criteria"), ("Fine print", "fine_print")):
        t = (getattr(q, campo, None) or "").strip()
        if t:
            parti.append(f"{nome}: {t[:6000]}")
    parti.append(str(ricerca or "")[:LETTERE])
    return "\n\n".join(parti)


def gradini(q):
    """Gli intervalli di una domanda col numero, dal basso in alto: [(testo per il modello, nome corto)]."""
    a, b, zero = float(q.lower_bound), float(q.upper_bound), getattr(q, "zero_point", None)

    def punto(x):  # come Metaculus: scala dritta, oppure logaritmica se c'e' zero_point
        if zero is None:
            return a + (b - a) * x
        r = (b - zero) / (a - zero) if a != zero else 0
        if r <= 0:
            raise ValueError("zero_point dentro i limiti")
        return zero + (a - zero) * r ** x
    tagli = [punto(i / FETTE) for i in range(FETTE + 1)]
    f = lambda v: f"{v:.6g}"
    g = [(f"The value is below {f(a)}", f"<{f(a)}")] if getattr(q, "open_lower_bound", False) else []
    g += [(f"The value is between {f(x)} and {f(y)}", f"{f(x)}-{f(y)}") for x, y in zip(tagli, tagli[1:])]
    return g + ([(f"The value is above {f(b)}", f">{f(b)}")] if getattr(q, "open_upper_bound", False) else [])


def _percento(p):
    p = float(p)
    if not (math.isfinite(p) and -1e-6 <= p <= 1 + 1e-6):
        raise ValueError("probabilita' fuori da 0-1")
    return f"{100 * p:.1f}%"


def in_ombra(q, ricerca, oggi):
    """La riga per la nota, o stringa vuota se il tipo di domanda non e' previsto. Gli errori li prende chi chiama."""
    tipi, testo = {c.__name__ for c in type(q).__mro__}, _testo(q, ricerca, oggi)
    capo = f"Shadow forecast by a second model, NOT used in the forecast above ({MODELLO}): "
    if "BinaryQuestion" in tipi:
        r = _chiedi(testo, {"type": "noul", "instructions": "Will the question in the input resolve Yes? " + COME,
                            "criteria": {"true_description": VERO, "false_description": FALSO}})
        return capo + _percento(r["noul"])
    if "MultipleChoiceQuestion" in tipi and q.options:
        nomi = {f"o{i:03d}": str(o) for i, o in enumerate(q.options)}
        r = _chiedi(testo, {"type": "choice", "instructions": "Which option will the question in the input resolve to? " + COME, "criteria": nomi})
        return capo + "; ".join(f"{o}: {_percento(r['probabilities'][k])}" for k, o in nomi.items())
    if tipi & {"NumericQuestion", "DiscreteQuestion"}:
        g = gradini(q)
        r = _chiedi(testo, {"type": "score", "instructions": "What value will the question in the input resolve to? " + COME, "criteria": [t for t, _ in g]})
        return capo + "; ".join(f"{n}: {_percento(r['probabilities'][str(i)])}" for i, (_, n) in enumerate(g))
    return ""
