from flask import Blueprint, jsonify, request, send_file

from app.extensions import get_db
from app.models import repository
from app.services.history_service import get_attachment_path, remove_conversation_files
from app.services.ai_provider import AIProviderError, generate

chat_bp = Blueprint("chat", __name__)


@chat_bp.get("/conversations")
def conversations():
    return jsonify({"conversations": repository.list_conversations(kind="chat")})


@chat_bp.post("/conversations")
def new_conversation():
    conversation_id = repository.create_conversation()
    repository.log_activity("محادثة جديدة", f"#{conversation_id}")
    return jsonify({"id": conversation_id, "title": "محادثة جديدة", "messages": []}), 201


@chat_bp.get("/conversations/<int:conversation_id>")
def conversation_detail(conversation_id):
    conversation = repository.get_conversation(conversation_id)
    if not conversation:
        return jsonify({"error": "المحادثة غير موجودة."}), 404
    conversation["messages"] = repository.get_messages(conversation_id)
    conversation["attachments"] = [
        {**item, "url": f"/api/conversations/{conversation_id}/attachments/{item['id']}"}
        for item in repository.get_attachments(conversation_id)
    ]
    conversation["document"] = repository.get_document_for_conversation(conversation_id)
    return jsonify(conversation)


@chat_bp.get("/conversations/<int:conversation_id>/attachments/<int:attachment_id>")
def conversation_attachment(conversation_id, attachment_id):
    if not repository.get_conversation(conversation_id):
        return jsonify({"error": "السجل غير موجود."}), 404
    attachment = repository.get_attachment(conversation_id, attachment_id)
    path = get_attachment_path(attachment) if attachment else None
    if not path:
        return jsonify({"error": "الملف المرتبط غير موجود."}), 404
    return send_file(
        path,
        mimetype=attachment["mime_type"],
        as_attachment=request.args.get("download") == "1",
        download_name=attachment["filename"],
        conditional=True,
    )


@chat_bp.delete("/conversations/<int:conversation_id>")
def remove_conversation(conversation_id):
    if not repository.get_conversation(conversation_id):
        return jsonify({"error": "المحادثة غير موجودة."}), 404
    remove_conversation_files(conversation_id)
    repository.delete_conversation(conversation_id)
    repository.log_activity("حذف محادثة", f"#{conversation_id}")
    return jsonify({"deleted": True})


@chat_bp.post("/chat/<int:conversation_id>")
def send_chat_message(conversation_id):
    conversation = repository.get_conversation(conversation_id)
    if not conversation:
        return jsonify({"error": "المحادثة غير موجودة. أنشئ محادثة جديدة."}), 404
    data = request.get_json(silent=True) or {}
    question = data.get("message", "")
    if not isinstance(question, str) or not question.strip():
        return jsonify({"error": "اكتب رسالة قبل الإرسال."}), 400
    question = question.strip()
    if len(question) > 20_000:
        return jsonify({"error": "الرسالة طويلة جداً. الحد الأقصى 20 ألف حرف."}), 413

    rows = repository.get_messages(conversation_id)[-24:]
    contents = [{"role": row["role"], "parts": [{"text": row["content"]}]} for row in rows]
    contents.append({"role": "user", "parts": [{"text": question}]})
    system = "أنت مساعد SALEH BAHAJ AI MASTER SYSTEM. أجب بوضوح وباللغة التي يستخدمها المستخدم، مع تنظيم مناسب للكود والنصوص."
    try:
        answer, used_model = generate(contents, system, max_output_tokens=2048, return_model=True)
    except AIProviderError as exc:
        return jsonify({"error": str(exc)}), exc.status_code

    repository.add_message(conversation_id, "user", question)
    repository.add_message(conversation_id, "model", answer)
    repository.log_activity("محادثة ذكية", f"#{conversation_id}")
    return jsonify({"answer": answer, "model": used_model})
