"""ALAB Sports Equipment Self-Service - touchscreen kiosk (Tkinter).
Run:  python kiosk.py        Exit:  Ctrl+Q

Screens follow the ALAB design: Home -> Student Information -> (Complete Profile) -> Choose Equipment
-> Confirm -> Photo Verification -> OTP(s) -> Game-ready.   Return: Return Your Equipment -> Return Status.
All drawing lives in ui.py; the artwork and fonts are in assets/.
"""
import os
import sqlite3
import sys
import time
import tkinter as tk
from datetime import datetime

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")   # hide harmless V4L2 "index 1..4 not found" warnings
import cv2  # noqa: E402
from PIL import Image, ImageDraw, ImageTk  # noqa: E402

import camera  # noqa: E402
import biometric  # noqa: E402
import config  # noqa: E402
import database as db  # noqa: E402
import hardware  # noqa: E402
import ui  # noqa: E402
from ui import GREEN, MAROON, RED, WHITE  # noqa: E402

PH_GRAY = (200, 184, 184)       # unfilled OTP digit
PRIVACY_TITLE = getattr(config, "PRIVACY_TITLE", "Privacy notice")
PRIVACY_TEXT = getattr(config, "PRIVACY_TEXT", "Your photo is intended for this borrowing transaction and may be viewed by "
                       "authorized PE staff. Please read the department's photo retention policy.")
CONSENT_TEXT = getattr(config, "CONSENT_TEXT", "I consent to having my photo captured and stored with this equipment transaction.")


# ======================================================================
# Face detection helpers
# ======================================================================
_cascade = None


def face_detection_error():
    """Loads the face detector once. Returns None if it works, otherwise a readable error."""
    global _cascade
    if _cascade is not None:
        return None
    if not hasattr(cv2, "CascadeClassifier"):
        return ("This OpenCV version has no face detector (OpenCV 5.x removed it). Install 4.x:  "
                "pip uninstall -y opencv-python opencv-python-headless opencv-contrib-python  then  "
                "pip install \"opencv-python<5\"")
    path = os.path.join(getattr(getattr(cv2, "data", None), "haarcascades", ""), "haarcascade_frontalface_default.xml")
    cascade = cv2.CascadeClassifier(path)
    if cascade.empty():
        return f"Face detector file could not be loaded: {path}"
    _cascade = cascade
    return None


def detect_faces(frame):
    gray = cv2.equalizeHist(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
    return list(_cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(80, 80)))


def items_text(cart):
    return ", ".join(f"{q} x {n}" for n, q in cart.items())


# ======================================================================
# Screens
# ======================================================================
class Screen(tk.Frame):
    bg = "main"

    def __init__(self, parent, app):
        super().__init__(parent, bg="white")
        self.app = app
        self._jobs = []
        self.stage = ui.Stage(self, app.W, app.H, self.bg)
        self.pack(fill="both", expand=True)

    def later(self, ms, fn):
        jid = self.after(ms, fn)
        self._jobs.append(jid)
        return jid

    def on_leave(self):
        for j in self._jobs:
            try:
                self.after_cancel(j)
            except Exception:
                pass
        self._jobs = []


class HomeScreen(Screen):
    bg = "home"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        st = self.stage
        st.home_logo()
        ui.home_button(st, 182.4, 328.8, ["BORROW", "EQUIPMENT"], "borrow", app.start_borrow, 33.6, 171.6)
        ui.home_button(st, 725.5, 328.8, ["RETURN", "EQUIPMENT"], "return", app.start_return, 62.5, 211.5)


