"""College Complaint Management System - Flask backend.

Roles: student, handler (complaint handler / staff), admin.
Database: MySQL by default, or SQLite when DB_ENGINE=sqlite (handy for a quick demo).
See README.md for setup.
"""
import csv
import hashlib
import io
import os
import re
import secrets
import smtplib
import sqlite3
import sys
import threading
import uuid
from datetime import datetime, timedelta
from email.message import EmailMessage
from functools import wraps

from flask import Flask, Response, g, jsonify, request, send_from_directory, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

BASE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder="static", static_url_path="")
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-this-key")
app.config.update(
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,      # 5 MB upload limit
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

ENGINE = os.environ.get("DB_ENGINE", "mysql").lower()
SQLITE_PATH = os.environ.get("SQLITE_PATH", os.path.join(BASE, "cms.db"))
UPLOAD_DIR = os.path.join(BASE, "uploads")
BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:5000").rstrip("/")
DEBUG = os.environ.get("APP_DEBUG", "1") == "1"
ALLOWED_EXT = {"png", "jpg", "jpeg", "gif", "webp", "pdf"}

CATEGORIES = ["Academics", "Hostel", "Transport", "Canteen", "Infrastructure",
              "Library", "IT / Wi-Fi", "Harassment or Ragging", "Other"]
PRIORITIES = ["Low", "Medium", "High"]
STATUSES = ["Pending", "In Progress", "Resolved", "Rejected"]
OPEN = ("Pending", "In Progress")
# Who can register and raise complaints (all use the "student" role = complainant).
USER_TYPES = ["Student", "Teacher", "Non-teaching staff"]
# Automatic assignment: each category is routed to a default department.
AUTO_DEPT = {
    "Academics": "Academic Office", "Hostel": "Hostel Administration",
    "Transport": "Transport Office", "Canteen": "Canteen Committee",
    "Infrastructure": "Maintenance", "Library": "Library",
    "IT / Wi-Fi": "IT Services", "Harassment or Ragging": "Anti-Ragging Cell",
    "Other": "General Administration",
}
# Categories where the complainant may NOT pick a named person (kept confidential).
CONFIDENTIAL = ("Harassment or Ragging",)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------------------------------------------------------- database
def db():
    if "db" not in g:
        if ENGINE == "sqlite":
            con = sqlite3.connect(SQLITE_PATH)
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA foreign_keys = ON")
        else:
            import mysql.connector
            con = mysql.connector.connect(
                host=os.environ.get("DB_HOST", "localhost"),
                user=os.environ.get("DB_USER", "root"),
                password=os.environ.get("DB_PASSWORD", ""),
                database=os.environ.get("DB_NAME", "college_cms"),
            )
        g.db = con
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    con = g.pop("db", None)
    if con is not None:
        con.close()


def _sql(sql):
    return sql.replace("%s", "?") if ENGINE == "sqlite" else sql


def q(sql, params=(), one=False):
    """Run a SELECT and return a list of dicts (or one dict / None)."""
    con = db()
    if ENGINE == "sqlite":
        rows = [dict(r) for r in con.execute(_sql(sql), params).fetchall()]
    else:
        cur = con.cursor(dictionary=True)
        cur.execute(sql, params)
        rows = cur.fetchall()
        cur.close()
    if one:
        return rows[0] if rows else None
    return rows


def run(sql, params=()):
    """Run INSERT/UPDATE/DELETE, commit, and return lastrowid."""
    con = db()
    if ENGINE == "sqlite":
        cur = con.execute(_sql(sql), params)
    else:
        cur = con.cursor()
        cur.execute(sql, params)
    rid = cur.lastrowid
    con.commit()
    if ENGINE != "sqlite":
        cur.close()
    return rid


# ---------------------------------------------------------------- helpers
def now():
    return datetime.now().replace(microsecond=0)


def stamp(d=None):
    return (d or now()).strftime("%Y-%m-%d %H:%M:%S")


def to_dt(v):
    if v is None or isinstance(v, datetime):
        return v
    return datetime.strptime(str(v)[:19], "%Y-%m-%d %H:%M:%S")


def iso(v):
    d = to_dt(v)
    return d.strftime("%Y-%m-%dT%H:%M:%S") if d else None


def err(msg, code=400):
    return jsonify(error=msg), code


def body():
    return request.get_json(silent=True) or {}


def clean(v, n=None):
    s = v.strip() if isinstance(v, str) else ("" if v is None else str(v).strip())
    return s[:n] if n else s


def as_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def sha(token):
    return hashlib.sha256(token.encode()).hexdigest()


def log(action, uid=None):
    if uid is None:
        u = current_user()
        uid = u["id"] if u else None
    run("INSERT INTO activity_log (user_id, action, created_at) VALUES (%s,%s,%s)",
        (uid, action[:255], stamp()))


# ---------------------------------------------------------------- email
def send_mail(to, subject, text):
    """Send an email in the background. Without SMTP settings it prints to the console."""
    if not to:
        return
    host = os.environ.get("SMTP_HOST")
    if not host:
        print(f"\n[EMAIL - SMTP not configured, printed instead]\nTo: {to}\nSubject: {subject}\n{text}\n",
              flush=True)
        return

    def go():
        try:
            m = EmailMessage()
            m["From"] = os.environ.get("MAIL_FROM") or os.environ.get("SMTP_USER", "noreply@localhost")
            m["To"] = to
            m["Subject"] = subject
            m.set_content(text)
            with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587")), timeout=20) as s:
                s.starttls()
                if os.environ.get("SMTP_USER"):
                    s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASS", ""))
                s.send_message(m)
        except Exception as e:  # never break a request because email failed
            print("[EMAIL ERROR]", e, flush=True)

    threading.Thread(target=go, daemon=True).start()


def notify(to, subject, text):
    send_mail(to, "[Complaint Portal] " + subject, f"{text}\n\nOpen the portal: {BASE_URL}\n")


# ---------------------------------------------------------------- auth
def current_user():
    uid = session.get("uid")
    if not uid:
        return None
    if "user" not in g:
        g.user = q("SELECT u.*, d.name AS department FROM users u "
                   "LEFT JOIN departments d ON d.id = u.department_id "
                   "WHERE u.id=%s AND u.active=1", (uid,), one=True)
    return g.user


def login_required(*roles):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **k):
            u = current_user()
            if not u:
                return err("Please sign in first.", 401)
            if roles and u["role"] not in roles:
                return err("You don't have permission to do this.", 403)
            return fn(*a, **k)
        return wrapper
    return deco


