"""Persistent tool-operation history using the existing conversations/messages tables."""

import mimetypes
import uuid
from pathlib import Path

from flask import current_app
from werkzeug.utils import secure_filename

from app.extensions import get_db
from app.models import repository


def _persist_file(item):
    filename = str(item.get("filename") or "attachment").replace("\\", "/").split("/")[-1][:255] or "attachment"
    suffix = Path(secure_filename(filename)).suffix.lower()[:12]
    stored_name = f"{uuid.uuid4().hex}{suffix}"
    root = Path(current_app.config["ATTACHMENTS_DIR"]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = (root / stored_name).resolve()
    if target.parent != root:
        raise ValueError("Invalid attachment path")
    raw = item["data"]
    target.write_bytes(raw)
    return {
        "filename": filename,
        "stored_name": stored_name,
        "mime_type": item.get("mime_type") or mimetypes.guess_type(filename)[0] or "application/octet-stream",
        "size": len(raw),
        "purpose": item.get("purpose", "input"),
    }, target


def record_operation(kind, title, prompt, result=None, files=None, metadata=None, conversation_id=None):
    """Append a tool interaction, create a new operation when no conversation is supplied."""
    saved = []
    created_conversation = conversation_id is None
    try:
        for item in files or []:
            saved.append(_persist_file(item))
        if conversation_id is None:
            conversation_id = repository.create_conversation(title, kind, metadata)
        else:
            conversation = repository.get_conversation(conversation_id)
            if not conversation or conversation["kind"] != kind:
                raise ValueError("Operation history does not match the requested tool")
            if metadata:
                repository.update_conversation_metadata(conversation_id, metadata)
        repository.add_message(conversation_id, "user", prompt)
        if result is not None:
            repository.add_message(conversation_id, "model", result)
        if saved:
            repository.add_attachments(conversation_id, [record for record, _path in saved])
        return conversation_id
    except Exception:
        if created_conversation and conversation_id is not None:
            repository.delete_conversation(conversation_id)
        for _record, path in saved:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def remove_conversation_files(conversation_id):
    root = Path(current_app.config["ATTACHMENTS_DIR"]).resolve()
    rows = get_db().execute(
        "SELECT stored_name FROM conversation_attachments WHERE conversation_id=?", (conversation_id,)
    ).fetchall()
    for row in rows:
        path = (root / row["stored_name"]).resolve()
        if path.parent == root:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                current_app.logger.warning("Could not remove stored operation attachment id=%s", conversation_id)


def get_attachment_path(attachment):
    root = Path(current_app.config["ATTACHMENTS_DIR"]).resolve()
    path = (root / attachment["stored_name"]).resolve()
    if path.parent != root or not path.is_file():
        return None
    return path