# ---------------------------------------------------------------- borrow
class StudentInfoScreen(Screen):
    def __init__(self, parent, app, prefill=None):
        super().__init__(parent, app)
        st = self.stage
        st.card(95, 149, 1346, 808)
        st.header()
        st.title("STUDENT INFORMATION", 240, "person")
        prefill = prefill or {}
        self.sn, self.name = prefill.get("sn", ""), prefill.get("name", "")
        self.step, self.mode = 1, "name"

        self.progress = ui.Label(st, 720, 282, "", size=18, weight=700, h="center")
        self.instruction = ui.Label(st, 720, 310, "", size=17, weight=500, h="center")
        self.name_title = ui.Label(st, 145, 339, "FULL NAME (AS ON YOUR STUDENT ID):", size=15, weight=700,
                                   tags=("name-step",))
        self.sn_title = ui.Label(st, 145, 339, "STUDENT NUMBER:", size=15, weight=700,
                                 tags=("number-step",))
        self.name_f = ui.Field(st, 145, 356, 1295, 412, "Tap here to type your full name",
                               lambda: self.focus("name"), tags=("name-step",))
        self.sn_f = ui.Field(st, 145, 356, 1295, 412, f"Enter your {config.STUDENT_NUMBER_LENGTH}-digit number",
                             lambda: self.focus("sn"), tags=("number-step",))
        st.rect(145, 418, 1295, 440, r=9, fill=WHITE)
        self.msg = ui.Label(st, 720, 429, "", size=16, weight=600, h="center", max_w=1100)
        self.kb = ui.qwerty(st, 145, 445, 1295, 735, self.key, self.back, self.clear, tags=("name-step",))
        self.np = ui.numpad_accessible(st, 290, 445, 1150, 735, self.key, self.back, self.clear,
                                       tags=("number-step",))
        self.back_btn = ui.Button(st, 145, 742, 360, 800, "BACK", "red", self.go_back, size=20)
        self.next_btn = ui.Button(st, 1080, 742, 1295, 800, "CONTINUE", "gold", self.next, size=19)
        self.name_f.set(self.name)
        self.sn_f.set(self.sn)
        self.show_step()

    def show_step(self):
        name_step = self.step == 1
        self.mode = "name" if name_step else "sn"
        self.stage.set_state("name-step", name_step)
        self.stage.set_state("number-step", not name_step)
        self.progress.set("STEP 1 OF 2  |  YOUR NAME" if name_step else "STEP 2 OF 2  |  STUDENT NUMBER")
        self.instruction.set("Enter your full name as it appears on your school ID." if name_step
                             else "Enter the number printed on your school ID.")
        self.back_btn.set_text("CANCEL" if name_step else "BACK")
        self.next_btn.set_text("CONTINUE" if name_step else "VERIFY & CONTINUE")
        self.msg.set("")
        self.name_f.focus(name_step)
        self.sn_f.focus(not name_step)

    def focus(self, mode):
        self.step = 1 if mode == "name" else 2
        self.show_step()
        self.mode = mode
        self.sn_f.focus(mode == "sn")
        self.name_f.focus(mode == "name")

    def _changed(self):
        self.sn_f.set(self.sn)
        self.msg.set("")

    def key(self, k):
        if self.mode == "sn":
            if k.isdigit() and len(self.sn) < config.STUDENT_NUMBER_LENGTH:
                self.sn += k
                self._changed()
        elif len(self.name) < 60:
            self.name += k
            self.name_f.set(self.name)
            self.msg.set("")

    def back(self):
        if self.mode == "sn":
            self.sn = self.sn[:-1]
            self._changed()
        else:
            self.name = self.name[:-1]
            self.name_f.set(self.name)
            self.msg.set("")

    def clear(self):
        if self.mode == "sn":
            self.sn = ""
            self._changed()
        else:
            self.name = ""
            self.name_f.set(self.name)
            self.msg.set("")

    def go_back(self):
        if self.step == 2:
            self.step = 1
            self.show_step()
        else:
            self.app.go_home()

    def next(self):
        if self.step == 1:
            name = " ".join(self.name.split()).title()
            if len(name.split()) < 2:
                self.msg.set("Enter your first and last name to continue.", RED)
                return
            self.name = name
            self.name_f.set(name)
            self.step = 2
            self.show_step()
            return

        n = config.STUDENT_NUMBER_LENGTH
        if len(self.sn) != n:
            self.msg.set(f"Please enter your full {n}-digit student number.", RED)
            return
        name = " ".join(self.name.split()).title()
        student = db.get_student(self.sn)
        if student:
            if db.normalize_student_name(name) != db.normalize_student_name(student.get("name")):
                self.msg.set("This number is already registered under another name. Go BACK to check your name.", RED)
                return
            if not db.student_is_complete(student):
                self.msg.set("This student record is incomplete. Please ask an administrator for help.", RED)
                return
            if not db.get_faceprint(self.sn):
                self.msg.set("No approved face profile is on this account. Please ask an administrator for help.", RED)
                return
            self.app.session.update(student_number=self.sn, student=student)
            self.app.show(EquipmentScreen)
            return
        pending = db.get_pending_registration(self.sn)
        if pending:
            if db.normalize_student_name(name) != db.normalize_student_name(pending.get("name")):
                self.msg.set("This number already has a registration request under another name. Go BACK to check your name.", RED)
                return
            self.app.show(RegistrationPendingScreen, student_number=self.sn, name=name)
            return
        self.app.show(ProfileScreen, student_number=self.sn, name=name)


