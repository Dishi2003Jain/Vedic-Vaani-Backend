#!/usr/bin/env bash
# Start the API. Keys are read from backend/.env (not from your shell history).
cd "$(dirname "$0")"
if [ -f .env ]; then set -a; . ./.env; set +a; fi
if [ -n "$GEMINI_API_KEY" ]; then echo "Reports: Gemini (${KUNDLI_GEMINI_MODEL:-gemini-flash-latest})"
elif [ -n "$ANTHROPIC_API_KEY" ]; then echo "Reports: Claude"
else echo "Reports: not configured (add GEMINI_API_KEY to backend/.env)"; fi
exec .venv/bin/uvicorn app.main:app --port "${PORT:-8000}"