def user_json(u):
    return {
        "id": u["id"], "name": u["name"], "email": u["email"], "role": u["role"],
        "user_type": u.get("user_type") or "Student",
        "roll_no": u.get("roll_no"), "phone": u.get("phone"), "branch": u.get("branch"),
        "year_of_study": u.get("year_of_study"), "department_id": u.get("department_id"),
        "department": u.get("department"), "active": bool(u.get("active", 1)),
        "created_at": iso(u.get("created_at")),
    }


# ---------------------------------------------------------------- complaints
C_SELECT = ("SELECT c.*, s.name AS student_name, s.roll_no AS student_roll, s.email AS student_email, "
            "s.user_type AS student_type, cu.name AS concerned_name, cu.role AS concerned_role, "
            "cu.user_type AS concerned_type, "
            "d.name AS department, h.name AS handler_name, h.email AS handler_email "
            "FROM complaints c JOIN users s ON s.id = c.student_id "
            "LEFT JOIN departments d ON d.id = c.department_id "
            "LEFT JOIN users h ON h.id = c.handler_id "
            "LEFT JOIN users cu ON cu.id = c.concerned_user_id ")


def get_c(code):
    return q(C_SELECT + "WHERE c.code=%s", (clean(code).upper(),), one=True)


def shared_with(u, c):
    """True when the admin has sent this complaint to this user (e.g. a teacher) to view and track."""
    return q("SELECT id FROM complaint_shares WHERE complaint_id=%s AND user_id=%s",
             (c["id"], u["id"]), one=True) is not None


def has_access(u, c):
    if u["role"] == "admin":
        return True
    if u["role"] == "student" and c["student_id"] == u["id"]:
        return True
    if u["role"] == "handler" and (c["handler_id"] == u["id"] or (
            u["department_id"] is not None and c["department_id"] == u["department_id"])):
        return True
    return shared_with(u, c)


def can_update_status(u, c):
    """Only the admin and the handlers responsible for a complaint change its status."""
    if u["role"] == "admin":
        return True
    return u["role"] == "handler" and (c["handler_id"] == u["id"] or (
        u["department_id"] is not None and c["department_id"] == u["department_id"]))


def is_overdue(c):
    if c["status"] not in OPEN:
        return False
    limit = timedelta(hours=24 if c["priority"] == "High" else 72)
    return now() - to_dt(c["created_at"]) > limit


def hidden(c, u):
    """Anonymous complaints show the complainant's identity only to the complainant."""
    return bool(c["is_anonymous"]) and c["student_id"] != u["id"]


def complaint_json(c, u):
    hide = hidden(c, u)
    return {
        "code": c["code"], "category": c["category"], "priority": c["priority"],
        "title": c["title"], "description": c["description"], "status": c["status"],
        "anonymous": bool(c["is_anonymous"]),
        "student": "Anonymous user" if hide else c["student_name"],
        "user_type": None if hide else (c.get("student_type") or "Student"),
        "roll": None if hide else c["student_roll"],
        "department_id": c["department_id"], "department": c["department"],
        "handler_id": c["handler_id"], "handler": c["handler_name"],
        "has_attachment": bool(c["attachment"]), "attachment_name": c["attachment_name"],
        "about": ({"name": c.get("concerned_name"),
                   "type": "Complaint handler" if c.get("concerned_role") == "handler" else (c.get("concerned_type") or "Staff")}
                  if c.get("concerned_name") else None),
        "place": c.get("place") or "",
        "created_at": iso(c["created_at"]), "updated_at": iso(c["updated_at"]),
        "resolved_at": iso(c["resolved_at"]), "overdue": is_overdue(c),
    }


def scoped(u, args):
    """Complaints this user may see, with optional filters and search."""
    where, p = [], []
    shared = "c.id IN (SELECT complaint_id FROM complaint_shares WHERE user_id=%s)"
    if u["role"] == "student":
        where.append("(c.student_id=%s OR " + shared + ")")
        p += [u["id"], u["id"]]
    elif u["role"] == "handler":
        where.append("(c.handler_id=%s OR c.department_id=%s OR " + shared + ")")
        p += [u["id"], u["department_id"] if u["department_id"] is not None else -1, u["id"]]
    for key, col, allowed in (("status", "c.status", STATUSES),
                              ("category", "c.category", CATEGORIES),
                              ("priority", "c.priority", PRIORITIES)):
        v = args.get(key)
        if v in allowed:
            where.append(col + "=%s")
            p.append(v)
    dep = as_int(args.get("department"))
    if dep:
        where.append("c.department_id=%s")
        p.append(dep)
    s = clean(args.get("q"), 100)
    if s:
        like = "%" + s + "%"
        where.append("(c.code LIKE %s OR c.title LIKE %s OR c.description LIKE %s "
                     "OR (c.is_anonymous=0 AND (s.name LIKE %s OR s.roll_no LIKE %s)))")
        p += [like] * 5
    sql = C_SELECT + ("WHERE " + " AND ".join(where) if where else "") + " ORDER BY c.id DESC"
    rows = q(sql, p)
    if args.get("overdue") == "1":
        rows = [r for r in rows if is_overdue(r)]
    return rows


def add_history(cid, status, note, uid):
    run("INSERT INTO complaint_history (complaint_id, status, note, changed_by, changed_at) "
        "VALUES (%s,%s,%s,%s,%s)", (cid, status, (note or "")[:500], uid, stamp()))


def touch(cid):
    run("UPDATE complaints SET updated_at=%s WHERE id=%s", (stamp(), cid))


# ================================================================ routes
@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/api/meta")
def meta():
    return jsonify(categories=CATEGORIES, priorities=PRIORITIES, statuses=STATUSES, user_types=USER_TYPES,
                   auto_dept=AUTO_DEPT, confidential=list(CONFIDENTIAL),
                   dev_mode=DEBUG and not os.environ.get("SMTP_HOST"))


