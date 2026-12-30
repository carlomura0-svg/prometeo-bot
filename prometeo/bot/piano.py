"""Le ricerche in piu' (dicembre 2026). La ricerca col titolo trova chi parla della domanda, quasi mai il fatto che la decide: le ultime notizie,
il calendario, che cosa puo' fermarla, le regole. Tre modi (MODO):
- "frasi": cinque ricerche a frase fissa, senza AI;
- "piano": un'AI leggera, prima di vedere una notizia, scrive quattro ricerche sui fatti che decideranno la risposta;
- "coppia": tutte e due, tenute separate: due giornali diversi, uno per testa (giornali).
Il programma le fa e aggiunge pochi estratti per ognuna, senza ripetere. Se qualcosa non va torna "" e il bot prevede come prima.
"""
import logging
import re
import threading
import time
from datetime import date, timedelta

import gemini_api
import notizie
from cervello_api import LEGGERO
from titolo import cosa

logger = logging.getLogger(__name__)
RICERCHE, A_RICERCA, RISULTATI, FRESCHI = 4, 4, 30, 10  # ricerche; estratti tenuti per ognuna; risultati chiesti; giorni di "LAST DAYS"
MODO = "coppia"
SOLA_LEGGE_TUTTO = True  # chi risponde con una testa sola (MiniBench) legge i due giornali insieme invece delle sole frasi: provato il 26/12 (regola 77 del protocollo)
SUI_NUMERI = True  # anche sulle domande col numero, un giornale solo (il piano) per tutte le teste: tre prove, circa 2 punti a domanda (regole 82 e 83 del protocollo)
TETTO, PASSO = 450, .25  # ricerche in piu' al massimo in un giro, e secondi fra l'una e l'altra: il sito ne ammette 1.000 l'ora e 10 al secondo in tutto (misurato il 26/12), e quella col titolo viene prima
CONTO, FERMO = {"ricerche": 0}, {"piano": ""}  # quante ne abbiamo fatte in questo giro; il "no" preso da una ricerca in piu'
_FILA, _ULTIMA = threading.Lock(), [0.0]
COPIA = .45  # quota di parole in comune oltre la quale due estratti raccontano la stessa notizia
SCHEMA = """Write exactly 4 lines, the most decisive first, each about a different kind of fact:
FACT: what you need to know | SEARCH: 4 to 12 words, the way a news site or an official page would say it, with names; use the local language if the source is local | WHEN: LAST DAYS or ANY TIME"""
EVENTO = """You plan the research of a careful forecaster. Today is {oggi}. Nothing after today is known.

Question: {q}
Rules: {r}

A search for the question's own words has already been done. Think about what will really decide the answer, and which facts that first search would NOT show. Facts that decided similar questions, with the search that found them:
- "Will CISA add at least 9 vulnerabilities to its catalog between December 11 and 23?" -> the usual pace. SEARCH: CISA KEV catalog number of additions per month 2026
- "Will initial jobless claims for the week ended December 5 exceed 195,000?" -> what economists expect. SEARCH: week ahead economic calendar December 10 initial jobless claims forecast
- "Will at least 49 senators vote against the Saudi nuclear deal by December 18?" -> who can vote by then. SEARCH: Sherrod Brown sworn in Senate December date
- "Will the weekend box office of December 11-13 exceed $70 million?" -> what opens that weekend. SEARCH: new movies opening December 11 box office prediction
- "Will Kenya keep the pump price of petrol unchanged on December 14?" -> the cost behind it. SEARCH: Brent crude price first week of December 2026
- "Will a national Quinnipiac poll be published between December 15 and 23?" -> what happened at the same time last year. SEARCH: Quinnipiac national poll December 2025 release
- "Will Kyrie Irving miss a game between December 15 and 21?" -> his status in the last days. SEARCH: Kyrie Irving injury status update
- "Will SpaceX launch at least 4 Falcon 9 between November 25 and December 3?" -> the calendar, and anything that stopped it. SEARCH: Falcon 9 launch schedule late November 2026

""" + SCHEMA
NUMERO = """You plan the research of a careful forecaster who must say how large a quantity will be on a given date. Today is {oggi}. Nothing after today is known.

Question: {q}
Rules: {r}

A search for the question's own words has already been done. Plan four more searches, each about a different kind of fact that will decide the number:
- the latest value of exactly this series, with its date (name the series the way its publisher does). SEARCH: 10-year Treasury yield close December 11 2026
- what is expected: analysts, surveys of economists, official models, box office tracking, weather forecasts. SEARCH: week ahead economic calendar December 10 initial jobless claims forecast
- the pace or the precedent: the same days last year, the counts of the last months, a table of past values. SEARCH: CISA KEV catalog number of additions per month 2026
- what can move it before the date: a scheduled event, a holiday, a deadline, an outage, a release. SEARCH: new movies opening December 11 box office prediction

""" + SCHEMA
RIGA = re.compile(r"(?im)^\W*(?:\d+[.)]\s*)?FACT:\s*(.+?)\s*\|\s*SEARCH:\s*(.+?)\s*(?:\|\s*WHEN:\s*(.+))?$")
VUOTE = frozenset("the and for are was were with from that this its will has have had not after before over new says said".split())


