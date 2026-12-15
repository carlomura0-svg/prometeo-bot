"""Prometeo, il bot di previsione per Metaculus (09/12/2026).

- Le domande che una ricetta statistica riconosce (prometeo/serie/ricette.py) ricevono la previsione statistica, senza
  AI e senza ricerca. Il commento privato obbligatorio spiega il calcolo.
- Tutte le altre passano dal bot di esempio di Metaculus (FallTemplateBot2026, commit 59fd2fa). Dal 10/12 sera:
  - la ricerca sono i titoli di Google News;
  - il cervello e' un modello via API con catena di riserva (cervello_api.py).
- Sicurezza: si pubblica solo nei tornei dell'elenco TORNEI, e solo col token del bot.
  - Il torneo d'autunno 33121 e' nell'elenco col si' di Carlo del 14/12/2026 sera.
  - Sul torneo vero si gira solo per pubblicare (--invia) e mai col modello leggero: provarlo senza pubblicare sarebbe
    un'anteprima vietata dalle regole di FutureEval.
Uso: python prometeo.py [--torneo prova|autunno] [--invia] [--quante N] [--previsioni K] [--leggero] [--post ID]
     [--tentativi FILE]
Senza --invia non pubblica nulla.
"""
import argparse
import asyncio
import contextvars
import json
import logging
import os
import sys
import time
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

# Tornei in cui il bot puo' lavorare: nome -> (id per l'API, slug che ogni domanda deve avere).
# - L'autunno col si' di Carlo del 14/12/2026 sera; slug letto dall'API lo stesso giorno.
# - MiniBench volutamente fuori: il premio in crediti guarda solo la prima MiniBench a cui si partecipa (pagina 38928).
TORNEI = {
    "prova": ("bot-testing-area", "bot-testing-area"),
    "autunno": (33121, "fall-futureeval-2026"),
}
MAX_TENTATIVI = 2  # per domanda, dentro un lavoro del motore: una domanda che fallisce non consuma tutta la quota
ID_BOT = 315602  # Prometeo
CONTATORI = {"senza_notizie": 0, "scala": 0}  # finiscono nel RIEPILOGO: cio' che manca deve vedersi
COMMENTI_SOSPESI = {}  # post -> testo dei commenti obbligatori caduti dopo la previsione: li ripubblica la ronda
TESTO_RISERVA = ("Forecast made by Prometeo, an autonomous forecasting bot. The full reasoning for this forecast could "
                 "not be posted because of an API error.")


class ClientPrometeo(MetaculusClient):
    """Revisione R2 del 14/12, D1. La libreria pubblica prima la previsione e poi il commento privato obbligatorio.
    Se il commento cade dopo che la previsione e' passata, si riprova una volta; se cade ancora, il testo si mette da
    parte e lo ripubblica la ronda dei commenti al giro dopo (ronda_commenti)."""

    def post_question_comment(self, post_id, comment_text, is_private=True, included_forecast=True):
        try:
            return super().post_question_comment(post_id, comment_text, is_private, included_forecast)
        except Exception:
            time.sleep(10)
        try:
            return super().post_question_comment(post_id, comment_text, is_private, included_forecast)
        except Exception:
            COMMENTI_SOSPESI[str(post_id)] = comment_text
            raise