# ---------------------------------------------------------------- account
@app.post("/api/register")
def register():
    d = body()
    name, email = clean(d.get("name"), 100), clean(d.get("email"), 120).lower()
    roll, pw = clean(d.get("roll_no"), 30).upper(), d.get("password") or ""
    utype = d.get("user_type") or "Student"
    if utype not in USER_TYPES:
        return err("Choose who you are: Student, Teacher or Non-teaching staff.")
    if not (name and email and roll):
        return err("Name, email and roll number / employee ID are required.")
    if not EMAIL_RE.match(email):
        return err("Enter a valid email address.")
    if len(pw) < 6:
        return err("Password must be at least 6 characters.")
    if q("SELECT id FROM users WHERE email=%s", (email,), one=True):
        return err("An account with this email already exists.")
    if q("SELECT id FROM users WHERE roll_no=%s", (roll,), one=True):
        return err("This roll number / employee ID is already registered.")
    uid = run("INSERT INTO users (name, email, password_hash, role, user_type, roll_no, phone, branch, "
              "year_of_study, active, created_at) VALUES (%s,%s,%s,'student',%s,%s,%s,%s,%s,1,%s)",
              (name, email, generate_password_hash(pw), utype, roll, clean(d.get("phone"), 20),
               clean(d.get("branch"), 60), clean(d.get("year_of_study"), 10) if utype == "Student" else "",
               stamp()))
    session.clear()
    session["uid"] = uid
    log(f"Registered as {utype.lower()}", uid)
    return jsonify(user=user_json(current_user())), 201


@app.post("/api/login")
def login():
    d = body()
    email = clean(d.get("email"), 120).lower()
    u = q("SELECT * FROM users WHERE email=%s", (email,), one=True)
    if not u or not check_password_hash(u["password_hash"], d.get("password") or ""):
        return err("Wrong email or password.", 401)
    if not u["active"]:
        return err("This account has been deactivated. Contact the admin.", 403)
    session.clear()
    session["uid"] = u["id"]
    log("Signed in", u["id"])
    return jsonify(user=user_json(current_user()))


@app.post("/api/logout")
def logout():
    u = current_user()
    if u:
        log("Signed out", u["id"])
    session.clear()
    return jsonify(ok=True)


@app.get("/api/me")
def me():
    u = current_user()
    return jsonify(user=user_json(u) if u else None)


@app.put("/api/me")
@login_required()
def update_me():
    u, d = current_user(), body()
    name = clean(d.get("name"), 100)
    if not name:
        return err("Name can't be empty.")
    run("UPDATE users SET name=%s, phone=%s, branch=%s, year_of_study=%s WHERE id=%s",
        (name, clean(d.get("phone"), 20), clean(d.get("branch"), 60),
         clean(d.get("year_of_study"), 10), u["id"]))
    g.pop("user", None)
    log("Updated profile")
    return jsonify(user=user_json(current_user()))


@app.post("/api/me/password")
@login_required()
def change_password():
    u, d = current_user(), body()
    if not check_password_hash(u["password_hash"], d.get("current") or ""):
        return err("Your current password is wrong.")
    new = d.get("new") or ""
    if len(new) < 6:
        return err("New password must be at least 6 characters.")
    run("UPDATE users SET password_hash=%s WHERE id=%s", (generate_password_hash(new), u["id"]))
    log("Changed password")
    return jsonify(ok=True)


@app.post("/api/forgot")
def forgot():
    email = clean(body().get("email"), 120).lower()
    u = q("SELECT id, name, email FROM users WHERE email=%s AND active=1", (email,), one=True)
    out = {"ok": True, "message": "If that email is registered, a reset link has been sent to it."}
    if u:
        token = secrets.token_urlsafe(32)
        run("INSERT INTO password_resets (user_id, token_hash, expires_at, used) VALUES (%s,%s,%s,0)",
            (u["id"], sha(token), stamp(now() + timedelta(minutes=30))))
        link = f"{BASE_URL}/#reset/{token}"
        notify(u["email"], "Reset your password",
               f"Hi {u['name']},\n\nUse this link within 30 minutes to set a new password:\n{link}\n\n"
               "If you didn't ask for this, you can ignore this email.")
        log("Requested a password reset", u["id"])
        if DEBUG and not os.environ.get("SMTP_HOST"):
            out["dev_link"] = link   # demo mode only: no email server configured
    return jsonify(out)


@app.post("/api/reset")
def reset_password():
    d = body()
    row = q("SELECT * FROM password_resets WHERE token_hash=%s AND used=0",
            (sha(clean(d.get("token"))),), one=True)
    if not row or to_dt(row["expires_at"]) < now():
        return err("This reset link is invalid or has expired. Ask for a new one.")
    pw = d.get("password") or ""
    if len(pw) < 6:
        return err("Password must be at least 6 characters.")
    run("UPDATE users SET password_hash=%s WHERE id=%s", (generate_password_hash(pw), row["user_id"]))
    run("UPDATE password_resets SET used=1 WHERE user_id=%s", (row["user_id"],))
    log("Reset password with an email link", row["user_id"])
    return jsonify(ok=True)


# ---------------------------------------------------------------- departments
@app.get("/api/departments")
@login_required()
def list_departments():
    rows = q("SELECT d.*, "
             "(SELECT COUNT(*) FROM users u WHERE u.department_id=d.id AND u.role='handler' AND u.active=1) AS handlers, "
             "(SELECT COUNT(*) FROM complaints c WHERE c.department_id=d.id AND c.status IN ('Pending','In Progress')) AS open_count, "
             "(SELECT COUNT(*) FROM complaints c WHERE c.department_id=d.id) AS total "
             "FROM departments d ORDER BY d.name")
    return jsonify([{"id": r["id"], "name": r["name"], "description": r["description"] or "",
                     "handlers": int(r["handlers"]), "open": int(r["open_count"]),
                     "total": int(r["total"])} for r in rows])


@app.post("/api/departments")
@login_required("admin")
def add_department():
    d = body()
    name = clean(d.get("name"), 80)
    if not name:
        return err("Department name is required.")
    if q("SELECT id FROM departments WHERE name=%s", (name,), one=True):
        return err("A department with this name already exists.")
    did = run("INSERT INTO departments (name, description, created_at) VALUES (%s,%s,%s)",
              (name, clean(d.get("description"), 255), stamp()))
    log(f"Added department {name}")
    return jsonify(id=did), 201


@app.put("/api/departments/<int:did>")
@login_required("admin")
def edit_department(did):
    d = body()
    name = clean(d.get("name"), 80)
    if not name:
        return err("Department name is required.")
    clash = q("SELECT id FROM departments WHERE name=%s AND id<>%s", (name, did), one=True)
    if clash:
        return err("A department with this name already exists.")
    run("UPDATE departments SET name=%s, description=%s WHERE id=%s",
        (name, clean(d.get("description"), 255), did))
    log(f"Edited department {name}")
    return jsonify(ok=True)