def scrivi(titolo, regole, oggi, numero=False):
    """[(ricerca, vero se serve la notizia fresca)] scritte dall'AI leggera; [] se risponde in un'altra forma. Errore se non risponde."""
    testo, errori = (NUMERO if numero else EVENTO).format(oggi=oggi, q=(titolo or "")[:600], r=(regole or "")[:900]), []
    for modello in LEGGERO:
        try:
            r = gemini_api.chiama(testo, modello, etichetta="piano", tentativi=1)[0] or ""
            r = re.sub(r"[ \t]+", " ", r.replace("*", ""))[:6000]  # grassetti via; e una risposta strana non deve tenere ferma la ricerca della forma giusta
        except Exception as e:  # piena o quota finita: si prova l'altra
            errori.append(f"{modello}: {type(e).__name__}")
            continue
        o = [(re.sub(r"\s+", " ", m[2]).strip(" \"'*")[:200], "LAST" in (m[3] or "").upper()) for m in RIGA.finditer(r)]
        if o:
            return [x for x in o if x[0]][:RICERCHE]
    if errori:
        raise RuntimeError("nessuna AI leggera ha scritto il piano: " + ", ".join(errori))
    return []


def frasi(titolo, regole, oggi):
    """[(ricerca, vero se serve la notizia fresca)] a frase fissa: notizie fresche col titolo, ultime notizie, regole, calendario, ostacoli."""
    titolo, n = titolo or "", cosa(titolo or "", oggi.year)[:300]
    v = [(titolo[:400], True), (n and "latest news: " + n, False), ((regole or "")[:380], False),
         (n and "scheduled date, timeline and next steps: " + n, False), (n and "delayed, postponed, blocked or unlikely: " + n, False)]
    return [x for x in v if x[0].strip()]


def _titolo(riga):
    return (riga.split(" | ", 3) + ["", "", ""])[2].lower()[:60]


def _parole(riga):
    """Le parole che dicono di che cosa parla un estratto (titolo e prime 300 lettere del testo)."""
    t = (riga.split(" | ", 3) + ["", "", "", ""])[2:4]
    t = (t[0] + " " + t[1][:300]).lower()
    p = {p for p in re.findall(r"[a-z0-9]+", t) if len(p) > 2 and p not in VUOTE}
    return p if len(p) >= 5 else p | {x for x in re.findall(r"\w+", t) if len(x) > 1}  # cinese, arabo, cirillico


def _basta():
    """Vero se non si fanno altre ricerche in piu' in questo giro: il motore ha detto no, a noi o alla ricerca col titolo, o il tetto e' finito."""
    return bool(notizie.FERMA["ricerca"] or FERMO["piano"] or CONTO["ricerche"] >= TETTO)


def _in_fila():
    """Una ricerca in piu' alla volta ogni PASSO secondi, fra tutte le domande."""
    with _FILA:
        time.sleep(max(0, min(PASSO, _ULTIMA[0] + PASSO - time.time())))
        _ULTIMA[0] = time.time()
        CONTO["ricerche"] += 1


