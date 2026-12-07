"""SQLite layer - STRICT edition (schema version 4). 

The database itself enforces the rules, so a bug in the app - or a wrong edit made
by hand in DB Browser for SQLite - cannot leave the locker in an impossible state:

  * foreign keys are ON for every connection
  * CHECK constraints and triggers on formats and states (student number, OTP, status, timestamps)
  * one ACTIVE borrow per compartment and one ACTIVE borrow per OTP (partial unique indexes)
  * compartments.status is AUTOMATIC: triggers keep it in sync with the transactions table
  * returned transactions are read-only, borrow facts (OTP, compartment, time) never change
  * every data change is written to an append-only audit_log by triggers
  * the schema is versioned (PRAGMA user_version) and old databases are migrated safely

Both the kiosk and the admin panel use ONLY this module.
"""
import os
import secrets
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime

import config

SCHEMA_VERSION = 4
MIN_SQLITE = (3, 25, 0)

TS_GLOB = "'[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9] [0-2][0-9]:[0-5][0-9]:[0-5][0-9]'"


class DatabaseError(Exception):
    """The database file itself is unusable (corrupt, too new, migration impossible)."""


class MigrationError(DatabaseError):
    """An old database could not be upgraded safely. Nothing was changed."""


class DataError(ValueError):
    """A rule was violated. The message is safe to show to a user."""


def _sql(s):
    return s.replace("@TS@", TS_GLOB)


# ======================================================================
# Schema
# ======================================================================
TABLE_STATEMENTS = [_sql(s) for s in [
    """CREATE TABLE students (
        student_number TEXT NOT NULL PRIMARY KEY
            CONSTRAINT ck_student_number
            CHECK (length(student_number) BETWEEN 6 AND 20 AND student_number NOT GLOB '*[^0-9]*'),
        name        TEXT NOT NULL DEFAULT '',
        department  TEXT NOT NULL DEFAULT '',
        year_level  TEXT NOT NULL DEFAULT '',
        created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            CONSTRAINT ck_student_created CHECK (created_at GLOB @TS@)
    )""",
    """CREATE TABLE pending_registrations (
        student_number TEXT NOT NULL PRIMARY KEY
            CONSTRAINT ck_pending_student_number
            CHECK (length(student_number) BETWEEN 6 AND 20 AND student_number NOT GLOB '*[^0-9]*'),
        name TEXT NOT NULL CHECK (length(trim(name)) >= 3),
        department TEXT NOT NULL CHECK (length(trim(department)) > 0),
        year_level TEXT NOT NULL CHECK (length(trim(year_level)) > 0),
        enrollment_photo TEXT,
        face_embedding BLOB,
        submitted_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            CHECK (submitted_at GLOB @TS@)
    )""",
    """CREATE TABLE student_faceprints (
        student_number TEXT NOT NULL PRIMARY KEY
            REFERENCES students(student_number) ON UPDATE CASCADE ON DELETE CASCADE,
        enrollment_photo TEXT NOT NULL,
        face_embedding BLOB NOT NULL,
        enrolled_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            CHECK (enrolled_at GLOB @TS@)
    )""",
    """CREATE TABLE compartments (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        item_name      TEXT    NOT NULL CONSTRAINT ck_item_name CHECK (length(trim(item_name)) > 0),
        compartment_no INTEGER NOT NULL
            CONSTRAINT ck_comp_no CHECK (typeof(compartment_no) = 'integer' AND compartment_no > 0),
        status         TEXT    NOT NULL DEFAULT 'available'
            CONSTRAINT ck_comp_status CHECK (status IN ('available','borrowed')),
        UNIQUE (item_name, compartment_no),
        UNIQUE (id, item_name, compartment_no)
    )""",
    """CREATE TABLE transactions (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        student_number TEXT    NOT NULL
            REFERENCES students(student_number) ON UPDATE CASCADE ON DELETE RESTRICT,
        compartment_id INTEGER NOT NULL,
        item_name      TEXT    NOT NULL,
        compartment_no INTEGER NOT NULL,
        otp            TEXT    NOT NULL
            CONSTRAINT ck_otp CHECK (length(otp) = 6 AND otp NOT GLOB '*[^0-9]*'),
        face_photo     TEXT,
        borrowed_at    TEXT    NOT NULL CONSTRAINT ck_borrowed_at CHECK (borrowed_at GLOB @TS@),
        returned_at    TEXT             CONSTRAINT ck_returned_at CHECK (returned_at IS NULL OR returned_at GLOB @TS@),
        status         TEXT    NOT NULL DEFAULT 'borrowed'
            CONSTRAINT ck_txn_status CHECK (status IN ('borrowed','returned')),
        CONSTRAINT ck_txn_state CHECK (
            (status = 'borrowed' AND returned_at IS NULL) OR
            (status = 'returned' AND returned_at IS NOT NULL AND returned_at >= borrowed_at)),
        FOREIGN KEY (compartment_id, item_name, compartment_no)
            REFERENCES compartments(id, item_name, compartment_no) ON UPDATE CASCADE ON DELETE RESTRICT
    )""",
    """CREATE TABLE audit_log (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        at        TEXT NOT NULL DEFAULT (datetime('now','localtime')),
        actor     TEXT NOT NULL DEFAULT 'db',
        event     TEXT NOT NULL,
        entity    TEXT,
        entity_id TEXT,
        details   TEXT
    )""",
    "CREATE UNIQUE INDEX ux_txn_active_compartment ON transactions(compartment_id) WHERE status = 'borrowed'",
    "CREATE UNIQUE INDEX ux_txn_active_otp ON transactions(otp) WHERE status = 'borrowed'",
    "CREATE INDEX idx_txn_student ON transactions(student_number)",
    "CREATE INDEX idx_audit_event ON audit_log(event, id)",
]]

