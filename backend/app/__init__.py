import os
import secrets
import sqlite3
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from .database import close_db, init_db


def create_app(test_config=None):
    project_root = Path(__file__).resolve().parents[2]
    frontend_dir = project_root / "frontend"
    instance_dir = Path(__file__).resolve().parents[1] / "instance"

    app = Flask(
        __name__,
        static_folder=str(frontend_dir),
        static_url_path="",
    )
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.environ.get(
            "DATABASE", str(instance_dir / "resume_analyzer.sqlite3")
        ),
        RESUME_STORAGE=os.environ.get(
            "RESUME_STORAGE", str(instance_dir / "uploads")
        ),
        MAX_CONTENT_LENGTH=10 * 1024 * 1024 + 128 * 1024,
        MAX_RESUME_BYTES=10 * 1024 * 1024,
        MAX_RESUME_TEXT=200_000,
        MAX_PDF_PAGES=100,
        MAX_OCR_PAGES=25,
        MAX_IMAGE_PIXELS=40_000_000,
        MAX_IMAGE_FRAMES=20,
        MAX_ARCHIVE_BYTES=50 * 1024 * 1024,
        MAX_ARCHIVE_ITEMS=4096,
        TESSERACT_CMD=os.environ.get("TESSERACT_CMD", ""),
        LIBREOFFICE_PATH=os.environ.get("LIBREOFFICE_PATH", ""),
        OTP_TTL_SECONDS=600,
        OTP_MAX_ATTEMPTS=5,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get(
            "SESSION_COOKIE_SECURE", "false"
        ).lower() in {"1", "true", "yes"},
        SMTP_HOST=os.environ.get("SMTP_HOST", ""),
        SMTP_PORT=int(os.environ.get("SMTP_PORT", "587")),
        SMTP_USERNAME=os.environ.get("SMTP_USERNAME", ""),
        SMTP_PASSWORD=os.environ.get("SMTP_PASSWORD", ""),
        SMTP_FROM=os.environ.get("SMTP_FROM", ""),
        SMTP_USE_TLS=os.environ.get("SMTP_USE_TLS", "true").lower()
        in {"1", "true", "yes"},
        SMTP_USE_SSL=os.environ.get("SMTP_USE_SSL", "false").lower()
        in {"1", "true", "yes"},
    )
    if test_config:
        app.config.update(test_config)

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    init_db(app)
    app.teardown_appcontext(close_db)

    from .analysis import analysis_api
    from .auth import auth_api
    from .resumes import resume_api

    app.register_blueprint(auth_api)
    app.register_blueprint(resume_api)
    app.register_blueprint(analysis_api)

    @app.get("/")
    def frontend():
        return send_from_directory(frontend_dir, "index.html")

    @app.get("/health")
    def health():
        from .database import get_db

        get_db().execute("SELECT 1")
        return {"status": "ok"}

    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        if request.path.startswith("/api/"):
            message = error.description
            return jsonify({"error": message, "message": message}), error.code
        return error

    @app.errorhandler(sqlite3.Error)
    def handle_database_error(error):
        app.logger.error("Database operation failed: %s", error)
        return jsonify({"error": "A database operation failed.", "message": "A database operation failed."}), 500

    return app
