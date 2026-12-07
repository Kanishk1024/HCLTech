"""Settings shared by the whole project, read from the .env file.

Minimal version created by Person 2 for embeddings. Person 4 owns this file
and will add the rest of the settings, keeping these names.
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
