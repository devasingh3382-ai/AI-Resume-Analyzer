import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request
from werkzeug.utils import secure_filename

from .analysis import save_analysis
from .auth import api_error, current_user, login_required
from .database import get_db
from .resume_extraction import ResumeInputError, extract_resume_text


resume_api = Blueprint("resumes", __name__)


def _store_resume(content, resume_id, extension):
    storage_root = Path(current_app.config["RESUME_STORAGE"])
    relative_path = Path(resume_id[:2]) / f"{resume_id}{extension}"
    destination = storage_root / relative_path
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        destination.parent.chmod(0o700)
    descriptor = os.open(
        str(destination),
        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        0o600,
    )
    try:
        with os.fdopen(descriptor, "wb") as stored_file:
            stored_file.write(content)
    except OSError:
        try:
            destination.unlink(missing_ok=True)
        except OSError:
            current_app.logger.exception("Unable to remove a partial resume upload.")
        raise
    return relative_path.as_posix(), destination


@resume_api.post("/api/resumes/analyze")
@login_required
def upload_resume():
    uploaded_file = request.files.get("resume")
    if uploaded_file is None or not uploaded_file.filename:
        return api_error("Choose a supported resume file to upload.", 400)

    file_name = secure_filename(uploaded_file.filename)
    if not file_name:
        return api_error("The uploaded filename is invalid.", 400)
    content = uploaded_file.stream.read(current_app.config["MAX_RESUME_BYTES"] + 1)
    if len(content) > current_app.config["MAX_RESUME_BYTES"]:
        return api_error("Resume files must be 10 MB or smaller.", 413)
    try:
        text = extract_resume_text(file_name, content)
    except ResumeInputError as error:
        return api_error(str(error), error.status)

    user = current_user()
    resume_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    db = get_db()
    storage_key = None
    stored_path = None
    try:
        storage_key, stored_path = _store_resume(
            content, resume_id, Path(file_name).suffix.lower()
        )
        db.execute(
            """
            INSERT INTO resumes(
                id, user_id, file_name, extracted_text, storage_key, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (resume_id, user["id"], file_name, text, storage_key, created_at),
        )
        analysis = save_analysis(db, user["id"], resume_id, file_name, text)
        db.commit()
    except OSError:
        db.rollback()
        if stored_path is not None:
            try:
                stored_path.unlink(missing_ok=True)
            except OSError:
                current_app.logger.exception("Unable to remove an incomplete resume upload.")
        current_app.logger.exception("Unable to store uploaded resume.")
        return api_error("The uploaded resume could not be stored securely.", 500)
    except Exception:
        db.rollback()
        if stored_path is not None:
            try:
                stored_path.unlink(missing_ok=True)
            except OSError:
                current_app.logger.exception("Unable to remove an incomplete resume upload.")
        raise
    return jsonify({"id": analysis["id"], "analysis": analysis}), 201


@resume_api.get("/api/resumes")
@login_required
def list_resumes():
    user = current_user()
    rows = get_db().execute(
        """
        SELECT id, file_name, created_at
        FROM resumes
        WHERE user_id = ?
        ORDER BY created_at DESC, rowid DESC
        """,
        (user["id"],),
    ).fetchall()
    return jsonify({
        "resumes": [
            {
                "id": row["id"],
                "fileName": row["file_name"],
                "createdAt": row["created_at"],
            }
            for row in rows
        ]
    })