STUDENT_NUMBER_TRIGGER_STATEMENTS = [
    f"""CREATE TRIGGER trg_student_number_length_insert BEFORE INSERT ON students
       WHEN length(NEW.student_number) <> {config.STUDENT_NUMBER_LENGTH}
       BEGIN SELECT RAISE(ABORT, 'Student number must contain exactly {config.STUDENT_NUMBER_LENGTH} digits.'); END""",
    f"""CREATE TRIGGER trg_student_number_length_update BEFORE UPDATE OF student_number ON students
       WHEN length(NEW.student_number) <> {config.STUDENT_NUMBER_LENGTH}
       BEGIN SELECT RAISE(ABORT, 'Student number must contain exactly {config.STUDENT_NUMBER_LENGTH} digits.'); END""",
    f"""CREATE TRIGGER trg_pending_number_length_insert BEFORE INSERT ON pending_registrations
       WHEN length(NEW.student_number) <> {config.STUDENT_NUMBER_LENGTH}
       BEGIN SELECT RAISE(ABORT, 'Student number must contain exactly {config.STUDENT_NUMBER_LENGTH} digits.'); END""",
    f"""CREATE TRIGGER trg_pending_number_length_update BEFORE UPDATE OF student_number ON pending_registrations
       WHEN length(NEW.student_number) <> {config.STUDENT_NUMBER_LENGTH}
       BEGIN SELECT RAISE(ABORT, 'Student number must contain exactly {config.STUDENT_NUMBER_LENGTH} digits.'); END""",
]

TRIGGER_STATEMENTS = [
    # ---- compartments: status is automatic ----
    """CREATE TRIGGER trg_comp_insert_guard BEFORE INSERT ON compartments
       WHEN NEW.status <> 'available'
       BEGIN SELECT RAISE(ABORT, 'New compartments must start as available.'); END""",
    """CREATE TRIGGER trg_comp_status_guard BEFORE UPDATE OF status ON compartments
       WHEN NEW.status <> OLD.status
       BEGIN
         SELECT RAISE(ABORT, 'Compartment status is automatic - it follows the transactions table.')
         WHERE (NEW.status = 'available' AND EXISTS
                   (SELECT 1 FROM transactions WHERE compartment_id = NEW.id AND status = 'borrowed'))
            OR (NEW.status = 'borrowed' AND NOT EXISTS
                   (SELECT 1 FROM transactions WHERE compartment_id = NEW.id AND status = 'borrowed'));
       END""",
    """CREATE TRIGGER trg_comp_added AFTER INSERT ON compartments
       BEGIN
         INSERT INTO audit_log(event, entity, entity_id, details)
         VALUES ('COMPARTMENT_ADDED', 'compartments', NEW.id, NEW.item_name || ' #' || NEW.compartment_no);
       END""",
    """CREATE TRIGGER trg_comp_edited AFTER UPDATE OF item_name, compartment_no ON compartments
       WHEN OLD.item_name IS NOT NEW.item_name OR OLD.compartment_no IS NOT NEW.compartment_no
       BEGIN
         INSERT INTO audit_log(event, entity, entity_id, details)
         VALUES ('COMPARTMENT_EDITED', 'compartments', NEW.id,
                 OLD.item_name || ' #' || OLD.compartment_no || ' -> ' || NEW.item_name || ' #' || NEW.compartment_no);
       END""",
    """CREATE TRIGGER trg_comp_deleted AFTER DELETE ON compartments
       BEGIN
         INSERT INTO audit_log(event, entity, entity_id, details)
         VALUES ('COMPARTMENT_DELETED', 'compartments', OLD.id, OLD.item_name || ' #' || OLD.compartment_no);
       END""",
    # ---- students ----
    """CREATE TRIGGER trg_student_added AFTER INSERT ON students
       BEGIN
         INSERT INTO audit_log(event, entity, entity_id, details)
         VALUES ('STUDENT_ADDED', 'students', NEW.student_number,
                 NEW.name || ' / ' || NEW.department || ' / ' || NEW.year_level);
       END""",
    """CREATE TRIGGER trg_student_edited AFTER UPDATE ON students
       WHEN OLD.student_number IS NOT NEW.student_number OR OLD.name IS NOT NEW.name
         OR OLD.department IS NOT NEW.department OR OLD.year_level IS NOT NEW.year_level
       BEGIN
         INSERT INTO audit_log(event, entity, entity_id, details)
         VALUES ('STUDENT_EDITED', 'students', NEW.student_number,
           trim(
             CASE WHEN OLD.student_number IS NOT NEW.student_number
                  THEN 'number ' || OLD.student_number || ' -> ' || NEW.student_number || '; ' ELSE '' END ||
             CASE WHEN OLD.name IS NOT NEW.name
                  THEN 'name ' || OLD.name || ' -> ' || NEW.name || '; ' ELSE '' END ||
             CASE WHEN OLD.department IS NOT NEW.department
                  THEN 'department ' || OLD.department || ' -> ' || NEW.department || '; ' ELSE '' END ||
             CASE WHEN OLD.year_level IS NOT NEW.year_level
                  THEN 'year ' || OLD.year_level || ' -> ' || NEW.year_level || '; ' ELSE '' END));
       END""",
    """CREATE TRIGGER trg_student_deleted AFTER DELETE ON students
       BEGIN
         INSERT INTO audit_log(event, entity, entity_id, details)
         VALUES ('STUDENT_DELETED', 'students', OLD.student_number, OLD.name);
       END""",
    # ---- transactions: history is protected ----
    """CREATE TRIGGER trg_txn_facts_immutable BEFORE UPDATE ON transactions
       WHEN NEW.otp IS NOT OLD.otp OR NEW.compartment_id IS NOT OLD.compartment_id
         OR NEW.borrowed_at IS NOT OLD.borrowed_at OR NEW.face_photo IS NOT OLD.face_photo
       BEGIN SELECT RAISE(ABORT, 'OTP, compartment, time and photo of a transaction can never be changed.'); END""",
    """CREATE TRIGGER trg_txn_returned_readonly BEFORE UPDATE ON transactions
       WHEN OLD.status = 'returned' AND (NEW.status IS NOT OLD.status OR NEW.returned_at IS NOT OLD.returned_at)
       BEGIN SELECT RAISE(ABORT, 'A returned transaction is read-only.'); END""",
    """CREATE TRIGGER trg_txn_insert_guard BEFORE INSERT ON transactions
       WHEN NEW.status <> 'borrowed'
       BEGIN SELECT RAISE(ABORT, 'A transaction can only be created as borrowed - returns are recorded by the kiosk.'); END""",
    """CREATE TRIGGER trg_txn_borrowed AFTER INSERT ON transactions
       BEGIN
         UPDATE compartments SET status = 'borrowed' WHERE id = NEW.compartment_id;
         INSERT INTO audit_log(event, entity, entity_id, details)
         VALUES ('BORROWED', 'transactions', NEW.id,
                 NEW.student_number || ' took ' || NEW.item_name || ' #' || NEW.compartment_no);
       END""",
    """CREATE TRIGGER trg_txn_returned AFTER UPDATE OF status ON transactions
       WHEN OLD.status = 'borrowed' AND NEW.status = 'returned'
       BEGIN
         UPDATE compartments SET status = 'available' WHERE id = NEW.compartment_id;
         INSERT INTO audit_log(event, entity, entity_id, details)
         VALUES ('RETURNED', 'transactions', NEW.id,
                 NEW.student_number || ' returned ' || NEW.item_name || ' #' || NEW.compartment_no);
       END""",
    """CREATE TRIGGER trg_txn_deleted AFTER DELETE ON transactions
       BEGIN
         UPDATE compartments SET status = 'available'
          WHERE id = OLD.compartment_id AND OLD.status = 'borrowed';
         INSERT INTO audit_log(event, entity, entity_id, details)
         VALUES ('TRANSACTION_DELETED', 'transactions', OLD.id,
                 OLD.student_number || ' / ' || OLD.item_name || ' #' || OLD.compartment_no || ' / ' || OLD.status);
       END""",
    # ---- audit log is append-only ----
    """CREATE TRIGGER trg_audit_no_update BEFORE UPDATE ON audit_log
       BEGIN SELECT RAISE(ABORT, 'audit_log is append-only.'); END""",
    """CREATE TRIGGER trg_audit_no_delete BEFORE DELETE ON audit_log
       BEGIN SELECT RAISE(ABORT, 'audit_log is append-only.'); END""",
]