class ProfileScreen(Screen):
    """Only for new / incomplete students: department and year level."""

    def __init__(self, parent, app, student_number, name, initial_department="", initial_year=""):
        super().__init__(parent, app)
        st = self.stage
        self.sn, self.name = student_number, name
        self.dept, self.year = initial_department, initial_year
        self.other_department = ""
        st.card(95, 149, 1346, 747)
        st.header()
        st.title("STUDENT REGISTRATION", 240, "person")
        ui.Label(st, 145, 304, f"{name}   |   {student_number}", size=21, weight=700)
        self.dept_title = ui.Label(st, 145, 342, "DEPARTMENT", size=15, weight=700)
        self.dept_btns, self.year_btns = {}, {}
        w, h, gap = 374, 56, 14
        rows = 0
        for i, opt in enumerate(config.DEPARTMENTS):
            r, c = divmod(i, 3)
            rows = r + 1
            x0, y0 = 145 + c * (w + gap), 358 + r * (h + gap)
            self.dept_btns[opt] = ui.Button(st, x0, y0, x0 + w, y0 + h, opt, "sel" if opt == self.dept else "white",
                                            lambda o=opt: self.pick("dept", o), size=17, tags=("dept-options",))
        self.other_label = ui.Label(st, 145, 344, "OTHER DEPARTMENT NAME:", size=15, weight=700)
        self.other_field = ui.Field(st, 145, 358, 1030, 414, "Type the department name",
                                    self.open_other_keyboard, size=21)
        self.change_dept_btn = ui.Button(st, 1050, 358, 1295, 414, "CHANGE", "white", self.change_department, size=17)
        self.other_label.hide(True)
        self.dept_title.hide(False)
        st.c.itemconfigure(self.other_field.item, state="hidden")
        self.other_field.label.hide(True)
        self.change_dept_btn.show(False)
        y_year = 358 + rows * (h + gap) + 12
        self.year_label = ui.Label(st, 145, y_year, "YEAR LEVEL", size=15, weight=700, tags=("year-select",))
        yw = (1150 - 3 * gap) / 4
        for i, opt in enumerate(config.YEAR_LEVELS[:4]):
            x0 = 145 + i * (yw + gap)
            self.year_btns[opt] = ui.Button(st, x0, y_year + 16, x0 + yw, y_year + 16 + h, opt,
                                            "sel" if opt == self.year else "white",
                                            lambda o=opt: self.pick("year", o), size=17, tags=("year-select",))
        self.msg = ui.Label(st, 720, 640, "", size=18, weight=600, h="center")
        ui.Button(st, 145, 665, 306, 729, "BACK", "red", self.back)
        self.next_btn = ui.Button(st, 1043, 665, 1295, 729, "NEXT", "gold", self.save)
        self.done_btn = ui.Button(st, 1043, 665, 1295, 729, "DONE", "gold", self.close_other_keyboard)
        self.done_btn.show(False)
        self.other_kb = ui.qwerty(st, 145, 438, 1295, 646, self.other_key, self.other_back, self.other_clear,
                                  tags=("other-kb",))
        st.set_state("other-kb", False)

    def pick(self, which, opt):
        if which == "dept":
            self.dept = opt
            if opt == "Other":
                self.stage.set_state("dept-options", False)
                self.dept_title.hide(True)
                self.other_label.hide(False)
                self.stage.c.itemconfigure(self.other_field.item, state="normal")
                self.other_field.label.hide(False)
                self.change_dept_btn.show(True)
                self.other_field.set(self.other_department)
            else:
                self.show_department_options()
        else:
            self.year = opt
        btns = self.dept_btns if which == "dept" else self.year_btns
        for o, b in btns.items():
            b.set_kind("sel" if (o == self.dept if which == "dept" else o == self.year) else "white")

    def show_department_options(self, clear_selection=False):
        if clear_selection:
            self.dept = ""
            for button in self.dept_btns.values():
                button.set_kind("white")
        self.dept_title.hide(False)
        self.other_label.hide(True)
        self.stage.c.itemconfigure(self.other_field.item, state="hidden")
        self.other_field.label.hide(True)
        self.change_dept_btn.show(False)
        self.stage.set_state("dept-options", True)

    def change_department(self):
        self.close_other_keyboard()
        self.show_department_options(clear_selection=True)

    def open_other_keyboard(self):
        self.other_field.focus(True)
        self.stage.set_state("other-kb", True)
        self.stage.set_state("year-select", False)
        self.msg.hide(True)
        self.next_btn.show(False)
        self.done_btn.show(True)

    def close_other_keyboard(self):
        self.other_field.focus(False)
        self.stage.set_state("other-kb", False)
        self.stage.set_state("year-select", True)
        self.msg.hide(False)
        self.next_btn.show(True)
        self.done_btn.show(False)

    def other_key(self, key):
        if len(self.other_department) < 70:
            self.other_department += key
            self.other_field.set(self.other_department)

    def other_back(self):
        self.other_department = self.other_department[:-1]
        self.other_field.set(self.other_department)

    def other_clear(self):
        self.other_department = ""
        self.other_field.set("")

    def back(self):
        self.app.show(StudentInfoScreen, prefill={"sn": self.sn, "name": self.name.upper()})

    def back_from_enrollment(self):
        self.app.show(ProfileScreen, student_number=self.sn, name=self.name,
                      initial_department=self.dept, initial_year=self.year)

    def save(self):
        if not self.dept or not self.year:
            self.msg.set("Please select a department and year level before continuing.", RED)
            return
        department = " ".join(self.other_department.split()) if self.dept == "Other" else self.dept
        if self.dept == "Other" and not department:
            self.msg.set("Please type your department name.", RED)
            self.open_other_keyboard()
            return
        enrollment = {"student_number": self.sn, "name": self.name,
                      "department": department, "year_level": self.year}
        self.app.show(PhotoScreen, enrollment=enrollment, return_to_registration=self.back_from_enrollment)


class RegistrationPendingScreen(Screen):
    """A new account cannot borrow until an administrator approves it."""

    def __init__(self, parent, app, student_number, name):
        super().__init__(parent, app)
        st = self.stage
        st.card(95, 149, 1346, 747)
        st.header()
        st.title("WAITING FOR APPROVAL", 240, "wait")
        ui.Label(st, 720, 342, "Your registration request was sent to an administrator.", size=24, weight=600,
                 h="center", max_w=1050)
        ui.Label(st, 720, 394, f"{name}  |  {student_number}", size=21, weight=700, h="center")
        ui.Label(st, 720, 462, "You can borrow after an administrator checks your school ID, enrollment photo, and account.",
                 size=18, h="center", max_w=1050)
        ui.Button(st, 520, 590, 920, 660, "RETURN TO HOME", "gold", app.go_home)


