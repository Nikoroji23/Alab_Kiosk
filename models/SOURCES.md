# Face model sources

- `face_detection_yunet_2023mar.onnx`: OpenCV Zoo YuNet, MIT license (`YUNET-LICENSE`).
- `face_recognition_sface_2021dec.onnx`: OpenCV Zoo SFace, Apache 2.0 license (`SFACE-LICENSE`).

Upstream: [OpenCV Zoo YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)
and [OpenCV Zoo SFace](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface).
The SFace reference demo uses cosine similarity threshold 0.363 as an example. The kiosk threshold
is configurable in `config.py` and has not been calibrated on the school's cameras or student population.
