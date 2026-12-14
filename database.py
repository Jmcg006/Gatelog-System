"""Database: ALL SQL, the pass lifecycle and data consistency live here (encapsulation)."""
import csv
import os
import sqlite3
from datetime import datetime, timedelta

from .models import (TIME_FMT, Staff, Visitor, VisitorPass, now_str, parse_time)

PASS_VALID_DAYS = 7
DEFAULT_DB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logbook.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS staff (
    staff_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS visitors (
    visitor_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    visitor_type TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS visit_log (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    visitor_id INTEGER NOT NULL REFERENCES visitors(visitor_id),
    purpose TEXT NOT NULL,
    details TEXT NOT NULL,
    time_in TEXT NOT NULL,
    time_out TEXT);
CREATE TABLE IF NOT EXISTS visitor_passes (
    pass_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pass_code TEXT NOT NULL UNIQUE,
    visitor_id INTEGER NOT NULL REFERENCES visitors(visitor_id),
    visitor_type TEXT NOT NULL,
    purpose TEXT NOT NULL,
    details TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE'
        CHECK (status IN ('ACTIVE','USED','EXPIRED','CANCELLED')),
    used_at TEXT,
    log_id INTEGER REFERENCES visit_log(log_id) ON DELETE SET NULL);
CREATE INDEX IF NOT EXISTS idx_log_time_in ON visit_log(time_in);
CREATE INDEX IF NOT EXISTS idx_pass_status ON visitor_passes(status);
"""

PASS_SELECT = """SELECT p.pass_id, p.pass_code, p.visitor_id, p.visitor_type, v.name, p.purpose,
       p.details, p.created_at, p.expires_at, p.status, p.used_at, p.log_id
       FROM visitor_passes p JOIN visitors v ON v.visitor_id = p.visitor_id"""


class ScanResult:
    """Outcome of scanning a pass: VALID, INSIDE, USED, EXPIRED, CANCELLED or INVALID."""

    def __init__(self, status, message, visitor_pass=None, log_id=None):
        self.status, self.message = status, message
        self.visitor_pass, self.log_id = visitor_pass, log_id


class Database:
    def __init__(self, path=DEFAULT_DB):
        self.path = path
        self._conn = sqlite3.connect(path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self):
        self._conn.close()

    # ------------------------------------------------------------------ staff
    def add_staff(self, name, username, password):
        name, username = (name or "").strip(), (username or "").strip()
        if not name or not username:
            raise ValueError("Full name and username are required.")
        if len(password or "") < Staff.MIN_PASSWORD:
            raise ValueError(f"Password must be at least {Staff.MIN_PASSWORD} characters.")
        try:
            with self._conn:
                self._conn.execute(
                    "INSERT INTO staff (name, username, password_hash) VALUES (?,?,?)",
                    (name, username, Staff.hash_password(password)))
        except sqlite3.IntegrityError:
            raise ValueError("That username is already taken.")

    def ensure_default_staff(self):
        """Create admin / admin123 on first run. Returns True if it was created."""
        if self._conn.execute("SELECT COUNT(*) FROM staff").fetchone()[0] == 0:
            self.add_staff("Administrator", "admin", "admin123")
            return True
        return False

    def change_password(self, staff_id, new_password):
        if len(new_password or "") < Staff.MIN_PASSWORD:
            raise ValueError(f"Password must be at least {Staff.MIN_PASSWORD} characters.")
        with self._conn:
            self._conn.execute("UPDATE staff SET password_hash=? WHERE staff_id=?",
                               (Staff.hash_password(new_password), staff_id))

    def authenticate(self, username, password):
        row = self._conn.execute("SELECT * FROM staff WHERE username = ?",
                                 ((username or "").strip(),)).fetchone()
        if row:
            staff = Staff(row["staff_id"], row["name"], row["username"], row["password_hash"])
            if staff.check_password(password or ""):
                return staff
        return None

    # ----------------------------------------------------------------- passes
    def create_pass(self, visitor):
        """Register a Visitor object and issue a QR pass valid for 7 days."""
        created = datetime.now()
        expires = created + timedelta(days=PASS_VALID_DAYS)
        with self._conn:
            vid = self._conn.execute("INSERT INTO visitors (name, visitor_type) VALUES (?,?)",
                                     (visitor.name, visitor.visitor_type)).lastrowid
            code = VisitorPass.new_code()
            while self._conn.execute("SELECT 1 FROM visitor_passes WHERE pass_code=?",
                                     (code,)).fetchone():
                code = VisitorPass.new_code()
            self._conn.execute(
                """INSERT INTO visitor_passes (pass_code, visitor_id, visitor_type, purpose, details,
                   created_at, expires_at) VALUES (?,?,?,?,?,?,?)""",
                (code, vid, visitor.visitor_type, visitor.purpose(), visitor.describe(),
                 created.strftime(TIME_FMT), expires.strftime(TIME_FMT)))
        return self.get_pass(code)

    def get_pass(self, code):
        row = self._conn.execute(PASS_SELECT + " WHERE p.pass_code = ?",
                                 (VisitorPass.clean_code(code),)).fetchone()
        return VisitorPass(*tuple(row)) if row else None

    def expire_old_passes(self):
        with self._conn:
            self._conn.execute(
                "UPDATE visitor_passes SET status='EXPIRED' WHERE status='ACTIVE' AND expires_at < ?",
                (now_str(),))

    def scan(self, code):
        """Scan a pass at the gate and apply the pass lifecycle rules."""
        self.expire_old_passes()
        vp = self.get_pass(code)
        if vp is None:
            return ScanResult("INVALID", "Pass not found. Check the QR code and try again.")
        if vp.status == "CANCELLED":
            return ScanResult("CANCELLED", "This pass was cancelled.", vp)
        if vp.status == "EXPIRED":
            return ScanResult("EXPIRED", f"This pass expired on {vp.expires_at}.", vp)
        if vp.status == "USED":
            row = self._conn.execute("SELECT time_out FROM visit_log WHERE log_id=?",
                                     (vp.log_id,)).fetchone()
            if row is not None and row["time_out"] is None:
                return ScanResult("INSIDE", f"{vp.name} is already inside. Record Time Out?",
                                  vp, vp.log_id)
            return ScanResult("USED", "This pass was already used and cannot be used again.", vp)
        # ACTIVE -> Time In
        with self._conn:
            log_id = self._conn.execute(
                "INSERT INTO visit_log (visitor_id, purpose, details, time_in) VALUES (?,?,?,?)",
                (vp.visitor_id, vp.purpose, vp.details, now_str())).lastrowid
            self._conn.execute(
                "UPDATE visitor_passes SET status='USED', used_at=?, log_id=? WHERE pass_id=?",
                (now_str(), log_id, vp.pass_id))
        return ScanResult("VALID", f"Welcome, {vp.name}. Time In recorded.", self.get_pass(code), log_id)

    def cancel_pass(self, pass_id):
        with self._conn:
            cur = self._conn.execute(
                "UPDATE visitor_passes SET status='CANCELLED' WHERE pass_id=? AND status='ACTIVE'",
                (pass_id,))
        if cur.rowcount == 0:
            raise ValueError("Only ACTIVE (unused) passes can be cancelled.")

    def list_passes(self, status=None):
        self.expire_old_passes()
        sql, args = PASS_SELECT, []
        if status and status != "ALL":
            sql += " WHERE p.status = ?"
            args.append(status)
        rows = self._conn.execute(sql + " ORDER BY p.pass_id DESC", args).fetchall()
        return [VisitorPass(*tuple(r)) for r in rows]

    # ------------------------------------------------------------------- logs
    def manual_time_in(self, visitor):
        """Record a visit without a QR pass (typed at the gate)."""
        with self._conn:
            vid = self._conn.execute("INSERT INTO visitors (name, visitor_type) VALUES (?,?)",
                                     (visitor.name, visitor.visitor_type)).lastrowid
            return self._conn.execute(
                "INSERT INTO visit_log (visitor_id, purpose, details, time_in) VALUES (?,?,?,?)",
                (vid, visitor.purpose(), visitor.describe(), now_str())).lastrowid

    def time_out(self, log_id):
        with self._conn:
            cur = self._conn.execute(
                "UPDATE visit_log SET time_out=? WHERE log_id=? AND time_out IS NULL",
                (now_str(), log_id))
        if cur.rowcount == 0:
            raise ValueError("This visitor already has a Time Out (or the record does not exist).")

    _LOG_SELECT = """SELECT l.log_id, v.name, v.visitor_type, l.purpose, l.details, l.time_in, l.time_out
                     FROM visit_log l JOIN visitors v ON v.visitor_id = l.visitor_id"""

    def inside_now(self):
        return self._conn.execute(self._LOG_SELECT +
                                  " WHERE l.time_out IS NULL ORDER BY l.time_in").fetchall()

    def search_logs(self, text=""):
        like = f"%{(text or '').strip()}%"
        return self._conn.execute(
            self._LOG_SELECT + """ WHERE v.name LIKE ? OR v.visitor_type LIKE ? OR l.purpose LIKE ?
            OR l.details LIKE ? OR l.time_in LIKE ? ORDER BY l.log_id DESC""",
            (like,) * 5).fetchall()

    def get_log(self, log_id):
        return self._conn.execute(self._LOG_SELECT + " WHERE l.log_id=?", (log_id,)).fetchone()

    def update_log(self, log_id, name, purpose, details, time_in, time_out):
        name = (name or "").strip()
        if not name or not (purpose or "").strip():
            raise ValueError("Name and purpose are required.")
        try:
            t_in = parse_time(time_in)
            t_out = parse_time(time_out) if (time_out or "").strip() else None
        except ValueError:
            raise ValueError("Times must be in the format YYYY-MM-DD HH:MM:SS.")
        if t_out and t_out < t_in:
            raise ValueError("Time Out cannot be earlier than Time In.")
        with self._conn:
            vid = self._conn.execute("SELECT visitor_id FROM visit_log WHERE log_id=?",
                                     (log_id,)).fetchone()["visitor_id"]
            self._conn.execute("UPDATE visitors SET name=? WHERE visitor_id=?", (name, vid))
            self._conn.execute(
                "UPDATE visit_log SET purpose=?, details=?, time_in=?, time_out=? WHERE log_id=?",
                (purpose.strip(), (details or "").strip(), t_in.strftime(TIME_FMT),
                 t_out.strftime(TIME_FMT) if t_out else None, log_id))

    def delete_log(self, log_id):
        with self._conn:
            self._conn.execute("DELETE FROM visit_log WHERE log_id=?", (log_id,))

    def export_csv(self, path, text=""):
        rows = self.search_logs(text)
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["Log ID", "Name", "Type", "Purpose", "Details", "Time In", "Time Out"])
            for r in rows:
                w.writerow([r["log_id"], r["name"], r["visitor_type"], r["purpose"],
                            r["details"], r["time_in"], r["time_out"] or ""])
        return len(rows)

    def stats(self):
        today = datetime.now().strftime("%Y-%m-%d") + "%"
        c = self._conn
        return {
            "inside": c.execute("SELECT COUNT(*) FROM visit_log WHERE time_out IS NULL").fetchone()[0],
            "today": c.execute("SELECT COUNT(*) FROM visit_log WHERE time_in LIKE ?", (today,)).fetchone()[0],
            "active": c.execute("SELECT COUNT(*) FROM visitor_passes WHERE status='ACTIVE'").fetchone()[0],
        }
