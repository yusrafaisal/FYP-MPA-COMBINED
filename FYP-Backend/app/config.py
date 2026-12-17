"""All settings in one place. Each one can be changed in a .env file next to this project (see .env.example).

Default folder layout (everything sits side by side in C:\\fyp):
    C:\\fyp\\FYP-Backend                            this project
    C:\\fyp\\FYP-phase-1--Rule-Records-Generation   Yusra's repo (rule records, policy PDFs, Phase 1 code)
    C:\\fyp\\FYP-Phase2-Matcher                     Sakina's repo (sorted records, matcher)
    C:\\fyp\\patients                               Synthea patient files (+ practitionerInformation files)
"""
import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent      # C:\fyp\FYP-Backend
FYP_DIR = BACKEND_DIR.parent                              # C:\fyp
load_dotenv(BACKEND_DIR / ".env")


def _path(name: str, default: Path) -> Path:
    return Path(os.environ.get(name) or default)


PHASE1_DIR = _path("PHASE1_DIR", FYP_DIR / "FYP-phase-1--Rule-Records-Generation")
MATCHER_DIR = _path("MATCHER_DIR", FYP_DIR / "FYP-Phase2-Matcher")
PATIENTS_DIR = _path("PATIENTS_DIR", FYP_DIR / "patients")          # searched with all its subfolders
UPLOADS_DIR = _path("UPLOADS_DIR", BACKEND_DIR / "uploads")         # policy PDFs uploaded through the UI

# SQLite file by default (no install needed). For PostgreSQL later, set e.g.
# DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/pa_assistant
DATABASE_URL = os.environ.get("DATABASE_URL") or f"sqlite:///{(BACKEND_DIR / 'pa_assistant.db').as_posix()}"

# The UI's address. The browser only sends the login cookie to the backend if this matches.
UI_ORIGIN = os.environ.get("UI_ORIGIN", "http://localhost:3000")

# SDS: a session ends after 15 minutes without activity. Large while developing (api.md), 15 for the demo.
SESSION_TIMEOUT_MINUTES = int(os.environ.get("SESSION_TIMEOUT_MINUTES", "720"))
SESSION_COOKIE = "pa_session"

# Password of the three demo users (ayesha, daniyal, zara). Maria's check:api uses the same default.
DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD", "demo123")

# Policy upload (POST /policies) is the ONLY thing that can spend OpenAI credits.
#   off     uploads are refused (default, so nothing can spend by accident)
#   replay  free: Yusra's real Phase 1 code runs, but each AI answer is taken from the finished (Claude-generated)
#           record for that drug + payer. Only works for a drug + payer that already has one.
#   openai  real calls. Needs OPENAI_API_KEY. OPENAI_MODEL (default gpt-5-mini) and MAX_SPEND_USD (cap per upload,
#           default 1.00) are read by Yusra's code (phase1/llm.py) from this same .env.
LLM_MODE = (os.environ.get("LLM_MODE") or "off").strip().lower()
AI_REVIEW = os.environ.get("AI_REVIEW", "false").strip().lower() in ("1", "true", "yes")   # second AI pass: more cost
FIX_ROUNDS = int(os.environ.get("FIX_ROUNDS", "1"))           # AI fix rounds after the free checks (Yusra's default: 1)
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "50"))



MODEL_PRICES = {"gpt-5-mini": (0.25, 2.00), "gpt-6.1-terra": (1.00, 5.00), "gpt-6-luna": (0.10, 0.50)}
OPENAI_PRICE_IN_PER_M = os.environ.get("OPENAI_PRICE_IN_PER_M")
OPENAI_PRICE_OUT_PER_M = os.environ.get("OPENAI_PRICE_OUT_PER_M")
