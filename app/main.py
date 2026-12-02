import os
import time as _time
from datetime import date, datetime, time
from itertools import chain
from typing import Optional

import anthropic
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .chart import compute_chart
from .dasha import vimshottari
from .matching import match
from . import payments, reports
from .transits import year_transits

app = FastAPI(title="Kundli API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("KUNDLI_ORIGINS", "http://localhost:3000,http://localhost:3001").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


class BirthInput(BaseModel):
    name: Optional[str] = None
    date: date
    time: time
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    tz: Optional[str] = Field(None, description="IANA timezone, e.g. Asia/Kolkata. Derived from lat/lon if omitted.")
    timeUnknown: bool = False  # chart was cast for noon; only used to tell the report writer


class MatchInput(BaseModel):
    bride: BirthInput
    groom: BirthInput


class ForecastInput(BaseModel):
    birth: BirthInput
    year: int = Field(default_factory=lambda: date.today().year, ge=1900, le=2100)
    lang: str = Field("en", pattern="^(en|hi)$")


class MatchReportInput(MatchInput):
    lang: str = Field("en", pattern="^(en|hi)$")


class VerifyInput(MatchInput):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


def _kundli(b: BirthInput) -> dict:
    try:
        chart = compute_chart(b.date, b.time, b.lat, b.lon, b.tz)
    except Exception as e:  # bad tz name, unresolved location, etc.
        raise HTTPException(status_code=422, detail=str(e))
    birth_local = datetime.combine(b.date, b.time)
    chart["dasha"] = vimshottari(chart["planets"]["Moon"]["longitude"], birth_local)
    return chart


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/api/kundli")
def kundli(b: BirthInput):
    return _kundli(b)


@app.post("/api/match")
def kundli_match(m: MatchInput):
    bride = _kundli(m.bride)
    groom = _kundli(m.groom)
    result = match(bride["planets"]["Moon"], groom["planets"]["Moon"])
    result["bride_moon"] = {k: bride["planets"]["Moon"][k] for k in ("sign", "nakshatra", "pada")}
    result["groom_moon"] = {k: groom["planets"]["Moon"][k] for k in ("sign", "nakshatra", "pada")}
    return result


def _llm(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except TypeError as e:  # anthropic client raises TypeError when no credentials are configured
        raise HTTPException(status_code=503, detail="Report service is not configured. Set GEMINI_API_KEY (free) or ANTHROPIC_API_KEY, then restart the backend.") from e
    except anthropic.APIError as e:
        raise HTTPException(status_code=502, detail="Report generation failed upstream: %s" % type(e).__name__) from e
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e


# NOTE: report endpoints cost money per call; gate them behind payment before going live.
@app.post("/api/report/forecast")
def report_forecast(f: ForecastInput):
    chart = _kundli(f.birth)
    transits = year_transits(f.year, chart["ascendant"]["sign_index"], chart["planets"]["Moon"]["sign_index"])
    text = _llm(reports.generate_forecast, f.birth.name, chart, transits, f.year, f.lang)
    return {"year": f.year, "lang": f.lang, "report_markdown": text}


@app.post("/api/report/match")
def report_match(m: MatchReportInput):
    result = kundli_match(m)
    text = _llm(reports.generate_match_report, m.bride.name, m.groom.name, result, m.lang)
    return {"lang": m.lang, "match": result, "report_markdown": text}


@app.post("/api/report/match/stream")
def report_match_stream(m: MatchReportInput):
    """Same report, sent as plain text while it is being written so the page can show progress."""
    result = kundli_match(m)
    gen = reports.stream_match_report(m.bride.name, m.groom.name, result, m.lang)
    # Pull the first chunk now so configuration/upstream errors become proper HTTP errors.
    first = _llm(next, gen, "")
    if not first:
        raise HTTPException(status_code=502, detail="The report service returned no text")
    return StreamingResponse(
        chain([first], gen),
        media_type="text/plain; charset=utf-8",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---- paid Detailed Report -------------------------------------------------
def _couple_fp(m: MatchInput) -> str:
    keep = lambda b: {k: getattr(b, k) for k in ("name", "date", "time", "lat", "lon", "tz")}
    return payments.fingerprint(keep(m.bride), keep(m.groom))


def _pay(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e


def _require_payments():
    if not payments.enabled():
        raise HTTPException(status_code=503, detail="Online payment is not set up on this server yet.")


@app.get("/api/pay/config")
def pay_config():
    return {
        "enabled": payments.enabled(),
        "key_id": payments.key_id() if payments.enabled() else "",
        "amount": payments.price_paise(),
        "currency": payments.CURRENCY,
    }


@app.post("/api/pay/order")
def pay_order(m: MatchInput):
    _require_payments()
    order = _pay(payments.create_order, _couple_fp(m))
    return {"order_id": order["id"], "amount": order["amount"], "currency": order["currency"], "key_id": payments.key_id()}


@app.post("/api/pay/verify")
def pay_verify(v: VerifyInput):
    _require_payments()
    if not payments.signature_ok(v.razorpay_order_id, v.razorpay_payment_id, v.razorpay_signature):
        raise HTTPException(status_code=400, detail="Payment could not be verified.")
    fp = _couple_fp(v)
    # Confirm with Razorpay that this order is paid, for our price, and for this exact couple.
    for attempt in range(3):
        order = _pay(payments.fetch_order, v.razorpay_order_id)
        if payments.order_is_paid_for(order, fp):
            return {"access_token": payments.make_token(fp, v.razorpay_order_id)}
        if order.get("status") != "attempted":
            break
        _time.sleep(1)  # the order can briefly lag behind the checkout callback
    raise HTTPException(status_code=402, detail="We could not confirm this payment for these birth details.")


@app.post("/api/report/detailed/stream")
def report_detailed_stream(m: MatchReportInput, x_access_token: str = Header(default="")):
    if not payments.check_token(x_access_token, _couple_fp(m)):
        raise HTTPException(status_code=402, detail="The Detailed Report is unlocked after payment.")
    bride, groom = _kundli(m.bride), _kundli(m.groom)
    result = match(bride["planets"]["Moon"], groom["planets"]["Moon"])
    result["bride_moon"] = {k: bride["planets"]["Moon"][k] for k in ("sign", "nakshatra", "pada")}
    result["groom_moon"] = {k: groom["planets"]["Moon"][k] for k in ("sign", "nakshatra", "pada")}
    gen = reports.stream_detailed_report(
        m.bride.name, m.groom.name, result, bride, groom, date.today().isoformat(), m.lang,
        {"the bride": m.bride.timeUnknown, "the groom": m.groom.timeUnknown},
    )
    first = _llm(next, gen, "")
    if not first:
        raise HTTPException(status_code=502, detail="The report service returned no text")
    return StreamingResponse(
        chain([first], gen),
        media_type="text/plain; charset=utf-8",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
