from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http import cookies
from pathlib import Path
from typing import Callable, Iterator
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"
INSTANCE_DIR.mkdir(exist_ok=True)
DATABASE_PATH = Path(os.environ.get("SMARTPORT_DATABASE", INSTANCE_DIR / "smartport.db"))
SESSION_LIFETIME = 8 * 60 * 60
COOKIE_NAME = "smartport_session"


@contextmanager
def database() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> None:
    with database() as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'operator',
                created_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active'
            )"""
        )
        user_columns = {row["name"] for row in connection.execute("PRAGMA table_info(users)")}
        if "status" not in user_columns:
            connection.execute("ALTER TABLE users ADD COLUMN status TEXT NOT NULL DEFAULT 'active'")
        connection.execute(
            """CREATE TABLE IF NOT EXISTS auth_sessions (
                session_hash TEXT PRIMARY KEY,
                user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                csrf_token TEXT NOT NULL,
                expires_at REAL NOT NULL
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                device_type TEXT NOT NULL,
                location TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                simulated INTEGER NOT NULL DEFAULT 1
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS sensor_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL,
                event_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                simulated INTEGER NOT NULL DEFAULT 1
            )"""
        )
        event_columns = {row["name"] for row in connection.execute("PRAGMA table_info(sensor_events)")}
        if "simulated" not in event_columns:
            connection.execute("ALTER TABLE sensor_events ADD COLUMN simulated INTEGER NOT NULL DEFAULT 1")
        connection.execute(
            """CREATE TABLE IF NOT EXISTS exceptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL,
                title TEXT NOT NULL,
                severity TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                details TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                simulated INTEGER NOT NULL DEFAULT 1,
                acknowledged_by INTEGER REFERENCES users(id),
                assigned_to INTEGER REFERENCES users(id),
                resolved_by INTEGER REFERENCES users(id),
                resolved_at TEXT,
                resolution TEXT NOT NULL DEFAULT ''
            )"""
        )
        exception_columns = {row["name"] for row in connection.execute("PRAGMA table_info(exceptions)")}
        if "simulated" not in exception_columns:
            connection.execute("ALTER TABLE exceptions ADD COLUMN simulated INTEGER NOT NULL DEFAULT 1")
        if "assigned_to" not in exception_columns:
            connection.execute("ALTER TABLE exceptions ADD COLUMN assigned_to INTEGER REFERENCES users(id)")
        if "resolution" not in exception_columns:
            connection.execute("ALTER TABLE exceptions ADD COLUMN resolution TEXT NOT NULL DEFAULT ''")
        connection.execute(
            """CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER REFERENCES users(id),
                action TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                details TEXT NOT NULL,
                created_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS containers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                container_id TEXT NOT NULL UNIQUE,
                iso_type TEXT NOT NULL,
                cargo_status TEXT NOT NULL,
                planned_location TEXT NOT NULL,
                actual_location TEXT NOT NULL,
                verification_status TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                simulated INTEGER NOT NULL DEFAULT 1
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS appointments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                appointment_code TEXT NOT NULL UNIQUE,
                truck_plate TEXT NOT NULL,
                driver_name TEXT NOT NULL,
                container_id TEXT NOT NULL,
                appointment_at TEXT NOT NULL,
                status TEXT NOT NULL,
                simulated INTEGER NOT NULL DEFAULT 1
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS gate_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                gate_id TEXT NOT NULL,
                truck_plate TEXT NOT NULL,
                container_id TEXT NOT NULL,
                rfid_result TEXT NOT NULL,
                ocr_result TEXT NOT NULL,
                weight_kg INTEGER NOT NULL,
                decision TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                simulated INTEGER NOT NULL DEFAULT 1
            )"""
        )
        now = datetime.now(timezone.utc).isoformat()
        demo_devices = [
            ("SIM-OCR-01", "OCR camera", "Gate North", now, 1),
            ("SIM-RFID-02", "RFID reader", "Gate 02", now, 1),
            ("SIM-WIM-02", "Weigh-in-motion", "Gate 02", now, 1),
            ("SIM-BARRIER-G01", "Barrier gate", "Gate 01", now, 1),
            ("SIM-VMS-G01", "Variable message sign", "Gate 01", now, 1),
            ("SIM-CCTV-G01", "CCTV", "Gate 01", now, 1),
            ("SIM-INTERCOM-G02", "IP intercom", "Gate 02", now, 1),
            ("SIM-DRONE-A1", "Drone", "Yard B", now, 1),
            ("SIM-RTG-09", "RTG crane", "Yard B2", now, 1),
        ]
        connection.executemany(
            "INSERT OR IGNORE INTO devices (code, device_type, location, last_seen, simulated) VALUES (?, ?, ?, ?, ?)",
            demo_devices,
        )
        if connection.execute("SELECT COUNT(*) FROM containers").fetchone()[0] == 0:
            connection.executemany(
                """INSERT INTO containers (container_id, iso_type, cargo_status, planned_location,
                   actual_location, verification_status, updated_at, simulated)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 1)""",
                [
                    ("MSCU1234567", "40HC", "Import", "A05-R12-B04-T03", "A05-R12-B04-T03", "verified", now),
                    ("TGHU4567890", "20GP", "Export", "B03-R04-B02-T01", "B05-R01-B02-T01", "mismatch", now),
                    ("MSKU9876543", "40HC", "Export", "C01-R08-B01-T02", "C01-R08-B01-T02", "verified", now),
                ],
            )
        if connection.execute("SELECT COUNT(*) FROM appointments").fetchone()[0] == 0:
            base_time = datetime.now(timezone.utc).replace(second=0, microsecond=0)
            connection.executemany(
                "INSERT INTO appointments (appointment_code, truck_plate, driver_name, container_id, appointment_at, status, simulated) VALUES (?, ?, ?, ?, ?, ?, 1)",
                [
                    ("APT-260928-101", "B 1234 XYZ", "Ahmad Santoso", "MSCU1234567", (base_time - timedelta(minutes=4)).isoformat(), "ARRIVED"),
                    ("APT-260928-102", "B 2222 ABC", "Siti Rahma", "TGHU4567890", (base_time - timedelta(minutes=15)).isoformat(), "COMPLETED"),
                    ("APT-260928-103", "B 7777 XYZ", "Dedi Pratama", "MSKU9876543", (base_time + timedelta(minutes=15)).isoformat(), "WAITING"),
                    ("APT-260928-104", "B 8888 ABC", "Rina Putri", "MSKU9876543", (base_time - timedelta(minutes=30)).isoformat(), "MISSED"),
                ],
            )
        if connection.execute("SELECT COUNT(*) FROM gate_transactions").fetchone()[0] == 0:
            base_time = datetime.now(timezone.utc)
            connection.executemany(
                """INSERT INTO gate_transactions (gate_id, truck_plate, container_id, rfid_result,
                   ocr_result, weight_kg, decision, occurred_at, simulated)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                [
                    ("G02", "B 1234 XYZ", "MSCU1234567", "PASS", "98.7%", 32450, "PASS", (base_time - timedelta(minutes=1)).isoformat()),
                    ("G01", "B 9876 ABC", "TGHU4567890", "PASS", "96.3%", 31800, "EXCEPTION", (base_time - timedelta(minutes=3)).isoformat()),
                    ("G03", "B 2222 ABC", "MSKU9876543", "PASS", "99.1%", 30120, "PASS", (base_time - timedelta(minutes=5)).isoformat()),
                    ("G02", "B 5555 XYZ", "UNKNOWN", "NO READ", "62.4%", 0, "REVIEW", (base_time - timedelta(minutes=8)).isoformat()),
                ],
            )
        if connection.execute("SELECT COUNT(*) FROM sensor_events").fetchone()[0] == 0:
            base_time = datetime.now(timezone.utc)
            demo_events = [
                ("SIM-GATE-02", "gate.truck_entered", {"truck": "B 1234 XYZ", "container": "MSCU1234567", "gate": "G02"}, 1),
                ("SIM-OCR-01", "ocr.read", {"container": "MSCU1234567", "plate": "B 1234 XYZ", "confidence": 0.987}, 2),
                ("SIM-WIM-02", "wim.weight_discrepancy", {"truck": "B 9876 ABC", "weight_kg": 32450, "difference_kg": 650}, 3),
                ("SIM-DRONE-A1", "container.position_verified", {"container": "MSCU1234567", "location": "A05-R12-B04-T03"}, 4),
                ("SIM-RTG-09", "rtg.container_moved", {"container": "MSKU9876543", "from": "C01-R08-B01-T02", "to": "C01-R08-B01-T02"}, 5),
                ("SIM-GATE-01", "gate.validation_failed", {"truck": "B 5555 XYZ", "reason": "booking_not_found", "gate": "G01"}, 6),
            ]
            connection.executemany(
                "INSERT INTO sensor_events (source, event_type, payload_json, occurred_at, simulated) VALUES (?, ?, ?, ?, 1)",
                [(source, event_type, json.dumps(payload, ensure_ascii=False), (base_time - timedelta(minutes=minutes)).isoformat()) for source, event_type, payload, minutes in demo_events],
            )
        if connection.execute("SELECT COUNT(*) FROM exceptions").fetchone()[0] == 0:
            demo_exceptions = [
                ("SIM-WIM-02", "Perbedaan berat terdeteksi", "warning", "Selisih 650 kg dari nilai booking.", now, now, 1),
                ("SIM-RTG-09", "Posisi kontainer perlu diverifikasi", "critical", "Posisi aktual berbeda dari slot target Yard B2.", now, now, 1),
            ]
            connection.executemany(
                """INSERT INTO exceptions (source, title, severity, details, created_at, updated_at, simulated)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                demo_exceptions,
            )


def user_count() -> int:
    with database() as connection:
        return int(connection.execute("SELECT COUNT(*) FROM users").fetchone()[0])


def write_audit(connection, user_id: int | None, action: str, entity_type: str, entity_id: str, details: str = "") -> None:
    connection.execute(
        "INSERT INTO audit_logs (user_id, action, entity_type, entity_id, details, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, action, entity_type, str(entity_id), details, datetime.now(timezone.utc).isoformat()),
    )


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def add_exception(connection, source: str, title: str, severity: str, details: str, simulated: bool = True) -> int:
    now = utc_now()
    cursor = connection.execute(
        """INSERT INTO exceptions (source, title, severity, details, created_at, updated_at, simulated)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (source, title, severity, details, now, now, int(simulated)),
    )
    return int(cursor.lastrowid)


