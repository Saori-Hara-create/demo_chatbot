"""
Microservice 1 (API Gateway & Auth) — Quản lý Tài khoản (PostgreSQL schema auth_svc.users),
Xác thực JWT (HMAC-SHA256) & Phân quyền RBAC 4 vai trò (student, agent, ba, admin).
"""
import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any, Dict, List, Optional, Tuple

import psycopg
from psycopg.rows import dict_row

JWT_SECRET = os.getenv("JWT_SECRET", "ictu-admission-chatbot-jwt-secret-2026")
JWT_TTL_SECONDS = 8 * 3600

ROLE_LABELS = {
    "student": "Thí sinh",
    "agent": "Tư vấn viên",
    "ba": "Quản trị viên BA",
    "admin": "Quản trị hệ thống",
}

ROLE_ALLOWED_TABS = {
    "student": ["student", "account"],
    "agent": ["student", "agent", "account"],
    "ba": ["student", "cms", "account"],
    "admin": ["student", "agent", "cms", "monitor", "account"],
}


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(s: str) -> bytes:
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode((s + pad).encode("ascii"))


def hash_password(password: str) -> str:
    return hashlib.sha256(f"ictu_salt_2026:{password}".encode("utf-8")).hexdigest()


def create_jwt(user: Dict[str, Any]) -> str:
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    now = int(time.time())
    payload_obj = {
        "sub": str(user["id"]),
        "username": user["username"],
        "full_name": user["full_name"],
        "role": user["role"],
        "iat": now,
        "exp": now + JWT_TTL_SECONDS,
    }
    payload = _b64url_encode(json.dumps(payload_obj, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(JWT_SECRET.encode("utf-8"), f"{header}.{payload}".encode("ascii"), hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url_encode(sig)}"


def verify_jwt(token: str) -> Optional[Dict[str, Any]]:
    try:
        parts = token.strip().split(".")
        if len(parts) != 3:
            return None
        header, payload, sig_b64 = parts
        expected = hmac.new(JWT_SECRET.encode("utf-8"), f"{header}.{payload}".encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(_b64url_encode(expected), sig_b64):
            return None
        data = json.loads(_b64url_decode(payload).decode("utf-8"))
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        return data
    except Exception:
        return None


class AuthDatabase:
    def __init__(self, dsn: str, schema: str = "auth_svc"):
        self.dsn = dsn
        self.schema = schema
        self._init_schema()
        self._seed_defaults()

    def _connect(self) -> psycopg.Connection:
        conn = psycopg.connect(self.dsn, row_factory=dict_row)
        with conn.cursor() as cur:
            cur.execute(f"SET search_path TO {self.schema}, public")
        return conn

    def _init_schema(self):
        with psycopg.connect(self.dsn, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(f"CREATE SCHEMA IF NOT EXISTS {self.schema}")
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        id SERIAL PRIMARY KEY,
                        username TEXT UNIQUE NOT NULL,
                        password_hash TEXT NOT NULL,
                        full_name TEXT NOT NULL,
                        role TEXT NOT NULL,
                        is_active INTEGER NOT NULL DEFAULT 1,
                        created_at TEXT NOT NULL,
                        last_login_at TEXT DEFAULT NULL
                    )
                    """
                )
            conn.commit()

    def _seed_defaults(self):
        defaults = [
            ("thisinh", "123456", "Thí sinh Tuyển sinh ICTU", "student"),
            ("tuvanvien", "123456", "Cán bộ Tư vấn Tuyển sinh", "agent"),
            ("quantri_ba", "123456", "Cán bộ Quản trị Tri thức (BA)", "ba"),
            ("admin", "123456", "Quản trị viên Hệ thống ICTU", "admin"),
        ]
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            with conn.cursor() as cur:
                for uname, pwd, fname, role in defaults:
                    cur.execute(
                        """
                        INSERT INTO users (username, password_hash, full_name, role, is_active, created_at)
                        VALUES (%s, %s, %s, %s, 1, %s)
                        ON CONFLICT (username) DO NOTHING
                        """,
                        (uname, hash_password(pwd), fname, role, now),
                    )
            conn.commit()

    def _public_user(self, row) -> Dict[str, Any]:
        d = dict(row)
        d.pop("password_hash", None)
        d["role_label"] = ROLE_LABELS.get(d["role"], d["role"])
        d["allowed_tabs"] = ROLE_ALLOWED_TABS.get(d["role"], ["student", "account"])
        return d

    def authenticate(self, username: str, password: str) -> Tuple[Optional[Dict[str, Any]], str]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM users WHERE username = %s", (username.strip().lower(),))
                row = cur.fetchone()
                if not row or row["password_hash"] != hash_password(password):
                    return None, "Tên đăng nhập hoặc mật khẩu không chính xác."
                if not row["is_active"]:
                    return None, "Tài khoản này đang bị tạm khóa bởi Quản trị viên."
                now = time.strftime("%Y-%m-%d %H:%M:%S")
                cur.execute(
                    "UPDATE users SET last_login_at = %s WHERE id = %s RETURNING *",
                    (now, row["id"]),
                )
                updated = cur.fetchone()
            conn.commit()
            return self._public_user(updated), ""

    def get_user_by_id(self, user_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM users WHERE id = %s", (user_id,))
                row = cur.fetchone()
                return self._public_user(row) if row else None

    def list_users(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM users ORDER BY id ASC")
                return [self._public_user(r) for r in cur.fetchall()]

    def create_user(self, username: str, password: str, full_name: str, role: str) -> Tuple[Optional[Dict[str, Any]], str]:
        uname = username.strip().lower()
        if role not in ROLE_LABELS:
            return None, "Vai trò không hợp lệ."
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM users WHERE username = %s", (uname,))
                if cur.fetchone():
                    return None, f"Tên đăng nhập '{uname}' đã tồn tại."
                cur.execute(
                    """
                    INSERT INTO users (username, password_hash, full_name, role, is_active, created_at)
                    VALUES (%s, %s, %s, %s, 1, %s)
                    RETURNING *
                    """,
                    (uname, hash_password(password), full_name.strip(), role, now),
                )
                row = cur.fetchone()
            conn.commit()
            return self._public_user(row), ""

    def toggle_user(self, user_id: int) -> Tuple[Optional[Dict[str, Any]], str]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM users WHERE id = %s", (user_id,))
                row = cur.fetchone()
                if not row:
                    return None, "Không tìm thấy tài khoản."
                if row["username"] == "admin":
                    return None, "Không thể khóa tài khoản Quản trị hệ thống mặc định."
                new_st = 0 if row["is_active"] else 1
                cur.execute(
                    "UPDATE users SET is_active = %s WHERE id = %s RETURNING *",
                    (new_st, user_id),
                )
                updated = cur.fetchone()
            conn.commit()
            return self._public_user(updated), ""
