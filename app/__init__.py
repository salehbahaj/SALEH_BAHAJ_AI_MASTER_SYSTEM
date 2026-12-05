from pathlib import Path
import logging
from logging.handlers import RotatingFileHandler

from flask import Flask, jsonify, request

from config import Config, ROOT_DIR
from app.extensions import close_db, init_db


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True, template_folder="../templates", static_folder="../static")
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    Path(app.config["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["ATTACHMENTS_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    if not app.config.get("TESTING"):
        log_path = Path(app.instance_path) / "saleh-ai.log"
        if not any(getattr(handler, "baseFilename", None) == str(log_path) for handler in app.logger.handlers):
            log_handler = RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
            log_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
            log_handler.setLevel(logging.INFO)
            app.logger.addHandler(log_handler)
        app.logger.setLevel(logging.INFO)

    from app.routes.web import web_bp
    from app.routes.chat import chat_bp
    from app.routes.media import media_bp
    from app.routes.documents import documents_bp
    from app.routes.tools import tools_bp
    from app.routes.settings import settings_bp

    app.register_blueprint(web_bp)
    app.register_blueprint(chat_bp, url_prefix="/api")
    app.register_blueprint(media_bp, url_prefix="/api")
    app.register_blueprint(documents_bp, url_prefix="/api")
    app.register_blueprint(tools_bp, url_prefix="/api")
    app.register_blueprint(settings_bp, url_prefix="/api")
    app.teardown_appcontext(close_db)
    init_db(app)

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Content-Security-Policy", "default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
        return response

    @app.errorhandler(413)
    def upload_too_large(_error):
        message = f"حجم الطلب يتجاوز الحد الأقصى ({app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)} ميغابايت)."
        if request.path.startswith("/api/"):
            return jsonify({"error": message}), 413
        return message, 413

    return app
