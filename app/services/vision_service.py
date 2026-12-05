"""OpenCV + Ultralytics YOLO11 object detection."""

from pathlib import Path

from flask import current_app

from config import ROOT_DIR

_model = None
_model_path = None


class VisionServiceError(RuntimeError):
    pass


def detect(raw):
    model_path = Path(current_app.config["YOLO_MODEL_PATH"])
    if not model_path.is_absolute():
        model_path = ROOT_DIR / model_path
    if not model_path.is_file():
        raise VisionServiceError(
            "نموذج YOLO غير موجود. ضع ملف yolo11n.pt داخل مجلد models أو عيّن YOLO_MODEL_PATH في .env."
        )
    try:
        import cv2
        import numpy as np
        from ultralytics import YOLO
    except ImportError as exc:
        raise VisionServiceError("OpenCV وUltralytics غير مثبتين. ثبّت requirements-vision.txt.") from exc

    global _model, _model_path
    if _model is None or _model_path != str(model_path.resolve()):
        try:
            _model = YOLO(str(model_path))
            _model_path = str(model_path.resolve())
        except Exception as exc:
            raise VisionServiceError("تعذر تحميل نموذج YOLO المحدد.") from exc

    image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise VisionServiceError("تعذر فك ترميز الصورة باستخدام OpenCV.")
    try:
        result = _model.predict(source=image, verbose=False)[0]
    except Exception as exc:
        raise VisionServiceError("فشل نموذج YOLO في تحليل الصورة.") from exc

    detections = []
    boxes = result.boxes
    if boxes is not None:
        for box in boxes:
            class_id = int(box.cls[0].item())
            confidence = float(box.conf[0].item())
            x1, y1, x2, y2 = [int(value) for value in box.xyxy[0].tolist()]
            name = str(result.names.get(class_id, class_id))
            detections.append({"label": name, "confidence": round(confidence, 4),
                               "box": [x1, y1, x2, y2]})
            cv2.rectangle(image, (x1, y1), (x2, y2), (45, 213, 187), 2)
            caption = f"{name} {confidence:.0%}"
            cv2.putText(image, caption, (x1, max(22, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX,
                        0.6, (255, 255, 255), 3, cv2.LINE_AA)
            cv2.putText(image, caption, (x1, max(22, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX,
                        0.6, (20, 78, 91), 1, cv2.LINE_AA)
    encoded_ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not encoded_ok:
        raise VisionServiceError("تعذر حفظ صورة نتيجة الاكتشاف.")
    return detections, encoded.tobytes()