def device_status(last_seen: str) -> str:
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(last_seen)).total_seconds()
    except (TypeError, ValueError):
        return "offline"
    if age <= 90:
        return "online"
    if age <= 300:
        return "stale"
    return "offline"


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return "scrypt$16384$8$1${}${}".format(
        base64.urlsafe_b64encode(salt).decode("ascii"),
        base64.urlsafe_b64encode(digest).decode("ascii"),
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, n_value, r_value, p_value, salt_value, digest_value = encoded.split("$", 5)
        if algorithm != "scrypt":
            return False
        salt = base64.urlsafe_b64decode(salt_value.encode("ascii"))
        expected = base64.urlsafe_b64decode(digest_value.encode("ascii"))
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_value),
            r=int(r_value),
            p=int(p_value),
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def session_hash(session_id: str) -> str:
    return hashlib.sha256(session_id.encode("ascii")).hexdigest()


def request_cookies(environ) -> cookies.SimpleCookie:
    parsed = cookies.SimpleCookie()
    parsed.load(environ.get("HTTP_COOKIE", ""))
    return parsed


def current_session(environ):
    parsed = request_cookies(environ)
    morsel = parsed.get(COOKIE_NAME)
    if morsel is None:
        return None, None

    raw_id = morsel.value
    with database() as connection:
        row = connection.execute(
            """SELECT auth_sessions.session_hash, auth_sessions.csrf_token,
                      users.id AS user_id, users.username, users.role, users.status
               FROM auth_sessions
               LEFT JOIN users ON users.id = auth_sessions.user_id
               WHERE auth_sessions.session_hash = ? AND auth_sessions.expires_at > ?""",
            (session_hash(raw_id), time.time()),
        ).fetchone()
        if row:
            connection.execute(
                "UPDATE auth_sessions SET expires_at = ? WHERE session_hash = ?",
                (time.time() + SESSION_LIFETIME, row["session_hash"]),
            )
    return raw_id, row


