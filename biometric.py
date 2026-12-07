"""One-to-one face matching for the kiosk prototype (OpenCV Zoo YuNet + SFace)."""
import os

import cv2
import numpy as np

import config

MATCH_THRESHOLD = config.FACE_MATCH_THRESHOLD
_detector = None
_recognizer = None


class FaceError(ValueError):
    pass


def _models():
    global _detector, _recognizer
    detector_path = os.path.join(config.BASE_DIR, "models", "face_detection_yunet_2023mar.onnx")
    recognizer_path = os.path.join(config.BASE_DIR, "models", "face_recognition_sface_2021dec.onnx")
    for path in (detector_path, recognizer_path):
        if not os.path.isfile(path) or os.path.getsize(path) < 100_000:
            raise FaceError("Face matching model is missing or incomplete. Please call the administrator.")
    if _detector is None:
        try:
            _detector = cv2.FaceDetectorYN.create(detector_path, "", (320, 320), 0.8, 0.3, 5000)
            _recognizer = cv2.FaceRecognizerSF.create(recognizer_path, "")
        except cv2.error as exc:
            _detector = _recognizer = None
            raise FaceError("Face matching could not start. Please call the administrator.") from exc
    return _detector, _recognizer


def embedding(frame):
    """Return a normalized SFace embedding; fail closed unless exactly one face is clear."""
    detector, recognizer = _models()
    if frame is None or frame.size == 0:
        raise FaceError("The camera did not return an image. Please try again.")
    height, width = frame.shape[:2]
    detector.setInputSize((width, height))
    _, faces = detector.detect(frame)
    if faces is None or len(faces) != 1:
        raise FaceError("Show one face clearly to the camera and try again.")
    face = faces[0]
    if float(face[-1]) < 0.90:
        raise FaceError("The face was unclear. Move closer, face the camera, and try again.")
    aligned = recognizer.alignCrop(frame, face)
    feature = recognizer.feature(aligned).astype(np.float32).reshape(-1)
    norm = float(np.linalg.norm(feature))
    if not norm:
        raise FaceError("The face could not be checked. Please try again.")
    return feature / norm


def encode(vector):
    return np.asarray(vector, dtype=np.float32).tobytes()


def decode(blob):
    if not blob:
        return None
    vector = np.frombuffer(blob, dtype=np.float32)
    return vector if vector.size == 128 else None


def matches(reference_blob, candidate):
    reference = decode(reference_blob)
    if reference is None:
        return False, 0.0
    reference = reference / max(float(np.linalg.norm(reference)), 1e-12)
    score = float(np.dot(reference, candidate))
    return score >= MATCH_THRESHOLD, score