class EquipmentScreen(Screen):
    COLS_X = [146, 311, 475, 639, 804]
    ROWS_Y = [317, 470]
    TW, TH = 128, 122

    def __init__(self, parent, app):
        super().__init__(parent, app)
        st = self.stage
        st.card(95, 149, 1346, 729)
        st.header()
        st.title("CHOOSE YOUR EQUIPMENT", 240, "grid")
        self.items = {a["item_name"]: a for a in db.availability()[:10]}
        old = app.session.get("cart", {})
        self.cart = {k: min(v, self.items[k]["available"]) for k, v in old.items() if k in self.items}
        self.cart = {k: v for k, v in self.cart.items() if v > 0}
        names = list(self.items)
        self.focus_name = next((n for n in names if self.items[n]["available"] > 0), names[0] if names else None)

        self.tiles = {}
        for i, name in enumerate(names):
            r, c = divmod(i, 5)
            x0, y0 = self.COLS_X[c], self.ROWS_Y[r]
            self.tiles[name] = ui.Button(st, x0, y0, x0 + self.TW, y0 + self.TH, "", "white",
                                         lambda n=name: self.tap_tile(n), render=self._renderer(name))

        # gold preview panel on the right
        st.gold(979, 216, 1309, 598)
        self.p_item = st.c.create_image(st.X(1144), st.Y(335), anchor="center")
        self.p_ref = None
        self.p_name = ui.Label(st, 1144, 452, "", kind="anton", size=34, h="center")
        self.p_avail = ui.Label(st, 1144, 487, "", size=17, weight=600, h="center")
        self.minus = ui.Button(st, 1004, 518, 1064, 578, "-", "white", lambda: self.change(-1), size=36, r=14)
        self.plus = ui.Button(st, 1224, 518, 1284, 578, "+", "white", lambda: self.change(+1), size=34, r=14)
        self.p_qty = ui.Label(st, 1144, 549, "0", kind="anton", size=42, h="center")

        self.summary = ui.Label(st, 545, 609, "", size=18, weight=700, h="center", max_w=800)
        ui.Button(st, 145, 623, 306, 687, "BACK", "red", self.back)
        ui.Button(st, 1114, 623, 1295, 687, "NEXT", "gold", self.next)
        self.refresh()

    # ---- tile look ----
    def _renderer(self, name):
        def render(state, w, h):
            st = self.stage
            a = self.items[name]
            out = a["available"] == 0
            qty = self.cart.get(name, 0)
            fill = (236, 230, 214) if out else (255, 255, 255) if state != "pressed" else (232, 226, 214)
            outline = RED if name == self.focus_name else ui.BLACK
            base = ui.rrect(w, h, st.S(18), fill, outline, st.S(6)).copy()
            icon_px = int(h * .60)
            base.alpha_composite(ui.equipment_icon(name, icon_px, out), ((w - icon_px) // 2, int(h * .10)))
            cap = "OUT" if out else name
            t, pad, ct, bl = ui.text_image(cap, "roboto", st.S(14), RED if out else MAROON, 700, 0.0, "center", w - 8)
            base.alpha_composite(t, ((w - t.width) // 2, int(h * .83 - (ct + bl) / 2)))
            if qty:
                d = st.S(36)
                badge = ui.disc(d, MAROON, None, False)
                tq, p2, c2, b2 = ui.text_image(str(qty), "anton", st.S(22), WHITE)
                badge = badge.copy()
                badge.alpha_composite(tq, ((d - tq.width) // 2, int(d / 2 - (c2 + b2) / 2)))
                base.alpha_composite(badge, (w - d - st.S(6), st.S(6)))
            return base
        return render

    def refresh(self):
        for b in self.tiles.values():
            b.refresh()
        st = self.stage
        n = self.focus_name
        if n:
            a = self.items[n]
            ic = ui.equipment_icon(n, st.S(170), a["available"] == 0)
            self.p_ref = ImageTk.PhotoImage(ic)
            st.c.itemconfigure(self.p_item, image=self.p_ref)
            self.p_name.set(n.upper())
            self.p_avail.set("Out of stock" if a["available"] == 0 else f"Available: {a['available']} of {a['total']}")
            q = self.cart.get(n, 0)
            self.p_qty.set(str(q))
            self.minus.set_enabled(q > 0)
            self.plus.set_enabled(q < a["available"])
        if self.cart:
            self.summary.set("Selected: " + items_text(self.cart), MAROON)
        else:
            self.summary.set("Tap an item to select it", MAROON)

    def tap_tile(self, name):
        self.focus_name = name
        if self.items[name]["available"] > 0 and not self.cart.get(name):
            self.cart[name] = 1
        self.refresh()

    def change(self, delta):
        n = self.focus_name
        if not n:
            return
        new = max(0, min(self.items[n]["available"], self.cart.get(n, 0) + delta))
        if new:
            self.cart[n] = new
        else:
            self.cart.pop(n, None)
        self.refresh()

    def back(self):
        s = self.app.session.get("student") or {}
        self.app.show(StudentInfoScreen, prefill={"sn": self.app.session.get("student_number", ""),
                                                  "name": (s.get("name") or "").upper()})

    def next(self):
        if not self.cart:
            self.summary.set("Please select at least one item.", RED)
            return
        self.app.session["cart"] = dict(self.cart)
        self.app.show(ConfirmScreen)


class ConfirmScreen(Screen):
    def __init__(self, parent, app):
        super().__init__(parent, app)
        st = self.stage
        s, cart = app.session["student"], app.session["cart"]
        st.card(102, 165, 1339, 639)
        st.header()
        st.title("CONFIRM YOUR BORROWING", 240, "clipboard")
        total = sum(cart.values())
        rows = [("FULL NAME:", s["name"]), ("STUDENT NUMBER:", s["student_number"]),
                ("EQUIPMENT:", f"{total} item{'s' if total != 1 else ''}")]
        for i, (lab, val) in enumerate(rows):
            y = 331 + i * 32
            t, pad, ct, bl = ui.text_image(lab, "roboto", st.S(18), MAROON, 700)
            ui.Label(st, 145, y, lab, size=18, weight=700)
            ui.Label(st, 145 + (t.width - 2 * pad) / st.f + 14, y, val, size=18, weight=500)
        st.rect(145, 439, 1295, 500, r=14, fill=WHITE)
        text = items_text(cart)
        ui.Label(st, 720, 470, text, size=22 if len(text) < 70 else 17, weight=700, h="center", max_w=1100)
        ui.Button(st, 145, 537, 306, 601, "BACK", "red", lambda: app.show(EquipmentScreen))
        ui.Button(st, 1043, 537, 1295, 601, "CONFIRM", "gold", self.go)

    def go(self):
        # Face comparison is a required authorization step. The camera test flag must
        # never bypass identity verification for a borrow.
        self.app.show(PhotoScreen)


class PhotoScreen(Screen):
    def __init__(self, parent, app, enrollment=None, return_to_registration=None):
        super().__init__(parent, app)
        self.enrollment = enrollment
        self.return_to_registration = return_to_registration
        st = self.stage
        st.card(95, 149, 1346, 729)
        st.header()
        st.title("FACE ENROLLMENT" if enrollment else "FACE VERIFICATION", 240, "camera")
        # privacy notice box
        st.rect(146, 317, 789, 402, r=22, fill=WHITE, outline=ui.BLACK, ow=6)
        ui.Label(st, 177, 340, PRIVACY_TITLE, kind="opensans", size=15, weight=700)
        notice = ("Your enrollment photo and face template will be sent to an administrator for review. "
                  "You cannot borrow until approved.") if enrollment else (
                  "The camera compares your face with the approved enrollment photo. Your capture is stored "
                  "with the borrowing transaction.")
        ui.Label(st, 177, 355, notice, kind="opensans", size=15, weight=400, v="top", max_w=590)
        # consent check box
        self.consent = False
        self.box = ui.Button(st, 146, 439, 196, 484, "", "white", self.toggle, render=self._box_look)
        consent_text = ("I consent to face enrollment and administrator review." if enrollment else
                        "I consent to a face match and transaction photo.")
        c_lab = ui.Label(st, 208, 442, consent_text, kind="opensans", size=15, weight=400, v="top", max_w=520)
        st.c.tag_bind(c_lab.item, "<ButtonRelease-1>", lambda e: st.tap(self.toggle))
        self.status = ui.Label(st, 146, 540, "Please tick the box to allow the photo.", size=18, weight=700, v="top",
                               max_w=700)
        self.preview = ui.Preview(st, 891, 178, 1310, 596)
        self.back_b = ui.Button(st, 145, 623, 306, 687, "BACK", "red", self.go_back)
        self.cap_b = ui.Button(st, 1114, 623, 1295, 687, "CAPTURE", "gold", self.start_countdown, enabled=False)

        self.cap, self.faces, self.last_check = None, [], 0.0
        self.counting, self.remaining, self.cam_ok = False, 0, False
        self.later(60, self.open_camera)

    def _box_look(self, state, w, h):
        st = self.stage
        base = ui.rrect(w, h, st.S(12), WHITE, ui.BLACK, st.S(6)).copy()
        if self.consent:
            g = ui.glyph("check", int(h * .8), MAROON)
            base.alpha_composite(g, ((w - g.width) // 2, (h - g.height) // 2))
        return base

    def toggle(self):
        self.consent = not self.consent
        self.box.refresh()
        self._update_button()
        if not self.counting:
            if not self.cam_ok:
                return
            self.status.set("Ready - tap CAPTURE." if self.consent else "Please tick the box to allow the photo.", MAROON)

    def _update_button(self):
        self.cap_b.set_enabled(self.consent and self.cam_ok and not self.counting)

    def open_camera(self):
        err = face_detection_error()
        if err:
            print("[CAMERA]", err)
            self.status.set("Face detection is not working. Please call the administrator.", RED)
            self.preview.message("Face detection unavailable")
            return
        self.preview.message("Starting camera...")
        self.update_idletasks()
        cap, info = camera.find_camera()
        if cap is None:
            self.status.set(info, RED)
            self.preview.message("Camera not found")
            return
        self.cap, self.cam_ok = cap, True
        print("[CAMERA]", info)
        self._update_button()
        self.loop()

    def loop(self):
        if self.cap is None:
            return
        ok, frame = self.cap.read()
        if ok:
            if time.time() - self.last_check > 0.4:
                self.last_check = time.time()
                self.faces = detect_faces(frame)
                if not self.counting and self.consent:
                    if self.faces:
                        self.status.set("Person detected - ready. Tap CAPTURE.", GREEN)
                    else:
                        self.status.set("No person detected. Please face the camera.", RED)
            disp = cv2.flip(frame, 1)
            h, w = disp.shape[:2]
            for (x, y, fw, fh) in self.faces:
                x2 = w - x - fw                                   # mirror the box to match the flipped picture
                cv2.rectangle(disp, (x2, y), (x2 + fw, y + fh), (0, 200, 0), 3)
            img = Image.fromarray(cv2.cvtColor(disp, cv2.COLOR_BGR2RGB))
            if self.counting:
                d = ImageDraw.Draw(img)
                d.text((img.width / 2, img.height / 2), str(self.remaining), font=ui.font("anton", img.height * .5),
                       fill=WHITE, anchor="mm", stroke_width=6, stroke_fill=MAROON)
            self.preview.show(img)
        self.later(33, self.loop)

    def start_countdown(self):
        if self.counting or self.cap is None or not self.consent:
            return
        subject = (self.enrollment or {}).get("student_number") or self.app.session.get("student_number")
        db.audit("PHOTO_CONSENT", "kiosk", "students", subject, "consent box ticked")
        self.counting, self.remaining = True, config.CAPTURE_COUNTDOWN
        self.cap_b.set_enabled(False)
        self.back_b.set_enabled(False)
        self.status.set("Get ready... look at the camera. The kiosk will check the enrolled face.", MAROON)
        self.later(1000, self.tick)

    def tick(self):
        self.remaining -= 1
        if self.remaining > 0:
            self.later(1000, self.tick)
        else:
            self.take_photo()

    def take_photo(self):
        frame, faces = None, []
        for _ in range(5):
            ok, f = self.cap.read()
            if ok:
                frame = f
                faces = detect_faces(f)
                if faces:
                    break
            time.sleep(0.1)
        if frame is None or not faces:
            self.counting = False
            self.back_b.set_enabled(True)
            self._update_button()
            self.status.set("No person detected - nothing was captured. Please try again.", RED)
            return
        try:
            face_vector = biometric.embedding(frame)
        except biometric.FaceError as e:
            self.counting = False
            self.back_b.set_enabled(True)
            self._update_button()
            self.status.set(str(e), RED)
            return

        if self.enrollment:
            student_number = self.enrollment["student_number"]
            fname = f"enrollment_{student_number}_{datetime.now():%Y%m%d_%H%M%S}.jpg"
            os.makedirs(config.CAPTURE_DIR, exist_ok=True)
            if not cv2.imwrite(os.path.join(config.CAPTURE_DIR, fname), frame):
                self.status.set("The photo could not be saved. Please call the administrator.", RED)
                self.counting = False
                self.back_b.set_enabled(True)
                self._update_button()
                return
            try:
                d = self.enrollment
                db.submit_registration(d["student_number"], d["name"], d["department"], d["year_level"],
                                       fname, biometric.encode(face_vector))
            except db.DataError as e:
                try:
                    os.remove(os.path.join(config.CAPTURE_DIR, fname))
                except OSError:
                    pass
                self.status.set(str(e), RED)
                self.counting = False
                self.back_b.set_enabled(True)
                self._update_button()
                return
            self.release()
            self.app.show(RegistrationPendingScreen, student_number=student_number, name=d["name"])
            return

        student_number = self.app.session["student_number"]
        faceprint = db.get_faceprint(student_number)
        if not faceprint:
            self.counting = False
            self.back_b.set_enabled(True)
            self._update_button()
            self.status.set("No approved face enrollment exists. Please contact the administrator.", RED)
            return
        matched, score = biometric.matches(faceprint["face_embedding"], face_vector)
        if not matched:
            db.audit("FACE_MISMATCH", "kiosk", "students", student_number,
                     f"similarity={score:.3f}")
            self.counting = False
            self.back_b.set_enabled(True)
            self._update_button()
            self.status.set("Face did not match the approved student record. Ask staff for help.", RED)
            return

        fname = f"{student_number}_{datetime.now():%Y%m%d_%H%M%S}.jpg"
        os.makedirs(config.CAPTURE_DIR, exist_ok=True)
        if not cv2.imwrite(os.path.join(config.CAPTURE_DIR, fname), frame):
            self.status.set("The photo could not be saved. Please call the administrator.", RED)
            self.counting = False
            self.back_b.set_enabled(True)
            self._update_button()
            return
        db.audit("FACE_MATCH_OK", "kiosk", "students", student_number, f"similarity={score:.3f}")
        self.release()
        self.app.finish_borrow(fname, face_verified=True)

    def release(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def go_back(self):
        if self.enrollment and self.return_to_registration:
            self.return_to_registration()
        else:
            self.app.show(ConfirmScreen)

    def on_leave(self):
        super().on_leave()
        self.release()


class OtpScreen(Screen):
    """One OTP per borrowed item, all on ONE screen (like the original kiosk). OK = the borrower recorded them."""

    def __init__(self, parent, app, txns):
        super().__init__(parent, app)
        st = self.stage
        self.txns = txns
        n = len(txns)
        st.card(95, 149, 1345, 747)
        st.header()
        st.title("YOUR PERSONAL ITEM OTP" if n == 1 else "YOUR PERSONAL ITEM OTPs", 240, "key")
        if n == 1:                                           # exactly the design: one big code
            t = txns[0]
            st.rect(337, 302, 1114, 517, r=22, fill=WHITE)
            ui.Label(st, 725.5, 412, t["otp"], kind="anton", size=113, shear=0.2, h="center")
            st.rect(337, 547, 1114, 600, r=18, fill=WHITE)
            ui.Label(st, 725.5, 574, f"{t['item_name']} - Compartment {t['compartment_no']}", size=22, weight=700,
                     h="center", max_w=760)
        else:                                                # several items: one card each
            cols = 1 if n <= 3 else 2
            rows = -(-n // cols)
            gap, x0, y0, x1, y1 = 12, 145, 292, 1295, 628
            cw, ch = (x1 - x0 - (cols - 1) * gap) / cols, (y1 - y0 - (rows - 1) * gap) / rows
            for i, t in enumerate(txns):
                r, c = divmod(i, cols)
                cx, cy = x0 + c * (cw + gap), y0 + r * (ch + gap)
                st.rect(cx, cy, cx + cw, cy + ch, r=18, fill=WHITE)
                ui.Label(st, cx + cw * .27, cy + ch / 2 + 2, t["otp"], kind="anton", size=min(ch * .62, 64),
                         shear=0.2, h="center")
                ui.Label(st, cx + cw * .55, cy + ch / 2, f"{t['item_name']}\nCompartment {t['compartment_no']}",
                         size=min(ch * .24, 24), weight=700, h="left", max_w=cw * .42)
        self.ok_b = ui.Button(st, 895, 645, 1295, 709, "OK - I RECORDED MY OTP", "gold", self.confirm, size=19)

    def confirm(self):
        lines = []
        for t in self.txns:                          # OK pressed = the borrower has recorded every OTP
            try:
                hardware.open_compartment(t["item_name"], t["compartment_no"])
                hardware.set_sim_present(t["item_name"], t["compartment_no"], False)
            except Exception as e:
                print("[HW] error:", e)
            lines.append(f"{t['item_name']} - Compartment {t['compartment_no']}")
        pairs = ["   |   ".join(lines[i:i + 2]) for i in range(0, len(lines), 2)]
        self.app.show(MessageScreen, title="YOU'RE GAME-READY!",
                      body="Please take your item(s):\n" + "\n".join(pairs), color=GREEN, seconds=12,
                      button="RETURN HOME")


class MessageScreen(Screen):
    def __init__(self, parent, app, title, body, color=GREEN, seconds=6, next_cls=None, button="OK"):
        super().__init__(parent, app)
        st = self.stage
        self.next_cls = next_cls or HomeScreen
        st.card(95, 149, 1345, 747)
        st.header()
        st.status_disc(726, 272, 100, color, "check" if color == GREEN else "bang")
        ui.Label(st, 726, 392, title, kind="anton", size=64, shear=0.2, h="center", max_w=1100)
        lines = body.count("\n") + 1
        bottom = min(592, 448 + 40 + 27 * lines) if lines > 2 else 565
        st.rect(271, 448, 1156, bottom, r=20, fill=WHITE)
        ui.Label(st, 713.5, (448 + bottom) / 2, body, size=22 if lines <= 2 else 18, weight=600, h="center", max_w=840)
        ui.Button(st, 600, 604, 852, 683, button, "gold", self.finish)
        self.later(seconds * 1000, self.finish)

    def finish(self):
        self.app.show(self.next_cls)


# ---------------------------------------------------------------- return
class ReturnOtpScreen(Screen):
    def __init__(self, parent, app):
        super().__init__(parent, app)
        st = self.stage
        st.card(95, 149, 1345, 767)
        st.header()
        st.title("RETURN YOUR EQUIPMENT", 216, "keypad")
        st.rect(479, 257, 973, 320, r=16, fill=WHITE, outline=ui.BLACK, ow=6)
        self.value = ""
        self.slots = [ui.Label(st, 726 + (i - 2.5) * 40, 289, "0", kind="anton", size=40, color=PH_GRAY, h="center")
                      for i in range(6)]
        ui.numpad_small(st, 726, 329, 64, 56, 8, self.key, self.back, self.clear)
        st.rect(479, 582, 973, 645, r=16, fill=WHITE)
        self.msg = ui.Label(st, 726, 613, "Enter the 6-digit OTP you received", size=17, weight=600, h="center",
                            max_w=450)
        ui.Button(st, 145, 665, 306, 729, "BACK", "red", app.go_home)
        ui.Button(st, 1117, 665, 1299, 729, "ENTER", "gold", self.submit)

    def _draw(self):
        for i, lab in enumerate(self.slots):
            if i < len(self.value):
                lab.set(self.value[i], MAROON)
            else:
                lab.set("0", PH_GRAY)

    def key(self, k):
        if k.isdigit() and len(self.value) < 6:
            self.value += k
            self._draw()

    def back(self):
        self.value = self.value[:-1]
        self._draw()

    def clear(self):
        self.value = ""
        self._draw()

    def submit(self):
        remaining, _ = db.otp_throttle()
        if remaining > 0:
            self.msg.set(f"Too many wrong attempts. Try again in {remaining} seconds.", RED)
            return
        if len(self.value) != 6:
            self.msg.set("Please enter all 6 digits.", RED)
            return
        txn = db.find_active_by_otp(self.value)
        if not txn:
            db.audit("OTP_FAIL", "kiosk")                    # the guess itself is never stored
            remaining, fails = db.otp_throttle()
            if remaining > 0:
                self.msg.set(f"Too many wrong attempts. Locked for {remaining} seconds.", RED)
            else:
                left = max(0, config.OTP_MAX_FAILS - fails)
                self.msg.set(f"Invalid OTP, or it was already used. {left} tries left.", RED)
            self.clear()
            return
        db.audit("OTP_OK", "kiosk", "transactions", txn["id"])
        self.app.show(ReturnStatusScreen, txn=txn)


class ReturnStatusScreen(Screen):
    def __init__(self, parent, app, txn):
        super().__init__(parent, app)
        st = self.stage
        self.txn = txn
        st.card(95, 149, 1345, 747)
        st.header()
        st.title("RETURN STATUS", 240, "status")
        self.disc_item = st.status_disc(726, 335, 100, ui.AMBER, "wait")
        self.disc_ref = None
        self.heading = ui.Label(st, 726, 447, "PLACE ITEM INSIDE", kind="anton", size=70, h="center", max_w=1150)
        st.rect(158, 547, 1295, 600, r=18, fill=WHITE)
        self.msg = ui.Label(st, 726, 574, "", size=21, weight=600, h="center", max_w=1100)
        self.cancel_b = ui.Button(st, 139, 645, 300, 709, "CANCEL", "red", app.go_home)
        self.retry_b = ui.Button(st, 1114, 645, 1295, 709, "TRY AGAIN", "gold", self.retry)
        self.done_b = ui.Button(st, 1114, 645, 1295, 709, "DONE", "gold", app.go_home)
        self.retry_b.show(False)
        self.done_b.show(False)
        self.sim_b = None
        if config.SIMULATE_HARDWARE:
            self.sim_b = ui.Button(st, 335, 645, 1085, 709, "SIMULATION:  ITEM PLACED INSIDE", "white",
                                   self.sim_place, size=17)
        item, no = txn["item_name"], txn["compartment_no"]
        hardware.set_sim_present(item, no, False)            # the item is currently out
        try:
            hardware.open_compartment(item, no)
        except Exception as e:
            print("[HW] error:", e)
        self.start_wait()

    def set_disc(self, color, glyph_name):
        st = self.stage
        self.disc_ref = ImageTk.PhotoImage(ui.disc(st.S(100), color, glyph_name))
        st.c.itemconfigure(self.disc_item, image=self.disc_ref)

    def start_wait(self):
        t = self.txn
        self.deadline, self.seen = time.time() + config.RETURN_TIMEOUT_SECONDS, 0
        self.retry_b.show(False)
        self.set_disc(ui.AMBER, "wait")
        self.heading.set("PLACE ITEM INSIDE", MAROON)
        who = t.get("name") or t["student_number"]
        self.msg.set(f"{t['item_name']} - Compartment {t['compartment_no']} is open  |  borrowed by {who}", MAROON)
        self.later(400, self.poll)

    def sim_place(self):
        hardware.set_sim_present(self.txn["item_name"], self.txn["compartment_no"], True)

    def poll(self):
        t = self.txn
        try:
            present = hardware.item_present(t["item_name"], t["compartment_no"])
        except Exception as e:
            print("[HW] sensor error:", e)
            present = False
        self.seen = self.seen + 1 if present else 0
        if self.seen >= 2:                                    # present on 2 checks in a row = stable
            returned_at = db.complete_return(t["id"])
            if not returned_at:
                self.set_disc(RED, "bang")
                self.heading.set("ALREADY RETURNED", RED)
                self.msg.set("This item was already marked as returned.", MAROON)
            else:
                self.set_disc(GREEN, "check")
                self.heading.set("ITEM RECEIVED", MAROON)
                self.msg.set(f"{t['item_name']} - Compartment {t['compartment_no']}  |  returned {returned_at}",
                             MAROON)
            self.cancel_b.show(False)
            if self.sim_b:
                self.sim_b.show(False)
            self.done_b.show(True)
            self.later(9000, self.app.go_home)
        elif time.time() > self.deadline:
            self.set_disc(RED, "bang")
            self.heading.set("ITEM NOT DETECTED", RED)
            self.msg.set("Place the item inside the compartment, close the door, then try again.", MAROON)
            self.retry_b.show(True)
        else:
            self.later(400, self.poll)

    def retry(self):
        self.start_wait()


# ======================================================================
# Application
# ======================================================================
class KioskApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("ALAB Sports Equipment Self-Service")
        self.configure(bg="white")
        self.W, self.H = self.winfo_screenwidth(), self.winfo_screenheight()
        self.attributes("-fullscreen", True)
        self.bind_all("<Control-q>", self.quit_app)
        self.bind_all("<Control-Q>", self.quit_app)
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        self.container = tk.Frame(self, bg="white")
        self.container.pack(fill="both", expand=True)
        self.current = None
        self.session = {}
        self.show(HomeScreen)

    def show(self, screen_cls, **kwargs):
        old = self.current
        self.current = screen_cls(self.container, self, **kwargs)
        if old is not None:
            old.on_leave()
            old.destroy()

    def go_home(self):
        self.session = {}
        self.show(HomeScreen)

    def start_borrow(self):
        self.session = {"cart": {}}
        self.show(StudentInfoScreen)

    def start_return(self):
        self.session = {}
        self.show(ReturnOtpScreen)

    def finish_borrow(self, photo, face_verified=False):
        try:
            txns = db.create_borrow(self.session["student_number"], self.session["cart"], photo,
                                    face_verified=face_verified)
        except db.DataError as e:
            self.show(MessageScreen, title="SORRY", body=str(e) + "\nPlease choose again.", color=RED, seconds=5,
                      next_cls=EquipmentScreen)
            return
        except sqlite3.Error as e:
            print("[DB] error while borrowing:", e)
            self.show(MessageScreen, title="SORRY", body="Database problem.\nPlease call the administrator.",
                      color=RED, seconds=8)
            return
        self.show(OtpScreen, txns=txns)

    def quit_app(self, event=None):
        if self.current is not None:
            self.current.on_leave()
        self.destroy()


def _fatal_db_dialog(err):
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror("Locker database problem", str(err)[:1500])
    root.destroy()


if __name__ == "__main__":
    try:
        db.init_db()                      # create / migrate / verify the database
    except (db.DatabaseError, sqlite3.Error) as e:
        print("[DB] startup failed:", e)
        _fatal_db_dialog(e)
        sys.exit(1)
    try:
        path = db.auto_backup_if_due()
        if path:
            print("[DB] automatic backup:", path)
    except Exception as e:                # a failed backup must never stop the kiosk
        print("[DB] automatic backup skipped:", e)
    KioskApp().mainloop()
