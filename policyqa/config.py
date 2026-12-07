"""Minimal shared configuration. Importing this file never loads a model."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[1]
ROOT = ROOT_DIR  # Compatibility with the shared config introduced on Person 2's branch.
load_dotenv(ROOT_DIR / ".env", override=False)
STORAGE_DIR = ROOT_DIR / "storage"
REGISTRY_DB = STORAGE_DIR / "registry.db"
MAX_UPLOAD_BYTES = 30_000_000
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "")
EMBED_MODEL = os.getenv("EMBED_MODEL", "gemini-embedding-001")
USE_LOCAL_MODELS = False  # This implementation must not download or run local models.
