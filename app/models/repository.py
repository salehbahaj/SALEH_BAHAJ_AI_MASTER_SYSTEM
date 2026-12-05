import json

from app.extensions import get_db


def create_conversation(title="محادثة جديدة", kind="chat", metadata=None):
    db = get_db()
    cursor = db.execute("INSERT INTO conversations(title,kind,metadata) VALUES (?,?,?)",
                        (title[:120], kind, json.dumps(metadata or {}, ensure_ascii=False)))
    db.commit()
    return cursor.lastrowid


def list_conversations(kind=None):
    query = (
        "SELECT c.id, c.title, c.kind, c.created_at, c.updated_at, "
        "(SELECT COUNT(*) FROM messages m WHERE m.conversation_id=c.id) AS message_count "
        "FROM conversations c"
    )
    params = ()
    if kind:
        query += " WHERE c.kind=?"
        params = (kind,)
    query += " ORDER BY c.updated_at DESC, c.id DESC"
    return [dict(row) for row in get_db().execute(query, params)]


def get_conversation(conversation_id):
    row = get_db().execute("SELECT * FROM conversations WHERE id=?", (conversation_id,)).fetchone()
    if not row:
        return None
    conversation = dict(row)
    try:
        conversation["metadata"] = json.loads(conversation.get("metadata") or "{}")
    except (TypeError, json.JSONDecodeError):
        conversation["metadata"] = {}
    return conversation


def get_messages(conversation_id):
    return [dict(row) for row in get_db().execute(
        "SELECT id, role, content, created_at FROM messages WHERE conversation_id=? ORDER BY id",
        (conversation_id,),
    )]


def add_message(conversation_id, role, content):
    db = get_db()
    db.execute("INSERT INTO messages(conversation_id, role, content) VALUES (?, ?, ?)",
               (conversation_id, role, content))
    if role == "user":
        db.execute("UPDATE conversations SET title=CASE WHEN title='محادثة جديدة' THEN ? ELSE title END, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                   (content[:72].replace("\n", " "), conversation_id))
    else:
        db.execute("UPDATE conversations SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (conversation_id,))
    db.commit()


def update_conversation_metadata(conversation_id, values):
    db = get_db()
    row = db.execute("SELECT metadata FROM conversations WHERE id=?", (conversation_id,)).fetchone()
    if not row:
        return False
    try:
        metadata = json.loads(row["metadata"] or "{}")
    except (TypeError, json.JSONDecodeError):
        metadata = {}
    metadata.update(values)
    db.execute("UPDATE conversations SET metadata=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
               (json.dumps(metadata, ensure_ascii=False), conversation_id))
    db.commit()
    return True


def add_attachments(conversation_id, attachments):
    db = get_db()
    db.executemany(
        "INSERT INTO conversation_attachments(conversation_id,filename,stored_name,mime_type,size,purpose) "
        "VALUES (?,?,?,?,?,?)",
        [(conversation_id, item["filename"], item["stored_name"], item["mime_type"],
          item["size"], item.get("purpose", "input")) for item in attachments],
    )
    db.execute("UPDATE conversations SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (conversation_id,))
    db.commit()


def get_attachments(conversation_id):
    return [dict(row) for row in get_db().execute(
        "SELECT id,filename,mime_type,size,purpose,created_at FROM conversation_attachments "
        "WHERE conversation_id=? ORDER BY id", (conversation_id,)
    )]


def get_attachment(conversation_id, attachment_id):
    row = get_db().execute(
        "SELECT id,filename,stored_name,mime_type,size,purpose FROM conversation_attachments "
        "WHERE conversation_id=? AND id=?", (conversation_id, attachment_id)
    ).fetchone()
    return dict(row) if row else None


def get_document_for_conversation(conversation_id):
    row = get_db().execute(
        "SELECT id,filename,file_type,text_content,created_at FROM documents WHERE conversation_id=?",
        (conversation_id,),
    ).fetchone()
    return dict(row) if row else None


def delete_conversation(conversation_id):
    db = get_db()
    cursor = db.execute("DELETE FROM conversations WHERE id=?", (conversation_id,))
    db.commit()
    return cursor.rowcount > 0


def add_document(filename, file_type, text_content, conversation_id=None):
    db = get_db()
    cursor = db.execute("INSERT INTO documents(filename,file_type,text_content,conversation_id,history_migrated) "
                        "VALUES (?,?,?,?,1)", (filename[:255], file_type, text_content, conversation_id))
    db.commit()
    return cursor.lastrowid


def set_document_conversation(document_id, conversation_id):
    db = get_db()
    db.execute("UPDATE documents SET conversation_id=? WHERE id=?", (conversation_id, document_id))
    db.commit()


def list_documents():
    return [dict(row) for row in get_db().execute(
        "SELECT id, filename, file_type, created_at, length(text_content) AS characters FROM documents ORDER BY id DESC"
    )]


def get_document(document_id):
    row = get_db().execute("SELECT * FROM documents WHERE id=?", (document_id,)).fetchone()
    return dict(row) if row else None


def delete_document(document_id):
    db = get_db()
    row = db.execute("SELECT conversation_id FROM documents WHERE id=?", (document_id,)).fetchone()
    if not row:
        return False
    cursor = db.execute("DELETE FROM documents WHERE id=?", (document_id,))
    if row["conversation_id"]:
        db.execute("DELETE FROM conversations WHERE id=?", (row["conversation_id"],))
    db.commit()
    return cursor.rowcount > 0


def log_activity(action, detail=""):
    db = get_db()
    db.execute("INSERT INTO activity_logs(action, detail) VALUES (?, ?)", (action[:80], detail[:400]))
    db.commit()


def list_activity(limit=30):
    return [dict(row) for row in get_db().execute(
        "SELECT id, action, detail, created_at FROM activity_logs ORDER BY id DESC LIMIT ?", (limit,)
    )]


def get_setting(key, default=None):
    row = get_db().execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_settings(values):
    db = get_db()
    db.executemany("INSERT INTO app_settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                   values.items())
    db.commit()


def clear_activity():
    db = get_db()
    db.execute("DELETE FROM activity_logs")
    db.commit()
