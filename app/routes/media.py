import base64
import io
import json

from flask import Blueprint, jsonify, request, send_file

from app.models import repository
from app.services.ai_provider import AIProviderError, generate
from app.services.file_service import AUDIO_EXTENSIONS, IMAGE_TYPES, UploadError, require_upload, validate_image_bytes
from app.services.history_service import record_operation
from app.services.speech_service import SpeechServiceError, make_mp3, transcribe
from app.services.vision_service import VisionServiceError, detect

media_bp = Blueprint("media", __name__)


@media_bp.post("/images/analyze")
def analyze_image():
    try:
        filename, suffix, raw = require_upload(request.files.get("image"), IMAGE_TYPES, 10 * 1024 * 1024)
        image_info = validate_image_bytes(raw, suffix)
        mime = image_info["mime_type"]
    except UploadError as exc:
        return jsonify({"error": str(exc)}), 400
    question = request.form.get("question", "").strip() or "صف الصورة واذكر الأشياء التي تظهر فيها بوضوح."
    if len(question) > 4000:
        return jsonify({"error": "السؤال طويل جداً."}), 400
    contents = [{"role": "user", "parts": [
        {"text": question},
        {"inlineData": {"mimeType": mime, "data": base64.b64encode(raw).decode("ascii")}},
    ]}]
    try:
        answer, used_model = generate(
            contents,
            "حلل الصورة المرفقة فقط. ميّز بوضوح بين ما تراه وما لا يمكن استنتاجه.",
            max_output_tokens=768,
            return_model=True,
        )
    except AIProviderError as exc:
        return jsonify({"error": str(exc)}), exc.status_code
    conversation_id = record_operation(
        "image", "تحليل صورة: " + filename, question, answer,
        files=[{"filename": filename, "data": raw, "mime_type": mime}],
        metadata={"filename": filename, "model": used_model},
    )
    repository.log_activity("تحليل صورة", filename)
    return jsonify({"answer": answer, "model": used_model, "filename": filename, "size": len(raw),
                    "conversation_id": conversation_id, **image_info})


@media_bp.post("/vision/detect")
def detect_objects():
    try:
        filename, suffix, raw = require_upload(request.files.get("image"), IMAGE_TYPES, 10 * 1024 * 1024)
        image_info = validate_image_bytes(raw, suffix)
        detections, result_bytes = detect(raw)
    except UploadError as exc:
        return jsonify({"error": str(exc)}), 400
    except VisionServiceError as exc:
        return jsonify({"error": str(exc)}), 503
    from collections import Counter
    counts = dict(Counter(item["label"] for item in detections))
    summary = json.dumps({"detections": detections, "counts": counts, "total": len(detections)},
                         ensure_ascii=False, indent=2)
    conversation_id = record_operation(
        "detection", "اكتشاف أجسام: " + filename,
        f"اكتشف الأجسام في الصورة {filename} وأظهر الاسم والثقة وعدد العناصر.", summary,
        files=[
            {"filename": filename, "data": raw, "mime_type": image_info["mime_type"], "purpose": "input"},
            {"filename": "detected-" + filename.rsplit(".", 1)[0] + ".jpg", "data": result_bytes,
             "mime_type": "image/jpeg", "purpose": "output"},
        ],
        metadata={"filename": filename, "counts": counts, "total": len(detections)},
    )
    repository.log_activity("اكتشاف أجسام", f"{filename} - {len(detections)}")
    return jsonify({
        "filename": filename,
        "detections": detections,
        "counts": counts,
        "total": len(detections),
        "conversation_id": conversation_id,
        "image_url": "data:image/jpeg;base64," + base64.b64encode(result_bytes).decode("ascii"),
    })


@media_bp.post("/speech/transcribe")
def transcribe_audio():
    try:
        filename, suffix, raw = require_upload(request.files.get("audio"), AUDIO_EXTENSIONS, 25 * 1024 * 1024)
        text = transcribe(raw, suffix)
    except UploadError as exc:
        return jsonify({"error": str(exc)}), 400
    except SpeechServiceError as exc:
        return jsonify({"error": str(exc)}), 503
    conversation_id = record_operation(
        "speech", "تحويل صوت إلى نص: " + filename,
        f"حوّل الملف الصوتي {filename} إلى نص باللغة العربية.", text,
        files=[{"filename": filename, "data": raw, "mime_type": request.files["audio"].mimetype}],
        metadata={"filename": filename, "task": "transcription"},
    )
    repository.log_activity("تحويل صوت إلى نص", filename)
    return jsonify({"text": text, "filename": filename, "conversation_id": conversation_id})


@media_bp.post("/speech/tts")
def text_to_speech():
    data = request.get_json(silent=True) or {}
    text = data.get("text", "")
    language = data.get("language", "ar")
    if not isinstance(text, str) or not text.strip():
        return jsonify({"error": "اكتب النص المراد تحويله إلى صوت."}), 400
    if len(text) > 5000:
        return jsonify({"error": "النص طويل جداً. الحد الأقصى 5000 حرف."}), 413
    if language not in {"ar", "en", "fr", "es", "de", "it", "tr"}:
        return jsonify({"error": "لغة الصوت غير مدعومة."}), 400
    try:
        audio = make_mp3(text.strip(), language)
    except SpeechServiceError as exc:
        return jsonify({"error": str(exc)}), 503
    audio_bytes = audio.getvalue()
    conversation_id = record_operation(
        "speech", "تحويل نص إلى صوت", f"حوّل النص التالي إلى صوت ({language}):\n\n{text.strip()}",
        f"تم إنشاء ملف MP3 باللغة {language} بنجاح.",
        files=[{"filename": "saleh-ai-speech.mp3", "data": audio_bytes,
                "mime_type": "audio/mpeg", "purpose": "output"}],
        metadata={"task": "speech_synthesis", "language": language},
    )
    repository.log_activity("تحويل نص إلى صوت", f"{len(text)} حرف")
    response = send_file(io.BytesIO(audio_bytes), mimetype="audio/mpeg", as_attachment=True,
                         download_name="saleh-ai-speech.mp3")
    response.headers["X-Operation-Id"] = str(conversation_id)
    return response
