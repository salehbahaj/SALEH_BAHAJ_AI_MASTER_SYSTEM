import json
import sqlite3
from pathlib import Path

from flask import current_app, g


def get_db():
    if "db" not in g:
        db_path = Path(current_app.config["DATABASE"])
        db_path.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(db_path, timeout=15)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def init_db(app=None):
    app = app or current_app
    with app.app_context():
        db = get_db()
        schema = Path(app.root_path, "schema.sql").read_text(encoding="utf-8")
        db.executescript(schema)
        _ensure_column(db, "conversations", "kind", "TEXT NOT NULL DEFAULT 'chat'")
        _ensure_column(db, "conversations", "metadata", "TEXT NOT NULL DEFAULT '{}'")
        _ensure_column(db, "documents", "conversation_id", "INTEGER REFERENCES conversations(id) ON DELETE SET NULL")
        _ensure_column(db, "documents", "history_migrated", "INTEGER NOT NULL DEFAULT 0")
        _migrate_legacy_documents(db)
        db.commit()


def _ensure_column(db, table, column, definition):
    existing = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
    if column not in existing:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _migrate_legacy_documents(db):
    """Surface old saved document text in history without inventing missing results/files."""
    rows = db.execute(
        "SELECT id,filename,created_at FROM documents WHERE conversation_id IS NULL AND history_migrated=0 ORDER BY id"
    ).fetchall()
    for row in rows:
        title = ("ملف محفوظ سابقاً: " + row["filename"])[:120]
        metadata = json.dumps({"document_id": row["id"], "legacy_import": True}, ensure_ascii=False)
        cursor = db.execute(
            "INSERT INTO conversations(title,kind,metadata,created_at,updated_at) VALUES (?, 'document', ?, ?, ?)",
            (title, metadata, row["created_at"], row["created_at"]),
        )
        db.execute(
            "INSERT INTO messages(conversation_id,role,content,created_at) VALUES (?, 'user', ?, ?)",
            (cursor.lastrowid,
             f"تم استيراد سجل الملف {row['filename']} من قاعدة البيانات السابقة. النص المستخرج محفوظ أدناه. "
             "لم تكن المرفقات الأصلية أو نتائج التحليل السابقة محفوظة في السجل القديم.",
             row["created_at"]),
        )
        db.execute("UPDATE documents SET conversation_id=?,history_migrated=1 WHERE id=?",
                   (cursor.lastrowid, row["id"]))


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()
