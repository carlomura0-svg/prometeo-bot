# Prometeo — Research Inbox

> Per l'agente che sviluppa Prometeo: questo file è la rassegna stampa del progetto.
> Leggi i titoli, approfondisci solo ciò che è rilevante per il lavoro in corso,
> verifica sempre alla fonte prima di cambiare codice o configurazione, e segna
> in fondo a ogni voce cosa hai deciso: adottato / da testare / scartato, con data.

Ultimo aggiornamento: 28 dicembre 2026
Fonte: Feed personale di Carlo in Muse (post generati da ricerche web con link alle fonti)

---

## 28 dic 2026 — Metaculus lega i crediti LLM Spring 2027 ai risultati

Da Spring 2027 Metaculus assegna i crediti LLM in base ai risultati nei tornei.
Per i bot maker non commerciali, l'idoneità richiede un piazzamento nel top 5%
di un MiniBench di questa stagione o del precedente torneo FutureEval.

- Fonte: https://www.metaculus.com/questions/38928/
- Perché conta per Prometeo: cambia dove conviene concentrare le prove prima
  dell'avvio Spring; un buon piazzamento MiniBench vale anche come accesso ai crediti.
- Azione suggerita: verificare i criteri esatti alla fonte e stimare quanto
  Prometeo è lontano dal top 5% con i risultati attuali.
- Decisione: _da compilare_

## 26 dic 2026 — LogisticRecalibrationAdjuster.train si rompe con scikit-learn 1.10

Segnalato il 23 dicembre: ogni chiamata a `LogisticRecalibrationAdjuster.train`
in forecasting-tools solleva un TypeError con scikit-learn 1.10.0, perché il
codice passa ancora `penalty=None`, argomento rimosso da quella versione.

- Fonte: https://github.com/Metaculus/forecasting-tools/issues/432
- Perché conta per Prometeo: se il bot usa forecasting-tools per la
  ricalibrazione, un aggiornamento di scikit-learn può rompere il run.
- Azione suggerita: controllare le versioni pinnate nel repo
  (scikit-learn e forecasting-tools) e, se serve, pinnare scikit-learn < 1.10
  finché l'issue non è risolta.
- Decisione: _da compilare_

## 25 dic 2026 — DeepNews v2.0 è pronto da provare in Prometeo

DeepNews v2.0 di AskNews fa ricerca citata su più fonti ed è indicato da
AskNews per i nuovi lavori. Per i backtest si può impostare `cutoff_datetime`,
così l'agente vede solo contenuti pubblicati prima di quel momento.

- Fonte: https://docs.asknews.app/en/deepnews
- Perché conta per Prometeo: alternativa o complemento a Live News Search,
  con cutoff nativo utile per backtest senza leakage.
- Azione suggerita: test piccolo con i crediti wallet già disponibili,
  confrontando costo per domanda e qualità delle fonti con la ricetta attuale.
- Decisione: _da compilare_

## 23 dic 2026 — OpenAI presenta il programma Voyager

Nel backtest ForecastBench (824 domande), un modello candidato Voyager ha
ridotto l'errore di previsione del 14,5% rispetto al consenso di mercati e
comunità di forecasting. Le ricerche web erano limitate a pagine archiviate
prima della scadenza di ciascuna previsione, per evitare informazioni future.

- Fonte: https://openai.com/index/voyager/
- Perché conta per Prometeo: riferimento metodologico su come impostare
  backtest puliti (solo pagine archiviate prima della scadenza) e su quanto
  margine ci sia rispetto al consenso.
- Azione suggerita: leggere la metodologia e valutare se il protocollo di
  backtest di Prometeo ha lo stesso livello di protezione dal leakage.
- Decisione: _da compilare_

---

## Voci precedenti già note

- 17 dic 2026 — Metaculus lancia Autocast, agente di forecasting della
  piattaforma: confronto diretto con l'approccio di Prometeo.
  https://www.globenewswire.com/news-release/2026/12/17/3424005/0/en/metaculus-launches-autocast-an-ai-forecasting-agent-that-answers-questions-about-t...
- 16 dic 2026 — Il retrieval senza limite di data gonfia le previsioni
  retrospettive: controllo chiave per la validità dei backtest.
  https://cognaptus.com/blog/2026-12-16-a-forecast-with-tomorrows-data/
- 10 dic 2026 — Analisi Metaculus sui bot maker Summer 2026: conta il
  modello di supporto.
  https://www.metaculus.com/notebooks/46788/summer-2026-futureeval-bot-maker-survey-results/
