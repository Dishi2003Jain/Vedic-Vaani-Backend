from datetime import date, datetime, time

from app.chart import compute_chart
from app.dasha import vimshottari
from app.matching import _NAK_YONI, _YONI_TABLE, _YONIS, _nadi, match


def test_ayanamsa_and_sun_j2000():
    c = compute_chart(date(2000, 1, 1), time(17, 30), 28.6139, 77.2090, "Asia/Kolkata")  # 12:00 UTC
    assert abs(c["ayanamsa"] - 23.857) < 0.01
    assert c["planets"]["Sun"]["sign"] == "Sagittarius"
    assert 255 < c["planets"]["Sun"]["longitude"] < 258


def test_known_chart_modi():
    c = compute_chart(date(1950, 9, 17), time(11, 0), 23.78, 72.63, "Asia/Kolkata")
    assert c["planets"]["Sun"]["sign"] == "Virgo"
    assert c["planets"]["Moon"]["sign"] == "Scorpio"
    assert c["planets"]["Moon"]["nakshatra"] == "Anuradha"
    assert c["ascendant"]["sign"] == "Scorpio"


def test_rahu_ketu_opposite():
    c = compute_chart(date(1990, 5, 5), time(6, 15), 19.07, 72.87)
    assert c["timezone"] == "Asia/Kolkata"
    diff = abs(c["planets"]["Rahu"]["longitude"] - c["planets"]["Ketu"]["longitude"])
    assert abs(diff - 180) < 1e-3
    assert sum(len(h["planets"]) for h in c["houses"]) == 9


def test_yoni_table_symmetric():
    for i in range(14):
        assert _YONI_TABLE[i][i] == 4
        for j in range(14):
            assert _YONI_TABLE[i][j] == _YONI_TABLE[j][i]
    assert len(_NAK_YONI) == 27 and set(_NAK_YONI) == set(_YONIS)


def test_nadi_each_has_nine():
    from collections import Counter
    assert set(Counter(_nadi(i) for i in range(27)).values()) == {9}


def test_dasha_balance_and_continuity():
    # Moon at start of Ashwini -> full Ketu dasha (7y) first
    d = vimshottari(0.0, datetime(2000, 1, 1))
    assert d[0]["lord"] == "Ketu" and abs(d[0]["years"] - 7) < 1e-6
    assert [x["lord"] for x in d[:3]] == ["Ketu", "Venus", "Sun"]
    # Moon halfway through Bharani (Venus) -> half of 20y left
    d = vimshottari(13.3333 + 6.6667, datetime(2000, 1, 1))
    assert d[0]["lord"] == "Venus" and abs(d[0]["years"] - 10) < 0.01
    # antardashas of the partial dasha start at birth and chain without gaps
    a = d[0]["antardashas"]
    assert a[0]["start"] == "2000-01-01"
    for x, y in zip(a, a[1:]):
        assert x["end"] == y["start"]
    assert a[-1]["end"] == d[0]["end"]


def test_match_same_chart_max_except_nadi():
    moon = {"sign_index": 7, "nakshatra_index": 16}
    r = match(moon, moon)
    scores = {k["name"]: k["score"] for k in r["kootas"]}
    assert scores["Nadi"] == 0 and r["doshas"]["nadi_dosha"]
    assert r["total"] == 28  # 36 - 8 for nadi
    assert r["max"] == 36


def test_match_range():
    for bs in range(12):
        for gs in range(12):
            r = match({"sign_index": bs, "nakshatra_index": (bs * 2) % 27},
                      {"sign_index": gs, "nakshatra_index": (gs * 5 + 1) % 27})
            assert 0 <= r["total"] <= 36
