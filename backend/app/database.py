import json
import sqlite3
from pathlib import Path

from flask import current_app, g


SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    is_verified INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
)
""",
    """
CREATE TABLE IF NOT EXISTS otp_codes (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0
)
""",
    """
CREATE TABLE IF NOT EXISTS resumes (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    file_name TEXT NOT NULL,
    extracted_text TEXT NOT NULL,
    storage_key TEXT,
    created_at TEXT NOT NULL
)
""",
    """
CREATE TABLE IF NOT EXISTS analysis_results (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    resume_id TEXT NOT NULL REFERENCES resumes(id) ON DELETE CASCADE,
    score INTEGER NOT NULL CHECK (score BETWEEN 1 AND 100),
    strengths_json TEXT NOT NULL DEFAULT '[]',
    weaknesses_json TEXT NOT NULL DEFAULT '[]',
    technical_skills_json TEXT NOT NULL DEFAULT '[]',
    missing_skills_json TEXT NOT NULL DEFAULT '[]',
    missing_keywords_json TEXT NOT NULL DEFAULT '[]',
    suggestions_json TEXT NOT NULL DEFAULT '[]',
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL
)
""",
    """
CREATE TABLE IF NOT EXISTS job_matches (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    resume_id TEXT NOT NULL REFERENCES resumes(id) ON DELETE CASCADE,
    job_description TEXT NOT NULL,
    match_score INTEGER NOT NULL CHECK (match_score BETWEEN 0 AND 100),
    matching_keywords_json TEXT NOT NULL,
    missing_keywords_json TEXT NOT NULL,
    matching_skills_json TEXT NOT NULL DEFAULT '[]',
    missing_skills_json TEXT NOT NULL DEFAULT '[]',
    suggestions_json TEXT NOT NULL,
    summary TEXT NOT NULL,
    methodology TEXT NOT NULL,
    created_at TEXT NOT NULL
)
""",
    "CREATE INDEX IF NOT EXISTS resumes_user_created ON resumes(user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS analysis_results_user_created ON analysis_results(user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS job_matches_user_created ON job_matches(user_id, created_at DESC)",
)

ANALYSIS_DETAIL_COLUMNS = {
    "strengths_json": "TEXT NOT NULL DEFAULT '[]'",
    "weaknesses_json": "TEXT NOT NULL DEFAULT '[]'",
    "technical_skills_json": "TEXT NOT NULL DEFAULT '[]'",
    "missing_skills_json": "TEXT NOT NULL DEFAULT '[]'",
    "missing_keywords_json": "TEXT NOT NULL DEFAULT '[]'",
    "suggestions_json": "TEXT NOT NULL DEFAULT '[]'",
}


def _table_names(connection):
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    return {row[0] for row in rows}


def _add_analysis_detail_columns(connection):
    existing = {
        row[1] for row in connection.execute("PRAGMA table_info(analysis_results)")
    }
    added = set()
    for column, definition in ANALYSIS_DETAIL_COLUMNS.items():
        if column not in existing:
            connection.execute(
                f"ALTER TABLE analysis_results ADD COLUMN {column} {definition}"
            )
            added.add(column)
    return added


def _add_resume_storage_column(connection):
    existing = {
        row[1] for row in connection.execute("PRAGMA table_info(resumes)")
    }
    if "storage_key" not in existing:
        connection.execute("ALTER TABLE resumes ADD COLUMN storage_key TEXT")


def _add_job_match_detail_columns(connection):
    existing = {
        row[1] for row in connection.execute("PRAGMA table_info(job_matches)")
    }
    for column in ("matching_skills_json", "missing_skills_json"):
        if column not in existing:
            connection.execute(
                f"ALTER TABLE job_matches ADD COLUMN {column} TEXT NOT NULL DEFAULT '[]'"
            )


def _details_from_result(result):
    return {
        "strengths_json": json.dumps(result.get("strengths", [])),
        "weaknesses_json": json.dumps(result.get("weaknesses", [])),
        "technical_skills_json": json.dumps(
            result.get("technicalSkills", result.get("skills", []))
        ),
        "missing_skills_json": json.dumps(result.get("missingSkills", [])),
        "missing_keywords_json": json.dumps(result.get("missingKeywords", [])),
        "suggestions_json": json.dumps(result.get("suggestions", [])),
    }


def _backfill_analysis_details(connection, added_columns, logger):
    if not added_columns:
        return
    rows = connection.execute(
        "SELECT id, result_json FROM analysis_results"
    ).fetchall()
    for row in rows:
        try:
            result = json.loads(row["result_json"])
        except (json.JSONDecodeError, TypeError):
            logger.warning("Skipping invalid legacy analysis result %s during migration.", row["id"])
            continue
        details = _details_from_result(result)
        columns = sorted(added_columns)
        assignments = ", ".join(f"{column} = ?" for column in columns)
        values = [details[column] for column in columns]
        connection.execute(
            f"UPDATE analysis_results SET {assignments} WHERE id = ?",
            (*values, row["id"]),
        )


def _copy_legacy_analyses(connection, tables):
    if "analyses" not in tables:
        return
    rows = connection.execute(
        "SELECT id, user_id, resume_id, score, result_json, created_at FROM analyses"
    ).fetchall()
    for row in rows:
        try:
            result = json.loads(row["result_json"])
        except (json.JSONDecodeError, TypeError):
            continue
        details = _details_from_result(result)
        connection.execute(
            """
            INSERT OR IGNORE INTO analysis_results(
                id, user_id, resume_id, score, strengths_json, weaknesses_json,
                technical_skills_json, missing_skills_json, missing_keywords_json,
                suggestions_json, result_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"], row["user_id"], row["resume_id"], row["score"],
                details["strengths_json"], details["weaknesses_json"],
                details["technical_skills_json"], details["missing_skills_json"],
                details["missing_keywords_json"], details["suggestions_json"],
                row["result_json"], row["created_at"],
            ),
        )


def get_db():
    if "db" not in g:
        database_path = Path(current_app.config["DATABASE"])
        database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        g.db = connection
    return g.db


def close_db(error):
    connection = g.pop("db", None)
    if connection is not None:
        if error is not None:
            connection.rollback()
        connection.close()


def init_db(app):
    database_path = Path(app.config["DATABASE"])
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        tables = _table_names(connection)
        if "analyses" in tables and "analysis_results" not in tables:
            connection.execute("ALTER TABLE analyses RENAME TO analysis_results")
        for statement in SCHEMA:
            connection.execute(statement)
        _add_resume_storage_column(connection)
        _add_job_match_detail_columns(connection)
        added_columns = _add_analysis_detail_columns(connection)
        _backfill_analysis_details(connection, added_columns, app.logger)
        if "analyses" in tables and "analysis_results" in tables:
            _copy_legacy_analyses(connection, tables)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