@app.delete("/api/departments/<int:did>")
@login_required("admin")
def delete_department(did):
    r = q("SELECT name FROM departments WHERE id=%s", (did,), one=True)
    if not r:
        return err("Department not found.", 404)
    run("UPDATE users SET department_id=NULL WHERE department_id=%s", (did,))
    run("UPDATE complaints SET department_id=NULL WHERE department_id=%s", (did,))
    run("DELETE FROM departments WHERE id=%s", (did,))
    log(f"Deleted department {r['name']}")
    return jsonify(ok=True)


# ---------------------------------------------------------------- users (admin)
@app.get("/api/users")
@login_required("admin")
def list_users():
    role = request.args.get("role")
    sql = ("SELECT u.*, d.name AS department FROM users u "
           "LEFT JOIN departments d ON d.id=u.department_id ")
    p = ()
    if role in ("student", "handler", "admin"):
        sql += "WHERE u.role=%s "
        p = (role,)
    return jsonify([user_json(u) for u in q(sql + "ORDER BY u.role, u.name", p)])


@app.post("/api/users")
@login_required("admin")
def add_user():
    d = body()
    name, email = clean(d.get("name"), 100), clean(d.get("email"), 120).lower()
    role, pw = d.get("role"), d.get("password") or ""
    dept = as_int(d.get("department_id"))
    if role not in ("handler", "admin"):
        return err("Staff role must be handler or admin.")
    if not name or not EMAIL_RE.match(email):
        return err("Enter a name and a valid email.")
    if len(pw) < 6:
        return err("Password must be at least 6 characters.")
    if q("SELECT id FROM users WHERE email=%s", (email,), one=True):
        return err("An account with this email already exists.")
    if role == "handler" and not dept:
        return err("Choose a department for the complaint handler.")
    uid = run("INSERT INTO users (name, email, password_hash, role, phone, department_id, active, created_at) "
              "VALUES (%s,%s,%s,%s,%s,%s,1,%s)",
              (name, email, generate_password_hash(pw), role, clean(d.get("phone"), 20),
               dept if role == "handler" else None, stamp()))
    log(f"Created {role} account for {email}")
    notify(email, "Your staff account",
           f"Hi {name},\n\nAn admin created a {role} account for you on the Complaint Portal.\n"
           f"Sign in with this email. Ask the admin for your first password, then change it in Profile.")
    return jsonify(id=uid), 201


@app.put("/api/users/<int:uid>")
@login_required("admin")
def edit_user(uid):
    u, d = current_user(), body()
    target = q("SELECT * FROM users WHERE id=%s", (uid,), one=True)
    if not target:
        return err("User not found.", 404)
    if uid == u["id"] and ("active" in d and not d["active"]):
        return err("You can't deactivate your own account.")
    active = 1 if d.get("active", bool(target["active"])) else 0
    dept = as_int(d.get("department_id")) if "department_id" in d else target["department_id"]
    run("UPDATE users SET active=%s, department_id=%s WHERE id=%s",
        (active, dept if target["role"] == "handler" else None, uid))
    log(f"Updated account {target['email']} ({'active' if active else 'deactivated'})")
    return jsonify(ok=True)


@app.get("/api/handlers")
@login_required("admin")
def handlers():
    rows = q("SELECT u.id, u.name, u.department_id, d.name AS department FROM users u "
             "LEFT JOIN departments d ON d.id=u.department_id "
             "WHERE u.role='handler' AND u.active=1 ORDER BY u.name")
    return jsonify(rows)


# ---------------------------------------------------------------- complaints
@app.get("/api/people")
@login_required()
def people():
    """Names a complainant can pick as the person concerned: teachers and complaint handlers (no emails)."""
    rows = q("SELECT u.id, u.name, u.role, u.user_type, u.branch, d.name AS department FROM users u "
             "LEFT JOIN departments d ON d.id=u.department_id WHERE u.active=1 AND "
             "(u.role='handler' OR (u.role='student' AND u.user_type IN ('Teacher','Non-teaching staff'))) "
             "ORDER BY u.name")
    return jsonify([{"id": r["id"], "name": r["name"],
                     "type": "Complaint handler" if r["role"] == "handler" else r["user_type"],
                     "department": r["department"] if r["role"] == "handler" else (r["branch"] or "")} for r in rows])


@app.post("/api/complaints")
@login_required("student")
def create_complaint():
    u, f = current_user(), request.form
    cat, pri = f.get("category"), f.get("priority", "Medium")
    title, desc = clean(f.get("title"), 120), clean(f.get("description"), 5000)
    anon = f.get("anonymous") in ("1", "true", "on")
    if cat not in CATEGORIES:
        return err("Choose a category.")
    if pri not in PRIORITIES:
        return err("Choose a priority.")
    if len(title) < 5:
        return err("The subject should be at least 5 characters.")
    if len(desc) < 10:
        return err("Please describe the problem in at least 10 characters.")

    stored = orig = None
    file = request.files.get("attachment")
    if file and file.filename:
        ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
        if ext not in ALLOWED_EXT:
            return err("Attachments must be an image (PNG, JPG, GIF, WEBP) or a PDF.")
        orig = (secure_filename(file.filename) or f"attachment.{ext}")[:200]
        stored = f"{uuid.uuid4().hex}.{ext}"
        os.makedirs(UPLOAD_DIR, exist_ok=True)
        file.save(os.path.join(UPLOAD_DIR, stored))

    place = clean(f.get("place"), 120)
    concerned = None
    if cat not in CONFIDENTIAL and as_int(f.get("concerned_user_id")):
        concerned = q("SELECT u.*, d.name AS department FROM users u LEFT JOIN departments d ON d.id=u.department_id "
                      "WHERE u.id=%s AND u.active=1 AND (u.role='handler' OR (u.role='student' AND "
                      "u.user_type IN ('Teacher','Non-teaching staff')))", (as_int(f.get("concerned_user_id")),), one=True)
        if not concerned:
            return err("The person you chose isn't available. Pick someone else or leave it empty.")
        if concerned["id"] == u["id"]:
            return err("You can't name yourself as the person concerned.")

    dept_name = AUTO_DEPT.get(cat)
    dept = q("SELECT id FROM departments WHERE name=%s", (dept_name,), one=True) if dept_name else None
    handler_id = None
    if concerned and concerned["role"] == "handler":
        # Naming a warden or handler sends the complaint straight to them and their department.
        handler_id = concerned["id"]
        if concerned["department_id"]:
            dept, dept_name = {"id": concerned["department_id"]}, concerned["department"]
    t = stamp()
    cid = run("INSERT INTO complaints (student_id, is_anonymous, category, priority, title, description, "
              "status, department_id, handler_id, concerned_user_id, place, attachment, attachment_name, "
              "created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,'Pending',%s,%s,%s,%s,%s,%s,%s,%s)",
              (u["id"], 1 if anon else 0, cat, pri, title, desc, dept["id"] if dept else None, handler_id,
               concerned["id"] if concerned else None, place, stored, orig, t, t))
    code = f"CMP-{now().year}-{cid:04d}"
    run("UPDATE complaints SET code=%s WHERE id=%s", (code, cid))
    route = f" and routed to {dept_name}" if dept else ""
    if handler_id:
        route = f" and sent to {concerned['name']} ({dept_name})"
    add_history(cid, "Pending", "Complaint submitted" + route, u["id"])
    if concerned and concerned["role"] == "student" and f.get("send_to_concerned") in ("1", "true", "on"):
        run("INSERT INTO complaint_shares (complaint_id, user_id, shared_by, message, created_at) "
            "VALUES (%s,%s,%s,%s,%s)", (cid, concerned["id"], u["id"],
                                        "The person who raised this complaint sent it to you.", t))
        add_history(cid, "Pending", f"Sent to {concerned['name']} to view and reply", u["id"])
        notify(concerned["email"], f"A complaint about your class: {code}",
               f"Hi {concerned['name']},\n\nA complaint \"{title}\" names you as the person concerned "
               "and was sent to you to view and reply.")
    if handler_id:
        notify(concerned["email"], f"Complaint {code} sent to you",
               f"Hi {concerned['name']},\n\nA {pri.lower()}-priority complaint names you directly:\n\"{title}\"")
    log(f"Submitted complaint {code}")
    notify(u["email"], f"Complaint {code} received",
           f"Hi {u['name']},\n\nWe received your complaint \"{title}\".\nYour complaint ID is {code}. "
           "Use it to track progress.")
    if dept:
        for h in q("SELECT email FROM users WHERE role='handler' AND active=1 AND department_id=%s AND id<>%s",
                   (dept["id"], handler_id or -1)):
            notify(h["email"], f"New complaint {code} for {dept_name}",
                   f"A new {pri.lower()}-priority complaint was routed to your department:\n\"{title}\"")
    return jsonify(code=code), 201


