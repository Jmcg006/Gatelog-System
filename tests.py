"""Run:  python tests.py     (uses a temporary database, your real data is untouched)"""
import csv
import os
import tempfile
import unittest
from datetime import datetime, timedelta

from gatelog.database import Database
from gatelog.models import Delivery, Guest, ParentVisitor, Staff, Visitor, VisitorPass


class GateLogTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.dir.name, "test.db"))

    def tearDown(self):
        self.db.close()
        self.dir.cleanup()

    def guest(self, name="Maria Santos"):
        return Visitor.create("Guest", name, person="Registrar", reason="Submit documents")

    def set_expiry(self, code, delta):
        stamp = (datetime.now() + delta).strftime("%Y-%m-%d %H:%M:%S")
        with self.db._conn:
            self.db._conn.execute("UPDATE visitor_passes SET expires_at=? WHERE pass_code=?", (stamp, code))

    # 1
    def test_01_register_creates_active_pass_valid_7_days(self):
        vp = self.db.create_pass(self.guest())
        self.assertEqual(vp.status, "ACTIVE")
        days = (datetime.strptime(vp.expires_at, "%Y-%m-%d %H:%M:%S") -
                datetime.strptime(vp.created_at, "%Y-%m-%d %H:%M:%S")).days
        self.assertEqual(days, 7)
        self.assertEqual(len(vp.code), 10)

    # 2
    def test_02_scan_new_pass_is_valid_and_logs_time_in(self):
        vp = self.db.create_pass(self.guest())
        r = self.db.scan(VisitorPass.payload(vp.code))
        self.assertEqual(r.status, "VALID")
        self.assertEqual(self.db.get_pass(vp.code).status, "USED")
        self.assertEqual(len(self.db.inside_now()), 1)

    # 3
    def test_03_scan_while_inside_offers_time_out(self):
        vp = self.db.create_pass(self.guest())
        self.db.scan(vp.code)
        r = self.db.scan(vp.code)
        self.assertEqual(r.status, "INSIDE")
        self.db.time_out(r.log_id)
        self.assertEqual(len(self.db.inside_now()), 0)

    # 4
    def test_04_scan_after_time_out_is_used(self):
        vp = self.db.create_pass(self.guest())
        log_id = self.db.scan(vp.code).log_id
        self.db.time_out(log_id)
        self.assertEqual(self.db.scan(vp.code).status, "USED")
        self.assertEqual(len(self.db.search_logs()), 1)      # no second Time In

    # 5
    def test_05_expired_pass(self):
        vp = self.db.create_pass(self.guest())
        self.set_expiry(vp.code, timedelta(days=-1))
        self.assertEqual(self.db.scan(vp.code).status, "EXPIRED")
        self.assertEqual(len(self.db.search_logs()), 0)

    # 6
    def test_06_cancelled_pass(self):
        vp = self.db.create_pass(self.guest())
        self.db.cancel_pass(vp.pass_id)
        self.assertEqual(self.db.scan(vp.code).status, "CANCELLED")
        self.assertEqual(len(self.db.search_logs()), 0)

    def test_06b_cannot_cancel_used_pass(self):
        vp = self.db.create_pass(self.guest())
        self.db.scan(vp.code)
        with self.assertRaises(ValueError):
            self.db.cancel_pass(vp.pass_id)

    # 7
    def test_07_unknown_code_is_invalid(self):
        self.assertEqual(self.db.scan("random text").status, "INVALID")
        self.assertEqual(self.db.scan("").status, "INVALID")

    # 8
    def test_08_manual_time_in(self):
        log_id = self.db.manual_time_in(Visitor.create("Delivery", "Juan Cruz", company="LBC",
                                                       item="Package", recipient="Office"))
        self.assertEqual(self.db.inside_now()[0]["log_id"], log_id)
        self.assertEqual(self.db.inside_now()[0]["visitor_type"], "Delivery")

    # 9
    def test_09_staff_password_rules(self):
        with self.assertRaises(ValueError):
            self.db.add_staff("Ana", "ana", "abc12")
        self.db.add_staff("Ana Reyes", "ana", "secret1")
        with self.assertRaises(ValueError):
            self.db.add_staff("Ana Two", "ana", "secret2")          # duplicate username
        self.assertIsNotNone(self.db.authenticate("ana", "secret1"))
        self.assertIsNone(self.db.authenticate("ana", "wrong"))
        stored = self.db._conn.execute("SELECT password_hash FROM staff WHERE username='ana'").fetchone()[0]
        self.assertNotIn("secret1", stored)                          # hashed, not plain text

    # 10
    def test_10_export_csv(self):
        self.db.scan(self.db.create_pass(self.guest("Maria")).code)
        self.db.scan(self.db.create_pass(self.guest("Pedro")).code)
        path = os.path.join(self.dir.name, "out.csv")
        self.assertEqual(self.db.export_csv(path), 2)
        with open(path, encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0][:3], ["Log ID", "Name", "Type"])
        self.assertEqual(len(rows), 3)

    # OOP checks
    def test_11_abstraction_cannot_create_visitor(self):
        with self.assertRaises(TypeError):
            Visitor("X")

    def test_12_inheritance_and_polymorphism(self):
        people = [Guest("A", person="Dean", reason="Meeting"),
                  ParentVisitor("B", student="Lia", section="G7-A", reason="Conference"),
                  Delivery("C", company="LBC", item="Box", recipient="Library")]
        for p in people:
            self.assertIsInstance(p, Visitor)
        self.assertEqual([p.describe() for p in people],
                         ["Visiting Dean", "Parent of Lia (G7-A)", "LBC for Library"])
        self.assertEqual(len({p.purpose() for p in people}), 3)

    def test_13_encapsulation_visitor_and_staff(self):
        g = self.guest()
        with self.assertRaises(AttributeError):
            g.name = "Hacker"                                        # read-only property
        s = Staff(1, "A", "a", Staff.hash_password("secret1"))
        self.assertFalse(hasattr(s, "password_hash"))
        self.assertTrue(s.check_password("secret1"))

    def test_14_validation(self):
        with self.assertRaises(ValueError):
            Visitor.create("Guest", "", person="X", reason="Y")
        with self.assertRaises(ValueError):
            Visitor.create("Guest", "Name", person="", reason="Y")

    def test_15_edit_and_delete_log(self):
        log_id = self.db.scan(self.db.create_pass(self.guest()).code).log_id
        self.db.update_log(log_id, "Maria S.", "New purpose", "Note", "2026-12-05 09:00:00", "2026-12-05 10:00:00")
        row = self.db.get_log(log_id)
        self.assertEqual((row["name"], row["time_out"]), ("Maria S.", "2026-12-05 10:00:00"))
        with self.assertRaises(ValueError):
            self.db.update_log(log_id, "M", "P", "", "2026-12-05 09:00:00", "2026-12-05 08:00:00")
        self.db.delete_log(log_id)
        self.assertEqual(len(self.db.search_logs()), 0)

    def test_16_default_staff_once(self):
        self.assertTrue(self.db.ensure_default_staff())
        self.assertFalse(self.db.ensure_default_staff())
        self.assertIsNotNone(self.db.authenticate("admin", "admin123"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
