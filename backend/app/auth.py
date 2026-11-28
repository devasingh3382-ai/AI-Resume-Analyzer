import base64
import hashlib
import hmac
import re
import secrets
import smtplib
import ssl
import time
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from functools import wraps

from flask import Blueprint, current_app, jsonify, request, session

from .database import get_db


auth_api = Blueprint("auth", __name__)
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
OTP_PATTERN = re.compile(r"^[0-9]{6}$")


def api_error(message, status):
    return jsonify({"error": message, "message": message}), status


def json_payload():
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


def normalize_email(value):
    return value.strip().lower() if isinstance(value, str) else ""


def mail_is_configured():
    return bool(current_app.config["SMTP_HOST"] and current_app.config["SMTP_FROM"])


def send_otp_email(email, code):
    if not mail_is_configured():
        raise RuntimeError("SMTP_HOST and SMTP_FROM must be configured for email verification.")

    message = EmailMessage()
    message["Subject"] = "Your AI Resume Analyzer verification code"
    message["From"] = current_app.config["SMTP_FROM"]
    message["To"] = email
    message.set_content(
        f"Your verification code is {code}. It expires in "
        f"{current_app.config['OTP_TTL_SECONDS'] // 60} minutes."
    )

    host = current_app.config["SMTP_HOST"]
    port = current_app.config["SMTP_PORT"]
    username = current_app.config["SMTP_USERNAME"]
    password = current_app.config["SMTP_PASSWORD"]
    if current_app.config["SMTP_USE_SSL"]:
        with smtplib.SMTP_SSL(host, port, timeout=10, context=ssl.create_default_context()) as server:
            if username:
                server.login(username, password)
            server.send_message(message)
        return

    with smtplib.SMTP(host, port, timeout=10) as server:
        if current_app.config["SMTP_USE_TLS"]:
            server.starttls(context=ssl.create_default_context())
        if username:
            server.login(username, password)
        server.send_message(message)


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return "scrypt${}${}".format(
        base64.urlsafe_b64encode(salt).decode("ascii"),
        base64.urlsafe_b64encode(digest).decode("ascii"),
    )


def verify_password(password, encoded):
    try:
        algorithm, salt_text, digest_text = encoded.split("$", 2)
        if algorithm != "scrypt":
            return False
        salt = base64.urlsafe_b64decode(salt_text)
        expected = base64.urlsafe_b64decode(digest_text)
    except (ValueError, TypeError):
        return False
    actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return hmac.compare_digest(actual, expected)


def otp_hash(user_id, code):
    secret = str(current_app.config["SECRET_KEY"]).encode("utf-8")
    value = f"{user_id}:{code}".encode("utf-8")
    return hmac.new(secret, value, hashlib.sha256).hexdigest()


