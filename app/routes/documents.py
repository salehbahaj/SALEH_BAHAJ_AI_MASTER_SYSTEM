from flask import Blueprint, jsonify, request

from app.models import repository
from app.services.ai_provider import AIProviderError, generate
from app.services.file_service import DOCUMENT_TYPES, UploadError, extract_document_text, require_upload
from app.services.history_service import record_operation, remove_conversation_files

documents_bp = Blueprint("documents", __name__)


@documents_bp.get("/documents")
def documents_list():
    return jsonify({"documents": repository.list_documents()})


@documents_bp.post("/documents")
def upload_document():
    try:
        filename, suffix, raw = require_upload(request.files.get("document"), DOCUMENT_TYPES, 20 * 1024 * 1024)
        text = extract_document_text(filename, suffix, raw)
    except UploadError as exc:
        return jsonify({"error": str(exc)}), 400
    title = "تحليل مستند: " + filename
    prompt = f"تم رفع الملف {filename} ({suffix[1:].upper()})، وحُفظ النص المستخرج للرجوع إليه وتحليله لاحقاً."
    conversation_id = record_operation(
        "document", title, prompt,
        files=[{"filename": filename, "data": raw, "mime_type": request.files.get("document").mimetype}],
    )
    try:
        document_id = repository.add_document(filename, suffix[1:], text, conversation_id)
        repository.update_conversation_metadata(conversation_id, {"document_id": document_id})
    except Exception:
        remove_conversation_files(conversation_id)
        repository.delete_conversation(conversation_id)
        raise
    repository.log_activity("تحليل ملف", filename)
    return jsonify({"id": document_id, "conversation_id": conversation_id, "filename": filename,
                    "file_type": suffix[1:], "characters": len(text), "text": text}), 201


@documents_bp.get("/documents/<int:document_id>")
def document_detail(document_id):
    document = repository.get_document(document_id)
    if not document:
        return jsonify({"error": "الملف غير موجود."}), 404
    return jsonify(document)


@documents_bp.delete("/documents/<int:document_id>")
def remove_document(document_id):
    document = repository.get_document(document_id)
    if not document:
        return jsonify({"error": "الملف غير موجود."}), 404
    conversation_id = document.get("conversation_id")
    if conversation_id:
        remove_conversation_files(conversation_id)
    if not repository.delete_document(document_id):
        return jsonify({"error": "الملف غير موجود."}), 404
    repository.log_activity("حذف ملف", f"#{document_id}")
    return jsonify({"deleted": True})


@documents_bp.post("/documents/<int:document_id>/actions")
def document_action(document_id):
    document = repository.get_document(document_id)
    if not document:
        return jsonify({"error": "الملف غير موجود."}), 404
    data = request.get_json(silent=True) or {}
    action = data.get("action", "summary")
    question = data.get("question", "")
    if action not in {"summary", "points", "definitions", "ask", "translate"}:
        return jsonify({"error": "نوع العملية غير مدعوم."}), 400
    if action == "ask" and (not isinstance(question, str) or not question.strip()):
        return jsonify({"error": "اكتب سؤالك عن محتوى الملف."}), 400
    task_prompts = {
        "summary": "لخّص المستند مع الحفاظ على المعنى والأسماء والتواريخ المهمة.",
        "points": "استخرج أهم النقاط في قائمة واضحة. لا تضف معلومات غير موجودة في المستند.",
        "definitions": "استخرج المصطلحات وتعريفاتها كما يدعمها المستند. إذا لم توجد تعريفات صريحة فقل ذلك.",
        "ask": "أجب عن سؤال المستخدم اعتماداً على المستند وحده. إذا لم يذكر المستند الجواب، قل إن المعلومة غير موجودة في الملف ولا تخمّن. السؤال: " + str(question)[:3000],
        "translate": "ترجم محتوى المستند إلى اللغة التي يطلبها المستخدم، مع الحفاظ على ترتيب الفقرات. لغة الترجمة: " + str(data.get("language", "الإنجليزية"))[:80],
    }
    contents = [{"role": "user", "parts": [{"text": "محتوى المستند:\n" + document["text_content"]}]}]
    try:
        result, used_model = generate(
            contents,
            "أنت مساعد لتحليل المستندات. " + task_prompts[action],
            max_output_tokens=6000,
            return_model=True,
        )
    except AIProviderError as exc:
        return jsonify({"error": str(exc)}), exc.status_code
    repository.log_activity("عملية على مستند", action + ": " + document["filename"])
    conversation_id = document.get("conversation_id")
    if not conversation_id:
        conversation_id = repository.create_conversation("تحليل مستند: " + document["filename"], "document",
                                                         {"document_id": document_id})
        repository.set_document_conversation(document_id, conversation_id)
    action_prompt = f"{task_prompts[action]}\n\nالملف: {document['filename']}"
    record_operation("document", "تحليل مستند: " + document["filename"], action_prompt, result,
                     metadata={"document_id": document_id, "last_action": action},
                     conversation_id=conversation_id)
    return jsonify({"result": result, "action": action, "model": used_model, "conversation_id": conversation_id})
