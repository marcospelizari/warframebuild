"""Secondary Enervate's average final critical chance (AFCC): +10% absolute crit chance per
hit, reset after 6 Big Critical Hits, averaged over many shots (saved Secondary_Enervate,
Notes: the AFCC cases, exact from 140% modded crit chance, within 0.1% below; derived for
hitscan weapons with no multishot)."""


def average_final(modded: float) -> float:
    """AFCC as a fraction, from the modded critical chance `modded` as a fraction."""
    x = modded * 100
    if x < 110:
        out = 102.45 + 0.5 * x
    elif x < 140:
        out = 128.8 - 0.0075 * x + 0.00244 * x**2
    elif x < 150:
        out = 77.5 + 0.7 * x
    elif x < 160:
        out = 70 + 0.75 * x
    elif x < 170:
        out = 62 + 0.8 * x
    elif x < 180:
        out = 53.5 + 0.85 * x
    elif x < 190:
        out = 44.5 + 0.9 * x
    elif x < 200:
        out = 35 + 0.95 * x
    else:
        out = 25 + x
    return out / 100
