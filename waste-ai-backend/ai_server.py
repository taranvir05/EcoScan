import __main__
import os
import base64
import logging
import time

import cv2
import torch.nn as nn

from flask import Flask, request, jsonify
from ultralytics import YOLO
from ultralytics.nn import tasks
from werkzeug.utils import secure_filename


class AuxTap(nn.Module):
    """Placeholder for the training-only AuxTap layer (passes features through unchanged)."""

    def __init__(self, c=0, level=0, nc=80):
        super().__init__()

    def forward(self, x):
        return x


# Make AuxTap findable wherever the saved model looks for it
tasks.AuxTap = AuxTap
__main__.AuxTap = AuxTap


# ============================================================
# LOGGING
# ============================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

logger = logging.getLogger(__name__)


# ============================================================
# FLASK APP
# ============================================================

app = Flask(__name__)


# ============================================================
# MODEL CONFIGURATION
# ============================================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Trained YOLO PyTorch weights (inference-only export without AuxTap head)
MODEL_PATH = os.path.join(BASE_DIR, "best_inference.pt")

CONFIDENCE_THRESHOLD = 0.25
IOU_THRESHOLD = 0.45
IMAGE_SIZE = 640

# IMPORTANT:
# This order must match the class order used when the YOLO model
# was trained.
CLASS_NAMES = [
    "Cardboard",
    "Glass",
    "Metal",
    "Paper",
    "Plastic"
]

# Fixed BGR colors matching frontend hex colors:
# Cardboard #D4A017, Glass #1E90FF, Metal #E0533B, Paper #8E44AD, Plastic #1E7A34
CLASS_COLORS_BGR = {
    "Cardboard": (23, 160, 212),
    "Glass": (255, 144, 30),
    "Metal": (59, 83, 224),
    "Paper": (173, 68, 142),
    "Plastic": (52, 122, 30),
}
DEFAULT_COLOR_BGR = (68, 68, 239)


# ============================================================
# TEMPORARY UPLOAD CONFIGURATION
# ============================================================

UPLOAD_FOLDER = os.path.join(
    BASE_DIR,
    "temp_uploads"
)

os.makedirs(
    UPLOAD_FOLDER,
    exist_ok=True
)

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER


# ============================================================
# SERVER CONFIGURATION
# ============================================================

FLASK_HOST = os.environ.get(
    "FLASK_HOST",
    "0.0.0.0"
)

FLASK_PORT = int(
    os.environ.get(
        "PORT",
        os.environ.get(
            "FLASK_PORT",
            "8000"
        )
    )
)


# ============================================================
# LOAD YOLO (.pt) MODEL
# ============================================================

def load_model():

    if not os.path.isfile(MODEL_PATH):

        raise FileNotFoundError(
            f"YOLO model not found at '{MODEL_PATH}'. "
            "Place best_inference.pt next to ai_server.py."
        )

    if os.path.getsize(MODEL_PATH) < 1024:

        raise FileNotFoundError(
            f"YOLO model at '{MODEL_PATH}' appears to be invalid."
        )

    logger.info(
        f"Loading YOLO model from: {MODEL_PATH}"
    )

    try:

        loaded_model = YOLO(MODEL_PATH)

        param_count = sum(p.numel() for p in loaded_model.model.parameters())

        logger.info(
            "YOLO model loaded successfully."
        )

        logger.info(
            f"Model parameters: {param_count}"
        )

        logger.info(
            f"Model classes: {loaded_model.names}"
        )

        return loaded_model

    except Exception as exc:

        logger.critical(
            f"FATAL: Failed to load YOLO model "
            f"from '{MODEL_PATH}': {exc}"
        )

        raise


try:

    model = load_model()

except Exception:

    logger.critical(
        "FATAL: Could not initialize the YOLO model.",
        exc_info=True
    )

    raise


# ============================================================
# IMAGE BASE64 ENCODING
# ============================================================

