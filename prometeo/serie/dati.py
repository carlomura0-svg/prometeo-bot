"""Spento. Qui stavano i programmi che leggevano i prezzi da Yahoo Finance, CBOE e FRED: le condizioni di quei siti non
ammettono l'uso automatico senza un permesso scritto. Il ramo statistico (`ricette.py`) e' spento dal 16/12/2026 e non
chiama piu' niente: queste funzioni restano solo perche' le sue ricette vecchie le nominano."""


def _scarica(*argomenti, **opzioni):
    raise RuntimeError("fonte tolta: le condizioni del sito non ammettono i programmi")


def yahoo(*argomenti, **opzioni):
    return _scarica()


fred = cboe_vix = yahoo
