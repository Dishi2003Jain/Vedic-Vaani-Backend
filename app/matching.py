"""Ashtakoot (36 guna) kundli matching, based on Moon sign and nakshatra.

Several kootas (Vashya, Gana, Yoni) have slightly different score tables across
traditions; the tables below follow the most widely used North-Indian convention.
"""
from typing import Dict

from .constants import NAKSHATRAS, SIGN_LORDS, SIGNS

# ---- Varna (max 1) -------------------------------------------------------
_VARNA_RANK = {"Brahmin": 3, "Kshatriya": 2, "Vaishya": 1, "Shudra": 0}
_SIGN_VARNA = [
    "Kshatriya", "Vaishya", "Shudra", "Brahmin", "Kshatriya", "Vaishya",
    "Shudra", "Brahmin", "Kshatriya", "Vaishya", "Shudra", "Brahmin",
]

# ---- Vashya (max 2) ------------------------------------------------------
_VASHYA_GROUPS = ["Chatushpada", "Manava", "Jalachara", "Vanachara", "Keeta"]
_SIGN_VASHYA = [
    "Chatushpada", "Chatushpada", "Manava", "Jalachara", "Vanachara", "Manava",
    "Manava", "Keeta", "Manava", "Chatushpada", "Manava", "Jalachara",
]
# rows: groom, cols: bride
_VASHYA_TABLE = [
    [2, 1, 1, 0.5, 1],
    [1, 2, 0.5, 0, 1],
    [1, 0.5, 2, 1, 1],
    [0, 0, 0, 2, 0],
    [1, 1, 1, 0, 2],
]

# ---- Yoni (max 4) --------------------------------------------------------
_YONIS = ["Horse", "Elephant", "Sheep", "Serpent", "Dog", "Cat", "Rat",
          "Cow", "Buffalo", "Tiger", "Deer", "Monkey", "Mongoose", "Lion"]
_NAK_YONI = [
    "Horse", "Elephant", "Sheep", "Serpent", "Serpent", "Dog", "Cat", "Sheep", "Cat",
    "Rat", "Rat", "Cow", "Buffalo", "Tiger", "Buffalo", "Tiger", "Deer", "Deer",
    "Dog", "Monkey", "Mongoose", "Monkey", "Lion", "Horse", "Lion", "Cow", "Elephant",
]
_YONI_TABLE = [
    [4, 2, 2, 3, 2, 2, 2, 1, 0, 1, 3, 3, 2, 1],
    [2, 4, 3, 3, 2, 2, 2, 2, 3, 1, 2, 3, 2, 0],
    [2, 3, 4, 2, 1, 2, 1, 3, 3, 1, 2, 0, 3, 1],
    [3, 3, 2, 4, 2, 1, 1, 1, 1, 2, 2, 2, 0, 2],
    [2, 2, 1, 2, 4, 2, 1, 2, 2, 1, 0, 2, 1, 1],
    [2, 2, 2, 1, 2, 4, 0, 2, 2, 1, 3, 3, 2, 1],
    [2, 2, 1, 1, 1, 0, 4, 2, 2, 2, 2, 2, 1, 2],
    [1, 2, 3, 1, 2, 2, 2, 4, 3, 0, 3, 2, 2, 1],
    [0, 3, 3, 1, 2, 2, 2, 3, 4, 1, 2, 2, 2, 1],
    [1, 1, 1, 2, 1, 1, 2, 0, 1, 4, 1, 1, 2, 1],
    [3, 2, 2, 2, 0, 3, 2, 3, 2, 1, 4, 2, 2, 1],
    [3, 3, 0, 2, 2, 3, 2, 2, 2, 1, 2, 4, 3, 2],
    [2, 2, 3, 0, 1, 2, 1, 2, 2, 2, 2, 3, 4, 2],
    [1, 0, 1, 2, 1, 1, 2, 1, 1, 1, 1, 2, 2, 4],
]

# ---- Graha Maitri (max 5) ------------------------------------------------
_FRIENDS = {
    "Sun": {"Moon", "Mars", "Jupiter"},
    "Moon": {"Sun", "Mercury"},
    "Mars": {"Sun", "Moon", "Jupiter"},
    "Mercury": {"Sun", "Venus"},
    "Jupiter": {"Sun", "Moon", "Mars"},
    "Venus": {"Mercury", "Saturn"},
    "Saturn": {"Mercury", "Venus"},
}
_ENEMIES = {
    "Sun": {"Venus", "Saturn"},
    "Moon": set(),
    "Mars": {"Mercury"},
    "Mercury": {"Moon"},
    "Jupiter": {"Mercury", "Venus"},
    "Venus": {"Sun", "Moon"},
    "Saturn": {"Sun", "Moon", "Mars"},
}

# ---- Gana (max 6) --------------------------------------------------------
_DEVA = {0, 4, 6, 7, 12, 14, 16, 21, 26}
_RAKSHASA = {2, 8, 9, 13, 15, 17, 18, 22, 23}


