from datetime import date, time
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app import reports
from app.chart import compute_chart
from app.dasha import vimshottari
from app.main import app
from app.transits import year_transits

BIRTH = {"name": "Asha", "date": "1995-03-14", "time": "08:30:00", "lat": 28.61, "lon": 77.20}


def _chart():
    c = compute_chart(date(1995, 3, 14), time(8, 30), 28.61, 77.20)
    from datetime import datetime
    c["dasha"] = vimshottari(c["planets"]["Moon"]["longitude"], datetime(1995, 3, 14, 8, 30))
    return c


def test_transits_shape_and_saturn():
    c = _chart()
    t = year_transits(2026, c["ascendant"]["sign_index"], c["planets"]["Moon"]["sign_index"])
    assert len(t["checkpoints"]) == 5
    # Saturn was in Pisces/Aries through 2026 (Lahiri)
    assert t["checkpoints"][0]["planets"]["Saturn"]["sign"] in ("Pisces", "Aries")
    for cp in t["checkpoints"]:
        assert 1 <= cp["planets"]["Jupiter"]["house_from_moon"] <= 12


def test_payload_filters_dashas_to_year():
    c = _chart()
    t = year_transits(2026, 0, 0)
    p = reports.forecast_payload("Asha", c, t, 2026)
    assert 1 <= len(p["dashas"]) <= 2
    for md in p["dashas"]:
        assert md["start"] <= "2026-12-31" and md["end"] >= "2026-01-01"
        assert md["antardashas_in_year"]
    assert set(p["natal"]["planets"]) >= {"Sun", "Moon", "Rahu", "Ketu"}


def _fake_response(text="# Report", stop="end_turn"):
    block = MagicMock(type="text", text=text)
    return MagicMock(content=[block], stop_reason=stop)


def test_forecast_endpoint_calls_model_with_data():
    client = TestClient(app)
    with patch.object(reports, "_client") as mk:
        mk.return_value.messages.create.return_value = _fake_response("# Forecast")
        r = client.post("/api/report/forecast", json={"birth": BIRTH, "year": 2026, "lang": "hi"})
    assert r.status_code == 200 and r.json()["report_markdown"] == "# Forecast"
    kwargs = mk.return_value.messages.create.call_args.kwargs
    assert kwargs["model"] == reports.MODEL
    assert "Hindi" in kwargs["messages"][0]["content"]
    assert "<chart_data>" in kwargs["messages"][0]["content"]
    assert "Asha" in kwargs["messages"][0]["content"]


def test_match_report_endpoint():
    client = TestClient(app)
    with patch.object(reports, "_client") as mk:
        mk.return_value.messages.create.return_value = _fake_response("# Match")
        r = client.post("/api/report/match", json={"bride": BIRTH, "groom": {**BIRTH, "date": "1992-11-02"}})
    assert r.status_code == 200
    assert r.json()["report_markdown"] == "# Match" and r.json()["match"]["max"] == 36


def test_refusal_and_missing_credentials():
    client = TestClient(app)
    with patch.object(reports, "_client") as mk:
        mk.return_value.messages.create.return_value = _fake_response("", stop="refusal")
        assert client.post("/api/report/forecast", json={"birth": BIRTH, "year": 2026}).status_code == 502
        mk.return_value.messages.create.side_effect = TypeError("Could not resolve authentication method")
        assert client.post("/api/report/forecast", json={"birth": BIRTH, "year": 2026}).status_code == 503


def test_bad_lang_rejected():
    r = TestClient(app).post("/api/report/forecast", json={"birth": BIRTH, "lang": "fr"})
    assert r.status_code == 422
