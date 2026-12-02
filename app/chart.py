"""Sidereal (Lahiri) chart computation using Swiss Ephemeris (Moshier mode, no data files needed)."""
from datetime import date, datetime, time, timezone
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

import swisseph as swe
from timezonefinder import TimezoneFinder

from .constants import NAKSHATRA_SPAN, NAKSHATRAS, SIGN_LORDS, SIGNS

_tf = TimezoneFinder()

PLANETS = {
    "Sun": swe.SUN,
    "Moon": swe.MOON,
    "Mars": swe.MARS,
    "Mercury": swe.MERCURY,
    "Jupiter": swe.JUPITER,
    "Venus": swe.VENUS,
    "Saturn": swe.SATURN,
    "Rahu": swe.MEAN_NODE,
}

_FLAGS = swe.FLG_MOSEPH | swe.FLG_SIDEREAL | swe.FLG_SPEED


def resolve_timezone(lat: float, lon: float, tz: Optional[str]) -> str:
    if tz:
        return tz
    found = _tf.timezone_at(lat=lat, lng=lon)
    if not found:
        raise ValueError("Could not determine timezone for the given coordinates")
    return found


def to_julian_day(d: date, t: time, tz_name: str) -> float:
    local = datetime.combine(d, t).replace(tzinfo=ZoneInfo(tz_name))
    utc = local.astimezone(timezone.utc)
    hour = utc.hour + utc.minute / 60 + utc.second / 3600
    return swe.julday(utc.year, utc.month, utc.day, hour)


def _describe(longitude: float) -> Dict:
    longitude %= 360
    sign_idx = int(longitude // 30)
    nak_idx = int(longitude // NAKSHATRA_SPAN)
    within_nak = longitude - nak_idx * NAKSHATRA_SPAN
    return {
        "longitude": round(longitude, 4),
        "sign": SIGNS[sign_idx],
        "sign_index": sign_idx,
        "sign_lord": SIGN_LORDS[sign_idx],
        "degree_in_sign": round(longitude - sign_idx * 30, 4),
        "nakshatra": NAKSHATRAS[nak_idx],
        "nakshatra_index": nak_idx,
        "pada": int(within_nak // (NAKSHATRA_SPAN / 4)) + 1,
    }


def compute_chart(d: date, t: time, lat: float, lon: float, tz: Optional[str] = None) -> Dict:
    tz_name = resolve_timezone(lat, lon, tz)
    jd = to_julian_day(d, t, tz_name)

    swe.set_sid_mode(swe.SIDM_LAHIRI)
    ayanamsa = swe.get_ayanamsa_ut(jd)

    # Ascendant (sidereal). Whole-sign houses counted from the ascendant's sign.
    _, ascmc = swe.houses_ex(jd, lat, lon, b"P", swe.FLG_SIDEREAL | swe.FLG_MOSEPH)
    asc = _describe(ascmc[0])
    asc_sign = asc["sign_index"]

    planets: Dict[str, Dict] = {}
    for name, pid in PLANETS.items():
        pos, _ = swe.calc_ut(jd, pid, _FLAGS)
        info = _describe(pos[0])
        info["retrograde"] = pos[3] < 0 or name == "Rahu"
        planets[name] = info
    ketu = _describe(planets["Rahu"]["longitude"] + 180)
    ketu["retrograde"] = True
    planets["Ketu"] = ketu

    for info in planets.values():
        info["house"] = (info["sign_index"] - asc_sign) % 12 + 1

    houses: List[Dict] = []
    for h in range(12):
        sign_idx = (asc_sign + h) % 12
        houses.append({
            "house": h + 1,
            "sign": SIGNS[sign_idx],
            "lord": SIGN_LORDS[sign_idx],
            "planets": [n for n, p in planets.items() if p["house"] == h + 1],
        })

    return {
        "timezone": tz_name,
        "julian_day": jd,
        "ayanamsa": round(ayanamsa, 4),
        "ascendant": asc,
        "planets": planets,
        "houses": houses,
    }