def scala_sbagliata(valori, basso, alto, zero=None, discreta=False, k=2.0, m=1e-3):
    """Studio A del 14/12 ("le bombe"): una corsa che risponde con l'unita' sbagliata (milioni invece di numeri) puo'
    costare circa 80 punti su una domanda. Vero se anche il 10o percentile sta oltre k intervalli sopra il limite alto o
    il 90o oltre k sotto il basso (in scala logaritmica come Metaculus); oppure se il limite basso e' positivo e tutti i
    valori stanno almeno mille volte sotto di lui (domanda lineare, non discreta: vicino allo zero una previsione puo'
    essere giusta, revisione R5). Verso l'alto la libreria scarta gia' le corse senza percentili entro i limiti +-25%.
    Nel dubbio (limiti degeneri) non si scarta."""
    import math

    def posizione(x):  # 0 = limite basso, 1 = limite alto
        if zero is None:
            return (x - basso) / (alto - basso)
        if x <= zero:
            return -math.inf
        return math.log((x - zero) / (basso - zero)) / math.log((alto - zero) / (basso - zero))
    try:
        if posizione(valori[0]) > 1 + k or posizione(valori[-1]) < -k:
            return True
        return (zero is None and not discreta and basso > 0
                and max(abs(valori[0]), abs(valori[-1])) < basso * m)
    except (ZeroDivisionError, OverflowError, ValueError, TypeError):
        return False


def controlla_scala(previsione, domanda):
    """Scarta la corsa (eccezione): la libreria tiene le altre e pubblica la loro mediana se ne restano abbastanza."""
    valori = sorted(p.value for p in previsione.prediction_value.declared_percentiles)
    discreta = any(c.__name__ == "DiscreteQuestion" for c in type(domanda).__mro__)  # anche le sottoclassi
    if valori and scala_sbagliata(valori, domanda.lower_bound, domanda.upper_bound, domanda.zero_point, discreta):
        CONTATORI["scala"] += 1
        raise ValueError("unita' o scala fuori dai limiti della domanda: corsa scartata")
    return previsione


def _api_metaculus(percorso):
    import ssl, urllib.request
    import certifi
    req = urllib.request.Request("https://www.metaculus.com/api/" + percorso, headers={
        "Authorization": f"Token {os.environ.get('METACULUS_TOKEN', '')}", "User-Agent": "prometeo"})
    with urllib.request.urlopen(req, context=ssl.create_default_context(cafile=certifi.where()), timeout=30) as r:
        return json.loads(r.read())


def controlla_token():
    """Si pubblica solo col token del bot, mai con un token personale."""
    import urllib.error
    try:
        io = _api_metaculus("users/me/")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):  # riga riconosciuta dal motore: guasto permanente, rosso subito
            raise SystemExit(f"TOKEN NON VALIDO: Metaculus risponde {e.code}")
        raise  # 429, 5xx: guasto passeggero di Metaculus, un giro rotto normale (revisione R4, D1)
    if io.get("id") != ID_BOT or io.get("is_bot") is not True:
        raise SystemExit(f"TOKEN NON VALIDO: non e' quello del bot Prometeo (id {io.get('id')}, bot {io.get('is_bot')})")


def ronda_commenti(nel_torneo, testi):
    """Revisione R3 del 14/12, difetto 1: ogni domanda aperta gia' prevista deve avere il nostro commento privato.
    Si controlla lo stato vero su Metaculus, non un file: cosi' si ripara anche una previsione arrivata al server con
    un errore al bot, o un commento perso alla fine di un lavoro. Il testo e' quello messo da parte, se c'e', altrimenti
    TESTO_RISERVA. Restituisce (riparati, ancora_mancanti)."""
    fatte = {q.id_of_post for q in nel_torneo if q.already_forecasted}
    if not fatte:
        return 0, 0
    try:
        nostri = _api_metaculus(f"comments/?author={ID_BOT}&is_private=true&limit=100&sort=-created_at")
        commentati = {c.get("on_post") for c in nostri.get("results", [])}
    except Exception as e:  # senza l'elenco non si ripara niente: meglio nessun commento doppio
        print(f"ronda dei commenti saltata: {type(e).__name__}")
        return 0, len([p for p in fatte if str(p) in testi])
    riparati, mancanti = 0, 0
    for post in sorted(fatte - commentati):
        fatto = False
        for testo in dict.fromkeys([testi.get(str(post), TESTO_RISERVA), TESTO_RISERVA]):  # salvato, poi riserva
            try:
                MetaculusClient().post_question_comment(post, testo)
                fatto = True
                break
            except Exception as e:
                print(f"ERRORE commento mancante post {post}: {type(e).__name__}")
        if fatto:
            testi.pop(str(post), None)
            riparati += 1
            print(f"commento mancante pubblicato sul post {post}")
        else:
            mancanti += 1
    return riparati, mancanti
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
        except Exception as e:  # senza notizie si prevede lo stesso, ma si conta
            logger.warning(f"notizie di Google non lette per {question.page_url}: {e}")
            CONTATORI["senza_notizie"] += 1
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
            return controlla_scala(await super()._run_forecast_on_numeric(question, research), question)
        griglia, cdf, nota = st
        try:
            dist = formato.a_metaculus(griglia, cdf, question.lower_bound, question.upper_bound,
                                       question.open_lower_bound, question.open_upper_bound)
            return ReasonedPrediction(prediction_value=dist, reasoning=nota)
        except Exception as e:  # revisione del 10/12, riga 7: una domanda persa vale 0
            logger.warning(f"distribuzione statistica rifiutata su {question.page_url}: {e}; passo al ramo AI")
            return controlla_scala(await super()._run_forecast_on_numeric(question, research), question)