@app.get("/api/complaints")
@login_required()
def list_complaints():
    u = current_user()
    mine = {r["complaint_id"] for r in q("SELECT complaint_id FROM complaint_shares WHERE user_id=%s", (u["id"],))}
    out = []
    for c in scoped(u, request.args):
        j = complaint_json(c, u)
        j["shared_with_me"] = c["id"] in mine and c["student_id"] != u["id"]
        out.append(j)
    return jsonify(out)


@app.get("/api/complaints/<code>")
@login_required()
def complaint_detail(code):
    u = current_user()
    c = get_c(code)
    if not c or not has_access(u, c):
        return err("Complaint not found.", 404)
    hide = hidden(c, u)

    def who(name, uid):
        if hide and uid == c["student_id"]:
            return "Anonymous user"
        return name or "System"

    hist = q("SELECT h.status, h.note, h.changed_at, us.id AS uid, us.name, us.role FROM complaint_history h "
             "LEFT JOIN users us ON us.id=h.changed_by WHERE h.complaint_id=%s ORDER BY h.id", (c["id"],))
    comments = q("SELECT cm.id, cm.body, cm.created_at, us.id AS uid, us.name, us.role FROM comments cm "
                 "JOIN users us ON us.id=cm.user_id WHERE cm.complaint_id=%s ORDER BY cm.id", (c["id"],))
    fb = q("SELECT rating, comment, created_at FROM feedback WHERE complaint_id=%s", (c["id"],), one=True)
    admin = u["role"] == "admin"
    data = complaint_json(c, u)
    shares = q("SELECT sh.user_id, sh.message, sh.created_at, us.name, us.role, us.user_type, d.name AS department, "
               "sb.role AS by_role FROM complaint_shares sh JOIN users us ON us.id=sh.user_id "
               "LEFT JOIN users sb ON sb.id=sh.shared_by "
               "LEFT JOIN departments d ON d.id=us.department_id WHERE sh.complaint_id=%s ORDER BY sh.id", (c["id"],))
    mine = [x for x in shares if x["user_id"] == u["id"]]
    data["shared_note"] = ({"message": mine[0]["message"] or "", "at": iso(mine[0]["created_at"]),
                            "by": "the admin" if mine[0]["by_role"] == "admin" else "the person who raised it"}
                           if mine and c["student_id"] != u["id"] else None)
    if admin:
        data["shares"] = [{"user_id": x["user_id"], "name": x["name"], "message": x["message"] or "",
                           "type": (x["user_type"] or "Student") if x["role"] == "student" else "Complaint handler",
                           "department": x["department"], "at": iso(x["created_at"])} for x in shares]
    data.update(
        history=[{"status": h["status"], "note": h["note"], "at": iso(h["changed_at"]),
                  "by": who(h["name"], h["uid"]), "role": h["role"]} for h in hist],
        comments=[{"id": m["id"], "body": m["body"], "at": iso(m["created_at"]),
                   "by": who(m["name"], m["uid"]), "role": m["role"], "mine": m["uid"] == u["id"],
                   "owner": m["uid"] == c["student_id"]}
                  for m in comments],
        feedback=({"rating": int(fb["rating"]), "comment": fb["comment"] or "",
                   "at": iso(fb["created_at"])} if fb else None),
        can={"edit": admin, "delete": admin, "assign": admin, "status": can_update_status(u, c),
             "comment": True,
             "feedback": c["student_id"] == u["id"] and c["status"] == "Resolved" and not fb,
             "share": admin},
    )
    return jsonify(data)


@app.put("/api/complaints/<code>")
@login_required("admin")
def edit_complaint(code):
    c, d = get_c(code), body()
    if not c:
        return err("Complaint not found.", 404)
    title, desc = clean(d.get("title"), 120), clean(d.get("description"), 5000)
    cat, pri = d.get("category"), d.get("priority")
    if len(title) < 5 or len(desc) < 10 or cat not in CATEGORIES or pri not in PRIORITIES:
        return err("Check the subject, description, category and priority.")
    run("UPDATE complaints SET title=%s, description=%s, category=%s, priority=%s, updated_at=%s "
        "WHERE id=%s", (title, desc, cat, pri, stamp(), c["id"]))
    changes = [k for k, old, new in (("subject", c["title"], title), ("description", c["description"], desc),
                                     ("category", c["category"], cat), ("priority", c["priority"], pri))
               if old != new]
    if changes:
        add_history(c["id"], c["status"], "Admin reviewed and edited the " + ", ".join(changes),
                    current_user()["id"])
    log(f"Edited complaint {c['code']}")
    return jsonify(ok=True)


