#!/usr/bin/env python3
"""Gemini via API, piano gratuito (10/12/2026).

- La chiave arriva da GEMINI_API_KEY (segreti di GitHub) o da un file locale, e non si stampa mai. Viaggia
  nell'intestazione x-goog-api-key, mai nell'indirizzo.
- Niente strumenti e niente ricerca Google: il modello risponde solo da cio' che riceve. Con l'API non c'e' nemmeno la
  data vera aggiunta di nascosto, come fa `claude -p`.
- Limiti gratuiti letti in AI Studio il 10/12:
  - Flash Lite: 15 al minuto e 500 al giorno;
  - 3.8 Flash, 3.6 Flash e 4 Hydrogen: 5 al minuto e 20 al giorno.
- Una pausa fissa tiene il ritmo al minuto. Su 429, 500 e 503 aspetta e riprova. Se finisce la quota del giorno solleva
  QuotaGiornalieraFinita, cosi' chi chiama si ferma e riprende il giorno dopo.
- Ogni chiamata va in prometeo/dati/consumi_gemini.csv: modello chiesto, versione vera, token, secondi, esito.
"""
import csv
import json
import os
import ssl
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import certifi

QUI = os.path.dirname(os.path.abspath(__file__))
REGISTRO = os.path.join(QUI, "..", "dati", "consumi_gemini.csv")
URL = "https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
SISTEMA = ("You are an expert superforecaster. Follow the requested output format exactly. "
           "You have no tools: reason only from the information given.")
PAUSA = {"gemini-3.5-flash-lite": 4.5, "gemini-3.1-flash-lite": 4.5}  # 15 al minuto
PAUSA_ALTRI = 13.0  # 5 al minuto
_ultima = {}
_ctx = ssl.create_default_context(cafile=certifi.where())
AL_GIORNO, CALIFORNIA = 20, ZoneInfo("America/Los_Angeles")  # richieste al giorno di ogni modello forte; l'orologio della quota
RIPOSO, _rifiuti = 180, {}  # secondi; modello -> quando ha detto l'ultimo no
_lucchetti, _guardia = {}, threading.Lock()  # il bot chiama da piu' fili insieme: il ritmo al minuto va protetto


class QuotaGiornalieraFinita(RuntimeError):
    pass


def _chiave():
    k = os.environ.get("GEMINI_API_KEY", "").strip()  # sul motore di GitHub la chiave arriva dai segreti
    return k or open(os.path.expanduser("~/.gemini_token"), encoding="utf-8").read().strip()


