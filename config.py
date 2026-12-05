"""Runtime configuration for SALEH BAHAJ AI MASTER SYSTEM."""

import os
import secrets
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # Keep startup possible before optional environment helpers are installed.
    def load_dotenv(_path=None):
        return False

ROOT_DIR = Path(__file__).resolve().parent
load_dotenv(ROOT_DIR / ".env")


class Config:
    SECRET_KEY = os.getenv("FLASK_SECRET_KEY", secrets.token_hex(32))
    DATABASE = os.getenv("DATABASE_PATH", str(ROOT_DIR / "instance" / "saleh_ai.sqlite3"))
    UPLOAD_DIR = os.getenv("UPLOAD_DIR", str(ROOT_DIR / "instance" / "uploads"))
    _attachments_dir = Path(os.getenv("ATTACHMENTS_DIR", str(ROOT_DIR / "instance" / "attachments"))).expanduser()
    if not _attachments_dir.is_absolute():
        _attachments_dir = ROOT_DIR / _attachments_dir
    ATTACHMENTS_DIR = str(_attachments_dir.resolve())
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_UPLOAD_MB", "26")) * 1024 * 1024
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
    GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.8-flash").strip()
    GEMINI_TIMEOUT_SECONDS = int(os.getenv("GEMINI_TIMEOUT_SECONDS", "45"))
    GEMINI_MAX_RETRIES = int(os.getenv("GEMINI_MAX_RETRIES", "1"))
    GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
    WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small").strip()
    _whisper_model_dir = Path(os.getenv("WHISPER_MODEL_DIR", str(ROOT_DIR / "models" / "whisper"))).expanduser()
    if not _whisper_model_dir.is_absolute():
        _whisper_model_dir = ROOT_DIR / _whisper_model_dir
    WHISPER_MODEL_DIR = str(_whisper_model_dir.resolve())
    FFMPEG_PATH = os.getenv("FFMPEG_PATH", "").strip()
    YOLO_MODEL_PATH = os.getenv("YOLO_MODEL_PATH", str(ROOT_DIR / "models" / "yolo11n.pt"))
    HOST = os.getenv("HOST", "127.0.0.1")
    PORT = int(os.getenv("PORT", "5000"))
    DEBUG = os.getenv("FLASK_DEBUG", "0").lower() in {"1", "true", "yes"}
    JSON_SORT_KEYS = False
