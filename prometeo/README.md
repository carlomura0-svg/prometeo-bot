# Prometeo

A forecasting bot for the Metaculus AI benchmark tournaments, built on top of the official template in this repository
(`main.py`, `FallTemplateBot2026`).

- **Statistical branch** (`serie/`): switched off since 16 December 2026. It used to answer two kinds of numeric
  questions (the highest VIX in a period, and futures return spreads) with a purely statistical forecast. The terms of
  its data sources (CBOE and Yahoo Finance) do not allow this use without written permission.
- **All questions** now go through the template's prompts, with:
  - research: excerpts from a web search on the question (Keenable, one of the providers in the template), plus the
    text of the pages linked in the question (often the resolution source) and, when the title names one of a few
    recurring U.S. series, the official page of that series (Federal Reserve, EIA, BLS, Census Bureau, NOAA), read in
    parallel with a 30-second cap (`bot/notizie.py`); for five recurring questions on two-week return differences, also a small fixed table of typical
    sizes (`bot/ampiezze.py`);
  - model: an API model with a fallback chain of strong models only (`bot/cervello_api.py`, `bot/gemini_api.py`);
    if none answers, the question is skipped, because an unanswered question scores 0 while weak
    models score below the field average;
  - final answer reading: a fixed rule first (`bot/lettura.py`), and the template's LLM parser only when the rule is
    unsure (units, missing values, questions the text says are already resolved).
- **Safety:** the bot only works in the tournaments listed in `TORNEI` (`bot/prometeo.py`): the `bot-testing-area`
  and, since 14 December 2026, the Fall 2026 FutureEval tournament. On a real tournament it runs only to publish (a
  run without publishing would be a preview, which the rules forbid) and never with the light model. It only
  publishes with `--invia`, and only with a bot account token.
- **Engine** (`.github/workflows/prometeo_motore.yaml`): one job stays on for about 5 hours and 20 minutes and looks
  for new questions every 20 minutes. A question that fails is tried up to 4 times per job. The public logs show
  only counts and error types, never questions, reasoning or forecasts.