def _encode_image_base64(image_bgr):

    success, buffer = cv2.imencode(
        ".jpg",
        image_bgr
    )

    if not success:

        raise ValueError(
            "Failed to encode annotated image."
        )

    return base64.b64encode(
        buffer
    ).decode("utf-8")


# ============================================================
# YOLO INFERENCE
# ============================================================

def _run_inference(image):

    inference_start = time.time()

    logger.info(
        "Starting YOLO inference..."
    )

    original_height, original_width = (
        image.shape[:2]
    )

    predict_start = time.perf_counter()
    results = model.predict(
        source=image,
        conf=CONFIDENCE_THRESHOLD,
        iou=IOU_THRESHOLD,
        imgsz=IMAGE_SIZE,
        verbose=False
    )
    inference_ms = round(
        (time.perf_counter() - predict_start) * 1000.0,
        1
    )

    detections = []

    annotated_image = image.copy()

    if results and results[0].boxes is not None:

        boxes = results[0].boxes

        for box in boxes:

            x1, y1, x2, y2 = box.xyxy[0].tolist()

            x1 = int(round(max(0, min(x1, original_width))))
            y1 = int(round(max(0, min(y1, original_height))))
            x2 = int(round(max(0, min(x2, original_width))))
            y2 = int(round(max(0, min(y2, original_height))))

            class_id = int(box.cls[0].item())
            confidence = float(box.conf[0].item())

            if 0 <= class_id < len(CLASS_NAMES):
                label = CLASS_NAMES[class_id]
            else:
                label = str(model.names.get(class_id, class_id))

            confidence_pct = round(
                confidence * 100,
                2
            )

            color_bgr = CLASS_COLORS_BGR.get(label, DEFAULT_COLOR_BGR)

            # ------------------------------------------------
            # DETECTION OBJECT
            # ------------------------------------------------

            detections.append(
                {
                    "label": label,

                    "confidence": confidence_pct,

                    "bbox": {
                        "x1": x1,
                        "y1": y1,
                        "x2": x2,
                        "y2": y2
                    }
                }
            )

            # ------------------------------------------------
            # DRAW BOUNDING BOX (3px)
            # ------------------------------------------------

            cv2.rectangle(
                annotated_image,
                (x1, y1),
                (x2, y2),
                color_bgr,
                3
            )

            # ------------------------------------------------
            # DRAW FILLED LABEL TAG
            # ------------------------------------------------

            text = f"{label} {round(confidence_pct)}%"
            (text_w, text_h), baseline = cv2.getTextSize(
                text,
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                2
            )
            tag_top = max(0, y1 - text_h - 10)
            tag_bottom = tag_top + text_h + 8
            tag_right = min(original_width, x1 + text_w + 10)
            tag_left = max(0, tag_right - (text_w + 10))

            cv2.rectangle(
                annotated_image,
                (tag_left, tag_top),
                (tag_right, tag_bottom),
                color_bgr,
                -1
            )

            cv2.putText(
                annotated_image,
                text,
                (tag_left + 5, tag_bottom - 5),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (255, 255, 255),
                2,
                cv2.LINE_AA
            )

    if not detections:

        logger.info(
            "No detections above confidence threshold."
        )

    logger.info(
        f"YOLO inference completed in {inference_ms} ms "
        f"(total {time.time() - inference_start:.2f} s)."
    )

    return (
        detections,
        annotated_image,
        inference_ms
    )


# ============================================================
# HEALTH CHECK
# ============================================================

@app.route(
    "/health",
    methods=["GET"]
)
def health():

    return jsonify(
        {
            "status": "ok",

            "model": "EcoScan OA-Aux (YOLO11n)",

            "runtime": "ultralytics",

            "model_path": MODEL_PATH,

            "confidence_threshold":
                CONFIDENCE_THRESHOLD,

            "classes": CLASS_NAMES
        }
    )


