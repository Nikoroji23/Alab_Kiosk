"""Database maintenance tool.     python db_tools.py <command>

  check                 create/upgrade the database if needed, then verify it
  backup                make a backup now (backups/ folder)
  restore <file>        replace the database with a backup (stop kiosk + admin first)
  reset                 wipe test data before a demo / go-live (asks for confirmation)
  audit [-n 50]         print the newest audit events
  set-admin-password    store a hashed admin password + secret key in config_local.py
"""
import argparse
import getpass
import os
import re
import secrets
import sys

import config
import database as db


def cmd_check(_):
    db.init_db()
    s = db.status_summary()
    print(f"Database : {s['path']}")
    print(f"Schema   : v{s['schema_version']}  (app expects v{db.SCHEMA_VERSION})")
    for k, v in s["counts"].items():
        print(f"  {k:<13}{v}")
    print(f"Active borrows: {s['active_borrows']}    Backups: {s['backups']}")
    problems = db.integrity_problems()
    print("Integrity: OK" if not problems else "Integrity PROBLEMS:\n - " + "\n - ".join(problems))
    return 1 if problems else 0


def cmd_backup(_):
    print("Backup written:", db.backup_db("manual"))


def cmd_restore(a):
    print("Stop the kiosk and the admin panel before restoring.")
    if input("Type RESTORE to continue: ").strip() != "RESTORE":
        print("Cancelled.")
        return 1
    safety = db.restore_db(a.file)
    print("Restored from:", a.file)
    if safety:
        print("The previous database was saved as:", safety)
    return cmd_check(a)


def cmd_reset(a):
    print("This deletes ALL transactions and the audit log" +
          (", ALL students" if a.students else "") + (", ALL face photos" if a.photos else "") + ".")
    print("A backup is made first. Stop the kiosk and admin panel before continuing.")
    if input("Type RESET to continue: ").strip() != "RESET":
        print("Cancelled.")
        return 1
    safety, removed = db.reset_data(students=a.students, photos=a.photos)
    print(f"Done. Backup: {safety}" + (f"   Photos deleted: {removed}" if a.photos else ""))


def cmd_audit(a):
    for r in reversed(db.get_audit(limit=a.n)):
        print(f"{r['id']:>5}  {r['at']}  {r['actor']:<7} {r['event']:<20} {r['entity_id'] or '':<12} {r['details'] or ''}")


def cmd_set_admin_password(_):
    from werkzeug.security import generate_password_hash
    pw = getpass.getpass("New admin password: ")
    if len(pw) < 8:
        print("Use at least 8 characters.")
        return 1
    if getpass.getpass("Repeat it: ") != pw:
        print("The two passwords differ.")
        return 1
    path = os.path.join(config.BASE_DIR, "config_local.py")
    lines = []
    if os.path.exists(path):
        lines = [l for l in open(path, encoding="utf-8").read().splitlines()
                 if not re.match(r"\s*(ADMIN_PASSWORD_HASH|ADMIN_PASSWORD)\s*=", l)]
    has_key = any(re.match(r"\s*SECRET_KEY\s*=", l) for l in lines)
    lines.append(f"ADMIN_PASSWORD_HASH = {generate_password_hash(pw)!r}")
    if not has_key:
        lines.append(f"SECRET_KEY = {secrets.token_hex(32)!r}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("Saved to config_local.py (git-ignored). Restart the admin panel.")


def main():
    p = argparse.ArgumentParser(description="Locker database tools")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    sub.add_parser("backup").set_defaults(fn=cmd_backup)
    r = sub.add_parser("restore"); r.add_argument("file"); r.set_defaults(fn=cmd_restore)
    z = sub.add_parser("reset"); z.add_argument("--students", action="store_true", help="also delete students")
    z.add_argument("--photos", action="store_true", help="also delete face photos"); z.set_defaults(fn=cmd_reset)
    a = sub.add_parser("audit"); a.add_argument("-n", type=int, default=50); a.set_defaults(fn=cmd_audit)
    sub.add_parser("set-admin-password").set_defaults(fn=cmd_set_admin_password)
    args = p.parse_args()
    try:
        sys.exit(args.fn(args) or 0)
    except (db.DatabaseError, db.DataError) as e:
        print("ERROR:", e)
        sys.exit(2)


if __name__ == "__main__":
    main()
