"""Configuration and workspace paths for the Unbox Lokal standalone affiliate bot."""

import os
from pathlib import Path
from dotenv import load_dotenv

BOT_DIR = Path(__file__).resolve().parent
WORKSPACE_DIR = BOT_DIR
ENV_PATH = BOT_DIR / ".env"

if ENV_PATH.exists():
    load_dotenv(ENV_PATH)

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED_TELEGRAM_USER_ID = os.getenv("ALLOWED_TELEGRAM_USER_ID", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

META_ACCESS_TOKEN = os.getenv("META_ACCESS_TOKEN", "").strip()
META_FB_PAGE_ID = os.getenv("META_FB_PAGE_ID", "").strip()
META_IG_USER_ID = os.getenv("META_IG_USER_ID", "").strip()

HOOK_HISTORY_PATH = WORKSPACE_DIR / "hook_history.json"
JOBS_DIR = BOT_DIR / "jobs"
JOBS_DIR.mkdir(parents=True, exist_ok=True)

# Mode B Voice & Render defaults
EDGE_TTS_VOICE = "fil-PH-AngeloNeural"
VIDEO_WIDTH = 1080
VIDEO_HEIGHT = 1920
VIDEO_FPS = 30
TARGET_LUFS = -14

HOOK_ARCHETYPES = [
    "A_DesignTwist_PriceShock",
    "B_Commuter_WFH_PainPoint",
    "C_PriceVsSpecs_Disbelief",
    "D_StopBuying_Warning",
    "E_FeatureTest_Challenge",
    "F_ViralBestseller_Proof",
]