@app.delete("/api/complaints/<code>")
@login_required("admin")
def delete_complaint(code):
    c = get_c(code)
    if not c:
        return err("Complaint not found.", 404)
    if c["attachment"]:
        try:
            os.remove(os.path.join(UPLOAD_DIR, c["attachment"]))
        except OSError:
            pass
    run("DELETE FROM complaints WHERE id=%s", (c["id"],))
    log(f"Deleted complaint {c['code']}")
    return jsonify(ok=True)


@app.post("/api/complaints/<code>/assign")
@login_required("admin")
def assign(code):
    c, d, u = get_c(code), body(), current_user()
    if not c:
        return err("Complaint not found.", 404)
    dept_id, handler_id = as_int(d.get("department_id")), as_int(d.get("handler_id"))
    dept = q("SELECT id, name FROM departments WHERE id=%s", (dept_id,), one=True) if dept_id else None
    if dept_id and not dept:
        return err("That department doesn't exist.")
    h = None
    if handler_id:
        h = q("SELECT id, name, email, department_id FROM users "
              "WHERE id=%s AND role='handler' AND active=1", (handler_id,), one=True)
        if not h:
            return err("That complaint handler doesn't exist.")
        if not dept and h["department_id"]:
            dept = q("SELECT id, name FROM departments WHERE id=%s", (h["department_id"],), one=True)
    run("UPDATE complaints SET department_id=%s, handler_id=%s, updated_at=%s WHERE id=%s",
        (dept["id"] if dept else None, h["id"] if h else None, stamp(), c["id"]))
    where = ", ".join(x for x in ((h["name"] if h else ""), (dept["name"] if dept else "")) if x)
    add_history(c["id"], c["status"], "Assigned to " + (where or "nobody (unassigned)"), u["id"])
    log(f"Assigned {c['code']} to {where or 'nobody'}")
    if h and h["id"] != c["handler_id"]:
        notify(h["email"], f"Complaint {c['code']} assigned to you",
               f"Hi {h['name']},\n\nThe admin assigned complaint {c['code']} \"{c['title']}\" "
               f"({c['priority']} priority) to you.")
    return jsonify(ok=True)


@app.post("/api/complaints/<code>/status")
@login_required("admin", "handler")
def set_status(code):
    u, c, d = current_user(), get_c(code), body()
    if not c or not has_access(u, c):
        return err("Complaint not found.", 404)
    if not can_update_status(u, c):
        return err("Only the handler responsible for this complaint can change its status.", 403)
    st, note = d.get("status"), clean(d.get("note"), 500)
    if st not in STATUSES:
        return err("Choose a valid status.")
    if st == "Rejected" and not note:
        return err("Give a reason when rejecting a complaint.")
    if st == c["status"] and not note:
        return err("The status is already " + st + ". Add a note to post an update.")
    handler_id = c["handler_id"]
    if u["role"] == "handler" and not handler_id:
        handler_id = u["id"]   # a handler who acts on a department complaint takes ownership
    run("UPDATE complaints SET status=%s, handler_id=%s, updated_at=%s, resolved_at=%s WHERE id=%s",
        (st, handler_id, stamp(), stamp() if st == "Resolved" else None, c["id"]))
    add_history(c["id"], st, note or f"Status changed to {st}", u["id"])
    log(f"Set {c['code']} to {st}")
    if st != c["status"]:
        extra = "\n\nPlease rate how it was handled in the portal." if st == "Resolved" else ""
        notify(c["student_email"], f"Complaint {c['code']} is now {st}",
               f"Hi {c['student_name']},\n\nYour complaint \"{c['title']}\" is now {st}."
               + (f"\nNote: {note}" if note else "") + extra)
    return jsonify(ok=True)


@app.post("/api/complaints/<code>/comments")
@login_required()
def add_comment(code):
    u, c = current_user(), get_c(code)
    if not c or not has_access(u, c):
        return err("Complaint not found.", 404)
    text = clean(body().get("body"), 1000)
    if not text:
        return err("Write a message first.")
    run("INSERT INTO comments (complaint_id, user_id, body, created_at) VALUES (%s,%s,%s,%s)",
        (c["id"], u["id"], text, stamp()))
    touch(c["id"])
    log(f"Commented on {c['code']}")
    if u["id"] == c["student_id"]:
        if c["handler_email"]:
            notify(c["handler_email"], f"New reply on {c['code']}",
                   f"The person who raised it replied on \"{c['title']}\":\n\n{text}")
    else:
        notify(c["student_email"], f"New response on {c['code']}",
               f"Hi {c['student_name']},\n\n{u['name']} responded to your complaint \"{c['title']}\":\n\n{text}")
    return jsonify(ok=True), 201


@app.post("/api/complaints/<code>/share")
@login_required("admin")
def share_complaint(code):
    """Admin sends a complaint to a teacher, staff member or handler so they can view and track it."""
    u, c, d = current_user(), get_c(code), body()
    if not c:
        return err("Complaint not found.", 404)
    target = q("SELECT * FROM users WHERE id=%s AND active=1 AND role<>'admin'", (as_int(d.get("user_id")),), one=True)
    if not target:
        return err("Choose a teacher, staff member or handler to send it to.")
    if target["id"] == c["student_id"]:
        return err("That person raised this complaint and can already see it.")
    msg = clean(d.get("message"), 500)
    if q("SELECT id FROM complaint_shares WHERE complaint_id=%s AND user_id=%s", (c["id"], target["id"]), one=True):
        run("UPDATE complaint_shares SET message=%s, shared_by=%s, created_at=%s WHERE complaint_id=%s AND user_id=%s",
            (msg, u["id"], stamp(), c["id"], target["id"]))
    else:
        run("INSERT INTO complaint_shares (complaint_id, user_id, shared_by, message, created_at) "
            "VALUES (%s,%s,%s,%s,%s)", (c["id"], target["id"], u["id"], msg, stamp()))
    add_history(c["id"], c["status"], f"Sent to {target['name']} to view and track" + (f": {msg}" if msg else ""), u["id"])
    log(f"Sent {c['code']} to {target['email']}")
    notify(target["email"], f"Complaint {c['code']} has been sent to you",
           f"Hi {target['name']},\n\nThe admin sent you complaint {c['code']} \"{c['title']}\" to view and track."
           + (f"\n\nMessage from the admin: {msg}" if msg else "")
           + "\n\nSign in and open it from your complaints list.")
    return jsonify(ok=True), 201