def _gana(nak: int) -> str:
    if nak in _DEVA:
        return "Deva"
    if nak in _RAKSHASA:
        return "Rakshasa"
    return "Manushya"


_GANA_SCORE = {  # (groom, bride)
    ("Deva", "Deva"): 6, ("Manushya", "Manushya"): 6, ("Rakshasa", "Rakshasa"): 6,
    ("Deva", "Manushya"): 6, ("Manushya", "Deva"): 5,
    ("Deva", "Rakshasa"): 1, ("Rakshasa", "Deva"): 0,
    ("Manushya", "Rakshasa"): 0, ("Rakshasa", "Manushya"): 0,
}

# ---- Nadi (max 8) --------------------------------------------------------
_NADIS = ["Adi", "Madhya", "Antya", "Antya", "Madhya", "Adi"]  # nakshatra index % 6


def _nadi(nak: int) -> str:
    return _NADIS[nak % 6]


# ---- Koota scorers -------------------------------------------------------
def _graha_maitri(lord_a: str, lord_b: str) -> float:
    if lord_a == lord_b:
        return 5

    def rel(x: str, y: str) -> str:
        if y in _FRIENDS[x]:
            return "F"
        if y in _ENEMIES[x]:
            return "E"
        return "N"

    pair = "".join(sorted(rel(lord_a, lord_b) + rel(lord_b, lord_a)))
    return {"FF": 5, "FN": 4, "NN": 3, "EF": 1, "EN": 0.5, "EE": 0}[pair]


def _tara(bride_nak: int, groom_nak: int) -> float:
    def bad(frm: int, to: int) -> bool:
        count = (to - frm) % 27 + 1
        return count % 9 in (3, 5, 7)

    bad_count = int(bad(bride_nak, groom_nak)) + int(bad(groom_nak, bride_nak))
    return {0: 3, 1: 1.5, 2: 0}[bad_count]


def _bhakoot(bride_sign: int, groom_sign: int) -> float:
    d = (groom_sign - bride_sign) % 12 + 1
    return 0 if d in (2, 12, 5, 9, 6, 8) else 7


def match(bride_moon: Dict, groom_moon: Dict) -> Dict:
    """Each arg needs `sign_index` and `nakshatra_index` (the Moon's placement)."""
    bs, gs = bride_moon["sign_index"], groom_moon["sign_index"]
    bn, gn = bride_moon["nakshatra_index"], groom_moon["nakshatra_index"]

    varna = 1 if _VARNA_RANK[_SIGN_VARNA[gs]] >= _VARNA_RANK[_SIGN_VARNA[bs]] else 0
    gv, bv = _SIGN_VASHYA[gs], _SIGN_VASHYA[bs]
    vashya = _VASHYA_TABLE[_VASHYA_GROUPS.index(gv)][_VASHYA_GROUPS.index(bv)]
    tara = _tara(bn, gn)
    gy, by = _NAK_YONI[gn], _NAK_YONI[bn]
    yoni = _YONI_TABLE[_YONIS.index(gy)][_YONIS.index(by)]
    maitri = _graha_maitri(SIGN_LORDS[bs], SIGN_LORDS[gs])
    gg, bg = _gana(gn), _gana(bn)
    gana = _GANA_SCORE[(gg, bg)]
    bhakoot = _bhakoot(bs, gs)
    gnadi, bnadi = _nadi(gn), _nadi(bn)
    nadi = 0 if gnadi == bnadi else 8

    kootas = [
        {"name": "Varna", "max": 1, "score": varna, "detail": f"{_SIGN_VARNA[gs]} / {_SIGN_VARNA[bs]}"},
        {"name": "Vashya", "max": 2, "score": vashya, "detail": f"{gv} / {bv}"},
        {"name": "Tara", "max": 3, "score": tara, "detail": f"{NAKSHATRAS[gn]} / {NAKSHATRAS[bn]}"},
        {"name": "Yoni", "max": 4, "score": yoni, "detail": f"{gy} / {by}"},
        {"name": "Graha Maitri", "max": 5, "score": maitri, "detail": f"{SIGN_LORDS[gs]} / {SIGN_LORDS[bs]}"},
        {"name": "Gana", "max": 6, "score": gana, "detail": f"{gg} / {bg}"},
        {"name": "Bhakoot", "max": 7, "score": bhakoot, "detail": f"{SIGNS[gs]} / {SIGNS[bs]}"},
        {"name": "Nadi", "max": 8, "score": nadi, "detail": f"{gnadi} / {bnadi}"},
    ]
    total = sum(k["score"] for k in kootas)
    if total >= 31:
        verdict = "Excellent match"
    elif total >= 25:
        verdict = "Very good match"
    elif total >= 18:
        verdict = "Acceptable match"
    else:
        verdict = "Not recommended without further analysis"

    return {
        "total": total,
        "max": 36,
        "verdict": verdict,
        "kootas": kootas,
        "doshas": {
            "nadi_dosha": nadi == 0,
            "bhakoot_dosha": bhakoot == 0,
            "gana_dosha": gana == 0,
        },
    }