def create_session(user_id: int | None) -> tuple[str, str]:
    raw_id = secrets.token_urlsafe(32)
    csrf_value = secrets.token_urlsafe(32)
    with database() as connection:
        connection.execute(
            "INSERT INTO auth_sessions (session_hash, user_id, csrf_token, expires_at) VALUES (?, ?, ?, ?)",
            (session_hash(raw_id), user_id, csrf_value, time.time() + SESSION_LIFETIME),
        )
    return raw_id, csrf_value


def cookie_header(session_id: str, max_age: int = SESSION_LIFETIME) -> tuple[str, str]:
    cookie = cookies.SimpleCookie()
    cookie[COOKIE_NAME] = session_id
    cookie[COOKIE_NAME]["path"] = "/"
    cookie[COOKIE_NAME]["max-age"] = str(max_age)
    cookie[COOKIE_NAME]["httponly"] = True
    cookie[COOKIE_NAME]["samesite"] = "Lax"
    if os.environ.get("SMARTPORT_HTTPS") == "1":
        cookie[COOKIE_NAME]["secure"] = True
    return "Set-Cookie", cookie[COOKIE_NAME].OutputString()


def clear_cookie_header() -> tuple[str, str]:
    return cookie_header("", max_age=0)


def response(start_response, status: str, body: bytes | str = b"", headers=(), content_type="text/html; charset=utf-8"):
    if isinstance(body, str):
        body = body.encode("utf-8")
    response_headers = [("Content-Type", content_type), ("Content-Length", str(len(body))), ("Cache-Control", "no-store")]
    response_headers.extend(headers)
    start_response(status, response_headers)
    return [body]


def redirect(start_response, location: str, headers=()):
    return response(start_response, "303 See Other", b"", [("Location", location), *headers])


def parse_form(environ) -> dict[str, str]:
    try:
        size = min(int(environ.get("CONTENT_LENGTH") or 0), 16384)
    except ValueError:
        size = 0
    values = parse_qs(environ["wsgi.input"].read(size).decode("utf-8", "replace"), keep_blank_values=True)
    return {key: entries[-1] for key, entries in values.items()}


def parse_json(environ) -> dict[str, object]:
    try:
        size = min(int(environ.get("CONTENT_LENGTH") or 0), 16384)
        payload = json.loads(environ["wsgi.input"].read(size).decode("utf-8", "replace"))
        return payload if isinstance(payload, dict) else {}
    except (ValueError, TypeError, json.JSONDecodeError):
        return {}


def csrf_is_valid(environ, form: dict[str, str], auth_session) -> bool:
    supplied = form.get("csrf_token") or environ.get("HTTP_X_CSRF_TOKEN", "")
    return bool(
        auth_session
        and supplied
        and hmac.compare_digest(auth_session["csrf_token"], supplied)
    )


def render_auth(mode: str, csrf_value: str, message: str = "", username: str = "") -> str:
    template = (BASE_DIR / "templates" / "auth.html").read_text(encoding="utf-8")
    setup_mode = mode == "setup"
    register_mode = mode == "register"
    replacements = {
        "__TITLE__": "Buat akun administrator" if setup_mode else "Daftar" if register_mode else "Masuk",
        "__HEADING__": "Buat akun administrator" if setup_mode else "Daftar akun SmartPort" if register_mode else "Masuk ke SmartPort",
        "__INTRO__": "Buat akun pertama untuk mengamankan akses dashboard." if setup_mode else "Daftar akun operator. Akses dashboard tersedia setelah disetujui administrator." if register_mode else "Gunakan akun operator untuk melanjutkan ke dashboard terminal.",
        "__ACTION__": "/setup" if setup_mode else "/register" if register_mode else "/login",
        "__BUTTON__": "Buat akun" if setup_mode or register_mode else "Masuk",
        "__USERNAME__": html.escape(username, quote=True),
        "__CSRF__": html.escape(csrf_value, quote=True),
        "__NOTICE__": f'<p class="notice error" role="alert">{html.escape(message)}</p>' if message else "",
        "__CONFIRM_FIELD__": '<label for="password_confirm">Ulangi kata sandi</label><input id="password_confirm" name="password_confirm" type="password" minlength="12" maxlength="128" autocomplete="new-password" required />' if setup_mode or register_mode else "",
        "__PASSWORD_MIN__": "12" if setup_mode or register_mode else "1",
        "__PASSWORD_AUTOCOMPLETE__": "new-password" if setup_mode or register_mode else "current-password",
        "__ACCOUNT_LINK__": '<p class="auth-switch">Sudah punya akun? <a href="/login">Masuk</a></p>' if register_mode else '<p class="auth-switch">Belum punya akun? <a href="/register">Daftar</a></p>' if mode == "login" else "",
    }
    for marker, value in replacements.items():
        template = template.replace(marker, value)
    return template


def hash_parameter_digest_matches(password: str, encoded: str) -> bool:
    return verify_password(password, encoded)


