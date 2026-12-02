"""Slow-planet transits over a calendar year, relative to the natal chart."""
from typing import Dict, List

import swisseph as swe

from .chart import PLANETS
from .constants import SIGNS

_SLOW = ["Jupiter", "Saturn", "Rahu", "Ketu"]
_FLAGS = swe.FLG_MOSEPH | swe.FLG_SIDEREAL
_CHECKPOINTS = [(1, 1), (4, 1), (7, 1), (10, 1), (12, 31)]


def _sign_index(jd: float, planet: str) -> int:
    swe.set_sid_mode(swe.SIDM_LAHIRI)
    if planet == "Ketu":
        lon = (swe.calc_ut(jd, PLANETS["Rahu"], _FLAGS)[0][0] + 180) % 360
    else:
        lon = swe.calc_ut(jd, PLANETS[planet], _FLAGS)[0][0]
    return int(lon // 30)


def year_transits(year: int, lagna_sign: int, moon_sign: int) -> Dict:
    """Sign of Jupiter/Saturn/Rahu/Ketu at quarterly checkpoints, with house from
    lagna and from Moon, plus a Sade Sati check (Saturn 12th/1st/2nd from Moon sign)."""
    checkpoints: List[Dict] = []
    for month, day in _CHECKPOINTS:
        jd = swe.julday(year, month, day, 12.0)
        row = {"date": f"{year}-{month:02d}-{day:02d}", "planets": {}}
        for p in _SLOW:
            s = _sign_index(jd, p)
            row["planets"][p] = {
                "sign": SIGNS[s],
                "house_from_lagna": (s - lagna_sign) % 12 + 1,
                "house_from_moon": (s - moon_sign) % 12 + 1,
            }
        checkpoints.append(row)

    sade_sati = [
        c["planets"]["Saturn"]["house_from_moon"] in (12, 1, 2) for c in checkpoints
    ]
    return {
        "year": year,
        "checkpoints": checkpoints,
        "sade_sati_at_checkpoints": sade_sati,
        "sade_sati_during_year": any(sade_sati),
    }
