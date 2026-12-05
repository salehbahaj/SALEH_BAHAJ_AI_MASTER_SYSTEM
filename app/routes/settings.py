import importlib.util
from flask import Blueprint, current_app, jsonify, request
from pathlib import Path

from app.extensions import get_db
from app.models import repository
from app.services.speech_service import find_ffmpeg

settings_bp = Blueprint("settings", __name__)


@settings_bp.get("/status")
def status():
    db = get_db()
    whisper_model = current_app.config["WHISPER_MODEL"]
    whisper_model_cached = (Path(current_app.config["WHISPER_MODEL_DIR"]) / f"{whisper_model}.pt").is_file()
    return jsonify({
        "ok": True,
        "provider": "Gemini",
        "api_key_configured": bool(current_app.config.get("GEMINI_API_KEY")),
        "model": current_app.config["GEMINI_MODEL"],
        "whisper_installed": importlib.util.find_spec("whisper") is not None,
        "whisper_model_cached": whisper_model_cached,
        "ffmpeg_installed": find_ffmpeg() is not None,
        "whisper_model": current_app.config["WHISPER_MODEL"],
        "gtts_installed": importlib.util.find_spec("gtts") is not None,
        "yolo_model_configured": __import__("pathlib").Path(current_app.config["YOLO_MODEL_PATH"]).is_file(),
        "yolo_installed": importlib.util.find_spec("ultralytics") is not None,
        "opencv_installed": importlib.util.find_spec("cv2") is not None,
        "document_readers": {"pdf": importlib.util.find_spec("pypdf") is not None,
                             "docx": importlib.util.find_spec("docx") is not None},
        "conversations": db.execute("SELECT COUNT(*) FROM conversations").fetchone()[0],
        "messages": db.execute("SELECT COUNT(*) FROM messages").fetchone()[0],
        "documents": db.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
        "activities": db.execute("SELECT COUNT(*) FROM activity_logs").fetchone()[0],
        "recent_activity": repository.list_activity(8),
        "language": repository.get_setting("language", "ar"),
        "theme": repository.get_setting("theme", "dark"),
    })


@settings_bp.get("/history")
def history():
    kind = request.args.get("kind")
    if kind not in {None, "all", "chat", "document", "image", "detection", "speech", "tool"}:
        return jsonify({"error": "نوع سجل غير مدعوم."}), 400
    return jsonify({"activity": repository.list_activity(100),
                    "conversations": repository.list_conversations(None if kind in {None, "all"} else kind)})


@settings_bp.delete("/history")
def clear_history():
    repository.clear_activity()
    return jsonify({"cleared": True})


@settings_bp.get("/settings")
def settings():
    return jsonify({
        "language": repository.get_setting("language", "ar"),
        "theme": repository.get_setting("theme", "dark"),
        "model": current_app.config["GEMINI_MODEL"],
        "api_key_configured": bool(current_app.config.get("GEMINI_API_KEY")),
    })


@settings_bp.put("/settings")
def update_settings():
    data = request.get_json(silent=True) or {}
    values = {}
    if "language" in data:
        if data["language"] not in {"ar", "en"}:
            return jsonify({"error": "اللغة غير مدعومة."}), 400
        values["language"] = data["language"]
    if "theme" in data:
        if data["theme"] not in {"dark", "light"}:
            return jsonify({"error": "المظهر غير مدعوم."}), 400
        values["theme"] = data["theme"]
    if not values:
        return jsonify({"error": "لا توجد إعدادات صالحة للحفظ."}), 400
    repository.set_settings(values)
    return jsonify({"saved": True, **values})
