# How to test the ALAB locker

Test in this order. Levels 1-4 need **no hardware**.

## 1. Automated database checks - 1 minute
    python -m unittest -v test_database
Expect `OK` (40 tests). They run on a throw-away database and never touch `kiosk.db`.

## 2. Look at the themed borrow UI - 5 minutes
    python tools/ui_demo.py                 (fake camera, simulated locker, throw-away data)
Walk through: Borrow -> demo student `2023200742` -> choose items -> Confirm -> tick consent ->
CAPTURE -> page through OTPs -> OK. The demo uses a fake camera and synthetic face vector. It does not
test actual recognition, liveness, or registration approval. Then Return -> enter an OTP -> tap the
"SIMULATION: ITEM PLACED INSIDE" button.
Ctrl+Q exits.

## 3. Real run in simulation (your real database) - 15 minutes
    python db_tools.py check
    python admin_app.py        (terminal 1 -> http://127.0.0.1:5001)
    python kiosk.py            (terminal 2)

| # | Scenario | Expected |
|---|----------|----------|
| 1 | New student | enters name and number, selects department + year, captures face, then waits for administrator approval |
| 2 | Approve new student | compare enrollment photo with physical student ID and student in person; then approve |
| 3 | Borrow as an approved student | choose equipment, match camera face, then receive OTPs |
| 4 | Borrow 1 Volleyball + 1 Basketball + 1 Chess Board | 3 OTPs, one per item, each with its compartment |
| 5 | Borrow a 2nd Basketball later | gets Compartment 2 |
| 6 | Item out of stock | tile shows OUT and cannot be selected |
| 7 | Face does not match | borrowing stops; no OTP or locker action |
| 8 | Photo: consent box not ticked | CAPTURE stays disabled |
| 9 | Return with the right OTP, press the simulation button | ITEM RECEIVED, row turns green in admin Logs |
| 10 | Return with a wrong OTP 5 times | locked for 60 seconds, message with countdown |
| 11 | Use the same OTP twice | second time is rejected |
| 12 | Admin: Logs, Students, Compartments, Audit log | review records and filters |
| 13 | Ctrl+Q on the kiosk | closes cleanly |

## 4. Camera
    python camera.py
Lists the cameras it finds and which one the kiosk will use (USB webcam first, then built-in).

## 5. Hardware bench tests (when the parts arrive) - one part at a time
1. **Arduino alone:** upload a blink sketch. Check the NUC sees it (`ls /dev/ttyACM*`, user in the `dialout` group).
2. **Relay board, no lock:** toggle each channel and listen for the click. Mark channel -> door number.
3. **One lock on 12 V through its relay:** pulse 1-2 s. Check the door unlatches and re-latches when pushed shut.
4. **IR sensors:** print the readings in the serial monitor. Test with each real item (ball, board, racket, cone).
   Test in sunlight and in the dark - IR can be fooled by sunlight.
5. **Then** connect `hardware.py` to the Arduino and set `SIMULATE_HARDWARE = False`. Repeat the level-3 table.
6. **Abuse tests:** pull the USB cable mid-borrow, cut the power, close a door on a hand-sized gap, hold a door open.
   The database must still pass `python db_tools.py check` afterwards.
7. **Heat test:** run the kiosk 2-3 hours in the closed locker. The NUC is rated to 35 C - check ventilation.

## 6. Before the defense / go-live
    python db_tools.py set-admin-password
    python db_tools.py reset --photos      (wipes TEST data; makes a backup first)
    python db_tools.py backup
    python -m unittest -v test_database
Also: edit `DEPARTMENTS` in `config.py`, read the privacy/consent wording in `config.py`, and decide the photo
retention rule your department wants.