def _cerca(parole, fresco, oggi, domanda):
    """Le righe di una ricerca, con gli stessi filtri della ricerca col titolo. Se il motore dice no si fermano solo le ricerche in piu', fino al
    giro dopo: quella col titolo e' obbligatoria e si accorge da sola se il motore non risponde (revisore R26)."""
    chiesta = re.sub("[\"\u201c\u201d\u201e]|(?<![\\w.])-(?=\\S)|\\bsite:", " ", parole)  # per il motore di ricerca sono comandi
    chiesta = re.sub(r"\s+", " ", re.sub(r"\b(OR|NOT)\b", lambda m: m.group().lower(), chiesta)).strip()
    if not chiesta:
        return []
    corpo = {"query": chiesta, "max_results": RISULTATI, "snippet_max_length": notizie.LETTERE, "disable_cards": True,
             "exclude_domains": sorted(set(notizie.SITI_FUORI))}
    if fresco:
        corpo["published_after"] = (oggi - timedelta(days=FRESCHI)).isoformat()
    _in_fila()
    prima = notizie.FERMA["ricerca"]
    try:
        risultati = notizie._chiedi(corpo)
    except Exception:
        if notizie.FERMA["ricerca"] and not prima:
            FERMO["piano"], notizie.FERMA["ricerca"] = notizie.FERMA["ricerca"], ""
        raise
    return [r for r in (notizie._riga(x, domanda) for x in risultati) if r]


def righe_in_piu(titolo, regole, gia="", numero=False, oggi=None, fine=None, modo=None):
    """Gli estratti trovati dal piano che non ci sono gia', uno per riga nella stessa forma della ricerca col titolo. "" se nessuno.
    fine: ora (time.time()) oltre la quale non si comincia un'altra ricerca, e si tiene quello che c'e'."""
    modo = modo or MODO
    if _basta() or (numero and not SUI_NUMERI):
        return ""  # il motore ha gia' detto no, o il tetto e' finito; oppure domanda col numero
    oggi, prima = oggi or date.today(), [r for r in (gia or "").split("\n") if r]
    visti, titoli, fuori, rotte, fila = [_parole(r) for r in prima], {_titolo(r) for r in prima}, [], 0, 0
    piano = frasi(titolo, regole, oggi) if modo == "frasi" else scrivi(titolo, regole, oggi.isoformat(), numero)
    for parole, fresco in piano:
        if _basta() or fila == 2 or (fine and time.time() > fine):
            break  # il motore ha detto no, o due ricerche di fila sono cadute, o il tempo e' finito: si tiene quello che c'e'
        try:
            righe = _cerca(parole, fresco, oggi, titolo)
        except Exception as e:  # una ricerca caduta non butta le altre
            rotte, fila = rotte + 1, fila + 1
            logger.warning(f"ricerca del piano non riuscita: {type(e).__name__} {str(e)[:80]}")
            continue
        prese = fila = 0
        for r in righe:
            if modo == "frasi":  # basta non ripetere la stessa pagina
                if _titolo(r) in titoli:
                    continue
                titoli.add(_titolo(r))
            else:
                p = _parole(r)
                if not p or any(len(p & v) >= COPIA * min(len(p), len(v)) for v in visti if v):
                    continue
                visti.append(p)
            fuori.append(r)
            prese += 1
            if prese == A_RICERCA:
                break
    if piano and not fuori and rotte and (rotte == len(piano) or fila == 2):
        raise RuntimeError("nessuna ricerca del piano e' riuscita")
    return "\n".join(fuori)


def giornali(titolo, regole, gia="", numero=False, oggi=None, fine=None):
    """[(nome, estratti in piu')]: un giornale per ogni modo, tenuti separati perche' le teste non leggano tutte le stesse cose.
    Un giornale caduto o vuoto si salta; se cadono tutti si alza l'errore dell'ultimo."""
    pronti, errore = [], None
    modi = ("frasi", "piano") if MODO == "coppia" else (MODO,)
    for modo in ("piano",) if numero else modi:  # sulle domande col numero le frasi fisse non servono (regola 72 del protocollo)
        try:
            righe = righe_in_piu(titolo, regole, gia, numero, oggi, fine, modo)
        except Exception as e:
            errore = e
            logger.warning(f"giornale {modo} non riuscito: {type(e).__name__} {str(e)[:80]}")
            continue
        if righe:
            pronti.append((modo, righe))
    if errore and not pronti:
        raise errore
    return pronti
