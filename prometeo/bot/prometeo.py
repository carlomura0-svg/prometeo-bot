"""Prometeo, il bot di previsione per Metaculus (09/12/2026).

- Le domande che una ricetta statistica riconosce (prometeo/serie/ricette.py) ricevono la previsione statistica, senza
  AI e senza ricerca. Il commento privato obbligatorio spiega il calcolo.
- Tutte le altre passano dal bot di esempio di Metaculus (FallTemplateBot2026, commit 59fd2fa). Dal 10/12 sera:
  - la ricerca sono i titoli di Google News;
  - il cervello e' un modello via API con catena di riserva (cervello_api.py).
- Sicurezza: si lavora SOLO nell'area di prova. La gara vera richiede GARA_PERMESSA = True, che oggi e' False.
Uso: python prometeo.py [--invia] [--quante N] [--previsioni K] [--leggero] [--post ID]
Senza --invia non pubblica nulla.
"""
import argparse
import asyncio
import contextvars
import logging
import os
import sys
from datetime import date, datetime, timezone

QUI = os.path.dirname(os.path.abspath(__file__))
# il bot di esempio: sul Mac e' la copia accanto, nel repo pubblico (fork del template) e' la radice
TEMPLATE = next((p for p in (os.path.join(QUI, "..", "metac-bot-template"), os.path.join(QUI, "..", ".."))
                 if os.path.exists(os.path.join(p, "main.py"))), None)
if TEMPLATE is None:
    raise SystemExit("Non trovo main.py del bot di esempio: fermo.")
sys.path[:0] = [TEMPLATE, os.path.join(QUI, "..", "serie"), QUI]

from forecasting_tools import MetaculusClient, NumericQuestion, ReasonedPrediction  # noqa: E402
from main import FallTemplateBot2026  # noqa: E402
import main as modello_esempio  # noqa: E402  (lo stesso modulo: serve per sostituirne la lettura)

import formato  # noqa: E402
import ricette  # noqa: E402
import notizie  # noqa: E402
from cervello_api import FORTE, LEGGERO, CervelloApi  # noqa: E402
import lettura  # noqa: E402

AREA_DI_PROVA = "bot-testing-area"
GARA_PERMESSA = False
ID_BOT = 315602  # Prometeo


def controlla_token():
    """Si pubblica solo col token del bot, mai con un token personale."""
    import json, ssl, urllib.request
    import certifi
    req = urllib.request.Request("https://www.metaculus.com/api/users/me/", headers={
        "Authorization": f"Token {os.environ.get('METACULUS_TOKEN', '')}", "User-Agent": "prometeo"})
    with urllib.request.urlopen(req, context=ssl.create_default_context(cafile=certifi.where()), timeout=30) as r:
        io = json.loads(r.read())
    if io.get("id") != ID_BOT or io.get("is_bot") is not True:
        raise SystemExit(f"Il token non e' quello del bot Prometeo (id {io.get('id')}, bot {io.get('is_bot')}): fermo.")
logger = logging.getLogger("prometeo")
_domanda = contextvars.ContextVar("domanda", default=None)
_lettore_ai = modello_esempio.structure_output


async def _lettura_prometeo(*args, **kw):
    """Prima la regola scritta (lettura.py); se ha un dubbio, il lettore AI del bot di esempio (10/12 sera)."""
    testo = args[0] if args else kw.get("text_to_structure")
    tipo = args[1] if len(args) > 1 else kw.get("output_type")
    try:
        letto = lettura.leggi(testo, tipo, _domanda.get())
    except Exception as e:  # la regola non deve mai far cadere il bot
        logger.warning(f"lettura con la regola fallita: {e}")
        letto = None
    lettura.registra(_domanda.get(), tipo, "regola" if letto is not None else "lettore AI")
    return letto if letto is not None else await _lettore_ai(*args, **kw)


modello_esempio.structure_output = _lettura_prometeo