@app.delete("/api/complaints/<code>/share/<int:uid>")
@login_required("admin")
def unshare_complaint(code, uid):
    c = get_c(code)
    if not c:
        return err("Complaint not found.", 404)
    t = q("SELECT name FROM users WHERE id=%s", (uid,), one=True)
    run("DELETE FROM complaint_shares WHERE complaint_id=%s AND user_id=%s", (c["id"], uid))
    if t:
        add_history(c["id"], c["status"], f"Access removed for {t['name']}", current_user()["id"])
    log(f"Stopped sharing {c['code']}")
    return jsonify(ok=True)


@app.get("/api/share-targets")
@login_required("admin")
def share_targets():
    rows = q("SELECT u.id, u.name, u.role, u.user_type, u.roll_no, d.name AS department FROM users u "
             "LEFT JOIN departments d ON d.id=u.department_id WHERE u.active=1 AND u.role<>'admin' "
             "ORDER BY u.role DESC, u.user_type DESC, u.name")
    return jsonify([{"id": r["id"], "name": r["name"], "roll": r["roll_no"],
                     "type": (r["user_type"] or "Student") if r["role"] == "student" else "Complaint handler",
                     "department": r["department"]} for r in rows])


@app.post("/api/complaints/<code>/feedback")
@login_required("student")
def add_feedback(code):
    u, c, d = current_user(), get_c(code), body()
    if not c or c["student_id"] != u["id"]:
        return err("Complaint not found.", 404)
    if c["status"] != "Resolved":
        return err("You can give feedback once the complaint is resolved.")
    if q("SELECT id FROM feedback WHERE complaint_id=%s", (c["id"],), one=True):
        return err("You already gave feedback on this complaint.")
    rating = as_int(d.get("rating"))
    if rating not in (1, 2, 3, 4, 5):
        return err("Pick a rating from 1 to 5 stars.")
    run("INSERT INTO feedback (complaint_id, rating, comment, created_at) VALUES (%s,%s,%s,%s)",
        (c["id"], rating, clean(d.get("comment"), 500), stamp()))
    log(f"Rated {c['code']} {rating}/5")
    return jsonify(ok=True), 201


@app.get("/api/complaints/<code>/attachment")
@login_required()
def attachment(code):
    u, c = current_user(), get_c(code)
    if not c or not has_access(u, c) or not c["attachment"]:
        return err("Attachment not found.", 404)
    return send_from_directory(UPLOAD_DIR, c["attachment"], download_name=c["attachment_name"])


@app.get("/api/track/<code>")
def track(code):
    """Public tracking by complaint ID: shows progress only, no personal details."""
    c = get_c(code)
    if not c:
        return err("No complaint found with that ID.", 404)
    hist = q("SELECT status, changed_at FROM complaint_history WHERE complaint_id=%s ORDER BY id",
             (c["id"],))
    return jsonify(code=c["code"], category=c["category"], priority=c["priority"],
                   status=c["status"], department=c["department"],
                   created_at=iso(c["created_at"]), updated_at=iso(c["updated_at"]),
                   history=[{"status": h["status"], "at": iso(h["changed_at"])} for h in hist])


# ---------------------------------------------------------------- analytics
@app.get("/api/stats")
@login_required()
def stats():
    u = current_user()
    rows = scoped(u, {})

    def count(key, keys):
        return {k: sum(1 for r in rows if r[key] == k) for k in keys}

    by_dept = {}
    for r in rows:
        name = r["department"] or "Unassigned"
        by_dept[name] = by_dept.get(name, 0) + 1
    hours = [(to_dt(r["resolved_at"]) - to_dt(r["created_at"])).total_seconds() / 3600
             for r in rows if r["status"] == "Resolved" and r["resolved_at"]]
    ids = [r["id"] for r in rows]
    ratings = []
    if ids:
        marks = ",".join(["%s"] * len(ids))
        ratings = [int(x["rating"]) for x in
                   q(f"SELECT rating FROM feedback WHERE complaint_id IN ({marks})", ids)]
    return jsonify(
        total=len(rows), by_status=count("status", STATUSES),
        by_category={k: v for k, v in count("category", CATEGORIES).items() if v},
        by_priority=count("priority", PRIORITIES),
        by_department=dict(sorted(by_dept.items(), key=lambda kv: -kv[1])),
        overdue=sum(1 for r in rows if is_overdue(r)),
        avg_resolution_hours=round(sum(hours) / len(hours), 1) if hours else None,
        avg_rating=round(sum(ratings) / len(ratings), 1) if ratings else None,
        ratings=len(ratings),
        recent=[complaint_json(r, u) for r in rows[:5]],
    )


@app.get("/api/export.csv")
@login_required("admin")
def export_csv():
    u = current_user()
    out = io.StringIO()
    out.write("﻿")  # BOM so Excel reads it as UTF-8
    w = csv.writer(out)
    w.writerow(["Complaint ID", "Subject", "Category", "Priority", "Status", "Raised by", "User type", "Roll No / Employee ID",
                "Department", "Handler", "Submitted", "Last updated", "Resolved", "Overdue"])
    for r in scoped(u, request.args):
        c = complaint_json(r, u)
        w.writerow([c["code"], c["title"], c["category"], c["priority"], c["status"], c["student"], c["user_type"] or "",
                    c["roll"] or "", c["department"] or "", c["handler"] or "",
                    (c["created_at"] or "").replace("T", " "), (c["updated_at"] or "").replace("T", " "),
                    (c["resolved_at"] or "").replace("T", " "), "Yes" if c["overdue"] else "No"])
    log("Exported complaints report (CSV)")
    name = f"complaints-report-{now():%Y%m%d}.csv"
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


@app.get("/api/activity")
@login_required("admin")
def activity():
    rows = q("SELECT a.action, a.created_at, u.name, u.role FROM activity_log a "
             "LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 300")
    return jsonify([{"action": r["action"], "at": iso(r["created_at"]), "by": r["name"] or "System",
                     "role": r["role"] or ""} for r in rows])


# ---------------------------------------------------------------- errors
@app.errorhandler(413)
def too_big(_e):
    return err("That file is too big. The limit is 5 MB.", 413)


