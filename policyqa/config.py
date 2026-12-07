"""Settings shared by the whole project, read from the .env file.

Person 4 owns this file. Never print or log GEMINI_API_KEY.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip()
EMBED_MODEL = os.getenv("EMBED_MODEL", "gemini-embedding-001").strip()
USE_LOCAL_MODELS = os.getenv("USE_LOCAL_MODELS", "0").strip() == "1"

STORAGE_DIR = ROOT / "storage"

CHROMA_DIR = STORAGE_DIR / "chroma"
REGISTRY_DB = STORAGE_DIR / "registry.db"
AUDIT_DB = STORAGE_DIR / "audit.db"
USERS_DB = STORAGE_DIR / "users.db"

# retrieval / answering thresholds (Person 3 tunes ABSTAIN_SCORE)
TOP_K = 6
ABSTAIN_SCORE = 0.35
