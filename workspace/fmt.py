"""Consistent number formatting for display (no calculations)."""


def money(x, digits=2):
    return 'n/a' if x is None else f'{x:,.{digits}f}'


def pct(x, digits=1):
    return 'n/a' if x is None else f'{100 * x:.{digits}f}%'


def pp(x, digits=1):
    return 'n/a' if x is None else f'{100 * x:+.{digits}f} pp'


def signed(x, digits=2):
    return 'n/a' if x is None else f'{x:+,.{digits}f}'


def by_unit(x, unit, difference=False):
    if unit == '%':
        return pct(x)
    if unit == 'pp':
        return pp(x)
    return signed(x) if difference else money(x)


def short(fp, n=12):
    return (fp or '')[:n]