@app.errorhandler(HTTPException)
def http_error(e):
    if request.path.startswith("/api/"):
        return err(e.description or e.name, e.code)
    return e


# ---------------------------------------------------------------- command line
def init_db():
    if ENGINE == "sqlite":
        con = sqlite3.connect(SQLITE_PATH)
        with open(os.path.join(BASE, "schema_sqlite.sql"), encoding="utf-8") as f:
            con.executescript(f.read())
        try:  # databases created before user types existed
            con.execute("ALTER TABLE users ADD COLUMN user_type TEXT")
        except sqlite3.OperationalError:
            pass
        for ddl in ("ALTER TABLE complaints ADD COLUMN concerned_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL",
                    "ALTER TABLE complaints ADD COLUMN place TEXT"):
            try:
                con.execute(ddl)
            except sqlite3.OperationalError:
                pass
        con.commit()
        con.close()
        print("SQLite database ready:", SQLITE_PATH)
        return
    import mysql.connector
    con = mysql.connector.connect(host=os.environ.get("DB_HOST", "localhost"),
                                  user=os.environ.get("DB_USER", "root"),
                                  password=os.environ.get("DB_PASSWORD", ""))
    cur = con.cursor()
    with open(os.path.join(BASE, "schema.sql"), encoding="utf-8") as f:
        text = "\n".join(l for l in f.read().splitlines() if not l.strip().startswith("--"))
    for stmt in text.split(";"):
        if stmt.strip():
            cur.execute(stmt)
    try:  # databases created before user types existed
        cur.execute("ALTER TABLE users ADD COLUMN user_type VARCHAR(30) NULL AFTER role")
    except Exception:
        pass
    try:  # databases created before "person concerned" existed
        cur.execute("ALTER TABLE complaints ADD COLUMN concerned_user_id INT NULL")
        cur.execute("ALTER TABLE complaints ADD FOREIGN KEY (concerned_user_id) REFERENCES users(id) ON DELETE SET NULL")
    except Exception:
        pass
    try:
        cur.execute("ALTER TABLE complaints ADD COLUMN place VARCHAR(120)")
    except Exception:
        pass
    con.commit()
    con.close()
    print("MySQL database ready: college_cms")


def create_user(name, email, password, role, dept_name=None, roll=None, utype="Student"):
    if q("SELECT id FROM users WHERE email=%s", (email,), one=True):
        print("Already exists:", email)
        return q("SELECT id FROM users WHERE email=%s", (email,), one=True)["id"]
    dept = q("SELECT id FROM departments WHERE name=%s", (dept_name,), one=True) if dept_name else None
    uid = run("INSERT INTO users (name, email, password_hash, role, user_type, roll_no, department_id, branch, "
              "year_of_study, active, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,1,%s)",
              (name, email, generate_password_hash(password), role, utype if role == "student" else None,
               roll, dept["id"] if dept else None, "CSE" if role == "student" else None,
               "3" if role == "student" and utype == "Student" else None, stamp()))
    print(f"Created {role}: {email} / {password}")
    return uid


def seed_demo():
    """Demo accounts plus a few sample complaints, for presentations."""
    admin = create_user("Portal Admin", "admin@college.edu", "admin123", "admin")
    warden = create_user("Hostel Warden", "warden@college.edu", "handler123", "handler", "Hostel Administration")
    create_user("Maintenance Team", "maintenance@college.edu", "handler123", "handler", "Maintenance")
    create_user("IT Helpdesk", "it@college.edu", "handler123", "handler", "IT Services")
    student = create_user("P. Goutham", "student@college.edu", "student123", "student", roll="A24126510216")
    teacher = create_user("Dr. K. Lakshmi", "teacher@college.edu", "teacher123", "student", roll="EMP-CSE-014",
                          utype="Teacher")
    if q("SELECT id FROM complaints LIMIT 1"):
        return
    samples = [
        ("Hostel", "High", "No water supply in Block B since morning",
         "There has been no water in Block B rooms 201-230 since 6 AM. Students can't get ready for class.",
         "Resolved", warden, 0),
        ("IT / Wi-Fi", "Medium", "Wi-Fi keeps disconnecting in the CSE lab",
         "The Wi-Fi in CSE Lab 3 disconnects every 10 minutes, so we lose work during lab sessions.",
         "In Progress", None, 0),
        ("Infrastructure", "Low", "Broken fan in classroom 204",
         "The ceiling fan in room 204 has not worked for a week. It gets very hot in the afternoon.",
         "Pending", None, 0),
        ("Canteen", "Medium", "Food quality has dropped this week",
         "The rice served at lunch was undercooked on Monday and Tuesday.", "Pending", None, 1),
        ("IT / Wi-Fi", "High", "Projector not working in seminar hall",
         "The projector in the CSE seminar hall shows no signal from the HDMI cable. I have a guest lecture on Friday.",
         "Pending", None, 0, "teacher"),
    ]
    for row in samples:
        cat, pri, title, desc, status, handler, anon = row[:7]
        owner = teacher if len(row) > 7 else student
        dept = q("SELECT id FROM departments WHERE name=%s", (AUTO_DEPT[cat],), one=True)
        t = stamp(now() - timedelta(days=4))
        cid = run("INSERT INTO complaints (student_id, is_anonymous, category, priority, title, description, "
                  "status, department_id, handler_id, created_at, updated_at, resolved_at) "
                  "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                  (owner, anon, cat, pri, title, desc, status, dept["id"], handler, t, stamp(),
                   stamp() if status == "Resolved" else None))
        run("UPDATE complaints SET code=%s WHERE id=%s", (f"CMP-{now().year}-{cid:04d}", cid))
        add_history(cid, "Pending", f"Complaint submitted and routed to {AUTO_DEPT[cat]}", owner)
        if status != "Pending":
            add_history(cid, "In Progress", "We are looking into this.", handler or admin)
        if status == "Resolved":
            add_history(cid, "Resolved", "Motor pump repaired. Water supply restored at 2 PM.", handler)
    print("Demo complaints added.")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    with app.app_context():
        if cmd == "init-db":
            init_db()
        elif cmd == "create-admin" and len(sys.argv) == 5:
            create_user(sys.argv[2], sys.argv[3].lower(), sys.argv[4], "admin")
        elif cmd == "seed-demo":
            seed_demo()
        elif cmd == "run":
            pass
        else:
            print('Usage: python app.py [init-db | seed-demo | create-admin "Name" email password]')
            sys.exit(1)
    if cmd == "run":
        app.run(debug=DEBUG)