def crea_bot(invia, previsioni, leggero=False):
    llms = {"default": CervelloApi(LEGGERO if leggero else FORTE, etichetta="prova" if leggero else "previsione",
                                   ragionamento=None if leggero else "high"),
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
        metaculus_client=ClientPrometeo(),  # commento obbligatorio che non si perde (vedi la classe)
    )


def leggi_tentativi(percorso):
    if not percorso or not os.path.exists(percorso):
        return {}
    with open(percorso, encoding="utf-8") as f:
        return json.load(f)


def scrivi_tentativi(percorso, dati):
    if percorso:
        with open(percorso, "w", encoding="utf-8") as f:
            json.dump(dati, f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--torneo", choices=sorted(TORNEI), default="prova", help="dove lavorare (predefinito: prova)")
    ap.add_argument("--invia", action="store_true", help="pubblica nel torneo scelto (senza: solo calcolo)")
    ap.add_argument("--quante", type=int, default=1, help="quante domande nuove al massimo")
    ap.add_argument("--previsioni", type=int, default=1, help="previsioni per domanda (il bot di esempio ne fa 5; "
                    "la quota gratuita dei modelli forti non e' verificata)")
    ap.add_argument("--leggero", action="store_true", help="solo prove di collegamento: modello leggero, pochi secondi")
    ap.add_argument("--post", type=int, help="solo questa domanda")
    ap.add_argument("--tentativi", help=f"file dei tentativi per domanda: oltre {MAX_TENTATIVI} la domanda si salta")
    a = ap.parse_args()
    if a.torneo != "prova" and not a.invia:
        raise SystemExit("Sul torneo vero si gira solo per pubblicare: un giro senza --invia e' un'anteprima vietata.")
    if a.torneo != "prova" and a.leggero:
        raise SystemExit("Sul torneo vero mai il modello leggero: i Flash Lite perdono punti.")
    id_torneo, slug = TORNEI[a.torneo]
    logging.basicConfig(level=logging.WARNING)
    if a.invia:
        controlla_token()
    file_testi = a.tentativi + ".commenti" if (a.tentativi and a.invia) else None
    testi = leggi_tentativi(file_testi)  # post -> testo dei commenti caduti nei giri prima
    tutte = MetaculusClient().get_all_open_questions_from_tournament(id_torneo)
    nel_torneo = [q for q in tutte if slug in (q.tournament_slugs or [])]
    fuori = len(tutte) - len(nel_torneo)  # prima del filtro --post: conta solo le domande di altri tornei
    riparati, sospesi = ronda_commenti(nel_torneo, testi) if a.invia else (0, 0)
    scrivi_tentativi(file_testi, testi)
    if a.post:
        nel_torneo = [q for q in nel_torneo if q.id_of_post == a.post]
    gia_fatte = [q for q in nel_torneo if q.already_forecasted]
    tentativi = leggi_tentativi(a.tentativi)
    chiave = lambda q: str(q.id_of_question or q.id_of_post)  # per domanda: un post a gruppi ne ha piu' d'una
    saltate = [q for q in nel_torneo if not q.already_forecasted
               and tentativi.get(chiave(q), 0) >= MAX_TENTATIVI]
    candidate = [q for q in nel_torneo if not q.already_forecasted
                 and tentativi.get(chiave(q), 0) < MAX_TENTATIVI]
    domande = candidate[:a.quante]
    # revisione R2, D3: al secondo tentativo una previsione sola, cosi' una domanda difettosa non brucia la quota
    riprese = [q for q in domande if tentativi.get(chiave(q), 0) >= 1]
    prime = [q for q in domande if tentativi.get(chiave(q), 0) == 0]
    conti = (f"torneo={a.torneo} aperte={len(tutte)} fuori={fuori} gia_fatte={len(gia_fatte)} "
             f"saltate={len(saltate)} rimandate={len(candidate) - len(domande)}")
    for q in saltate:  # gia' contate nel RIEPILOGO (saltate=): niente riga ERRORE a ogni giro
        print(f"saltata post {q.id_of_post} (domanda {chiave(q)}): gia' {tentativi[chiave(q)]} tentativi in questo lavoro")
    for q in domande:
        print(f"domanda {q.id_of_post} ({type(q).__name__}): {q.question_text[:90]}")
        tentativi[chiave(q)] = tentativi.get(chiave(q), 0) + 1  # contato prima: vale anche se il giro cade
    scrivi_tentativi(a.tentativi, tentativi)
    if not domande:
        print(f"nessuna domanda nuova nel torneo {a.torneo}")
        print(f"RIEPILOGO {conti} nuove=0 riuscite=0 errori=0 senza_notizie=0 riparati={riparati} scala={CONTATORI['scala']} istruzioni={notizie.TOLTE['istruzioni']} sospesi={sospesi}")
        return

    async def prevedi_tutte():
        gruppi = [(qs, crea_bot(a.invia, n, a.leggero)) for qs, n in ((prime, a.previsioni), (riprese, 1)) if qs]
        esiti = await asyncio.gather(*[b.forecast_questions(qs, return_exceptions=True) for qs, b in gruppi])
        return [(q, r) for (qs, _), rs in zip(gruppi, esiti) for q, r in zip(qs, rs)]

    coppie = asyncio.run(prevedi_tutte())
    testi.update(COMMENTI_SOSPESI)  # li ripubblica la ronda del giro dopo
    scrivi_tentativi(file_testi, testi)
    errori = 0
    for q, r in coppie:
        if isinstance(r, BaseException):
            errori += 1
            # la riga ERRORE finisce nel registro pubblico del motore: solo il tipo, mai il testo (potrebbe
            # contenere il ragionamento o la previsione su una domanda aperta)
            print(f"ERRORE post {q.id_of_post}: {type(r).__name__}")
            print("  dettaglio:", str(r)[:300])
        else:
            print(f"post {r.question.id_of_post}: previsione {str(r.prediction)[:160]}")
    print(f"pubblicato nel torneo {a.torneo}" if a.invia else "NON pubblicato (manca --invia)")
    # riga letta dal motore su GitHub (prometeo_motore.yaml): una domanda persa vale 0, quindi tutto si conta
    print(f"RIEPILOGO {conti} nuove={len(domande)} riuscite={len(domande) - errori} errori={errori} "
          f"senza_notizie={CONTATORI['senza_notizie']} riparati={riparati} scala={CONTATORI['scala']} istruzioni={notizie.TOLTE['istruzioni']} sospesi={sospesi + len(COMMENTI_SOSPESI)}")
    if errori:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
