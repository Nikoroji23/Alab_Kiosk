# Database guide (SQLite, schema v4)

One file, `kiosk.db`, used by both the kiosk and the admin panel. Strict on purpose: the **database**
enforces the rules, not just the app.

## Tables
| table | purpose |
|---|---|
| `students` | approved students who can borrow; student numbers must match the configured 10-digit campus format |
| `pending_registrations` | new kiosk registrations waiting for an administrator to check the student's ID and approve |
| `student_faceprints` | approved enrollment image reference and SFace vector used for one-to-one camera matching |
| `compartments` | the physical doors: item, number per item, `available` / `borrowed` (automatic) |
| `transactions` | every borrow/return: student, compartment, OTP, face photo, times |
| `audit_log` | append-only record of every data change and security event |

## Rules the database enforces
- Foreign keys are on: no transaction without a real student and a real compartment.
- New kiosk registrations stay in `pending_registrations`; an administrator must check the school ID and approve before borrowing is enabled. A student number already in `students` cannot be registered again.
- A new registration includes an enrollment photo and face vector. Approval transfers the vector to `student_faceprints`; borrowing fails closed without an approved faceprint.
- The admin page shows enrollment photos. Staff must compare the face with the student and the physical school ID in person before approval.
- All new student records and student-number changes must use exactly `STUDENT_NUMBER_LENGTH` ASCII digits (10 by default); the app and SQLite triggers both enforce this. Existing records are preserved during migration and should be corrected by an administrator if they use another length.
- One ACTIVE borrow per compartment and one ACTIVE borrow per OTP (partial unique indexes).
- `compartments.status` is set by triggers from `transactions` - it cannot be edited to a wrong value.
- A transaction's OTP, compartment, borrow time and photo can never change; a returned transaction is read-only.
- Transactions can only be created as `borrowed`; the return is recorded by the return flow.
- A student with borrow history cannot be deleted (editing is allowed, the history follows a changed number).
- OTP = exactly 6 digits, timestamps = `YYYY-MM-DD HH:MM:SS`, return time >= borrow time.
- `audit_log` rows cannot be edited or deleted. Actor `db` = recorded by triggers (kiosk, admin page or a
  direct edit in DB Browser), `kiosk` / `admin` = recorded by the app (OTP tries, logins, force return).

## Everyday commands (run inside the project folder, venv active)
    python db_tools.py check                 # create/upgrade + verify
    python db_tools.py backup                # manual backup -> backups/
    python db_tools.py restore backups\FILE  # stop kiosk + admin first
    python db_tools.py reset --photos        # wipe TEST data before the demo (asks for confirmation)
    python db_tools.py audit -n 50           # newest audit events
    python db_tools.py set-admin-password    # hashed password + secret key -> config_local.py (git-ignored)
    python -m unittest -v test_database      # 39 integrity tests on a throw-away database

Automatic backups: the kiosk and the admin panel back up on start-up when the newest backup is older
than `AUTO_BACKUP_HOURS`; the newest `BACKUP_KEEP` are kept. Photos live in `captures/` - back that folder
up too (the database only stores file names). Biometric templates are sensitive data; restrict access to
the project folder, admin account, database, backups, and captures.

## Editing by hand in DB Browser for SQLite
Allowed and safe: students (name, department, year, even the number), item names. Close the kiosk first
if you can. Anything that breaks a rule is rejected with a message; every change shows up in the audit log.
To free a compartment use *Force return* in the admin panel, not a manual status edit.

## Upgrading an old (pre-v1) database
Start the kiosk or run `python db_tools.py check`. A safety copy goes to `backups/*-pre-migrate.db`, then
everything is converted in a single transaction. If the old data breaks a rule the migration stops, changes
nothing, and lists exactly what to fix.
