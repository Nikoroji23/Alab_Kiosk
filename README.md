# ALAB Sports Equipment Self-Service (BulSU Bustos)

Touchscreen kiosk (Tkinter) + admin panel (Flask) + strict SQLite database for borrowing and returning
sports equipment with student numbers, one-to-one face matching, and one OTP per item.

New kiosk registrations capture a face photo and template. They remain pending until staff compare the
student to their physical school ID and enrollment photo in Admin > Students. Borrowing requires an
approved face template and a passing camera match before the existing OTP stage. Existing student
numbers cannot be registered under a different name.

This is a camera-only prototype, not a spoof-resistant biometric system. A printed photo or screen replay
may fool the matcher; the camera flow does not perform certified liveness detection. Keep staff ID checks
for enrollment and supervised kiosk testing. The locker relay remains simulated.

## Install (once)
Ubuntu:  `sudo apt install -y python3 python3-venv python3-tk v4l-utils`
Then, inside this folder:

    python3 -m venv .venv
    source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
    pip install -r requirements.txt

## Run
    python db_tools.py check           # creates / upgrades kiosk.db
    python db_tools.py set-admin-password
    python admin_app.py                # http://127.0.0.1:5001   (terminal 1)
    python kiosk.py                    # fullscreen kiosk, Ctrl+Q exits   (terminal 2)

No hardware yet? `python tools/ui_demo.py` runs the existing-student borrow flow with a fake camera,
demo-only face vector, throw-away database, and simulated locker. It does not test real face recognition.

## Folders
| path | what |
|---|---|
| `kiosk.py`, `ui.py` | kiosk screens and the ALAB theme drawing code |
| `assets/` | artwork, fonts, equipment icons (drop your own `basketball.png` etc. into `assets/equipment/`) |
| `admin_app.py`, `templates/`, `static/` | admin panel (HTML and CSS are separate) |
| `database.py`, `db_tools.py` | strict SQLite layer, backup / restore / reset tools |
| `hardware.py` | locker hardware (simulated until real hardware is connected) |
| `camera.py` | webcam auto-detection (USB webcam first) |
| `biometric.py`, `models/` | YuNet face detection and SFace matching models from OpenCV Zoo |
| `config.py` | settings, wording, items, departments |
| `test_database.py`, `TESTING.md`, `DATABASE.md` | tests and guides |

Fonts: Anton (SIL OFL), Roboto (Apache 2.0). See `assets/fonts`.
The YuNet model in `models/` is MIT licensed; SFace is Apache 2.0 licensed. See `models/SOURCES.md`.