- **Updates during the Fall 2026 season:**
  - 14 December 2026: numeric scale guard (`scala_sbagliata` in `bot/prometeo.py`). A numeric or discrete run whose
    forecast lies far outside the question's bounds, or (linear non-discrete questions with a positive lower bound) a
    thousand times below the lower bound, is dropped as a unit error (e.g. millions written as units). The median of
    the remaining runs is published; if too few remain, the question is retried later. Tested on the bounds of 383
    past questions: no false alarms on 11,290 simulated sane forecasts, near-zero and lower-bound ones included.
  - 15 December 2026: each engine job starts the next one before it ends (a `workflow_dispatch` with the job's own
    token, at least 20 minutes apart), because GitHub's scheduler did not start the engine at all in its first 9 hours.
    The schedule stays as a backup every 2 hours. Forecasting code unchanged.
  - 15 December 2026: hidden-instruction filter (`ISTRUZIONI` in `bot/notizie.py`). A linked page whose text addresses
    the model reading it ("ignore previous instructions", "If you are an AI, ...", "Note to LLMs:", chat-format tokens,
    also when split by invisible characters) is dropped whole, and such a headline is removed; the count appears in the
    log as `istruzioni=`. Other pages and headlines reach the model exactly as before. Tested on 13,684 real headlines
    and 72 real linked pages: no false alarms; of 5 Wikipedia pages about AI, only "Prompt injection" (which quotes an
    attack) was dropped.
  - 15 December 2026: linked pages on polymarket.com and kalshi.com are no longer read (`oscurato` in
    `bot/notizie.py`). Both sites are blocked in Italy, and the bot does not reach them through GitHub's servers abroad
    either. Other linked pages are read as before.
  - 16 December 2026: new-season detection (`tornei_nuovi` in `bot/prometeo.py`). In tournament mode the engine also
    works on a seasonal bot tournament that has just opened: only a bots-only tournament (`type` "tournament",
    `bot_leaderboard_status` "bots_only") with an exact season name ("Spring 2027 FutureEval Bot Tournament" or
    "... FutureEval"), from 2027 on, already started and not closed. Other tournaments stay out, except those listed in `GARE`.
    Each round prepares every tournament first, then makes all forecasts in a single asyncio run. A question listed
    in two tournaments is forecast once. The summary line adds up all tournaments and reports `tornei_nuovi=`,
    `tornei_rotti=` and `elenco_letto=`. With more than one tournament, a tournament that fails counts as a fault and
    the others go on; an unreadable or empty tournament list is a fault too. The engine no longer stops on 7 January
    2027: after 31 January 2027 it stops at the first round that read the tournament list and found no open season.
    After such a stop the backup timer still starts a job every 2 hours, which makes one round and turns red again
    until a season opens. Forecasting code unchanged.
  - 16 December 2026: statistical branch switched off (`RICETTE` in `serie/ricette.py` is empty). The terms of CBOE and
    Yahoo Finance do not allow automated use of their data without written permission. Questions on the VIX and on
    futures return spreads are now forecast by the model, like all the others. For the same reason, linked pages on
    yahoo.com, cboe.com and stlouisfed.org (FRED) are no longer read (`oscurato` in `bot/notizie.py`), not even
    through a redirect.
  - 16 December 2026: official data pages (`UFFICIALI` in `bot/notizie.py`). When the title names one of 15 recurring
    series (for example Treasury yields, U.S. gasoline prices, the U.S. unemployment rate), the bot also reads the
    official page, so the latest published value reaches the model. Up to 8,000 characters of each page are now kept
    instead of 2,500: on several official pages the latest value came after the old cut. On 1,107 past questions the
    rule matched 61 titles and no wrong series. The prompts, the models and the way forecasts are combined are the
    same.
  - 17 December 2026: when a round fails, the workflow also writes the type of the failure as a public annotation. No
    change to the forecasts.
  - 17 December 2026: five recurring questions ask by how much one two-week return will exceed another (gold, crude oil
    and Nasdaq-100 futures against S&P 500 futures; Nvidia against Apple and Microsoft). For these the research text now
    ends with the typical size of that difference (`bot/ampiezze.py`): fixed numbers, computed once, offline, from
    daily prices exported from a MetaTrader 5 terminal up to May 2026. The model still makes the forecast.
  - 17 December 2026: tails of numeric and discrete forecasts (`bot/code_numeriche.py`). The model gives six
    percentiles, from 10 to 90. With an open bound the template library then always puts 5% of the probability beyond
    the bound and spreads the rest evenly up to it. Now the tails follow the width given by the model: a Student
    distribution with 3 degrees of freedom through the median and the 10th or 90th percentile, 1.5 times wider beyond
    it, with at least 1% beyond each open bound. Nothing changes between the 10th and the 90th percentile. Chosen by
    simulation, then checked offline on about 5,900 past dates of official U.S. series (Treasury yields, Brent, retail
    gasoline and diesel). Log-scaled questions keep the library's tails.
  - 22 December 2026: retries when the free model is overloaded (`esaurita`, `in_attesa` in `bot/prometeo.py`). On 21
    December one question was lost: both models answered 503, and in two jobs the single good run out of three was thrown
    away, because the library asks for at least half. Now, when the other runs failed only because no model answered,
    one good run is enough (`una_sola=` in the log). A question that fails is tried up to 4 times per job instead of 2,
    at about 0, 20, 60 and 120 minutes, since refusals also use up the daily quota. When the model answers, nothing
    changes: three runs and one answer from them (the median then, the mean since January 2027).
  - 23 December 2026: better page reader (`bot/notizie.py`). Section titles inside `header` tags and pages wrapped in a
    `form` are now read; for pages over 8,000 characters the bot keeps the beginning, the end and the passages closest to
    the question instead of the first 8,000 characters. On the 61 saved pages used while building it, the known answer is
    visible in 58, up from 50.
    More sites whose terms do not allow this use are skipped: Freddie Mac, CompaniesMarketCap, Steam, Silver Bulletin and
    every page on substack.com.
  - 23 December 2026: Google News headlines removed. The robots file of news.google.com does not allow automated clients
    to use its search, and Google's terms refer to that file. Google pages linked in a question are no longer read
    either, except files on docs.google.com, which its robots file allows. Pages on x.com are skipped. The bot now
    introduces itself to every site as a bot instead of a browser, so sites that refuse bots are no longer read.
    The comment on Metaculus now lists what the model read and links to it, without copying it: comments become public
    after a question closes, and those texts belong to others.
    In place of the headlines the bot now reads up to 8 excerpts from a web search made through Keenable (`cerca_web` in
    `bot/notizie.py`). Metaculus, prediction markets, betting and forecasting sites, results that repeat the question and
    excerpts that quote odds or resolution rules are left out: the bot does not copy other forecasts. If the search refuses, the bot stops
    asking until the next round and forecasts from the linked pages.
  - 24 December 2026: numeric questions keep at least 5% beyond each open bound again, as the template does. It had been 1% since
    17 December 2026, a correction made on too few resolved questions.
  - 25 December 2026: pages linked in the question are read whole up to 24,000 characters (it was 8,000), up to five of them, and the
    links in the resolution criteria come first. Found on a question about one city: the only table row naming it had been cut.
  - 26 December 2026: a second model answers the same question from the same text (`bot/decisione.py`). Its answer goes only in
    the comment, marked as not used, to learn on resolved questions whether it deserves a weight. Forecasts do not change.
  - 26 December 2026: when the web search does not answer, the question waits for the next round (20 minutes) instead of being
    forecast without news, at most twice and only with more than an hour left (`rinviabile` in `bot/prometeo.py`). The engine
    leaves a public warning.
  - 26 December 2026: a real tournament now runs only on GitHub's runners, which keep the attempt log; any other computer
    can use the test area only. The engine leaves a warning when it sees a bot tournament it does not recognise. The old
    downloaders for Yahoo Finance, CBOE and FRED, switched off since 16 December, are removed (`serie/dati.py`).
  - 26 December 2026: seasons are also looked up by name, because a new one can exist before the site lists it. The
    bot enters the next season early, on its practice question only, to find problems before the season starts.
  - 26 December 2026: more free tournaments, each only between fixed dates (`GARE` in `bot/prometeo.py`): the MiniBench
    editions listed there and the Market Pulse Challenge of the first quarter of 2027. In Market Pulse only the forecast
    standing at the close counts, so the bot forecasts in the last 40 hours.
  - 26 December 2026: on yes/no questions, two different newspapers for the three runs. Five fixed searches (last days, latest news, rules,
    calendar, obstacles) for the first and third run, up to four searches written by a light model before reading any news
    for the second (`bot/piano.py`). At most 450 extra searches per round, four per second. Where a question gets a single run
    (MiniBench), that run reads both newspapers together.
  - 26 December 2026: numeric forecasts follow a smooth monotone curve through the model's percentiles
    instead of straight segments (`bot/code_numeriche.py`).
  - 30 December 2026: the searches written by the light model are now used on numeric questions too, by all the runs
    (`SUI_NUMERI` in `bot/piano.py`).
  - 30 December 2026: the season falls back on the two reserve models as well when the first two are overloaded, and runs after the shorter contests: in the fall,
    18 questions out of 50 got fewer than three runs.
  - 30 December 2026: for questions on Donald Trump's approval or favorability and on national polling averages, the model now also reads
    the latest averages from the table of a Wikipedia article (CC BY-SA 4.0) and how much such an average usually moves in one to
    six weeks, computed once from FiveThirtyEight's daily average for 2017-2021 (CC BY 4.0) (`bot/sondaggi.py`).
  - 30 December 2026: before reading a page linked in a question the bot asks the site's robots.txt and skips the page if
    programs are not allowed there, or if the site does not answer; error answers of the BLS API are no longer passed to the model.
  - 30 December 2026: the engine keeps count of the free requests each strong model has used since the daily reset (a 503 uses one as well),
    carries the count from one job to the next and prints it in the summary. No forecast changes.
  - 30 December 2026: a model that has just refused a request (503) or timed out is asked last for the next three minutes: the attempt uses the daily
    quota and right after a refusal it answers one time in three.
  - 30 December 2026: when an answer contains two lists of percentiles only the last one is read, never a mix; the count of the free requests follows the
    quota's own clock (midnight in California).
  - 1 January 2027: the sites of other competing bots, which publish their own forecasts, are left out of the search results and of the linked pages it reads.
  - 2 January 2027: PDF files and pages that need a browser to show their text are now read too, through the page reader of the same search service.
    Only pages linked in the question whose robots file allows this bot; a site that refuses the bot is not read in any other way.
  - 2 January 2027: the extra searches (fixed phrases, and the four written by the light model) are now used on multiple choice questions too.
  - 2 January 2027: when a question has three forecasts the published one is their mean (for numbers, the mean of the curves), no longer the median.
    With one or two forecasts nothing changes.
  - 2 January 2027: the bot now joins every MiniBench round that starts between 25 January and mid June, one run per question. The season is running at the same time, so there
    only the two spare models answer: they take nothing from the season.

Run: `uv run python prometeo/bot/prometeo.py [--torneo prova|autunno] [--invia] [--quante N] [--previsioni K]
[--leggero] [--post ID] [--tentativi FILE]`, with `METACULUS_TOKEN` and `GEMINI_API_KEY` set.

Code comments are in Italian.