def application(environ, start_response):
    path = environ.get("PATH_INFO", "/")
    method = environ.get("REQUEST_METHOD", "GET").upper()
    raw_session, auth_session = current_session(environ)
    authenticated = bool(auth_session and auth_session["user_id"] and auth_session["status"] == "active")

    if path == "/health" and method == "GET":
        return response(start_response, "200 OK", json.dumps({"status": "ok", "database": "sqlite"}), content_type="application/json")

    if path == "/auth.css" and method == "GET":
        body = (BASE_DIR / "templates" / "auth.css").read_bytes()
        return response(start_response, "200 OK", body, content_type="text/css; charset=utf-8")

    if path == "/setup":
        if user_count() > 0:
            return redirect(start_response, "/login")
        if method == "GET":
            if not auth_session or auth_session["user_id"] is not None:
                raw_session, csrf_value = create_session(None)
                cookie_headers = [cookie_header(raw_session)]
            else:
                csrf_value = auth_session["csrf_token"]
                cookie_headers = []
            page = render_auth("setup", csrf_value)
            return response(start_response, "200 OK", page, cookie_headers)
        if method == "POST":
            form = parse_form(environ)
            username = form.get("username", "").strip()
            password = form.get("password", "")
            csrf_valid = bool(
                auth_session
                and auth_session["user_id"] is None
                and form.get("csrf_token")
                and hmac.compare_digest(auth_session["csrf_token"], form["csrf_token"])
            )
            message = ""
            status = "400 Bad Request"
            if not csrf_valid:
                message = "Sesi formulir tidak valid. Muat ulang halaman."
            elif not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
                message = "Username harus 3–32 karakter: huruf, angka, titik, garis bawah, atau strip."
            elif len(password) < 12:
                message = "Kata sandi harus memiliki minimal 12 karakter."
            elif password != form.get("password_confirm", ""):
                message = "Konfirmasi kata sandi tidak cocok."
            else:
                try:
                    with database() as connection:
                        cursor = connection.execute(
                            "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
                            (username, hash_password(password), "administrator", datetime.now(timezone.utc).isoformat()),
                        )
                        write_audit(connection, cursor.lastrowid, "user.created", "user", str(cursor.lastrowid), "Initial administrator setup")
                        if auth_session:
                            connection.execute("DELETE FROM auth_sessions WHERE session_hash = ?", (auth_session["session_hash"],))
                    return redirect(start_response, "/login?created=1", [clear_cookie_header()])
                except sqlite3.IntegrityError:
                    message = "Username tersebut sudah digunakan."
            if not auth_session:
                raw_session, csrf_value = create_session(None)
                cookie_headers = [cookie_header(raw_session)]
            else:
                csrf_value = auth_session["csrf_token"]
                cookie_headers = []
            return response(start_response, status, render_auth("setup", csrf_value, message, username), cookie_headers)
        return response(start_response, "405 Method Not Allowed", "Method not allowed")

    if path == "/login":
        if user_count() == 0:
            return redirect(start_response, "/setup")
        if authenticated:
            return redirect(start_response, "/")
        if method == "GET":
            if not auth_session or auth_session["user_id"] is not None:
                raw_session, csrf_value = create_session(None)
                cookie_headers = [cookie_header(raw_session)]
            else:
                csrf_value = auth_session["csrf_token"]
                cookie_headers = []
            query = environ.get("QUERY_STRING", "")
            notice = "Akun administrator berhasil dibuat. Silakan masuk." if "created=1" in query else "Akun berhasil didaftarkan dan menunggu persetujuan administrator." if "registered=1" in query else ""
            return response(start_response, "200 OK", render_auth("login", csrf_value, notice), cookie_headers)
        if method == "POST":
            form = parse_form(environ)
            username = form.get("username", "").strip()
            csrf_valid = bool(
                auth_session
                and auth_session["user_id"] is None
                and form.get("csrf_token")
                and hmac.compare_digest(auth_session["csrf_token"], form["csrf_token"])
            )
            user = None
            if csrf_valid:
                with database() as connection:
                    user = connection.execute(
                        "SELECT id, username, password_hash, role, status FROM users WHERE username = ?",
                        (username,),
                    ).fetchone()
            if not csrf_valid or not user or not verify_password(form.get("password", ""), user["password_hash"]):
                if not auth_session:
                    raw_session, csrf_value = create_session(None)
                    cookie_headers = [cookie_header(raw_session)]
                else:
                    csrf_value = auth_session["csrf_token"]
                    cookie_headers = []
                message = "Sesi formulir tidak valid. Muat ulang halaman." if not csrf_valid else "Username atau kata sandi salah."
                return response(start_response, "401 Unauthorized", render_auth("login", csrf_value, message, username), cookie_headers)
            if user["status"] != "active":
                notice = "Pendaftaran berhasil. Tunggu persetujuan administrator sebelum masuk." if user["status"] == "pending" else "Akun ini tidak memiliki akses. Hubungi administrator."
                return response(start_response, "403 Forbidden", render_auth("login", auth_session["csrf_token"], notice, username))
            new_session, _ = create_session(user["id"])
            with database() as connection:
                write_audit(connection, user["id"], "auth.login", "user", str(user["id"]))
                if auth_session:
                    connection.execute("DELETE FROM auth_sessions WHERE session_hash = ?", (auth_session["session_hash"],))
            return redirect(start_response, "/", [cookie_header(new_session)])
        return response(start_response, "405 Method Not Allowed", "Method not allowed")

    if path == "/register":
        if user_count() == 0:
            return redirect(start_response, "/setup")
        if authenticated:
            return redirect(start_response, "/")
        if method == "GET":
            if not auth_session or auth_session["user_id"] is not None:
                raw_session, csrf_value = create_session(None)
                cookie_headers = [cookie_header(raw_session)]
            else:
                csrf_value = auth_session["csrf_token"]
                cookie_headers = []
            return response(start_response, "200 OK", render_auth("register", csrf_value), cookie_headers)
        if method == "POST":
            form = parse_form(environ)
            username = form.get("username", "").strip()
            password = form.get("password", "")
            csrf_valid = bool(
                auth_session
                and auth_session["user_id"] is None
                and form.get("csrf_token")
                and hmac.compare_digest(auth_session["csrf_token"], form["csrf_token"])
            )
            message = ""
            if not csrf_valid:
                message = "Sesi formulir tidak valid. Muat ulang halaman."
            elif not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
                message = "Username harus 3–32 karakter: huruf, angka, titik, garis bawah, atau strip."
            elif len(password) < 12:
                message = "Kata sandi harus memiliki minimal 12 karakter."
            elif password != form.get("password_confirm", ""):
                message = "Konfirmasi kata sandi tidak cocok."
            else:
                try:
                    with database() as connection:
                        cursor = connection.execute(
                            "INSERT INTO users (username, password_hash, role, status, created_at) VALUES (?, ?, ?, ?, ?)",
                            (username, hash_password(password), "operator", "pending", datetime.now(timezone.utc).isoformat()),
                        )
                        write_audit(connection, cursor.lastrowid, "user.registered", "user", str(cursor.lastrowid), "Awaiting administrator approval")
                        if auth_session:
                            connection.execute("DELETE FROM auth_sessions WHERE session_hash = ?", (auth_session["session_hash"],))
                    return redirect(start_response, "/login?registered=1", [clear_cookie_header()])
                except sqlite3.IntegrityError:
                    message = "Username tersebut sudah digunakan."
            if not auth_session:
                raw_session, csrf_value = create_session(None)
                cookie_headers = [cookie_header(raw_session)]
            else:
                csrf_value = auth_session["csrf_token"]
                cookie_headers = []
            return response(start_response, "400 Bad Request", render_auth("register", csrf_value, message, username), cookie_headers)
        return response(start_response, "405 Method Not Allowed", "Method not allowed")

    if path == "/logout" and method == "POST":
        form = parse_form(environ) if not environ.get("CONTENT_TYPE", "").startswith("application/json") else {}
        csrf_valid = authenticated and csrf_is_valid(environ, form, auth_session)
        if not csrf_valid:
            return response(start_response, "400 Bad Request", "Sesi formulir tidak valid.")
        with database() as connection:
            write_audit(connection, auth_session["user_id"], "auth.logout", "user", str(auth_session["user_id"]))
            connection.execute("DELETE FROM auth_sessions WHERE session_hash = ?", (auth_session["session_hash"],))
        return redirect(start_response, "/login", [clear_cookie_header()])

    if path == "/api/admin/users" and method == "GET":
        if not authenticated:
            return response(start_response, "401 Unauthorized", json.dumps({"error": "authentication_required"}), content_type="application/json")
        if auth_session["role"] != "administrator":
            return response(start_response, "403 Forbidden", json.dumps({"error": "administrator_required"}), content_type="application/json")
        with database() as connection:
            users = connection.execute(
                "SELECT id, username, role, status, created_at FROM users ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, username"
            ).fetchall()
        return response(start_response, "200 OK", json.dumps([dict(user) for user in users]), content_type="application/json")

    if path.startswith("/api/admin/users/") and method == "POST":
        if not authenticated:
            return response(start_response, "401 Unauthorized", json.dumps({"error": "authentication_required"}), content_type="application/json")
        if auth_session["role"] != "administrator":
            return response(start_response, "403 Forbidden", json.dumps({"error": "administrator_required"}), content_type="application/json")
        parts = path.strip("/").split("/")
        form = parse_form(environ)
        payload = parse_json(environ) if environ.get("CONTENT_TYPE", "").startswith("application/json") else form
        if not csrf_is_valid(environ, form, auth_session):
            return response(start_response, "400 Bad Request", json.dumps({"error": "csrf_invalid"}), content_type="application/json")
        try:
            user_id = int(parts[3])
        except (IndexError, ValueError):
            return response(start_response, "404 Not Found", json.dumps({"error": "not_found"}), content_type="application/json")
        with database() as connection:
            target = connection.execute("SELECT id, username, role, status FROM users WHERE id = ?", (user_id,)).fetchone()
            if not target:
                return response(start_response, "404 Not Found", json.dumps({"error": "not_found"}), content_type="application/json")
            if len(parts) == 5 and parts[4] == "approve" and target["status"] == "pending":
                connection.execute("UPDATE users SET status = 'active' WHERE id = ?", (user_id,))
                write_audit(connection, auth_session["user_id"], "user.approved", "user", str(user_id), target["username"])
            elif len(parts) == 5 and parts[4] == "role":
                role = str(payload.get("role", ""))
                allowed_roles = {"operator", "gate_operator", "yard_operator", "supervisor", "maintainer"}
                if role not in allowed_roles:
                    return response(start_response, "400 Bad Request", json.dumps({"error": "invalid_role"}), content_type="application/json")
                connection.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
                write_audit(connection, auth_session["user_id"], "user.role_changed", "user", str(user_id), role)
            else:
                return response(start_response, "409 Conflict", json.dumps({"error": "invalid_user_transition"}), content_type="application/json")
        return response(start_response, "200 OK", json.dumps({"status": "ok"}), content_type="application/json")

    if path == "/api/admin/audit" and method == "GET":
        if not authenticated:
            return response(start_response, "401 Unauthorized", json.dumps({"error": "authentication_required"}), content_type="application/json")
        if auth_session["role"] != "administrator":
            return response(start_response, "403 Forbidden", json.dumps({"error": "administrator_required"}), content_type="application/json")
        with database() as connection:
            rows = connection.execute(
                """SELECT audit_logs.id, users.username, audit_logs.action, audit_logs.entity_type,
                          audit_logs.entity_id, audit_logs.details, audit_logs.created_at
                   FROM audit_logs LEFT JOIN users ON users.id = audit_logs.user_id
                   ORDER BY audit_logs.id DESC LIMIT 50"""
            ).fetchall()
        return response(start_response, "200 OK", json.dumps([dict(row) for row in rows]), content_type="application/json")

    if path == "/api/devices" and method == "GET":
        if not authenticated:
            return response(start_response, "401 Unauthorized", json.dumps({"error": "authentication_required"}), content_type="application/json")
        if auth_session["role"] not in {"administrator", "supervisor", "maintainer"}:
            return response(start_response, "403 Forbidden", json.dumps({"error": "device_monitoring_role_required"}), content_type="application/json")
        with database() as connection:
            devices = connection.execute("SELECT code, device_type, location, last_seen, simulated FROM devices ORDER BY code").fetchall()
        items = [
            {**dict(device), "status": device_status(device["last_seen"]), "simulated": bool(device["simulated"])}
            for device in devices
        ]
        return response(start_response, "200 OK", json.dumps(items), content_type="application/json")

    if path == "/api/overview" and method == "GET":
        if not authenticated:
            return response(start_response, "401 Unauthorized", json.dumps({"error": "authentication_required"}), content_type="application/json")
        with database() as connection:
            active_exceptions = connection.execute("SELECT COUNT(*) FROM exceptions WHERE status != 'resolved'").fetchone()[0]
            total_devices = connection.execute("SELECT COUNT(*) FROM devices").fetchone()[0]
            online_devices = sum(
                1 for row in connection.execute("SELECT last_seen FROM devices")
                if device_status(row["last_seen"]) == "online"
            )
            container_count = connection.execute("SELECT COUNT(*) FROM containers").fetchone()[0]
            transaction_count = connection.execute("SELECT COUNT(*) FROM gate_transactions").fetchone()[0]
            vessel_count = connection.execute("SELECT COUNT(*) FROM (SELECT 1 FROM containers)").fetchone()[0]
        metrics = {
            "vessels_in_port": 14,
            "gate_throughput": 1248,
            "yard_utilization": 67,
            "containers_in_yard": 8452,
            "active_exceptions": int(active_exceptions),
            "equipment_availability": round(online_devices * 100 / total_devices) if total_devices else 0,
            "average_gate_turnaround_minutes": 8.4,
            "transactions_today": int(transaction_count),
            "demo_container_records": int(container_count),
            "simulated": True,
        }
        return response(start_response, "200 OK", json.dumps(metrics), content_type="application/json")

    if path == "/api/operations" and method == "GET":
        if not authenticated:
            return response(start_response, "401 Unauthorized", json.dumps({"error": "authentication_required"}), content_type="application/json")
        if auth_session["role"] not in {"administrator", "supervisor", "gate_operator"}:
            return response(start_response, "403 Forbidden", json.dumps({"error": "gate_operations_role_required"}), content_type="application/json")
        with database() as connection:
            appointments = connection.execute("SELECT * FROM appointments ORDER BY appointment_at DESC LIMIT 100").fetchall()
            transactions = connection.execute("SELECT * FROM gate_transactions ORDER BY occurred_at DESC LIMIT 100").fetchall()
        return response(
            start_response,
            "200 OK",
            json.dumps({
                "appointments": [{**dict(row), "simulated": bool(row["simulated"])} for row in appointments],
                "transactions": [{**dict(row), "simulated": bool(row["simulated"])} for row in transactions],
            }),
            content_type="application/json",
        )

    if path == "/api/containers" and method == "GET":
        if not authenticated:
            return response(start_response, "401 Unauthorized", json.dumps({"error": "authentication_required"}), content_type="application/json")
        if auth_session["role"] not in {"administrator", "supervisor", "yard_operator"}:
            return response(start_response, "403 Forbidden", json.dumps({"error": "yard_operations_role_required"}), content_type="application/json")
        query = parse_qs(environ.get("QUERY_STRING", ""))
        search = query.get("search", [""])[0].strip()[:32]
        with database() as connection:
            if search:
                containers = connection.execute(
                    "SELECT * FROM containers WHERE container_id LIKE ? OR planned_location LIKE ? OR actual_location LIKE ? ORDER BY container_id LIMIT 50",
                    (f"%{search}%", f"%{search}%", f"%{search}%"),
                ).fetchall()
            else:
                containers = connection.execute("SELECT * FROM containers ORDER BY container_id LIMIT 100").fetchall()
        return response(
            start_response,
            "200 OK",
            json.dumps([{**dict(row), "simulated": bool(row["simulated"])} for row in containers]),
            content_type="application/json",
        )

    if path.startswith("/api/containers/") and method == "POST":
        if not authenticated:
            return response(start_response, "401 Unauthorized", json.dumps({"error": "authentication_required"}), content_type="application/json")
        if auth_session["role"] not in {"administrator", "supervisor", "yard_operator"}:
            return response(start_response, "403 Forbidden", json.dumps({"error": "yard_operations_role_required"}), content_type="application/json")
        parts = path.strip("/").split("/")
        form = parse_form(environ) if not environ.get("CONTENT_TYPE", "").startswith("application/json") else {}
        if len(parts) != 4 or parts[3] != "verify":
            return response(start_response, "404 Not Found", json.dumps({"error": "not_found"}), content_type="application/json")
        if not csrf_is_valid(environ, form, auth_session):
            return response(start_response, "400 Bad Request", json.dumps({"error": "csrf_invalid"}), content_type="application/json")
        payload = parse_json(environ)
        actual_location = str(payload.get("actual_location", "")).strip()[:64]
        if not actual_location:
            return response(start_response, "400 Bad Request", json.dumps({"error": "actual_location_required"}), content_type="application/json")
        container_id = parts[2]
        now = utc_now()
        with database() as connection:
            container = connection.execute("SELECT planned_location FROM containers WHERE container_id = ?", (container_id,)).fetchone()
            if not container:
                return response(start_response, "404 Not Found", json.dumps({"error": "container_not_found"}), content_type="application/json")
            is_match = container["planned_location"] == actual_location
            status = "verified" if is_match else "mismatch"
            connection.execute(
                "UPDATE containers SET actual_location = ?, verification_status = ?, updated_at = ? WHERE container_id = ?",
                (actual_location, status, now, container_id),
            )
            if is_match:
                connection.execute(
                    "INSERT INTO sensor_events (source, event_type, payload_json, occurred_at, simulated) VALUES (?, ?, ?, ?, 1)",
                    ("SIM-DRONE-A1", "container.position_verified", json.dumps({"container": container_id, "location": actual_location}), now),
                )
            else:
                add_exception(connection, "SIM-DRONE-A1", "Posisi kontainer tidak cocok", "critical", f"{container_id}: target {container['planned_location']}, terdeteksi {actual_location}")
            write_audit(connection, auth_session["user_id"], "container.position_verified" if is_match else "container.position_mismatch", "container", container_id, actual_location)
        return response(start_response, "200 OK", json.dumps({"container_id": container_id, "status": status, "simulated": True}), content_type="application/json")

    if path == "/api/events" and method == "GET":
        if not authenticated:
            return response(start_response, "401 Unauthorized", json.dumps({"error": "authentication_required"}), content_type="application/json")
        with database() as connection:
            rows = connection.execute("SELECT id, source, event_type, payload_json, occurred_at, simulated FROM sensor_events ORDER BY id DESC LIMIT 100").fetchall()
        events = []
        for row in rows:
            item = dict(row)
            item["payload"] = json.loads(item.pop("payload_json"))
            item["simulated"] = bool(item["simulated"])
            events.append(item)
        return response(start_response, "200 OK", json.dumps(events), content_type="application/json")

    if path == "/api/exceptions" and method == "GET":
        if not authenticated:
            return response(start_response, "401 Unauthorized", json.dumps({"error": "authentication_required"}), content_type="application/json")
        with database() as connection:
            items = connection.execute(
                  """SELECT exceptions.id, exceptions.source, exceptions.title, exceptions.severity,
                         exceptions.status, exceptions.details, exceptions.created_at, exceptions.updated_at,
                         exceptions.simulated, exceptions.acknowledged_by, exceptions.assigned_to,
                         exceptions.resolution, ack_user.username AS acknowledged_by_name,
                         assigned_user.username AS assigned_to_name
                     FROM exceptions
                     LEFT JOIN users AS ack_user ON ack_user.id = exceptions.acknowledged_by
                     LEFT JOIN users AS assigned_user ON assigned_user.id = exceptions.assigned_to
                   ORDER BY CASE exceptions.status WHEN 'open' THEN 0 WHEN 'acknowledged' THEN 1 WHEN 'in_progress' THEN 2 ELSE 3 END,
                            exceptions.id DESC LIMIT 100"""
            ).fetchall()
        return response(
            start_response,
            "200 OK",
            json.dumps([{**dict(item), "simulated": bool(item["simulated"])} for item in items]),
            content_type="application/json",
        )

    if path == "/api/events" and method == "POST":
        if not authenticated:
            return response(start_response, "401 Unauthorized", json.dumps({"error": "authentication_required"}), content_type="application/json")
        if auth_session["role"] not in {"administrator", "supervisor"}:
            return response(start_response, "403 Forbidden", json.dumps({"error": "supervisor_required"}), content_type="application/json")
        payload = parse_json(environ)
        csrf_valid = csrf_is_valid(environ, {}, auth_session)
        source = str(payload.get("source", "")).strip()[:64]
        event_type = str(payload.get("event_type", "")).strip()
        event_payload = payload.get("payload", {})
        allowed_events = {
            "device.heartbeat",
            "device.offline",
            "gate.truck_entered",
            "container.position_mismatch",
            "gate.validation_failed",
            "wim.weight_discrepancy",
            "container.position_verified",
            "rtg.container_moved",
            "ocr.read",
        }
        if not csrf_valid:
            return response(start_response, "400 Bad Request", json.dumps({"error": "csrf_invalid"}), content_type="application/json")
        if not source or event_type not in allowed_events or not isinstance(event_payload, dict):
            return response(start_response, "400 Bad Request", json.dumps({"error": "invalid_event"}), content_type="application/json")

        now = utc_now()
        event_id = 0
        exception_id = None
        exception_templates = {
            "container.position_mismatch": ("Posisi kontainer tidak cocok", "critical"),
            "gate.validation_failed": ("Validasi gate gagal", "warning"),
            "wim.weight_discrepancy": ("Perbedaan berat terdeteksi", "warning"),
            "device.offline": ("Perangkat offline", "critical"),
        }
        with database() as connection:
            cursor = connection.execute(
                "INSERT INTO sensor_events (source, event_type, payload_json, occurred_at, simulated) VALUES (?, ?, ?, ?, 1)",
                (source, event_type, json.dumps(event_payload, ensure_ascii=False), now),
            )
            event_id = int(cursor.lastrowid)
            if event_type in {"device.heartbeat", "device.offline"}:
                device_type = str(event_payload.get("device_type", "IoT device"))[:64]
                location = str(event_payload.get("location", "Unknown"))[:64]
                last_seen = now if event_type == "device.heartbeat" else "2000-01-01T00:00:00+00:00"
                connection.execute(
                    """INSERT INTO devices (code, device_type, location, last_seen, simulated)
                       VALUES (?, ?, ?, ?, 1)
                       ON CONFLICT(code) DO UPDATE SET device_type = excluded.device_type,
                         location = excluded.location, last_seen = excluded.last_seen""",
                    (source, device_type, location, last_seen),
                )
            if event_type == "gate.truck_entered":
                connection.execute(
                    """INSERT INTO gate_transactions (gate_id, truck_plate, container_id, rfid_result,
                       ocr_result, weight_kg, decision, occurred_at, simulated)
                       VALUES (?, ?, ?, ?, ?, ?, 'PROCESSING', ?, 1)""",
                    (
                        str(event_payload.get("gate", "G01"))[:16],
                        str(event_payload.get("truck", "UNKNOWN"))[:24],
                        str(event_payload.get("container", "UNKNOWN"))[:16],
                        str(event_payload.get("rfid", "PENDING"))[:32],
                        str(event_payload.get("ocr", "PENDING"))[:32],
                        int(event_payload.get("weight_kg", 0) or 0),
                        now,
                    ),
                )
            if event_type in exception_templates:
                title, severity = exception_templates[event_type]
                exception_id = add_exception(
                    connection,
                    source,
                    title,
                    severity,
                    json.dumps(event_payload, ensure_ascii=False),
                )
            write_audit(connection, auth_session["user_id"], "event.simulated", "sensor_event", str(event_id), event_type)
        return response(
            start_response,
            "201 Created",
            json.dumps({"event_id": event_id, "exception_id": exception_id, "simulated": True}),
            content_type="application/json",
        )

    if path.startswith("/api/exceptions/") and method == "POST":
        if not authenticated:
            return response(start_response, "401 Unauthorized", json.dumps({"error": "authentication_required"}), content_type="application/json")
        parts = path.strip("/").split("/")
        try:
            exception_id = int(parts[2])
            action = parts[3]
        except (IndexError, ValueError):
            return response(start_response, "404 Not Found", json.dumps({"error": "not_found"}), content_type="application/json")
        if action not in {"acknowledge", "start", "resolve"}:
            return response(start_response, "404 Not Found", json.dumps({"error": "not_found"}), content_type="application/json")
        if action == "start" and auth_session["role"] not in {"administrator", "supervisor", "gate_operator", "yard_operator"}:
            return response(start_response, "403 Forbidden", json.dumps({"error": "operator_role_required"}), content_type="application/json")
        form = parse_form(environ) if not environ.get("CONTENT_TYPE", "").startswith("application/json") else {}
        if not csrf_is_valid(environ, form, auth_session):
            return response(start_response, "400 Bad Request", json.dumps({"error": "csrf_invalid"}), content_type="application/json")
        with database() as connection:
            item = connection.execute("SELECT id, status, source, assigned_to FROM exceptions WHERE id = ?", (exception_id,)).fetchone()
            if not item:
                return response(start_response, "404 Not Found", json.dumps({"error": "not_found"}), content_type="application/json")
            if item["status"] == "resolved":
                return response(start_response, "409 Conflict", json.dumps({"error": "already_resolved"}), content_type="application/json")
            if action == "resolve" and auth_session["role"] not in {"administrator", "supervisor"} and item["assigned_to"] != auth_session["user_id"]:
                return response(start_response, "403 Forbidden", json.dumps({"error": "exception_assignee_required"}), content_type="application/json")
            now = utc_now()
            if action == "acknowledge":
                connection.execute(
                    "UPDATE exceptions SET status = 'acknowledged', acknowledged_by = ?, updated_at = ? WHERE id = ?",
                    (auth_session["user_id"], now, exception_id),
                )
            elif action == "start":
                connection.execute(
                    "UPDATE exceptions SET status = 'in_progress', assigned_to = ?, updated_at = ? WHERE id = ?",
                    (auth_session["user_id"], now, exception_id),
                )
            else:
                payload = parse_json(environ) if environ.get("CONTENT_TYPE", "").startswith("application/json") else form
                resolution = str(payload.get("resolution", ""))[:500]
                if len(resolution.strip()) < 5:
                    return response(start_response, "400 Bad Request", json.dumps({"error": "resolution_note_required"}), content_type="application/json")
                connection.execute(
                    "UPDATE exceptions SET status = 'resolved', resolved_by = ?, resolved_at = ?, updated_at = ?, resolution = ? WHERE id = ?",
                    (auth_session["user_id"], now, now, resolution, exception_id),
                )
            write_audit(connection, auth_session["user_id"], f"exception.{action}", "exception", str(exception_id), item["source"])
        return response(start_response, "200 OK", json.dumps({"status": "ok"}), content_type="application/json")

    if path == "/api/me" and method == "GET":
        if not authenticated:
            return redirect(start_response, "/login")
        body = json.dumps({"id": auth_session["user_id"], "username": auth_session["username"], "role": auth_session["role"], "csrfToken": auth_session["csrf_token"]})
        return response(start_response, "200 OK", body, content_type="application/json")

    if path == "/" and method == "GET":
        if not authenticated:
            return redirect(start_response, "/login")
        return response(start_response, "200 OK", (BASE_DIR / "index.html").read_bytes())

    if path.startswith("/assets/") and method == "GET":
        filename = path.removeprefix("/assets/")
        if not authenticated:
            return redirect(start_response, "/login")
        if filename not in {"styles.css", "app.js"}:
            return response(start_response, "404 Not Found", "Not found")
        content_type = "text/css; charset=utf-8" if filename.endswith(".css") else "text/javascript; charset=utf-8"
        return response(start_response, "200 OK", (BASE_DIR / filename).read_bytes(), content_type=content_type)

    return response(start_response, "404 Not Found", "Not found")


initialize_database()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    with make_server("127.0.0.1", port, application) as server:
        print(f"SmartPort berjalan di http://127.0.0.1:{port}")
        server.serve_forever()
