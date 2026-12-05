from flask import Blueprint, abort, render_template

from app.models import repository

web_bp = Blueprint("web", __name__)
VIEWS = {"home", "chat", "image-analysis", "detection", "speech", "documents", "tools", "history", "settings"}


def _render(view):
    return render_template(
        "index.html",
        active=view,
        conversation_count=len(repository.list_conversations()),
        document_count=len(repository.list_documents()),
        activity=repository.list_activity(8),
    )


@web_bp.get("/")
def home():
    return _render("home")


@web_bp.get("/<view>")
def page(view):
    if view not in VIEWS:
        abort(404)
    return _render(view)