def _registra(etichetta, modello, versione, entrata, uscita, secondi, esito):
    nuovo = not os.path.exists(REGISTRO)
    os.makedirs(os.path.dirname(REGISTRO), exist_ok=True)
    with open(REGISTRO, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if nuovo:
            w.writerow(["ora_utc", "etichetta", "modello", "versione", "token_entrata", "token_uscita", "secondi",
                        "esito"])
        w.writerow([datetime.now(timezone.utc).isoformat(timespec="seconds"), etichetta, modello, versione, entrata,
                    uscita, f"{secondi:.1f}", esito])


def in_ordine(catena, adesso=None):
    """La catena, con in fondo chi ha appena detto di no (503 o tempo scaduto). Il tentativo a vuoto consuma la quota, e subito dopo un no la
    stessa AI risponde una volta su tre; dopo un si' tre su quattro (registro dal 15/12/2026)."""
    adesso = adesso or time.time()
    return sorted(catena, key=lambda m: adesso - _rifiuti.get(m, 0) < RIPOSO)


def oggi(adesso=None):
    """Dall'azzeramento della quota (mezzanotte in California: le 08:00 UTC d'inverno, le 07:00 dal 14/03): modello -> [risposte buone,
    richieste consumate]. Un 503 consuma la richiesta come una risposta (visto il 23 e il 24/12/2026: 9 risposte e 11 rifiuti, poi quota
    finita); un 429 no, ma due di fila vogliono dire che la quota e' finita, anche per richieste che questo registro non conosce."""
    adesso, conto, di_fila = adesso or datetime.now(timezone.utc), {}, {}
    giorno = adesso.astimezone(CALIFORNIA).date()
    if not os.path.exists(REGISTRO):
        return conto
    with open(REGISTRO, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                suo = datetime.fromisoformat(r["ora_utc"]).astimezone(CALIFORNIA).date()
            except (KeyError, TypeError, ValueError):  # una riga tagliata a meta' non ferma il conto
                continue
            if suo != giorno or not r.get("esito"):
                continue
            c, di_fila[r["modello"]] = conto.setdefault(r["modello"], [0, 0]), di_fila.get(r["modello"], 0) + 1 if r["esito"] == "http 429" else 0
            if r["esito"] != "http 429":
                c[0] += r["esito"] == "ok"
                c[1] += 1
    for m, n in di_fila.items():
        if n >= 2 and "lite" not in m:
            conto[m][1] = max(conto[m][1], AL_GIORNO)
    return {m: c for m, c in conto.items() if c[1]}


def giorno_coperto(adesso=None):
    """Vero se il registro comincia prima dell'azzeramento di oggi: altrimenti si e' perso per strada e il conto del giorno non e' completo."""
    if not os.path.exists(REGISTRO):
        return False
    with open(REGISTRO, newline="", encoding="utf-8") as f:
        prima = next(csv.DictReader(f), None)
    try:
        return datetime.fromisoformat(prima["ora_utc"]).astimezone(CALIFORNIA).date() < (adesso or datetime.now(timezone.utc)).astimezone(CALIFORNIA).date()
    except (KeyError, TypeError, ValueError):
        return False


def chiama(testo, modello, etichetta="", temperatura=None, tentativi=5, sistema=SISTEMA, ragionamento=None):
    """Restituisce (testo della risposta, versione vera del modello). Errore dopo i tentativi."""
    corpo = {"systemInstruction": {"parts": [{"text": sistema}]},
             "contents": [{"role": "user", "parts": [{"text": testo}]}]}
    if temperatura is not None:
        corpo["generationConfig"] = {"temperature": temperatura}
    if ragionamento:  # "low", "medium", "high" (11/12: col livello alto 6 coppie su 8 della classifica dei modelli migliorano)
        corpo.setdefault("generationConfig", {})["thinkingConfig"] = {"thinkingLevel": ragionamento}
    attesa, n429 = 20, 0
    for n in range(tentativi):
        with _guardia:
            lucchetto = _lucchetti.setdefault(modello, threading.Lock())
        with lucchetto:
            manca = PAUSA.get(modello, PAUSA_ALTRI) - (time.time() - _ultima.get(modello, 0))
            if manca > 0:
                time.sleep(manca)
            _ultima[modello] = time.time()
        t0 = time.time()
        req = urllib.request.Request(URL.format(m=modello), data=json.dumps(corpo).encode(),
                                     headers={"x-goog-api-key": _chiave(), "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, context=_ctx, timeout=420 if ragionamento == "high" else 180) as r:
                j = json.loads(r.read())
        except urllib.error.HTTPError as e:
            dettaglio = e.read()[:400].decode("utf-8", "replace")
            _registra(etichetta, modello, "", 0, 0, time.time() - t0, f"http {e.code}")
            _rifiuti[modello] = time.time()
            n429 += e.code == 429
            # Il 429 della quota del giorno spesso non dice 'PerDay' (10/12: 76 rifiuti senza dettagli). 3 rifiuti di fila,
            # con attese di 20 e 40 secondi in mezzo, durano piu' di un minuto: non e' il limite al minuto.
            if e.code == 429 and ("PerDay" in dettaglio or n429 >= 3):
                raise QuotaGiornalieraFinita(f"{modello}: quota del giorno finita")
            if e.code in (429, 500, 503) and n < tentativi - 1:
                time.sleep(attesa)
                attesa = min(attesa * 2, 300)
                continue
            raise RuntimeError(f"Gemini {modello}: HTTP {e.code} {dettaglio[:150]}")
        except (urllib.error.URLError, TimeoutError) as e:
            _registra(etichetta, modello, "", 0, 0, time.time() - t0, f"rete {type(e).__name__}")
            _rifiuti[modello] = time.time()
            if n < tentativi - 1:
                time.sleep(attesa)
                continue
            raise RuntimeError(f"Gemini {modello}: rete {e}")
        u = j.get("usageMetadata", {})
        parti = ((j.get("candidates") or [{}])[0].get("content") or {}).get("parts", [])
        risposta = "".join(p.get("text", "") for p in parti if not p.get("thought"))
        _registra(etichetta, modello, j.get("modelVersion", ""), u.get("promptTokenCount", 0),
                  u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0), time.time() - t0,
                  "ok" if risposta else "vuota")
        if risposta:
            _rifiuti.pop(modello, None)
            return risposta, j.get("modelVersion", modello)
    raise RuntimeError(f"Gemini {modello}: nessuna risposta dopo {tentativi} tentativi")
