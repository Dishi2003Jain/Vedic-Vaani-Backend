"""Razorpay payments for the paid Detailed Report.

Flow: the browser asks for an order (price is fixed here, never taken from the browser), pays in
Razorpay Checkout, then sends back the payment ids. We check Razorpay's signature, confirm with
Razorpay that the order is paid, for the right amount and for this couple, and only then hand out
a signed access token. The detailed-report endpoint accepts nothing without that token.

Secrets are read from the environment only (backend/.env): RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET.
"""
import base64
import hashlib
import hmac
import json
import os
import time
from typing import Dict, Optional

import httpx

API = "https://api.razorpay.com/v1"
CURRENCY = "INR"
TOKEN_TTL_SECONDS = 7 * 24 * 3600


def price_paise() -> int:
    return int(os.environ.get("KUNDLI_PRICE_PAISE", "19900"))  # Rs 199


def key_id() -> str:
    return os.environ.get("RAZORPAY_KEY_ID", "")


def _secret() -> str:
    return os.environ.get("RAZORPAY_KEY_SECRET", "")


def enabled() -> bool:
    return bool(key_id() and _secret())


def fingerprint(*parts: Dict) -> str:
    """Stable id for 'this couple', so a payment cannot unlock a report for different people."""
    canon = json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canon.encode()).hexdigest()


def _request(method: str, path: str, **kw) -> Dict:
    try:
        resp = httpx.request(method, API + path, auth=(key_id(), _secret()), timeout=20, **kw)
    except httpx.HTTPError as e:
        raise RuntimeError("Could not reach the payment service (%s)" % type(e).__name__) from e
    if resp.status_code >= 400:
        raise RuntimeError("Payment service returned HTTP %d" % resp.status_code)
    return resp.json()


def create_order(fp: str) -> Dict:
    return _request("POST", "/orders", json={
        "amount": price_paise(),
        "currency": CURRENCY,
        "receipt": fp[:32],
        "notes": {"fp": fp},
    })


def fetch_order(order_id: str) -> Dict:
    return _request("GET", f"/orders/{order_id}")


def signature_ok(order_id: str, payment_id: str, signature: str) -> bool:
    expected = hmac.new(_secret().encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


def order_is_paid_for(order: Dict, fp: str) -> bool:
    return (
        order.get("status") == "paid"
        and order.get("amount") == price_paise()
        and order.get("currency") == CURRENCY
        and (order.get("notes") or {}).get("fp") == fp
    )


# ---- access tokens (stateless, HMAC-signed) -------------------------------
def _token_key() -> bytes:
    explicit = os.environ.get("KUNDLI_TOKEN_SECRET")
    return (explicit or "token:" + _secret()).encode()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def make_token(fp: str, order_id: str, now: Optional[float] = None) -> str:
    payload = _b64(json.dumps({"fp": fp, "o": order_id, "exp": int((now or time.time()) + TOKEN_TTL_SECONDS)}).encode())
    sig = _b64(hmac.new(_token_key(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def check_token(token: str, fp: str, now: Optional[float] = None) -> bool:
    if not enabled() or not token or "." not in token:
        return False
    payload, sig = token.rsplit(".", 1)
    expected = _b64(hmac.new(_token_key(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(expected, sig):
        return False
    try:
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except ValueError:
        return False
    return data.get("fp") == fp and data.get("exp", 0) >= (now or time.time())