class Prometeo(FallTemplateBot2026):
    _structure_output_validation_samples = 1  # un campione solo: la lettura passa prima dalla regola (lettura.py)

    def _statistica(self, question):
        if type(question) is not NumericQuestion or question.zero_point is not None:
            return None  # discrete e scala logaritmica: al ramo AI
        try:
            return ricette.prevedi(question.question_text, question.lower_bound, question.upper_bound, date.today())
        except Exception as e:  # il ramo statistico non deve mai far cadere il bot
            logger.warning(f"ramo statistico fallito su {question.page_url}: {e}")
            return None

    async def run_research(self, question):
        if self._statistica(question) is not None:
            return "Statistical branch: no research used."
        try:  # titoli di Google News fino ad adesso, i piu' recenti per primi
            n = await asyncio.to_thread(notizie.notizie_google, question.question_text, datetime.now(timezone.utc))
            testo = "Recent news headlines from Google News, newest first (date | source | headline):\n" + n["testo"]
        except Exception as e:  # senza notizie si prevede lo stesso
            logger.warning(f"notizie di Google non lette per {question.page_url}: {e}")
            testo = "No news could be retrieved for this question."
        try:  # pagine citate nella domanda, di solito la fonte di risoluzione (10/12 sera)
            pagine = await asyncio.to_thread(notizie.pagine_della_domanda, question.question_text,
                                             question.background_info, question.resolution_criteria,
                                             getattr(question, "fine_print", ""))
        except Exception as e:
            logger.warning(f"pagine della domanda non lette per {question.page_url}: {e}")
            pagine = ""
        if pagine:
            testo += ("\n\nText extracted now from pages linked in the question (often the resolution source; it may be "
                      "partial or outdated):\n" + pagine)
        return testo

    async def _run_forecast_on_binary(self, question, research):
        _domanda.set(question)  # la regola di lettura ha bisogno della domanda
        return await super()._run_forecast_on_binary(question, research)

    async def _run_forecast_on_multiple_choice(self, question, research):
        _domanda.set(question)
        return await super()._run_forecast_on_multiple_choice(question, research)

    async def _run_forecast_on_date(self, question, research):
        _domanda.set(question)
        return await super()._run_forecast_on_date(question, research)

    async def _run_forecast_on_numeric(self, question, research):
        _domanda.set(question)
        st = self._statistica(question)
        if st is None:
            return await super()._run_forecast_on_numeric(question, research)
        griglia, cdf, nota = st
        try:
            dist = formato.a_metaculus(griglia, cdf, question.lower_bound, question.upper_bound,
                                       question.open_lower_bound, question.open_upper_bound)
            return ReasonedPrediction(prediction_value=dist, reasoning=nota)
        except Exception as e:  # revisione del 10/12, riga 7: una domanda persa vale 0
            logger.warning(f"distribuzione statistica rifiutata su {question.page_url}: {e}; passo al ramo AI")
            return await super()._run_forecast_on_numeric(question, research)


def crea_bot(invia, previsioni, leggero=False):
    llms = {"default": CervelloApi(LEGGERO if leggero else FORTE, etichetta="prova" if leggero else "previsione"),
            "parser": CervelloApi(LEGGERO, etichetta="lettore"),
            "summarizer": CervelloApi(LEGGERO, etichetta="riassunto"),
            "researcher": "no_research"}  # le notizie le prende run_research
    return Prometeo(
        research_reports_per_question=1,
        predictions_per_research_report=previsioni,
        publish_reports_to_metaculus=invia,
        skip_previously_forecasted_questions=True,
        enable_summarize_research=False,
        llms=llms,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--invia", action="store_true", help="pubblica nell'area di prova (senza: solo calcolo)")
    ap.add_argument("--quante", type=int, default=1, help="quante domande nuove dell'area di prova")
    ap.add_argument("--previsioni", type=int, default=1, help="previsioni per domanda (il bot di esempio ne fa 5; "
                    "Gemini gratuito da' 20 chiamate al giorno per ogni modello forte)")
    ap.add_argument("--leggero", action="store_true", help="solo prove di collegamento: modello leggero, pochi secondi")
    ap.add_argument("--post", type=int, help="solo questa domanda dell'area di prova")
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING)
    if a.invia:
        controlla_token()
    domande = MetaculusClient().get_all_open_questions_from_tournament(AREA_DI_PROVA)
    domande = [q for q in domande if AREA_DI_PROVA in (q.tournament_slugs or []) and not q.already_forecasted]
    if a.post:
        domande = [q for q in domande if q.id_of_post == a.post]
    domande = domande[:a.quante]
    for q in domande:
        print(f"domanda {q.id_of_post} ({type(q).__name__}): {q.question_text[:90]}")
    if not domande:
        print("nessuna domanda nuova nell'area di prova")
        return
    bot = crea_bot(a.invia, a.previsioni, a.leggero)
    rapporti = asyncio.run(bot.forecast_questions(domande, return_exceptions=True))
    for r in rapporti:
        if isinstance(r, BaseException):
            print("ERRORE:", type(r).__name__, str(r)[:300])
        else:
            print(f"post {r.question.id_of_post}: previsione {str(r.prediction)[:160]}")
    print("pubblicato nell'area di prova" if a.invia else "NON pubblicato (manca --invia)")


if __name__ == "__main__":
    if GARA_PERMESSA:
        raise SystemExit("GARA_PERMESSA e' True ma questo programma conosce solo l'area di prova: fermo.")
    main()
