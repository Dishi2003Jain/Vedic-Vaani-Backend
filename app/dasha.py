"""Vimshottari dasha (mahadasha + antardasha) from the Moon's sidereal longitude."""
from datetime import datetime, timedelta
from typing import Dict, List

from .constants import DASHA_ORDER, DASHA_YEARS, DAYS_PER_YEAR, NAKSHATRA_SPAN


def _add_years(start: datetime, years: float) -> datetime:
    return start + timedelta(days=years * DAYS_PER_YEAR)


def vimshottari(moon_longitude: float, birth: datetime, years: int = 120) -> List[Dict]:
    """Return mahadashas (each with antardashas) covering `years` from birth."""
    nak_idx = int(moon_longitude // NAKSHATRA_SPAN)
    elapsed_fraction = (moon_longitude % NAKSHATRA_SPAN) / NAKSHATRA_SPAN
    start_idx = nak_idx % 9

    result: List[Dict] = []
    cursor = birth
    end_limit = _add_years(birth, years)
    i = 0
    while cursor < end_limit:
        lord = DASHA_ORDER[(start_idx + i) % 9]
        full = DASHA_YEARS[lord]
        # Only the first dasha is partial (balance at birth); its antardashas are
        # computed on the full period, then clipped to what remains after birth.
        length = full * (1 - elapsed_fraction) if i == 0 else full
        md_start_virtual = _add_years(cursor, -(full - length)) if i == 0 else cursor
        md_end = _add_years(cursor, length)

        antars = []
        a_cursor = md_start_virtual
        a_start_idx = DASHA_ORDER.index(lord)
        for j in range(9):
            a_lord = DASHA_ORDER[(a_start_idx + j) % 9]
            a_len = full * DASHA_YEARS[a_lord] / 120
            a_end = _add_years(a_cursor, a_len)
            if a_end > cursor:
                antars.append({
                    "lord": a_lord,
                    "start": max(a_cursor, cursor).date().isoformat(),
                    "end": a_end.date().isoformat(),
                })
            a_cursor = a_end

        result.append({
            "lord": lord,
            "start": cursor.date().isoformat(),
            "end": md_end.date().isoformat(),
            "years": round(length, 2),
            "antardashas": antars,
        })
        cursor = md_end
        i += 1
    return result
