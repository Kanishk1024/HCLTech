"""Settings shared by the whole project, read from the .env file.

Person 4 owns this file. Never print or log GEMINI_API_KEY.
Importing this file never loads a model.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[1]
ROOT = ROOT_DIR
load_dotenv(ROOT_DIR / ".env", override=False)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip()
EMBED_MODEL = os.getenv("EMBED_MODEL", "gemini-embedding-2").strip()
# Gemini first; "1" forces the local backup models (bge-small, Ollama).
USE_LOCAL_MODELS = os.getenv("USE_LOCAL_MODELS", "0").strip() == "1"

STORAGE_DIR = ROOT_DIR / "storage"
CHROMA_DIR = STORAGE_DIR / "chroma"
REGISTRY_DB = STORAGE_DIR / "registry.db"
AUDIT_DB = STORAGE_DIR / "audit.db"

MAX_UPLOAD_BYTES = 30_000_000

# retrieval / answering thresholds (Person 3 tunes ABSTAIN_SCORE)
TOP_K = 6
ABSTAIN_SCORE = 0.35

# The app's login users and their salted password hashes (never plain passwords).
USERS_CSV = ROOT_DIR / "data" / "app_users.csv"
