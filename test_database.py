"""Database integrity tests.   Run:  python -m unittest -v test_database

Every test uses a throw-away database in a temp folder - your real kiosk.db is never touched.
Good evidence for the thesis: it proves the rules are enforced by the database itself.
"""
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import datetime, timedelta

import config
import database as db

LEGACY_SCHEMA = """
CREATE TABLE students (student_number TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '',
    department TEXT NOT NULL DEFAULT '', year_level TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')));
CREATE TABLE compartments (id INTEGER PRIMARY KEY AUTOINCREMENT, item_name TEXT NOT NULL,
    compartment_no INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'available', UNIQUE(item_name, compartment_no));
CREATE TABLE transactions (id INTEGER PRIMARY KEY AUTOINCREMENT, student_number TEXT NOT NULL,
    compartment_id INTEGER NOT NULL, item_name TEXT NOT NULL, compartment_no INTEGER NOT NULL,
    otp TEXT NOT NULL, face_photo TEXT, borrowed_at TEXT NOT NULL, returned_at TEXT,
    status TEXT NOT NULL DEFAULT 'borrowed', FOREIGN KEY (compartment_id) REFERENCES compartments(id));
CREATE INDEX idx_txn_otp ON transactions(otp, status);
CREATE INDEX idx_txn_student ON transactions(student_number);
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._old = (config.DB_PATH, config.CAPTURE_DIR, config.BACKUP_DIR)
        config.DB_PATH = os.path.join(self.tmp, "t.db")
        config.CAPTURE_DIR = os.path.join(self.tmp, "captures")
        config.BACKUP_DIR = os.path.join(self.tmp, "backups")

    def tearDown(self):
        config.DB_PATH, config.CAPTURE_DIR, config.BACKUP_DIR = self._old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fresh(self):
        db.init_db()
        db.save_student("2023200742", "Juan Dela Cruz", "Computer Engineering", "4th Year")

    def raw(self):
        return db.get_conn()          # same connection settings the app uses (foreign keys ON)

    def borrow(self, **cart):
        return db.create_borrow("2023200742", cart or {"Volleyball": 1}, "x.jpg")


class TestFreshSchema(Base):
    def test_version_and_seed(self):
        db.init_db()
        s = db.status_summary()
        self.assertEqual(s["schema_version"], db.SCHEMA_VERSION)
        self.assertEqual(s["counts"]["compartments"], len(config.COMPARTMENTS))
        self.assertEqual(db.integrity_problems(), [])

    def test_init_is_idempotent(self):
        self.fresh()
        self.borrow()
        db.init_db()
        db.init_db()
        self.assertEqual(db.status_summary()["counts"]["transactions"], 1)


class TestConstraints(Base):
    def setUp(self):
        super().setUp()
        self.fresh()

    def assertRejected(self, sql, args=()):
        with closing(self.raw()) as c:
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute(sql, args)
                c.commit()

    def test_bad_compartment_status(self):
        self.assertRejected("UPDATE compartments SET status='banana' WHERE id=1")

    def test_bad_student_number(self):
        self.assertRejected("INSERT INTO students(student_number) VALUES ('ABC123')")
        self.assertRejected("INSERT INTO students(student_number) VALUES ('123')")

    def test_transaction_needs_real_student_and_compartment(self):
        ts = db.now_str()
        self.assertRejected("""INSERT INTO transactions(student_number,compartment_id,item_name,compartment_no,otp,borrowed_at)
                               VALUES ('9999999999',1,'Volleyball',1,'123456',?)""", (ts,))
        self.assertRejected("""INSERT INTO transactions(student_number,compartment_id,item_name,compartment_no,otp,borrowed_at)
                               VALUES ('2023200742',999,'Ghost',1,'123456',?)""", (ts,))

    def test_transaction_item_must_match_its_compartment(self):
        self.assertRejected("""INSERT INTO transactions(student_number,compartment_id,item_name,compartment_no,otp,borrowed_at)
                               VALUES ('2023200742',1,'Basketball',1,'123456',?)""", (db.now_str(),))

    def test_bad_otp_and_timestamp(self):
        for otp, ts in (("12345", db.now_str()), ("12345a", db.now_str()), ("123456", "yesterday")):
            self.assertRejected("""INSERT INTO transactions(student_number,compartment_id,item_name,compartment_no,otp,borrowed_at)
                                   VALUES ('2023200742',1,'Volleyball',1,?,?)""", (otp, ts))

    def test_second_active_borrow_of_same_compartment(self):
        self.borrow()
        self.assertRejected("""INSERT INTO transactions(student_number,compartment_id,item_name,compartment_no,otp,borrowed_at)
                               VALUES ('2023200742',1,'Volleyball',1,'555555',?)""", (db.now_str(),))

    def test_duplicate_active_otp(self):
        t = self.borrow()[0]
        self.assertRejected("""INSERT INTO transactions(student_number,compartment_id,item_name,compartment_no,otp,borrowed_at)
                               VALUES ('2023200742',3,'Basketball',1,?,?)""", (t["otp"], db.now_str()))

    def test_state_consistency(self):
        t = self.borrow()[0]
        self.assertRejected("UPDATE transactions SET returned_at=? WHERE id=?", (db.now_str(), t["id"]))
        self.assertRejected("UPDATE transactions SET status='returned' WHERE id=?", (t["id"],))   # no return time

    def test_compartment_status_cannot_be_forced(self):
        self.borrow()
        self.assertRejected("UPDATE compartments SET status='available' WHERE id=1")     # still borrowed
        self.assertRejected("UPDATE compartments SET status='borrowed' WHERE id=5")      # nobody has it

    def test_borrow_facts_are_immutable(self):
        t = self.borrow()[0]
        self.assertRejected("UPDATE transactions SET otp='000000' WHERE id=?", (t["id"],))
        self.assertRejected("UPDATE transactions SET compartment_id=2 WHERE id=?", (t["id"],))
        self.assertRejected("UPDATE transactions SET borrowed_at=? WHERE id=?", ("2000-01-01 00:00:00", t["id"]))

    def test_returned_history_is_read_only(self):
        t = self.borrow()[0]
        db.complete_return(t["id"])
        self.assertRejected("UPDATE transactions SET status='borrowed', returned_at=NULL WHERE id=?", (t["id"],))
        self.assertRejected("UPDATE transactions SET returned_at='2000-01-01 00:00:00' WHERE id=?", (t["id"],))

    def test_cannot_insert_history_by_hand(self):
        self.assertRejected("""INSERT INTO transactions(student_number,compartment_id,item_name,compartment_no,otp,
                               borrowed_at,returned_at,status) VALUES ('2023200742',1,'Volleyball',1,'123456',?,?, 'returned')""",
                            (db.now_str(), db.now_str()))


class TestBorrowReturn(Base):
    def setUp(self):
        super().setUp()
        self.fresh()

    def test_one_otp_per_item_with_its_compartment(self):
        t = self.borrow(Volleyball=1, Basketball=1, **{"Chess Board": 1})
        self.assertEqual(len(t), 3)
        self.assertEqual(len({x["otp"] for x in t}), 3)
        self.assertEqual({(x["item_name"], x["compartment_no"]) for x in t},
                         {("Volleyball", 1), ("Basketball", 1), ("Chess Board", 1)})
        a = {r["item_name"]: r["available"] for r in db.availability()}
        self.assertEqual((a["Volleyball"], a["Basketball"], a["Chess Board"], a["Cone"]), (1, 1, 1, 1))

    def test_second_unit_goes_to_compartment_2(self):
        self.borrow(Basketball=1)
        t = self.borrow(Basketball=1)[0]
        self.assertEqual(t["compartment_no"], 2)

    def test_out_of_stock_is_all_or_nothing(self):
        before = db.status_summary()["counts"]["transactions"]
        with self.assertRaises(db.DataError):
            self.borrow(Volleyball=1, Arnis=2)           # only 1 Arnis exists
        self.assertEqual(db.status_summary()["counts"]["transactions"], before)
        self.assertEqual({r["item_name"]: r["available"] for r in db.availability()}["Volleyball"], 2)

    def test_return_frees_compartment_and_kills_otp(self):
        t = self.borrow()[0]
        self.assertIsNotNone(db.find_active_by_otp(t["otp"]))
        self.assertIsNotNone(db.complete_return(t["id"]))
        self.assertIsNone(db.find_active_by_otp(t["otp"]))          # single use
        self.assertIsNone(db.complete_return(t["id"]))              # cannot return twice
        self.assertEqual({r["item_name"]: r["available"] for r in db.availability()}["Volleyball"], 2)
        self.assertEqual(db.integrity_problems(), [])

    def test_concurrent_borrows_only_one_wins(self):
        results = []

        def go():
            try:
                db.create_borrow("2023200742", {"Arnis": 1}, "x.jpg")
                results.append("ok")
            except db.DataError:
                results.append("full")

        threads = [threading.Thread(target=go) for _ in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(results), ["full"] * 5 + ["ok"])
        self.assertEqual(db.integrity_problems(), [])


class TestStudents(Base):
    def setUp(self):
        super().setUp()
        self.fresh()

    def test_number_change_cascades_to_history(self):
        t = self.borrow()[0]
        db.update_student("2023200742", "2023200999", "Juan Dela Cruz", "Computer Engineering", "4th Year")
        self.assertEqual(db.get_logs()[0]["student_number"], "2023200999")
        self.assertEqual(db.find_active_by_otp(t["otp"])["student_number"], "2023200999")

    def test_duplicate_number_rejected_with_friendly_message(self):
        db.add_student("2023200111", "Ana", "CpE", "1st Year")
        with self.assertRaises(db.DataError) as cm:
            db.update_student("2023200111", "2023200742", "Ana", "CpE", "1st Year")
        self.assertIn("already exists", str(cm.exception))

    def test_cannot_delete_student_with_history(self):
        self.borrow()
        with self.assertRaises(db.DataError):
            db.delete_student("2023200742")
        db.add_student("2023200555", "Temp", "CpE", "2nd Year")
        db.delete_student("2023200555")                       # no history -> allowed
        self.assertIsNone(db.get_student("2023200555"))


class TestAudit(Base):
    def setUp(self):
        super().setUp()
        self.fresh()

    def events(self):
        return [r["event"] for r in db.get_audit(limit=100)]

    def test_events_are_recorded(self):
        t = self.borrow()[0]
        db.complete_return(t["id"])
        db.update_student("2023200742", "2023200742", "Juan D.", "Computer Engineering", "4th Year")
        for e in ("DB_CREATED", "STUDENT_ADDED", "BORROWED", "RETURNED", "STUDENT_EDITED"):
            self.assertIn(e, self.events())

    def test_force_return_has_its_own_line(self):
        t = self.borrow()[0]
        db.force_return(t["id"], actor="admin")
        self.assertIn("FORCE_RETURN", self.events())

    def test_direct_edit_is_still_audited(self):                 # what DB Browser would do
        with closing(self.raw()) as c:
            c.execute("UPDATE students SET name='Edited By Hand' WHERE student_number='2023200742'")
            c.commit()
        row = [r for r in db.get_audit() if r["event"] == "STUDENT_EDITED"][0]
        self.assertIn("Edited By Hand", row["details"])

    def test_audit_log_is_append_only(self):
        with closing(self.raw()) as c:
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("DELETE FROM audit_log")
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("UPDATE audit_log SET event='x'")


class TestThrottle(Base):
    def setUp(self):
        super().setUp()
        self.fresh()

    def test_lockout_after_max_fails_and_reset_on_success(self):
        self.assertEqual(db.otp_throttle()[0], 0)
        for _ in range(config.OTP_MAX_FAILS - 1):
            db.audit("OTP_FAIL", "kiosk")
        self.assertEqual(db.otp_throttle()[0], 0)               # one try left
        db.audit("OTP_FAIL", "kiosk")
        remaining, fails = db.otp_throttle()
        self.assertGreater(remaining, 0)
        self.assertLessEqual(remaining, config.OTP_LOCK_SECONDS)
        db.audit("OTP_OK", "kiosk")
        self.assertEqual(db.otp_throttle()[0], 0)

    def test_old_failures_expire(self):
        for _ in range(config.OTP_MAX_FAILS):
            db.audit("OTP_FAIL", "kiosk")
        old = (datetime.now() - timedelta(seconds=config.OTP_FAIL_WINDOW_SECONDS + 60)).strftime("%Y-%m-%d %H:%M:%S")
        # age the rows through the same path the reset tool uses (triggers off) - test-only shortcut
        with closing(sqlite3.connect(config.DB_PATH)) as c:
            c.execute("DROP TRIGGER trg_audit_no_update")
            c.execute("UPDATE audit_log SET at=? WHERE event='OTP_FAIL'", (old,))
            c.commit()
        self.assertEqual(db.otp_throttle()[0], 0)


class TestBackup(Base):
    def setUp(self):
        super().setUp()
        self.fresh()

    def test_backup_restore_roundtrip(self):
        t = self.borrow()[0]
        path = db.backup_db("manual")
        self.assertTrue(os.path.exists(path))
        db.complete_return(t["id"])
        self.borrow(Basketball=1)
        db.restore_db(path)
        self.assertEqual(db.status_summary()["active_borrows"], 1)
        self.assertIsNotNone(db.find_active_by_otp(t["otp"]))     # back to the state at backup time
        self.assertEqual(db.integrity_problems(), [])
        self.assertTrue(any(f.endswith("pre-restore.db") for f in os.listdir(config.BACKUP_DIR)))

    def test_damaged_backup_is_refused(self):
        bad = os.path.join(self.tmp, "bad.db")
        with open(bad, "wb") as f:
            f.write(b"this is not a database" * 100)
        with self.assertRaises(db.DatabaseError):
            db.restore_db(bad)
        self.assertEqual(db.integrity_problems(), [])

    def test_auto_backup_only_when_due_and_rotates(self):
        self.assertIsNotNone(db.auto_backup_if_due())
        self.assertIsNone(db.auto_backup_if_due())                # too soon
        old_keep, config.BACKUP_KEEP = config.BACKUP_KEEP, 2
        try:
            for i in range(4):
                db.backup_db("auto")
            autos = [f for f in os.listdir(config.BACKUP_DIR) if f.endswith("-auto.db")]
            self.assertEqual(len(autos), 2)
        finally:
            config.BACKUP_KEEP = old_keep

    def test_reset_keeps_compartments_and_logs_the_reset(self):
        self.borrow()
        db.reset_data()
        s = db.status_summary()
        self.assertEqual((s["counts"]["transactions"], s["counts"]["students"], s["active_borrows"]), (0, 1, 0))
        self.assertEqual(s["counts"]["compartments"], len(config.COMPARTMENTS))
        self.assertEqual([r["event"] for r in db.get_audit()], ["DATA_RESET"])
        self.assertEqual(db.integrity_problems(), [])
        self.assertTrue(len(db.create_borrow("2023200742", {"Volleyball": 1}, "x.jpg")) == 1)   # triggers are back


class TestMigration(Base):
    def make_legacy(self, extra=None, active=True):
        with closing(sqlite3.connect(config.DB_PATH)) as c:
            c.executescript(LEGACY_SCHEMA)
            c.executemany("INSERT INTO compartments(item_name, compartment_no, status) VALUES (?,?,?)",
                          [("Volleyball", 1, "borrowed"), ("Volleyball", 2, "available"), ("Cone", 1, "borrowed")])
            c.execute("INSERT INTO students(student_number,name,department,year_level) VALUES ('2023200742','Juan','CpE','4th Year')")
            c.execute("""INSERT INTO transactions(student_number,compartment_id,item_name,compartment_no,otp,face_photo,borrowed_at,status)
                         VALUES ('2023200742',1,'Volleyball',1,'911025','a.jpg','2026-11-19 21:12:46','borrowed')""")
            # a returned one with an impossible return time, and a borrower that has no student record
            c.execute("""INSERT INTO transactions(student_number,compartment_id,item_name,compartment_no,otp,face_photo,borrowed_at,returned_at,status)
                         VALUES ('2023200888',2,'Volleyball',2,'222222','b.jpg','2026-11-19 20:00:00','2026-11-19 19:00:00','returned')""")
            c.execute("""INSERT INTO transactions(student_number,compartment_id,item_name,compartment_no,otp,face_photo,borrowed_at,status)
                         VALUES ('2023200742',3,'Cone',1,'333333','c.jpg','2026-11-19 22:00:00','borrowed')""")
            for sql in (extra or []):
                c.execute(sql)
            c.commit()

    def test_legacy_database_is_upgraded_without_losing_data(self):
        self.make_legacy()
        db.init_db()
        s = db.status_summary()
        self.assertEqual(s["schema_version"], db.SCHEMA_VERSION)
        self.assertEqual((s["counts"]["students"], s["counts"]["compartments"], s["counts"]["transactions"]), (2, 3, 3))
        self.assertEqual(s["active_borrows"], 2)
        self.assertEqual(db.find_active_by_otp("911025")["name"], "Juan")                 # data preserved
        self.assertEqual(db.get_student("2023200888")["name"], "")                         # placeholder student
        returned = [t for t in db.get_logs() if t["status"] == "returned"][0]
        self.assertGreaterEqual(returned["returned_at"], returned["borrowed_at"])          # fixed
        self.assertTrue(any(f.endswith("pre-migrate.db") for f in os.listdir(config.BACKUP_DIR)))
        self.assertIn("DB_MIGRATED", [r["event"] for r in db.get_audit()])
        self.assertEqual(db.integrity_problems(), [])
        # strict rules are active afterwards
        with closing(db.get_conn()) as c:
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("UPDATE compartments SET status='banana'")

    def test_new_borrow_after_migration_uses_next_ids(self):
        self.make_legacy()
        db.init_db()
        t = db.create_borrow("2023200742", {"Volleyball": 1}, "n.jpg")[0]
        self.assertEqual(t["id"], 4)
        self.assertEqual(t["compartment_no"], 2)

    def test_status_that_disagreed_with_transactions_is_corrected(self):
        self.make_legacy(["UPDATE compartments SET status='available' WHERE id=1"])        # lie in the old data
        db.init_db()
        row = [c for c in db.list_compartments() if c["id"] == 1][0]
        self.assertEqual(row["status"], "borrowed")

    def test_unfixable_data_blocks_migration_and_changes_nothing(self):
        self.make_legacy(["UPDATE transactions SET otp='911025' WHERE id=3"])               # two active, same OTP
        with self.assertRaises(db.MigrationError) as cm:
            db.init_db()
        self.assertIn("911025", str(cm.exception))
        with closing(sqlite3.connect(config.DB_PATH)) as c:
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT count(*) FROM transactions").fetchone()[0], 3)   # untouched
        self.assertTrue(any(f.endswith("pre-migrate.db") for f in os.listdir(config.BACKUP_DIR)))

    def test_bad_student_numbers_are_reported(self):
        self.make_legacy(["INSERT INTO students(student_number,name) VALUES ('12ab','Typo')"])
        with self.assertRaises(db.MigrationError) as cm:
            db.init_db()
        self.assertIn("12ab", str(cm.exception))


class TestAdminApp(Base):
    def test_pages_and_actions(self):
        try:
            import admin_app
        except ImportError:
            self.skipTest("flask not installed")
        self.fresh()
        t = self.borrow()[0]
        c = admin_app.app.test_client()
        self.assertEqual(c.get("/").status_code, 302)                                     # login required
        c.post("/login", data={"password": "wrong"})
        self.assertEqual(c.get("/").status_code, 302)
        c.post("/login", data={"password": config.ADMIN_PASSWORD})
        for url in ("/", "/?q=2023200742", "/students", "/compartments", "/audit", "/students/2023200742/edit"):
            self.assertEqual(c.get(url).status_code, 200, url)
        body = c.get("/").data.decode()
        self.assertEqual(body.count('class="out"'), 1)
        c.post(f"/logs/{t['id']}/force-return")
        self.assertEqual(c.get("/").data.decode().count('class="in"'), 1)
        self.assertIn("FORCE_RETURN", c.get("/audit").data.decode())
        r = c.post("/students/2023200742/delete", follow_redirects=True)
        self.assertIn("borrow history", r.data.decode())
        r = c.post("/students/add", data={"student_number": "12ab", "name": "X"}, follow_redirects=True)
        self.assertIn("digits only", r.data.decode())

    def test_css_is_separate_from_html(self):
        try:
            import admin_app
        except ImportError:
            self.skipTest("flask not installed")
        self.fresh()
        c = admin_app.app.test_client()
        css = c.get("/static/admin.css")                       # stylesheet loads even before login (login page needs it)
        self.assertEqual(css.status_code, 200)
        self.assertIn(b".flash", css.data)
        css.close()
        c.post("/login", data={"password": config.ADMIN_PASSWORD})
        for url in ("/", "/students", "/compartments", "/audit", "/students/2023200742/edit"):
            html = c.get(url).data.decode()
            self.assertIn("/static/admin.css", html, url)
            self.assertNotIn("<style", html, url)
            self.assertNotIn(' style="', html, url)

    def test_admin_login_lockout(self):
        try:
            import admin_app
        except ImportError:
            self.skipTest("flask not installed")
        self.fresh()
        c = admin_app.app.test_client()
        for _ in range(config.ADMIN_MAX_FAILS):
            c.post("/login", data={"password": "nope"})
        r = c.post("/login", data={"password": config.ADMIN_PASSWORD}, follow_redirects=True)
        self.assertIn("Too many wrong passwords", r.data.decode())


if __name__ == "__main__":
    unittest.main(verbosity=2)