# ============================================================
# DETECTION ENDPOINT
# ============================================================

@app.route(
    "/detect",
    methods=["POST"]
)
def detect():

    logger.info(
        "=== DETECTION REQUEST RECEIVED ==="
    )

    # --------------------------------------------------------
    # CHECK IMAGE FIELD
    # --------------------------------------------------------

    if "image" not in request.files:

        return jsonify(
            {
                "error":
                    'No image field in request. '
                    'Use multipart/form-data with key "image".'
            }
        ), 400

    file = request.files["image"]

    # --------------------------------------------------------
    # CHECK FILENAME
    # --------------------------------------------------------

    if file.filename == "":

        return jsonify(
            {
                "error":
                    "Image field is empty. "
                    "Please attach an image file."
            }
        ), 400

    # --------------------------------------------------------
    # SECURE FILENAME
    # --------------------------------------------------------

    filename = secure_filename(
        file.filename
    )

    filepath = os.path.join(
        app.config["UPLOAD_FOLDER"],
        filename
    )

    try:

        # ----------------------------------------------------
        # SAVE IMAGE
        # ----------------------------------------------------

        file.save(
            filepath
        )

        logger.info(
            f"Image received: {filename}"
        )

        # ----------------------------------------------------
        # READ IMAGE
        # ----------------------------------------------------

        image = cv2.imread(
            filepath
        )

        if image is None:

            return jsonify(
                {
                    "error":
                        "Could not read uploaded image."
                }
            ), 400

        logger.info(
            f"Image dimensions: "
            f"{image.shape[1]}x{image.shape[0]}"
        )

        # ----------------------------------------------------
        # RUN YOLO INFERENCE
        # ----------------------------------------------------

        detections, annotated, inference_ms = (
            _run_inference(image)
        )

        # ----------------------------------------------------
        # FIND TOP DETECTION
        # ----------------------------------------------------

        top_label = None

        top_confidence = 0.0

        if detections:

            top_detection = max(
                detections,
                key=lambda item:
                    item["confidence"]
            )

            top_label = (
                top_detection["label"]
            )

            top_confidence = (
                top_detection["confidence"]
            )

        # ----------------------------------------------------
        # ANNOTATED IMAGE
        # ----------------------------------------------------

        annotation_start = time.time()

        annotated_image = (
            _encode_image_base64(
                annotated
            )
        )

        logger.info(
            f"Annotated image generated in "
            f"{time.time() - annotation_start:.2f} seconds."
        )

        # ----------------------------------------------------
        # RESPONSE
        # ----------------------------------------------------

        response = {

            "type":
                top_label or "unknown",

            "label":
                top_label or "unknown",

            "confidence":
                top_confidence,

            "detections":
                detections,

            "totalDetections":
                len(detections),

            "inference_ms":
                inference_ms,

            "model":
                "EcoScan OA-Aux (YOLO11n)",

            "annotated_image":
                annotated_image
        }

        logger.info(
            f"Result -> "
            f"type={response['type']}, "
            f"confidence={response['confidence']}%, "
            f"totalDetections={response['totalDetections']}"
        )

        return jsonify(
            response
        )

    except Exception as exc:

        logger.error(
            f"Prediction error: {exc}",
            exc_info=True
        )

        return jsonify(
            {
                "error":
                    f"Prediction failed: {str(exc)}"
            }
        ), 500

    finally:

        # ----------------------------------------------------
        # ALWAYS DELETE TEMPORARY IMAGE
        # ----------------------------------------------------

        if os.path.exists(
            filepath
        ):

            os.remove(
                filepath
            )


# ============================================================
# START SERVER
# ============================================================

if __name__ == "__main__":

    logger.info(
        f"Starting YOLO AI server "
        f"on {FLASK_HOST}:{FLASK_PORT}..."
    )

    app.run(
        host=FLASK_HOST,
        port=FLASK_PORT,
        debug=False
    )
