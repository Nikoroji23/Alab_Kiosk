"""Try the whole kiosk (themed UI) WITHOUT hardware and WITHOUT touching your real data.

    python tools/ui_demo.py                 fake camera + simulated locker
    python tools/ui_demo.py --real-camera   your real webcam + simulated locker

A throw-away database is used and deleted when you exit.  Ctrl+Q exits.
Sample student already registered:  2023200742
Any other 10-digit number shows the new-student registration flow.
"""
import argparse
import atexit
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config  # noqa: E402


def fake_frame():
    """A simple 'person' picture so the demo works without a webcam."""
    import cv2
    import numpy as np
    img = np.zeros((480, 640, 3), np.uint8)
    for y in range(480):                                     # soft backdrop
        img[y, :] = (205 - y // 8, 215 - y // 10, 225 - y // 12)
    cv2.ellipse(img, (320, 520), (210, 170), 0, 180, 360, (90, 55, 40), -1)      # shoulders
    cv2.rectangle(img, (290, 300), (350, 380), (120, 150, 190), -1)              # neck
    cv2.ellipse(img, (320, 210), (95, 120), 0, 0, 360, (130, 170, 215), -1)      # face
    cv2.ellipse(img, (320, 150), (105, 85), 0, 180, 360, (30, 25, 25), -1)       # hair
    for dx in (-35, 35):
        cv2.circle(img, (320 + dx, 205), 9, (40, 30, 30), -1)                    # eyes
    cv2.ellipse(img, (320, 265), (28, 12), 0, 0, 180, (60, 60, 170), 3)          # smile
    return img


def main():
    ap = argparse.ArgumentParser(description="Kiosk UI demo (no hardware, throw-away data)")
    ap.add_argument("--real-camera", action="store_true", help="use your webcam instead of the fake picture")
    args = ap.parse_args()

    tmp = tempfile.mkdtemp(prefix="alab_demo_")
    atexit.register(lambda: shutil.rmtree(tmp, ignore_errors=True))
    config.DB_PATH = os.path.join(tmp, "demo.db")
    config.CAPTURE_DIR = os.path.join(tmp, "captures")
    config.BACKUP_DIR = os.path.join(tmp, "backups")
    config.SIMULATE_HARDWARE = True
    config.SKIP_CAMERA_FOR_TESTING = False

    import database as db
    import numpy as np
    import biometric
    db.init_db()
    db.save_student("2023200742", "Juan Dela Cruz", "Computer Engineering", "4th Year")
    demo_vector = np.zeros(128, dtype=np.float32)
    demo_vector[0] = 1.0
    with db.write_tx() as conn:
        conn.execute("INSERT INTO student_faceprints(student_number,enrollment_photo,face_embedding) VALUES (?,?,?)",
                     ("2023200742", "demo-only.jpg", demo_vector.tobytes()))

    import camera
    import kiosk
    if not args.real_camera:
        frame = fake_frame()

        class FakeCap:
            def isOpened(self):
                return True

            def read(self):
                return True, frame.copy()

            def release(self):
                pass

        camera.find_camera = lambda: (FakeCap(), "demo camera (fake picture)")
        kiosk.detect_faces = lambda f: [(215, 85, 210, 250)]
        kiosk.face_detection_error = lambda: None
        biometric.embedding = lambda f: demo_vector.copy()

    print("Demo started. Sample student: 2023200742  |  Ctrl+Q to exit.")
    kiosk.KioskApp().mainloop()


if __name__ == "__main__":
    main()