def create_otp(db, user_id):
    code = f"{secrets.randbelow(1_000_000):06d}"
    now = int(time.time())
    expires_at = now + current_app.config["OTP_TTL_SECONDS"]
    db.execute(
        """
        INSERT INTO otp_codes(user_id, code_hash, expires_at, created_at, attempts)
        VALUES (?, ?, ?, ?, 0)
        ON CONFLICT(user_id) DO UPDATE SET
            code_hash = excluded.code_hash,
            expires_at = excluded.expires_at,
            created_at = excluded.created_at,
            attempts = 0
        """,
        (user_id, otp_hash(user_id, code), expires_at, now),
    )
    db.commit()
    return code


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return get_db().execute(
        "SELECT id, name, email, is_verified FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None or not user["is_verified"]:
            return api_error("Authentication required.", 401)
        return view(*args, **kwargs)

    return wrapped


def deliver_otp(email, code):
    try:
        send_otp_email(email, code)
    except (OSError, smtplib.SMTPException, RuntimeError):
        current_app.logger.exception("Unable to deliver email verification code.")
        return api_error("Email delivery is unavailable. Check SMTP configuration and try again.", 503)
    return None


@auth_api.post("/api/auth/register")
def register():
    data = json_payload()
    name = data.get("name", "").strip() if isinstance(data.get("name"), str) else ""
    email = normalize_email(data.get("email"))
    password = data.get("password")
    if not 2 <= len(name) <= 80:
        return api_error("Name must contain between 2 and 80 characters.", 400)
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        return api_error("Enter a valid email address.", 400)
    if not isinstance(password, str) or not 8 <= len(password) <= 128:
        return api_error("Password must contain between 8 and 128 characters.", 400)
    db = get_db()
    if db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone():
        return api_error("An account with this email already exists.", 409)

    user_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    db.execute(
        """
        INSERT INTO users(id, name, email, password_hash, is_verified, created_at)
        VALUES (?, ?, ?, ?, 1, ?)
        """,
        (user_id, name, email, hash_password(password), created_at),
    )
    db.commit()
    session.clear()
    session["user_id"] = user_id
    return jsonify({"message": "Registration successful.", "requiresOtp": False}), 201


@auth_api.post("/api/auth/login")
def login():
    data = json_payload()
    email = normalize_email(data.get("email"))
    password = data.get("password")
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        return api_error("Enter a valid email address.", 400)
    if not isinstance(password, str) or not 1 <= len(password) <= 128:
        return api_error("Enter your password.", 400)

    user = get_db().execute(
        "SELECT id, password_hash, is_verified FROM users WHERE email = ?",
        (email,),
    ).fetchone()
    if user is None or not verify_password(password, user["password_hash"]):
        return api_error("Email or password is incorrect.", 401)
    session.clear()
    session["user_id"] = user["id"]
    return jsonify({"message": "Login successful."})


@auth_api.post("/api/auth/verify-otp")
def verify_otp():
    data = json_payload()
    email = normalize_email(data.get("email"))
    code = data.get("otp")
    if not EMAIL_PATTERN.fullmatch(email):
        return api_error("Enter a valid email address.", 400)
    if not isinstance(code, str) or not OTP_PATTERN.fullmatch(code):
        return api_error("Enter the 6-digit verification code.", 400)

    db = get_db()
    user = db.execute(
        "SELECT id, is_verified FROM users WHERE email = ?",
        (email,),
    ).fetchone()
    if user is None:
        return api_error("The verification code is invalid or expired.", 400)
    if user["is_verified"]:
        session["user_id"] = user["id"]
        return jsonify({"message": "Email already verified."})

    otp = db.execute(
        "SELECT code_hash, expires_at, attempts FROM otp_codes WHERE user_id = ?",
        (user["id"],),
    ).fetchone()
    if otp is None or otp["expires_at"] < int(time.time()):
        db.execute("DELETE FROM otp_codes WHERE user_id = ?", (user["id"],))
        db.commit()
        return api_error("The verification code is invalid or expired.", 400)
    if otp["attempts"] >= current_app.config["OTP_MAX_ATTEMPTS"]:
        db.execute("DELETE FROM otp_codes WHERE user_id = ?", (user["id"],))
        db.commit()
        return api_error("Too many incorrect attempts. Request a new code.", 429)
    if not hmac.compare_digest(otp_hash(user["id"], code), otp["code_hash"]):
        db.execute(
            "UPDATE otp_codes SET attempts = attempts + 1 WHERE user_id = ?",
            (user["id"],),
        )
        db.commit()
        return api_error("The verification code is invalid or expired.", 400)

    db.execute("UPDATE users SET is_verified = 1 WHERE id = ?", (user["id"],))
    db.execute("DELETE FROM otp_codes WHERE user_id = ?", (user["id"],))
    db.commit()
    session.clear()
    session["user_id"] = user["id"]
    return jsonify({"message": "Email verified successfully."})


@auth_api.post("/api/auth/resend-otp")
def resend_otp():
    data = json_payload()
    email = normalize_email(data.get("email"))
    if not EMAIL_PATTERN.fullmatch(email):
        return api_error("Enter a valid email address.", 400)
    if not mail_is_configured():
        return api_error("Email verification is not configured. Set SMTP_HOST and SMTP_FROM.", 503)

    db = get_db()
    user = db.execute(
        "SELECT id, is_verified FROM users WHERE email = ?",
        (email,),
    ).fetchone()
    if user is None or user["is_verified"]:
        return jsonify({"message": "If the account needs verification, a code has been sent."})

    previous = db.execute(
        "SELECT created_at FROM otp_codes WHERE user_id = ?",
        (user["id"],),
    ).fetchone()
    if previous and int(time.time()) - previous["created_at"] < 30:
        return api_error("Please wait before requesting another code.", 429)

    code = create_otp(db, user["id"])
    delivery_error = deliver_otp(email, code)
    if delivery_error:
        return delivery_error
    return jsonify({"message": "If the account needs verification, a code has been sent."})


@auth_api.post("/api/auth/logout")
def logout():
    session.clear()
    return jsonify({"message": "Logged out."})


@auth_api.get("/api/profile")
@login_required
def get_profile():
    user = current_user()
    return jsonify({"profile": {"name": user["name"], "email": user["email"]}})


@auth_api.put("/api/profile")
@login_required
def update_profile():
    data = json_payload()
    name = data.get("name", "").strip() if isinstance(data.get("name"), str) else ""
    email = normalize_email(data.get("email"))
    user = current_user()
    if not 2 <= len(name) <= 80:
        return api_error("Name must contain between 2 and 80 characters.", 400)
    if email and email != user["email"]:
        return api_error("Email changes require a separate verification flow.", 400)
    get_db().execute("UPDATE users SET name = ? WHERE id = ?", (name, user["id"]))
    get_db().commit()
    return jsonify({"message": "Profile updated.", "profile": {"name": name, "email": user["email"]}})
