"""Dal titolo di una domanda: la quantita' senza la data, e il giorno a cui si riferisce il numero (24/12/2026)."""
import datetime as dt, re

MESI = {m: i + 1 for i, m in enumerate("january february march april may june july august september october november december".split())}
MESI.update({m[:3]: i for m, i in list(MESI.items())} | {"sept": 9})
_M = r"(?:january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)\.?"
_G = r"\d{1,2}(?!\d)(?:st|nd|rd|th)?"
_T = r"\s*(?:-|\u2013|\u2014|to|and|through)\s*"
# "December 28-29, 2026", "26-27 November 2026", "October 30 to November 2, 2026", "December 2026"
_MG = re.compile(rf"(?i)\b({_M})\s+({_G})(?:{_T}(?:({_M})\s+)?({_G}))?(?:,?\s*(20\d\d))?")
_GM = re.compile(rf"(?i)\b({_G})(?:{_T}({_G}))?\s+(?:of\s+)?({_M})(?:,?\s*(20\d\d))?")
_MA = re.compile(rf"(?i)\b({_M})\s+(20\d\d)\b")
_PRIMA = r"(?:\b(?:on|for|as of|as at|by|before|at the end of|at the close of|at the start of|during|in|of|dated|released|published|through|until|ending|overnight on|the week of|the week ending|the night of|the period)\s+)*"
_SETT = r"(?:\b(?:mon|tues|wednes|thurs|fri|satur|sun)day,?\s+)?"


_LEGATE = re.compile(r"(?i)\bbetween\b[^@]*@[^@]{0,40}\band\b[^@]*@|\bfrom\b[^@]*@[^@]{0,40}\b(?:to|until|through)\b[^@]*@|@\s*(?:\([^)]*\)\s*)?(?:through|until|to|-|\u2013)\s[^@]{0,20}@")


def _numero(g):
    return int(re.match(r"\d+", g).group())


def date_nel_titolo(titolo, anno):
    """Lista di (inizio, fine, giorno) delle date scritte nel titolo; se mancano l'anno o il giorno si completano (fine del mese)."""
    t, trovate = titolo, []

    def metti(a, b, y, m, g):
        try:
            trovate.append((a, b, dt.date(y, m, g)))
        except ValueError:
            pass
    for m in _MG.finditer(t):
        mese = MESI[(m.group(3) or m.group(1)).lower().rstrip(".")]
        metti(m.start(), m.end(), int(m.group(5) or anno), mese, _numero(m.group(4) or m.group(2)))
    for m in _GM.finditer(t):
        if not any(a < m.end() and m.start() < b for a, b, _ in trovate):
            metti(m.start(), m.end(), int(m.group(4) or anno), MESI[m.group(3).lower().rstrip(".")], _numero(m.group(2) or m.group(1)))
    for m in _MA.finditer(t):
        if not any(a < m.end() and m.start() < b for a, b, _ in trovate):
            y, mm = int(m.group(2)), MESI[m.group(1).lower().rstrip(".")]
            fine = dt.date(y + (mm == 12), mm % 12 + 1, 1) - dt.timedelta(days=1)
            trovate.append((m.start(), m.end(), fine))
    return sorted(trovate)


def giorno(titolo, oggi, scadenza=None):
    """Il giorno del numero chiesto: la prima data del titolo che non e' gia' passata da piu' di 40 giorni; se non c'e', la scadenza."""
    d = [x for x in date_nel_titolo(titolo, oggi.year) if x[2] >= oggi - dt.timedelta(days=40)]
    if not d:
        return scadenza
    i = next((i for i, x in enumerate(d) if x[2] >= oggi), len(d) - 1)
    while i + 1 < len(d) and d[i + 1][2] >= d[i][2] and _LEGATE.search(titolo[max(0, d[i][0] - 60):d[i][0]] + "@" + titolo[d[i][1]:d[i + 1][0]] + "@"):
        i += 1  # "from X to Y", "between X and Y", "X through Y": conta la fine
    return d[i][2]


def cosa(titolo, anno=2026):
    """Il titolo senza date e senza "What will ... be": resta il nome della quantita', buono per cercare."""
    t = titolo
    for a, b, _ in reversed(date_nel_titolo(titolo, anno)):
        prima = re.sub(rf"(?i){_PRIMA}{_SETT}$", "", t[:a])
        t = prima.rstrip(" ,(") + " " + re.sub(r"^\s*(?:\(UTC\)|\(ET\)|\)|,)", " ", t[b:])
    t = re.sub(r"(?i)^\s*(what will be|what will|what is|how many|how much|what percentage of|what|will)\b", " ", t)
    t = re.sub(r"(?i)\b(will|be|close at|settle at|finish at|as reported|as first published|have recorded|have reported)\b", " ", t)
    return re.sub(r"\s+", " ", re.sub(r"\(\s*\)", " ", t)).strip(" ?.,;:-")
