"""Code delle domande numeriche (17/12/2026, Confronto 9 in prometeo/BANCO_DI_PROVA.md).

- Il modello da' 6 percentili, dal 10 al 90. La libreria di esempio completa il resto sempre allo stesso modo: con un
  bordo aperto mette il 5% oltre il bordo e sparge l'altro 5% in modo uniforme. Non guarda quanto sono larghi i
  percentili del modello.
- Qui le code seguono quella larghezza: oltre il percentile 90 (o sotto il 10) la coda e' quella di una Student che passa
  per la mediana e per quel percentile, con la scala moltiplicata per W. Il corpo, dal 10 al 90, non cambia.
- Bordo chiuso: la stessa coda, troncata al bordo. Bordo aperto: oltre il bordo resta almeno il 5%, come nella libreria (MINIMO).
- Nel dubbio (scala logaritmica, percentili non crescenti, limiti strani) si torna la lista com'era.
"""
import math

NU, W = 3, 1.5  # scelti con la simulazione del Confronto 9, prima di guardare gli esiti
MINIMO = 0.05  # probabilita' che resta almeno oltre un bordo aperto, come nella libreria. Dal 17 al 24/12/2026 era 0,01: cambiata troppo presto
ATTESI = (0.1, 0.2, 0.4, 0.6, 0.8, 0.9)
PUNTI = (0.07, 0.05, 0.035, 0.02, 0.01, 0.005, 0.002)  # probabilita' rimaste oltre ciascun punto aggiunto


def _oltre(x, nu):
    """P(T > x) per una Student con nu gradi interi e x >= 0: serie esatta (Abramowitz e Stegun 26.7.3 e 26.7.4)."""
    a = math.atan(x / math.sqrt(nu))
    s, c2, somma, k = math.sin(a), math.cos(a) ** 2, 0.0, 0
    termine = math.cos(a) if nu % 2 else 1.0
    while 2 * k < nu - 1 - (nu % 2):
        somma += termine
        k += 1
        termine *= c2 * ((2 * k) / (2 * k + 1) if nu % 2 else (2 * k - 1) / (2 * k))
    dentro = (2 / math.pi) * (a + s * somma) if nu % 2 else s * somma
    return (1 - dentro) / 2


def _punto(q, nu):
    """Il punto x >= 0 con P(T > x) = q."""
    basso, alto = 0.0, 1.0
    while _oltre(alto, nu) > q:
        alto *= 2
    for _ in range(80):
        x = (basso + alto) / 2
        basso, alto = (x, alto) if _oltre(x, nu) > q else (basso, x)
    return (basso + alto) / 2


def _coda(distanza, aperto, ampiezza, nu, w):
    """Punti di una coda, misurati dal percentile 10 (o 90) verso il bordo, che sta a `distanza`.
    Torna [(scarto dal percentile, probabilita' rimasta oltre)], dal piu' vicino al piu' lontano."""
    t90 = _punto(0.1, nu)
    scala = w * ampiezza / t90
    al_bordo = _oltre(t90 + distanza / scala, nu)  # probabilita' oltre il bordo, se e' aperto
    if aperto:
        al_bordo = max(al_bordo, MINIMO)
    punti = []
    for q in PUNTI:
        s = q if aperto else al_bordo + q / 0.1 * (0.1 - al_bordo)  # bordo chiuso: coda troncata
        scarto = scala * (_punto(s, nu) - t90)
        if scarto < distanza * (1.0 if aperto else 0.97) and (not aperto or s > al_bordo + 2e-4):
            punti.append((scarto, q))
    if aperto:
        punti.append((distanza, al_bordo))
    return punti


def con_code(valori, basso, alto, aperto_sotto, aperto_sopra, zero=None, nu=None, w=None):
    """valori: i 6 valori ai percentili 10, 20, 40, 60, 80, 90. Torna [(percentile, valore)] con le code aggiunte."""
    nu, w = NU if nu is None else nu, W if w is None else w
    base = list(zip(ATTESI, valori))
    if zero is not None or len(valori) != 6 or alto <= basso or any(b <= a for a, b in zip(valori, valori[1:])):
        return base
    mediana = (valori[2] + valori[3]) / 2
    sotto, sopra = [], []
    if valori[0] > basso:
        sotto = [(p, valori[0] - d) for d, p in _coda(valori[0] - basso, aperto_sotto, mediana - valori[0], nu, w)][::-1]
    if valori[5] < alto:
        sopra = [(1 - p, valori[5] + d) for d, p in _coda(alto - valori[5], aperto_sopra, valori[5] - mediana, nu, w)]
    return sotto + base + sopra
