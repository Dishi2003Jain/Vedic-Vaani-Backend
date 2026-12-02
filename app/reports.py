"""LLM-written interpretation on top of the deterministic chart data.

The model never computes positions: it receives the computed chart as JSON and only
writes the narrative. Model and effort are configurable via KUNDLI_MODEL / KUNDLI_EFFORT.
"""
import hashlib
import json
import logging
import os
import time
from collections import OrderedDict
from typing import Dict, Iterator, Optional

import anthropic
import httpx

MODEL = os.environ.get("KUNDLI_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("KUNDLI_EFFORT", "medium")

# Shorter reports are written faster. Override with e.g. KUNDLI_REPORT_WORDS="900-1300" for the long version.
REPORT_WORDS = os.environ.get("KUNDLI_REPORT_WORDS", "550-750")
DETAILED_WORDS = os.environ.get("KUNDLI_DETAILED_WORDS", "1500-2000")
log = logging.getLogger("uvicorn.error")

GEMINI_MODEL = os.environ.get("KUNDLI_GEMINI_MODEL", "gemini-flash-latest")

LANGUAGES = {"en": "English", "hi": "Hindi (Devanagari script)"}

_SYSTEM_TEMPLATE = """You are an experienced Vedic (Jyotish) astrologer writing a personalised report for a client.

Rules:
- Use ONLY the chart data supplied in the user message. Never invent or recalculate planetary positions, dashas or scores; if something is not in the data, do not mention it.
- Write in a warm, clear, respectful voice for an ordinary reader. Briefly explain any Sanskrit term the first time you use it.
- Frame everything as tendencies and favourable or challenging periods, not certainties. Never predict death, serious illness, accidents or specific financial outcomes, and never guarantee anything.
- For health, money, legal or relationship decisions, remind the reader once, gently, that astrology is guidance and not a substitute for professional advice.
- Do not use fear-based language or recommend expensive remedies, gemstones or rituals. Simple, low-cost suggestions (a mantra, charity, routine) are fine.
- Format in Markdown with the section headings requested. Length: about {words} words, so keep every section tight."""

SYSTEM = _SYSTEM_TEMPLATE.replace("{words}", REPORT_WORDS)
SYSTEM_DETAILED = _SYSTEM_TEMPLATE.replace("{words}", DETAILED_WORDS)

FORECAST_TASK = """Write the {year} yearly forecast for {name}.

Sections: 1. Overview of the year  2. Career and finances  3. Relationships and family  4. Health and wellbeing (general only)  5. Key periods (use the dasha/antardasha dates and the Jupiter/Saturn transit data)  6. Simple suggestions.

If sade_sati_during_year is true, address it calmly and proportionately.

Write the report in {language}."""

MATCH_TASK = """Write a kundli-matching (Ashtakoot) report for the couple below.

Sections: 1. Summary of the match (score and verdict)  2. Koota-by-koota explanation in plain language  3. Doshas found (Nadi, Bhakoot, Gana) and how seriously to take them, including common cancellation considerations  4. Strengths of the pairing  5. Areas that need care  6. Closing guidance.

Explain each koota in one or two plain sentences, not a paragraph.

Remind the reader that a full decision should also consider the complete charts, compatibility of values and the couple's own judgement.

Write the report in {language}."""


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


def _prompt(task: str, data: Dict) -> str:
    return f"{task}\n\n<chart_data>\n{json.dumps(data, ensure_ascii=False, indent=1)}\n</chart_data>"


def _complete_gemini(task: str, data: Dict) -> str:
    """Free-tier friendly provider. Used when GEMINI_API_KEY is set; the key is read from the environment only."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    try:
        resp = httpx.post(
            url,
            headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
            json={
                "systemInstruction": {"parts": [{"text": SYSTEM}]},
                "contents": [{"role": "user", "parts": [{"text": _prompt(task, data)}]}],
                "generationConfig": {"maxOutputTokens": 8192},
            },
            timeout=120,
        )
    except httpx.HTTPError as e:
        raise RuntimeError("Could not reach the report service (%s)" % type(e).__name__) from e
    if resp.status_code != 200:
        raise RuntimeError("Report service returned HTTP %d" % resp.status_code)
    body = resp.json()
    parts = (body.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts).strip()
    if not text:
        raise RuntimeError("The model returned no text")
    return text


def _complete(task: str, data: Dict) -> str:
    if os.environ.get("GEMINI_API_KEY"):
        return _complete_gemini(task, data)
    resp = _client().messages.create(
        model=MODEL,
        max_tokens=16000,
        thinking={"type": "adaptive"},
        output_config={"effort": EFFORT},
        system=SYSTEM,
        messages=[{
            "role": "user",
            "content": _prompt(task, data),
        }],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("The model declined to write this report")
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    if not text:
        raise RuntimeError("The model returned no text (stop_reason=%s)" % resp.stop_reason)
    return text


def _gemini_body(task: str, data: Dict, thinking_off: bool, system: str = SYSTEM) -> Dict:
    cfg: Dict = {"maxOutputTokens": 16000}
    if thinking_off:
        cfg["thinkingConfig"] = {"thinkingBudget": 0}  # faster: skip the hidden reasoning step
    return {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": _prompt(task, data)}]}],
        "generationConfig": cfg,
    }


def _stream_gemini(task: str, data: Dict, system: str = SYSTEM) -> Iterator[str]:
    """Yield the report text as Gemini produces it (server-sent events)."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:streamGenerateContent?alt=sse"
    headers = {"x-goog-api-key": os.environ["GEMINI_API_KEY"]}
    # Some models reject thinkingBudget=0; if so, retry once without it.
    for thinking_off in (True, False):
        try:
            with httpx.Client(timeout=httpx.Timeout(120.0)) as client:
                with client.stream("POST", url, headers=headers, json=_gemini_body(task, data, thinking_off, system)) as resp:
                    if resp.status_code == 400 and thinking_off:
                        continue
                    if resp.status_code != 200:
                        raise RuntimeError("Report service returned HTTP %d" % resp.status_code)
                    for line in resp.iter_lines():
                        if not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if not payload:
                            continue
                        parts = (json.loads(payload).get("candidates") or [{}])[0].get("content", {}).get("parts", [])
                        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                        if text:
                            yield text
                    return
        except httpx.HTTPError as e:
            raise RuntimeError("Could not reach the report service (%s)" % type(e).__name__) from e


def _stream_claude(task: str, data: Dict, system: str = SYSTEM) -> Iterator[str]:
    with _client().messages.stream(
        model=MODEL,
        max_tokens=16000,
        thinking={"type": "adaptive"},
        output_config={"effort": EFFORT},
        system=system,
        messages=[{"role": "user", "content": _prompt(task, data)}],
    ) as stream:
        for text in stream.text_stream:
            yield text


_CACHE: "OrderedDict[str, str]" = OrderedDict()
_CACHE_MAX = 50


def _cached_stream(task: str, data: Dict, producer, system: str = SYSTEM) -> Iterator[str]:
    """Replay a report we already wrote instantly; otherwise stream it and remember it."""
    provider = "gemini:" + GEMINI_MODEL if os.environ.get("GEMINI_API_KEY") else "claude:" + MODEL
    key = hashlib.sha256(json.dumps([provider, system, task, data], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if key in _CACHE:
        _CACHE.move_to_end(key)
        log.info("report: served from cache")
        text = _CACHE[key]
        for i in range(0, len(text), 200):
            yield text[i:i + 200]
        return
    start, first_at, parts = time.perf_counter(), None, []
    for chunk in producer(task, data, system):
        if first_at is None:
            first_at = time.perf_counter() - start
        parts.append(chunk)
        yield chunk
    total = time.perf_counter() - start
    text = "".join(parts)
    log.info("report: %s first text after %.1fs, finished in %.1fs, %d words", provider, first_at or 0, total, len(text.split()))
    if text:
        _CACHE[key] = text
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)


def stream_match_report(bride_name: Optional[str], groom_name: Optional[str], result: Dict, lang: str = "en") -> Iterator[str]:
    task = MATCH_TASK.format(language=LANGUAGES[lang])
    data = {"bride": bride_name or "the bride", "groom": groom_name or "the groom", "match": result}
    producer = _stream_gemini if os.environ.get("GEMINI_API_KEY") else _stream_claude
    return _cached_stream(task, data, producer)


def _compact_chart(chart: Dict) -> Dict:
    """Trim the chart to what the writer needs (keeps the prompt small and cacheable)."""
    return {
        "ascendant": {k: chart["ascendant"][k] for k in ("sign", "nakshatra", "pada", "degree_in_sign")},
        "planets": {
            n: {k: p[k] for k in ("sign", "degree_in_sign", "house", "nakshatra", "pada", "retrograde")}
            for n, p in chart["planets"].items()
        },
        "houses": [{"house": h["house"], "sign": h["sign"], "lord": h["lord"], "planets": h["planets"]}
                   for h in chart["houses"]],
    }


def _dashas_for_year(dasha: list, year: int) -> list:
    """Mahadashas overlapping the year, with only the antardashas that overlap it."""
    start, end = f"{year}-01-01", f"{year}-12-31"
    out = []
    for md in dasha:
        if md["end"] < start or md["start"] > end:
            continue
        out.append({
            "mahadasha": md["lord"], "start": md["start"], "end": md["end"],
            "antardashas_in_year": [a for a in md["antardashas"] if a["end"] >= start and a["start"] <= end],
        })
    return out


def forecast_payload(name: Optional[str], chart: Dict, transits: Dict, year: int) -> Dict:
    return {
        "name": name or "the client",
        "natal": _compact_chart(chart),
        "dashas": _dashas_for_year(chart["dasha"], year),
        "transits": transits,
    }


def generate_forecast(name: Optional[str], chart: Dict, transits: Dict, year: int, lang: str = "en") -> str:
    task = FORECAST_TASK.format(year=year, name=name or "the client", language=LANGUAGES[lang])
    return _complete(task, forecast_payload(name, chart, transits, year))


def generate_match_report(bride_name: Optional[str], groom_name: Optional[str], result: Dict, lang: str = "en") -> str:
    task = MATCH_TASK.format(language=LANGUAGES[lang])
    data = {"bride": bride_name or "the bride", "groom": groom_name or "the groom", "match": result}
    return _complete(task, data)


# ---- paid Detailed Report ---------------------------------------------------
DETAILED_TASK = """Write a DETAILED kundli-matching report for the couple below. This is the paid, in-depth edition.

Sections: 1. Summary of the match (score, verdict and what they mean together)  2. Koota-by-koota: for each of the eight kootas, what it measures, the score for this couple and what it may mean in daily life  3. Doshas (Nadi, Bhakoot, Gana): whether present, how seriously to take them and common traditional cancellation considerations that apply to THIS pair  4. Manglik for both partners, using the supplied manglik data  5. Each partner on their own: Moon sign, nakshatra, rising sign and the running dasha/antardasha, and how the two running periods interact  6. Area-by-area guidance: communication, family and in-laws, money and home, affection and intimacy (respectful, non-explicit), and handling disagreements  7. Strengths of the pairing  8. Areas that need care, each with a practical, low-cost suggestion  9. A conversation plan: six questions to talk through together before deciding  10. Closing guidance.

If a partner's birth time is marked unknown, say once that the rising sign, houses and Manglik-from-rising-sign are approximate.

Write the report in {language}."""


def _manglik(chart: Dict) -> Dict:
    mars = chart["planets"]["Mars"]["sign_index"]
    refs = {"rising_sign": chart["ascendant"]["sign_index"], "moon": chart["planets"]["Moon"]["sign_index"], "venus": chart["planets"]["Venus"]["sign_index"]}
    houses = {k: (mars - v) % 12 + 1 for k, v in refs.items()}
    count = sum(1 for h in houses.values() if h in (1, 2, 4, 7, 8, 12))
    return {"level": ["None", "Low", "Medium", "High"][count], "mars_house_from": houses}


def _running_period(chart: Dict, today: str) -> Dict:
    for md in chart["dasha"]:
        if md["start"] <= today <= md["end"]:
            ad = next((a for a in md["antardashas"] if a["start"] <= today <= a["end"]), None)
            return {"mahadasha": md["lord"], "until": md["end"], "antardasha": ad["lord"] if ad else None, "antardasha_until": ad["end"] if ad else None}
    return {}


def stream_detailed_report(
    bride_name: Optional[str], groom_name: Optional[str], result: Dict,
    bride_chart: Dict, groom_chart: Dict, today: str, lang: str = "en",
    time_unknown: Optional[Dict] = None,
) -> Iterator[str]:
    def person(name, chart, label):
        return {
            "name": name or label,
            "natal": _compact_chart(chart),
            "manglik": _manglik(chart),
            "running_period": _running_period(chart, today),
            "birth_time_unknown": bool((time_unknown or {}).get(label)),
        }
    data = {
        "today": today,
        "match": result,
        "bride": person(bride_name, bride_chart, "the bride"),
        "groom": person(groom_name, groom_chart, "the groom"),
    }
    task = DETAILED_TASK.format(language=LANGUAGES[lang])
    producer = _stream_gemini if os.environ.get("GEMINI_API_KEY") else _stream_claude
    return _cached_stream(task, data, producer, SYSTEM_DETAILED)
