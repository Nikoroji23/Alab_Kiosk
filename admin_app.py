"""Admin panel (Flask) - runs on its own port (default 5001).
Run:  python admin_app.py     then open  http://127.0.0.1:5001
"""
import hmac
import os
import secrets

from flask import (Flask, abort, flash, redirect, render_template, request,
                   send_from_directory, session, url_for)
from werkzeug.security import check_password_hash

import config
import database as db

app = Flask(__name__)
app.secret_key = config.SECRET_KEY or secrets.token_hex(32)   # no key configured -> random per start
db.init_db()
try:
    db.auto_backup_if_due()
except Exception as e:      # a failed backup must never stop the admin panel
    print("[DB] automatic backup skipped:", e)


@app.context_processor
def inject_flags():
    default_pw = not config.ADMIN_PASSWORD_HASH and config.ADMIN_PASSWORD == "admin123"
    return {"default_password": default_pw}


@app.before_request
def require_login():
    if request.endpoint in (None, "login", "static"):
        return None
    if not session.get("admin"):
        return redirect(url_for("login"))
    return None


def _password_ok(candidate):
    if config.ADMIN_PASSWORD_HASH:
        return check_password_hash(config.ADMIN_PASSWORD_HASH, candidate)
    return hmac.compare_digest(candidate.encode(), str(config.ADMIN_PASSWORD).encode())


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        remaining, _ = db.admin_throttle()
        if remaining > 0:
            flash(f"Too many wrong passwords. Try again in {remaining} seconds.", "error")
        elif _password_ok(request.form.get("password", "")):
            db.audit("ADMIN_LOGIN_OK", "admin", details=request.remote_addr)
            session["admin"] = True
            return redirect(url_for("logs"))
        else:
            db.audit("ADMIN_LOGIN_FAIL", "admin", details=request.remote_addr)
            flash("Wrong password.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------- Logs ----------------
@app.route("/")
def logs():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    rows = db.get_logs(q, status)
    out = sum(1 for r in rows if r["status"] == "borrowed")
    return render_template("logs.html", rows=rows, q=q, status=status,
                           out_count=out, back_count=len(rows) - out)


@app.route("/logs/<int:tid>/force-return", methods=["POST"])
def force_return(tid):
    if db.force_return(tid, actor="admin"):
        flash("Transaction marked as returned manually (recorded in the audit log).", "ok")
    else:
        flash("That transaction is not an active borrow.", "error")
    return redirect(request.referrer or url_for("logs"))


@app.route("/captures/<path:filename>")
def photo(filename):
    return send_from_directory(config.CAPTURE_DIR, filename)


# ---------------- Students ----------------
@app.route("/students")
def students():
    q = request.args.get("q", "").strip()
    department = request.args.get("department", "").strip()
    year_level = request.args.get("year_level", "").strip()
    departments = sorted(set(config.DEPARTMENTS) | set(db.student_departments()), key=str.casefold)
    years = sorted(set(config.YEAR_LEVELS) | set(db.student_year_levels()), key=str.casefold)
    return render_template("students.html", rows=db.list_students(q, department, year_level), q=q,
                           departments=config.DEPARTMENTS, years=config.YEAR_LEVELS,
                           filter_departments=departments, filter_years=years,
                           selected_department=department, selected_year=year_level,
                           pending=db.pending_registrations())


@app.route("/students/registrations/<sn>/approve", methods=["POST"])
def registration_approve(sn):
    try:
        db.approve_registration(sn)
        flash("Registration approved. The student can now borrow equipment.", "ok")
    except db.DataError as e:
        flash(str(e), "error")
    return redirect(url_for("students"))


@app.route("/students/registrations/<sn>/reject", methods=["POST"])
def registration_reject(sn):
    pending = db.get_pending_registration(sn)
    try:
        db.reject_registration(sn)
        if pending and pending.get("enrollment_photo"):
            path = os.path.join(config.CAPTURE_DIR, os.path.basename(pending["enrollment_photo"]))
            try:
                os.remove(path)
            except OSError:
                pass
        flash("Registration request rejected and removed.", "ok")
    except db.DataError as e:
        flash(str(e), "error")
    return redirect(url_for("students"))


@app.route("/students/add", methods=["POST"])
def student_add():
    flash("Students must register through the kiosk so an enrollment photo can be reviewed before borrowing.", "error")
    return redirect(url_for("students"))


@app.route("/students/<sn>/edit", methods=["GET", "POST"])
def student_edit(sn):
    student = db.get_student(sn)
    if not student:
        abort(404)
    if request.method == "POST":
        f = request.form
        try:
            db.update_student(sn, f.get("student_number", "").strip(), f.get("name", "").strip(),
                              f.get("department", "").strip(), f.get("year_level", "").strip())
            flash("Student updated (history follows the new number).", "ok")
            return redirect(url_for("students"))
        except db.DataError as e:
            flash(str(e), "error")
    return render_template("student_edit.html", s=student, departments=config.DEPARTMENTS, years=config.YEAR_LEVELS)


@app.route("/students/<sn>/delete", methods=["POST"])
def student_delete(sn):
    faceprint = db.get_faceprint(sn)
    try:
        db.delete_student(sn)
        if faceprint and faceprint.get("enrollment_photo"):
            path = os.path.join(config.CAPTURE_DIR, os.path.basename(faceprint["enrollment_photo"]))
            try:
                os.remove(path)
            except OSError:
                pass
        flash("Student deleted.", "ok")
    except db.DataError as e:
        flash(str(e), "error")
    return redirect(url_for("students"))


# ---------------- Compartments ----------------
@app.route("/compartments")
def compartments():
    return render_template("compartments.html", rows=db.list_compartments())


# ---------------- Audit log ----------------
@app.route("/audit")
def audit_log():
    q = request.args.get("q", "").strip()
    event = request.args.get("event", "")
    return render_template("audit.html", rows=db.get_audit(q, event), q=q, event=event,
                           events=db.audit_events())


if __name__ == "__main__":
    app.run(host=config.ADMIN_HOST, port=config.ADMIN_PORT, debug=False)
