"""Cervello via API per Prometeo (10/12/2026).

- Oggi l'unica API gratuita e' Gemini (gemini_api.py). Quando arrivano i crediti di Metaculus si aggiunge qui un altro
  fornitore e si cambiano le catene: il bot non cambia.
- Catena di riserva. Si passa al modello successivo se il primo:
  - e' pieno (503);
  - ha finito la quota del giorno (429);
  - non risponde.
- Un solo tentativo per modello (10/12 sera): se e' pieno, ha finito la quota o supera i 3 minuti, si passa subito al
  successivo senza una seconda attesa. Il 3.8 di solito risponde in 1-3 minuti: un taglio piu' corto butterebbe le
  sue risposte e consumerebbe comunque la quota del giorno.
- La classe madre NON ripete la catena (allowed_tries=1, 14/12): un fallimento costa al massimo un tentativo per modello.
  Il motore riprova la domanda al giro dopo, al massimo 2 volte per lavoro (prometeo.py, MAX_TENTATIVI).
- Il modello che ha risposto davvero va in prometeo/dati/consumi_gemini.csv.
- Ogni scambio, domanda e risposta per intero, va in prometeo/dati/conversazioni_bot.jsonl: serve a capire gli errori
  e a controllare il bot in gara.
"""
import asyncio
import json
import os
from datetime import datetime, timezone

from forecasting_tools import GeneralLlm
from forecasting_tools.ai_models.ai_utils.response_types import TextTokenCostResponse

import gemini_api

# Previsione finale: solo modelli forti. Nella classifica ufficiale dei modelli (futureeval/leaderboard, 11/12/2026)
# Gemini 3.6 Flash vale 11,66 punti, i Flash Lite 1,2-1,6; in gara i bot con Flash Lite perdono punti (estate 2026:
# da -1,6 a -4,9 a domanda). Una domanda saltata vale 0: se i forti non rispondono, meglio non prevedere.
FORTE = ["gemini-3.8-flash", "gemini-3.6-flash"]                            # 20 + 20 al giorno, gratis
# Forti anche questi, 20 + 20 al giorno, gratis: nelle gare in piu' dal 24/12/2026; in stagione quando i primi due non rispondono (28/12/2026).
# Il bot di esempio con 4 Hydrogen fa +1,5 punti a domanda in un MiniBench, +1,9 col 3.8 Flash; Helium e' il suo successore.
RISERVA = ["gemini-4-helium", "gemini-4-hydrogen"]
LEGGERO = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]               # 500 + 500 al giorno, gratis
CONVERSAZIONI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dati", "conversazioni_bot.jsonl")


class CervelloApi(GeneralLlm):
    def __init__(self, catena, etichetta="", tentativi=1, ragionamento=None):
        # il nome passato alla classe madre e' solo un segnaposto: non viene mai chiamato
        super().__init__(model="anthropic/claude-sonnet-4-5", allowed_tries=1, timeout=1800)
        self.catena, self.etichetta, self.tentativi = list(catena), etichetta, tentativi
        self.ragionamento = ragionamento

    async def _mockable_direct_call_to_model(self, prompt):
        if isinstance(prompt, str):
            testo = prompt
        else:  # lista di messaggi: si uniscono come testo
            testo = "\n\n".join(str(m.get("content", "")) if isinstance(m, dict) else str(m) for m in prompt)
        errori = []
        for modello in gemini_api.in_ordine(self.catena):  # chi ha appena detto di no va in fondo (30/12/2026)
            try:
                r, vero = await asyncio.to_thread(gemini_api.chiama, testo, modello, etichetta=self.etichetta,
                                                  tentativi=self.tentativi, ragionamento=self.ragionamento)
            except Exception as e:  # pieno, quota finita o rete: si prova il prossimo
                errori.append(f"{modello}: {type(e).__name__} {str(e)[:120]}")
                continue
            os.makedirs(os.path.dirname(CONVERSAZIONI), exist_ok=True)
            with open(CONVERSAZIONI, "a", encoding="utf-8") as f:
                f.write(json.dumps({"ora_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                    "etichetta": self.etichetta, "modello": vero, "domanda": testo, "risposta": r},
                                   ensure_ascii=False) + "\n")
            return TextTokenCostResponse(data=r, prompt_tokens_used=0, completion_tokens_used=0, total_tokens_used=0,
                                         model=vero, cost=0.0)
        raise RuntimeError("nessun modello della catena ha risposto: " + " | ".join(errori))