# ======================================================================
# Connections
# ======================================================================
def _check_sqlite_version():
    if sqlite3.sqlite_version_info < MIN_SQLITE:
        raise DatabaseError(
            f"SQLite {sqlite3.sqlite_version} is too old (need {'.'.join(map(str, MIN_SQLITE))}+). "
            "Install a newer Python.")


def get_conn():
    os.makedirs(config.CAPTURE_DIR, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")      # per-connection: SQLite never enforces FKs by default
    conn.execute("PRAGMA synchronous = FULL")     # survive a power cut on the kiosk
    return conn


@contextmanager
def write_tx():
    """One atomic write transaction (takes the write lock immediately, so two writers can't race)."""
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _friendly(e):
    m = str(e)
    rules = [
        ("ck_student_number", "Student number must be digits only (6 to 20 digits)."),
        ("students.student_number", "That student number already exists."),
        ("ck_item_name", "Item name cannot be empty."),
        ("ck_comp_no", "Compartment number must be a whole number above 0."),
        ("compartments.item_name", "That item / compartment number already exists."),
        ("transactions.compartment_id", "That compartment is already borrowed."),
        ("transactions.otp", "OTP collision - please try again."),
        ("ck_otp", "OTP must be exactly 6 digits."),
        ("FOREIGN KEY", "A related record was not found, or this record is still in use."),
    ]
    for key, text in rules:
        if key in m:
            return text
    return m


# ======================================================================
# Create / migrate
# ======================================================================
def init_db():
    """Create, migrate and verify the database. Safe to call on every start."""
    _check_sqlite_version()
    os.makedirs(os.path.dirname(os.path.abspath(config.DB_PATH)), exist_ok=True)
    with closing(get_conn()) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    has_data_tables = bool(tables & {"students", "compartments", "transactions"})

    if version > SCHEMA_VERSION:
        raise DatabaseError(f"This database is schema v{version}, but this app only knows v{SCHEMA_VERSION}. "
                            "Update the app.")
    if not has_data_tables:
        _create_fresh()
    elif version < SCHEMA_VERSION:
        backup_db("pre-migrate")
        _migrate(version)

    problems = integrity_problems()
    if problems:
        raise DatabaseError("Database integrity check failed:\n - " + "\n - ".join(problems) +
                            "\nRestore a backup with:  python db_tools.py restore <file>")


def _q(s):
    return "'" + str(s).replace("'", "''") + "'"


def _create_fresh():
    conn = sqlite3.connect(config.DB_PATH, timeout=15, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        for stmt in TABLE_STATEMENTS:
            conn.execute(stmt)
        conn.executemany("INSERT INTO compartments(item_name, compartment_no) VALUES (?, ?)", config.COMPARTMENTS)
        for stmt in TRIGGER_STATEMENTS + STUDENT_NUMBER_TRIGGER_STATEMENTS:  # no audit rows for seed data
            conn.execute(stmt)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.execute("INSERT INTO audit_log(actor, event, details) VALUES ('system', 'DB_CREATED', ?)",
                     (f"schema v{SCHEMA_VERSION}, {len(config.COMPARTMENTS)} compartments",))
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _migrate(from_version):
    # The legacy conversion builds the current schema in one transaction, so it is terminal.
    if from_version == 0:
        _migrate_legacy_to_current()
        return
    steps = {1: _migrate_v1_to_v2, 2: _migrate_v2_to_v3, 3: _migrate_v3_to_v4}
    for v in range(from_version, SCHEMA_VERSION):
        steps[v]()


def _bullets(title, rows):
    return f"{title}:\n" + "\n".join(f"   - {r}" for r in rows[:15]) + ("\n   - ..." if len(rows) > 15 else "")


def _migrate_legacy_to_current():
    """Upgrade the original (unversioned, unconstrained) database to the current strict schema.
    Everything runs in ONE transaction - any problem rolls back and leaves the old file untouched.
    A copy was already saved to backups/ before this started."""
    conn = sqlite3.connect(config.DB_PATH, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    notes = []
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN IMMEDIATE")
        for idx in ("idx_txn_otp", "idx_txn_student"):
            conn.execute(f"DROP INDEX IF EXISTS {idx}")
        for t in ("transactions", "compartments", "students"):
            conn.execute(f"ALTER TABLE {t} RENAME TO {t}_legacy")

        # ---- 1. fix what can be fixed, report what cannot ----
        orphan = conn.execute("""SELECT DISTINCT student_number FROM transactions_legacy
                                 WHERE student_number NOT IN (SELECT student_number FROM students_legacy)""").fetchall()
        for r in orphan:
            conn.execute("INSERT INTO students_legacy(student_number) VALUES (?)", (r[0],))
        if orphan:
            notes.append(f"{len(orphan)} borrower(s) had no student record - empty records created "
                         "(the kiosk will ask them to register next time)")

        problems = []

        def check(title, sql):
            rows = [" / ".join(map(str, r)) for r in conn.execute(sql).fetchall()]
            if rows:
                problems.append(_bullets(title, rows))

        check("Student numbers that are not 6-20 digits",
              """SELECT student_number FROM students_legacy
                 WHERE length(student_number) NOT BETWEEN 6 AND 20 OR student_number GLOB '*[^0-9]*'""")
        check("Compartments with an empty item name or a bad number",
              """SELECT id, item_name, compartment_no FROM compartments_legacy
                 WHERE length(trim(item_name)) = 0 OR typeof(compartment_no) <> 'integer' OR compartment_no <= 0""")
        check("Transactions pointing to a compartment that does not exist (transaction id)",
              """SELECT id FROM transactions_legacy WHERE compartment_id NOT IN (SELECT id FROM compartments_legacy)""")
        check("Transactions whose status is not 'borrowed' or 'returned' (transaction id)",
              "SELECT id FROM transactions_legacy WHERE status NOT IN ('borrowed','returned')")
        check("Transactions with a badly formatted OTP (transaction id)",
              "SELECT id FROM transactions_legacy WHERE length(otp) <> 6 OR otp GLOB '*[^0-9]*'")
        check("Transactions with a badly formatted borrow time (transaction id)",
              f"SELECT id FROM transactions_legacy WHERE borrowed_at IS NULL OR NOT (borrowed_at GLOB {TS_GLOB})")
        check("Two ACTIVE borrows share the same OTP (OTP)",
              "SELECT otp FROM transactions_legacy WHERE status='borrowed' GROUP BY otp HAVING count(*) > 1")
        check("Two ACTIVE borrows of the same compartment (compartment id)",
              """SELECT compartment_id FROM transactions_legacy WHERE status='borrowed'
                 GROUP BY compartment_id HAVING count(*) > 1""")
        if problems:
            raise MigrationError(
                "The existing database has data the strict rules reject, so it was NOT changed.\n"
                "Fix these in DB Browser for SQLite (or restore a clean backup), then start again:\n\n"
                + "\n\n".join(problems) +
                "\n\nA safety copy of the database is in the backups folder.")

        fixed_ret = conn.execute("""SELECT count(*) FROM transactions_legacy
            WHERE (status='returned' AND (returned_at IS NULL OR returned_at < borrowed_at))
               OR (status='borrowed' AND returned_at IS NOT NULL)""").fetchone()[0]
        if fixed_ret:
            notes.append(f"{fixed_ret} transaction(s) had inconsistent return times - corrected")
        bad_created = conn.execute(f"""SELECT count(*) FROM students_legacy
            WHERE created_at IS NULL OR NOT (created_at GLOB {TS_GLOB})""").fetchone()[0]
        if bad_created:
            notes.append(f"{bad_created} student(s) had an invalid created_at - set to now")

        # ---- 2. new strict tables ----
        for stmt in TABLE_STATEMENTS:
            conn.execute(stmt)

        # ---- 3. copy the data ----
        conn.execute(f"""INSERT INTO students(student_number, name, department, year_level, created_at)
            SELECT student_number, COALESCE(name,''), COALESCE(department,''), COALESCE(year_level,''),
                   CASE WHEN created_at GLOB {TS_GLOB} THEN created_at ELSE datetime('now','localtime') END
            FROM students_legacy""")
        conn.execute("""INSERT INTO compartments(id, item_name, compartment_no, status)
            SELECT c.id, c.item_name, c.compartment_no,
                   CASE WHEN EXISTS (SELECT 1 FROM transactions_legacy t
                                      WHERE t.compartment_id = c.id AND t.status = 'borrowed')
                        THEN 'borrowed' ELSE 'available' END
            FROM compartments_legacy c""")
        mism = conn.execute("""SELECT count(*) FROM transactions_legacy t JOIN compartments_legacy c ON c.id = t.compartment_id
                               WHERE t.item_name <> c.item_name OR t.compartment_no <> c.compartment_no""").fetchone()[0]
        if mism:
            notes.append(f"{mism} transaction(s) had an item name/number that disagreed with the compartment - aligned")
        conn.execute("""INSERT INTO transactions(id, student_number, compartment_id, item_name, compartment_no,
                                                 otp, face_photo, borrowed_at, returned_at, status)
            SELECT t.id, t.student_number, t.compartment_id, c.item_name, c.compartment_no,
                   t.otp, t.face_photo, t.borrowed_at,
                   CASE WHEN t.status = 'borrowed' THEN NULL
                        WHEN t.returned_at IS NULL OR t.returned_at < t.borrowed_at THEN t.borrowed_at
                        ELSE t.returned_at END,
                   t.status
            FROM transactions_legacy t JOIN compartments_legacy c ON c.id = t.compartment_id""")
        n_students = conn.execute("SELECT count(*) FROM students").fetchone()[0]
        n_txn = conn.execute("SELECT count(*) FROM transactions").fetchone()[0]
        n_comp = conn.execute("SELECT count(*) FROM compartments").fetchone()[0]
        if n_txn != conn.execute("SELECT count(*) FROM transactions_legacy").fetchone()[0]:
            raise MigrationError("Row count mismatch while copying transactions - migration cancelled.")

        # ---- 4. drop old tables, add triggers, verify ----
        for t in ("transactions", "students", "compartments"):
            conn.execute(f"DROP TABLE {t}_legacy")
        for stmt in TRIGGER_STATEMENTS + STUDENT_NUMBER_TRIGGER_STATEMENTS:
            conn.execute(stmt)
        fk = conn.execute("PRAGMA foreign_key_check").fetchall()
        if fk:
            raise MigrationError(f"Foreign key check failed after migration ({len(fk)} problem rows).")
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        summary = f"{n_students} students, {n_comp} compartments, {n_txn} transactions" + \
                  ("; " + "; ".join(notes) if notes else "")
        conn.execute("INSERT INTO audit_log(actor, event, details) VALUES ('system','DB_MIGRATED', ?)",
                     (f"legacy -> schema v{SCHEMA_VERSION}: {summary}",))
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _migrate_v1_to_v2():
    """Add the administrator-reviewed registration queue."""
    conn = sqlite3.connect(config.DB_PATH, timeout=15, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(TABLE_STATEMENTS[1])
        conn.execute("PRAGMA user_version = 2")
        conn.execute("INSERT INTO audit_log(actor, event, details) VALUES ('system','DB_MIGRATED','schema v1 -> v2: registration approval queue added')")
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _migrate_v2_to_v3():
    """Require campus-length student numbers for new records and edits."""
    conn = sqlite3.connect(config.DB_PATH, timeout=15, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        for stmt in STUDENT_NUMBER_TRIGGER_STATEMENTS:
            conn.execute(stmt)
        conn.execute("PRAGMA user_version = 3")
        conn.execute("INSERT INTO audit_log(actor,event,details) VALUES ('system','DB_MIGRATED','schema v2 -> v3: student numbers must match campus length')")
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _migrate_v3_to_v4():
    """Add approved biometric templates and enrollment photo fields."""
    conn = sqlite3.connect(config.DB_PATH, timeout=15, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        columns = {r[1] for r in conn.execute("PRAGMA table_info(pending_registrations)")}
        if "enrollment_photo" not in columns:
            conn.execute("ALTER TABLE pending_registrations ADD COLUMN enrollment_photo TEXT")
        if "face_embedding" not in columns:
            conn.execute("ALTER TABLE pending_registrations ADD COLUMN face_embedding BLOB")
        conn.execute(TABLE_STATEMENTS[2])
        conn.execute("PRAGMA user_version = 4")
        conn.execute("INSERT INTO audit_log(actor,event,details) VALUES ('system','DB_MIGRATED','schema v3 -> v4: face enrollment and approval templates added')")
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


# ======================================================================
# Integrity, audit, throttling
# ======================================================================
def integrity_problems():
    problems = []
    with closing(get_conn()) as c:
        qc = c.execute("PRAGMA quick_check").fetchall()
        if not (len(qc) == 1 and qc[0][0] == "ok"):
            problems += [f"file check: {r[0]}" for r in qc[:5]]
        for r in c.execute("PRAGMA foreign_key_check").fetchall()[:10]:
            problems.append(f"foreign key: row {r[1]} of '{r[0]}' points to a missing '{r[2]}'")
        for r in c.execute("""SELECT c.id, c.item_name, c.compartment_no, c.status FROM compartments c
            WHERE c.status <> CASE WHEN EXISTS (SELECT 1 FROM transactions t
                                    WHERE t.compartment_id = c.id AND t.status = 'borrowed')
                                   THEN 'borrowed' ELSE 'available' END""").fetchall():
            problems.append(f"compartment {r['item_name']} #{r['compartment_no']} says '{r['status']}' "
                            "but the transactions say otherwise")
    return problems


def audit(event, actor="system", entity=None, entity_id=None, details=None):
    with write_tx() as conn:
        conn.execute("INSERT INTO audit_log(actor, event, entity, entity_id, details) VALUES (?,?,?,?,?)",
                     (actor, event, entity, None if entity_id is None else str(entity_id), details))


def get_audit(q="", event="", limit=300):
    sql, args = "SELECT * FROM audit_log WHERE 1=1", []
    if q:
        sql += " AND (details LIKE ? OR entity_id LIKE ? OR actor LIKE ?)"
        args += [f"%{q}%"] * 3
    if event:
        sql += " AND event = ?"
        args.append(event)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    return fetchall(sql, args)


def audit_events():
    return [r["event"] for r in fetchall("SELECT DISTINCT event FROM audit_log ORDER BY event")]


def throttle_state(fail_event, reset_events, max_fails, window_s, lock_s):
    """Returns (seconds_still_locked, fails_in_window).
    Locks when max_fails failures happened inside the window; while locked-out every new failure
    extends the lock, so guessing is limited to about one try per lock period."""
    marks = ",".join("?" * len(reset_events))
    with closing(get_conn()) as c:
        last_reset = c.execute(f"SELECT COALESCE(MAX(id), 0) FROM audit_log WHERE event IN ({marks})",
                               tuple(reset_events)).fetchone()[0]
        rows = c.execute("SELECT at FROM audit_log WHERE event = ? AND id > ? ORDER BY id DESC",
                         (fail_event, last_reset)).fetchall()
    now = datetime.now()
    times = []
    for r in rows:
        t = datetime.strptime(r["at"], "%Y-%m-%d %H:%M:%S")
        if (now - t).total_seconds() <= window_s:
            times.append(t)
    if len(times) >= max_fails:
        remaining = lock_s - (now - times[0]).total_seconds()
        return max(0, int(remaining + 0.999)), len(times)
    return 0, len(times)


def otp_throttle():
    return throttle_state("OTP_FAIL", ("OTP_OK",), config.OTP_MAX_FAILS,
                          config.OTP_FAIL_WINDOW_SECONDS, config.OTP_LOCK_SECONDS)


def admin_throttle():
    return throttle_state("ADMIN_LOGIN_FAIL", ("ADMIN_LOGIN_OK",), config.ADMIN_MAX_FAILS,
                          config.ADMIN_FAIL_WINDOW_SECONDS, config.ADMIN_LOCK_SECONDS)


# ======================================================================
# Backup / restore / reset
# ======================================================================
def _quick_ok(path):
    try:
        with closing(sqlite3.connect(path)) as c:
            return c.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    except sqlite3.Error:
        return False


def backup_db(tag="manual"):
    """Consistent hot backup (works while the kiosk is running, WAL-safe). Returns the file path."""
    os.makedirs(config.BACKUP_DIR, exist_ok=True)
    # microseconds in the name: unique, and file names sort in time order (needed for rotation)
    dest = os.path.join(config.BACKUP_DIR, f"kiosk-{datetime.now():%Y%m%d-%H%M%S-%f}-{tag}.db")
    src = sqlite3.connect(config.DB_PATH, timeout=15)
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    if not _quick_ok(dest):
        os.remove(dest)
        raise DatabaseError("Backup was written but failed its integrity check - it was deleted.")
    if tag == "auto":
        autos = sorted(f for f in os.listdir(config.BACKUP_DIR) if f.endswith("-auto.db"))
        for old in autos[:-config.BACKUP_KEEP]:
            os.remove(os.path.join(config.BACKUP_DIR, old))
    return dest


def auto_backup_if_due():
    """Called at kiosk / admin start-up. Returns the new backup path, or None if one is recent enough."""
    if not os.path.exists(config.DB_PATH):
        return None
    autos = []
    if os.path.isdir(config.BACKUP_DIR):
        autos = sorted(os.path.join(config.BACKUP_DIR, f) for f in os.listdir(config.BACKUP_DIR)
                       if f.endswith("-auto.db"))
    if autos:
        age_h = (datetime.now().timestamp() - os.path.getmtime(autos[-1])) / 3600
        if age_h < config.AUTO_BACKUP_HOURS:
            return None
    return backup_db("auto")


def list_backups():
    if not os.path.isdir(config.BACKUP_DIR):
        return []
    return sorted(os.path.join(config.BACKUP_DIR, f) for f in os.listdir(config.BACKUP_DIR) if f.endswith(".db"))


def restore_db(path):
    """Replace the live database with a backup (stop the kiosk and admin first!).
    The current database is saved as a 'pre-restore' backup before anything is touched."""
    if not os.path.isfile(path):
        raise DatabaseError(f"Backup file not found: {path}")
    if not _quick_ok(path):
        raise DatabaseError("That backup file is damaged (integrity check failed). Nothing was changed.")
    with closing(sqlite3.connect(path)) as c:
        v = c.execute("PRAGMA user_version").fetchone()[0]
    if v > SCHEMA_VERSION:
        raise DatabaseError(f"That backup is schema v{v}, newer than this app (v{SCHEMA_VERSION}).")
    safety = backup_db("pre-restore") if os.path.exists(config.DB_PATH) else None
    src = sqlite3.connect(path)
    dst = sqlite3.connect(config.DB_PATH, timeout=15)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return safety


def reset_data(students=False, photos=False):
    """Wipe test data before a demo / go-live: transactions + audit log (+ students, + photos).
    Compartments are kept. A 'pre-reset' backup is made first."""
    safety = backup_db("pre-reset")
    conn = sqlite3.connect(config.DB_PATH, timeout=15, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
            conn.execute(f'DROP TRIGGER "{name}"')
        conn.execute("DELETE FROM transactions")
        conn.execute("DELETE FROM audit_log")
        conn.execute("UPDATE compartments SET status = 'available'")
        if students:
            conn.execute("DELETE FROM students")
        conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('transactions', 'audit_log')")
        for stmt in TRIGGER_STATEMENTS:
            conn.execute(stmt)
        conn.execute("INSERT INTO audit_log(actor, event, details) VALUES ('system', 'DATA_RESET', ?)",
                     (f"transactions+audit cleared; students={'cleared' if students else 'kept'}; "
                      f"photos={'deleted' if photos else 'kept'}",))
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    removed = 0
    if photos and os.path.isdir(config.CAPTURE_DIR):
        for f in os.listdir(config.CAPTURE_DIR):
            if f.lower().endswith((".jpg", ".jpeg", ".png")):
                os.remove(os.path.join(config.CAPTURE_DIR, f))
                removed += 1
    return safety, removed


def status_summary():
    with closing(get_conn()) as c:
        v = c.execute("PRAGMA user_version").fetchone()[0]
        counts = {t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                  for t in ("students", "compartments", "transactions", "audit_log")}
        active = c.execute("SELECT count(*) FROM transactions WHERE status = 'borrowed'").fetchone()[0]
    return {"schema_version": v, "counts": counts, "active_borrows": active,
            "backups": len(list_backups()), "path": config.DB_PATH}


# ======================================================================
# Queries and operations used by the kiosk / admin
# ======================================================================
def fetchall(sql, args=()):
    with closing(get_conn()) as conn:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]


def fetchone(sql, args=()):
    with closing(get_conn()) as conn:
        r = conn.execute(sql, args).fetchone()
        return dict(r) if r else None


# ---------------- Students ----------------
def get_student(student_number):
    return fetchone("SELECT * FROM students WHERE student_number = ?", (student_number,))


def get_faceprint(student_number):
    return fetchone("SELECT * FROM student_faceprints WHERE student_number = ?", (student_number,))


def get_pending_registration(student_number):
    return fetchone("SELECT * FROM pending_registrations WHERE student_number = ?", (student_number,))


def student_is_complete(student):
    return bool(student) and all((student.get(k) or "").strip() for k in ("name", "department", "year_level"))


def normalize_student_name(name):
    return " ".join((name or "").split()).casefold()


def _validate_student_number(student_number):
    if (not isinstance(student_number, str) or len(student_number) != config.STUDENT_NUMBER_LENGTH
            or not student_number.isascii() or not student_number.isdigit()):
        raise DataError(f"Student number must be exactly {config.STUDENT_NUMBER_LENGTH} digits.")


def submit_registration(student_number, name, department, year_level, enrollment_photo, face_embedding):
    """Queue a new student for admin review; never grants borrowing access."""
    _validate_student_number(student_number)
    if (not enrollment_photo or os.path.basename(enrollment_photo) != enrollment_photo
            or not isinstance(face_embedding, (bytes, bytearray)) or len(face_embedding) != 128 * 4):
        raise DataError("A valid face enrollment photo and template are required.")
    try:
        with write_tx() as conn:
            if conn.execute("SELECT 1 FROM students WHERE student_number=?", (student_number,)).fetchone():
                raise DataError("That student number is already registered and cannot be used for a new registration.")
            conn.execute("""INSERT INTO pending_registrations
                (student_number,name,department,year_level,enrollment_photo,face_embedding)
                VALUES (?,?,?,?,?,?)""",
                         (student_number, name, department, year_level, enrollment_photo, face_embedding))
            conn.execute("INSERT INTO audit_log(actor,event,entity,entity_id,details) VALUES ('kiosk','REGISTRATION_SUBMITTED','pending_registrations',?,?)",
                         (student_number, name))
    except sqlite3.IntegrityError as e:
        if "pending_registrations.student_number" in str(e):
            raise DataError("A registration for this student number is already awaiting administrator review.") from e
        raise DataError(_friendly(e)) from e


def pending_registrations():
    return fetchall("SELECT * FROM pending_registrations ORDER BY submitted_at, student_number")


def approve_registration(student_number):
    try:
        with write_tx() as conn:
            row = conn.execute("SELECT * FROM pending_registrations WHERE student_number=?", (student_number,)).fetchone()
            if not row:
                raise DataError("Registration request not found.")
            if (not row["enrollment_photo"] or os.path.basename(row["enrollment_photo"]) != row["enrollment_photo"]
                    or not row["face_embedding"] or len(row["face_embedding"]) != 128 * 4):
                raise DataError("This request has no face enrollment. Ask the student to submit it again at the kiosk.")
            conn.execute("INSERT INTO students(student_number,name,department,year_level) VALUES (?,?,?,?)",
                         (row["student_number"], row["name"], row["department"], row["year_level"]))
            conn.execute("INSERT INTO student_faceprints(student_number,enrollment_photo,face_embedding) VALUES (?,?,?)",
                         (row["student_number"], row["enrollment_photo"], row["face_embedding"]))
            conn.execute("DELETE FROM pending_registrations WHERE student_number=?", (student_number,))
            conn.execute("INSERT INTO audit_log(actor,event,entity,entity_id,details) VALUES ('admin','REGISTRATION_APPROVED','students',?,?)",
                         (student_number, row["name"]))
    except sqlite3.IntegrityError as e:
        raise DataError(_friendly(e)) from e


def reject_registration(student_number):
    with write_tx() as conn:
        row = conn.execute("SELECT name FROM pending_registrations WHERE student_number=?", (student_number,)).fetchone()
        if not row:
            raise DataError("Registration request not found.")
        conn.execute("DELETE FROM pending_registrations WHERE student_number=?", (student_number,))
        conn.execute("INSERT INTO audit_log(actor,event,entity,entity_id,details) VALUES ('admin','REGISTRATION_REJECTED','pending_registrations',?,?)",
                     (student_number, row["name"]))


def save_student(student_number, name, department, year_level):
    """Insert or update (kiosk quick registration)."""
    _validate_student_number(student_number)
    try:
        with write_tx() as conn:
            conn.execute(
                """INSERT INTO students(student_number, name, department, year_level) VALUES (?,?,?,?)
                   ON CONFLICT(student_number) DO UPDATE SET
                       name = excluded.name, department = excluded.department, year_level = excluded.year_level""",
                (student_number, name, department, year_level))
    except sqlite3.IntegrityError as e:
        raise DataError(_friendly(e)) from e


def add_student(student_number, name, department, year_level):
    _validate_student_number(student_number)
    try:
        with write_tx() as conn:
            conn.execute("INSERT INTO students(student_number, name, department, year_level) VALUES (?,?,?,?)",
                         (student_number, name, department, year_level))
    except sqlite3.IntegrityError as e:
        raise DataError(_friendly(e)) from e


def update_student(old_sn, new_sn, name, department, year_level):
    """Changing the student number also updates every transaction (ON UPDATE CASCADE)."""
    _validate_student_number(new_sn)
    try:
        with write_tx() as conn:
            cur = conn.execute(
                "UPDATE students SET student_number=?, name=?, department=?, year_level=? WHERE student_number=?",
                (new_sn, name, department, year_level, old_sn))
            if cur.rowcount == 0:
                raise DataError("Student not found.")
    except sqlite3.IntegrityError as e:
        raise DataError(_friendly(e)) from e


def delete_student(student_number):
    """A student with any borrow history cannot be deleted - the logs must stay readable."""
    try:
        with write_tx() as conn:
            cur = conn.execute("DELETE FROM students WHERE student_number = ?", (student_number,))
            if cur.rowcount == 0:
                raise DataError("Student not found.")
    except sqlite3.IntegrityError as e:
        raise DataError("This student has borrow history and cannot be deleted. "
                        "Edit the record instead.") from e


def list_students(q="", department="", year_level=""):
    sql, args = "SELECT * FROM students WHERE 1=1", []
    if q:
        like = f"%{q}%"
        sql += " AND (student_number LIKE ? OR name LIKE ?)"
        args.extend((like, like))
    if department:
        sql += " AND department = ?"
        args.append(department)
    if year_level:
        sql += " AND year_level = ?"
        args.append(year_level)
    sql += " ORDER BY name"
    return fetchall(sql, args)


def student_departments():
    return [r["department"] for r in fetchall(
        "SELECT DISTINCT department FROM students WHERE length(trim(department)) > 0 ORDER BY department")]


def student_year_levels():
    return [r["year_level"] for r in fetchall(
        "SELECT DISTINCT year_level FROM students WHERE length(trim(year_level)) > 0 ORDER BY year_level")]


# ---------------- Compartments / items ----------------
def availability():
    rows = fetchall(
        """SELECT item_name, COUNT(*) AS total,
                  SUM(CASE WHEN status = 'available' THEN 1 ELSE 0 END) AS available
           FROM compartments GROUP BY item_name ORDER BY MIN(id)""")
    for r in rows:
        r["available"] = r["available"] or 0
    return rows


def list_compartments():
    return fetchall(
        """SELECT c.*, t.id AS txn_id, t.student_number, s.name AS student_name, t.borrowed_at
           FROM compartments c
           LEFT JOIN transactions t ON t.compartment_id = c.id AND t.status = 'borrowed'
           LEFT JOIN students s ON s.student_number = t.student_number
           ORDER BY c.id""")


# ---------------- Borrow / return ----------------
def _new_otp(taken):
    while True:
        otp = f"{secrets.randbelow(900000) + 100000}"
        if otp not in taken:
            return otp


def create_borrow(student_number, cart, photo, face_verified=False):
    """cart = {"Basketball": 1, "Volleyball": 1, ...}
    One transaction (and one unique OTP) per item, each bound to a specific compartment.
    All-or-nothing: if any item is out of stock nothing is written."""
    _validate_student_number(student_number)
    if face_verified is not True:
        raise DataError("Face verification is required before borrowing.")
    if not get_faceprint(student_number):
        raise DataError("This student has no approved face enrollment and cannot borrow yet.")
    items = {k: int(v) for k, v in cart.items() if int(v) > 0}
    if not items:
        raise DataError("No item selected.")
    try:
        with write_tx() as conn:
            taken = {r[0] for r in conn.execute("SELECT otp FROM transactions WHERE status = 'borrowed'")}
            ts = now_str()
            created = []
            for item, qty in items.items():
                comps = conn.execute(
                    """SELECT id, compartment_no FROM compartments
                       WHERE item_name = ? AND status = 'available' ORDER BY compartment_no LIMIT ?""",
                    (item, qty)).fetchall()
                if len(comps) < qty:
                    raise DataError(f"Not enough {item} available anymore.")
                for comp in comps:
                    otp = _new_otp(taken)
                    taken.add(otp)
                    cur = conn.execute(
                        """INSERT INTO transactions(student_number, compartment_id, item_name, compartment_no,
                                                    otp, face_photo, borrowed_at)
                           VALUES (?,?,?,?,?,?,?)""",
                        (student_number, comp["id"], item, comp["compartment_no"], otp, photo, ts))
                    created.append({"id": cur.lastrowid, "item_name": item,
                                    "compartment_no": comp["compartment_no"], "otp": otp})
            return created
    except sqlite3.IntegrityError as e:
        raise DataError(_friendly(e)) from e


def find_active_by_otp(otp):
    return fetchone(
        """SELECT t.*, s.name, s.department, s.year_level
           FROM transactions t LEFT JOIN students s ON s.student_number = t.student_number
           WHERE t.otp = ? AND t.status = 'borrowed'""", (otp,))


def complete_return(txn_id):
    """Marks the item returned (the OTP stops working; triggers free the compartment).
    Returns the return time, or None if it was not an active borrow."""
    with write_tx() as conn:
        ts = now_str()
        cur = conn.execute("UPDATE transactions SET status = 'returned', returned_at = ? "
                           "WHERE id = ? AND status = 'borrowed'", (ts, txn_id))
        return ts if cur.rowcount else None


def force_return(txn_id, actor="admin"):
    """Admin override - same as a return, plus an explicit audit line saying a human did it."""
    with write_tx() as conn:
        ts = now_str()
        cur = conn.execute("UPDATE transactions SET status = 'returned', returned_at = ? "
                           "WHERE id = ? AND status = 'borrowed'", (ts, txn_id))
        if not cur.rowcount:
            return None
        conn.execute("INSERT INTO audit_log(actor, event, entity, entity_id, details) VALUES (?,?,?,?,?)",
                     (actor, "FORCE_RETURN", "transactions", str(txn_id), "marked returned manually"))
        return ts


def get_logs(q="", status=""):
    sql = """SELECT t.*, s.name, s.department, s.year_level
             FROM transactions t LEFT JOIN students s ON s.student_number = t.student_number
             WHERE 1=1"""
    args = []
    if q:
        sql += " AND (t.student_number LIKE ? OR s.name LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    if status in ("borrowed", "returned"):
        sql += " AND t.status = ?"
        args.append(status)
    sql += " ORDER BY t.id DESC"
    return fetchall(sql, args)
