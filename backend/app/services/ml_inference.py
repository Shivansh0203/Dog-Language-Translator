
import math
import time

from pathlib import Path
from threading import Lock
from functools import lru_cache

import cv2
import numpy as np

from ai_edge_litert.interpreter import Interpreter
from app.config import get_settings


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parents[3]

MODEL_PATH = (
    ROOT_DIR
    / "ML"
    / "dog_emotion"
    / "models"
    / "dog_emotion_mobilenetv3_best.tflite"
)

CLASS_NAMES = [
    "alert",
    "angry",
    "frown",
    "happy",
    "relax",
]

IMAGE_SIZE = (224, 224)

SAMPLE_FPS = 2

MAX_VIDEO_PIXELS = 1920 * 1080
MAX_VIDEO_FPS = 60
MAX_PROCESSING_SECONDS = 60

inference_lock = Lock()


# --------------------------------------------------
# LOAD MODEL ONCE
# --------------------------------------------------

@lru_cache(maxsize=1)
def get_interpreter():

    if not MODEL_PATH.is_file():
        raise FileNotFoundError(
            f"Model not found: {MODEL_PATH}"
        )

    interpreter = Interpreter(
        model_path=str(MODEL_PATH),
        num_threads=2,
    )

    interpreter.allocate_tensors()

    return interpreter


# --------------------------------------------------
# FRAME PREDICTION
# --------------------------------------------------

def predict_frame(frame):

    frame = cv2.cvtColor(
        frame,
        cv2.COLOR_BGR2RGB,
    )

    frame = cv2.resize(
        frame,
        IMAGE_SIZE,
    )

    image_array = np.asarray(
        frame,
        dtype=np.float32,
    )

    image_array = np.expand_dims(
        image_array,
        axis=0,
    )

    with inference_lock:

        interpreter = get_interpreter()

        input_details = (
            interpreter.get_input_details()
        )

        output_details = (
            interpreter.get_output_details()
        )

        interpreter.set_tensor(
            input_details[0]["index"],
            image_array,
        )

        interpreter.invoke()

        predictions = interpreter.get_tensor(
            output_details[0]["index"]
        )[0]

    return predictions


# --------------------------------------------------
# VIDEO PREDICTION
# --------------------------------------------------

def predict_video(video_path):

    settings = get_settings()

    max_duration = settings.max_video_duration_seconds

    max_sampled_frames = (
        max_duration * SAMPLE_FPS
    )

    video_path = Path(video_path)

    if not video_path.is_file():
        raise FileNotFoundError(
            f"Video not found: {video_path}"
        )

    start_time = time.monotonic()

    cap = cv2.VideoCapture(str(video_path))

    try:

        if not cap.isOpened():
            raise ValueError(
                "Could not open video."
            )

        # Read video metadata.

        fps = float(
            cap.get(cv2.CAP_PROP_FPS)
        )

        raw_frame_count = float(
            cap.get(cv2.CAP_PROP_FRAME_COUNT)
        )

        width = float(
            cap.get(cv2.CAP_PROP_FRAME_WIDTH)
        )

        height = float(
            cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
        )

        # Validate frame rate.

        if not math.isfinite(fps) or fps <= 0:
            raise ValueError(
                "Invalid video frame rate."
            )

        if fps > MAX_VIDEO_FPS:
            raise ValueError(
                "Video frame rate must not exceed 60 FPS."
            )

        # Validate video resolution.

        if (
            not math.isfinite(width)
            or not math.isfinite(height)
            or width <= 0
            or height <= 0
        ):
            raise ValueError(
                "Invalid video resolution."
            )

        if width * height > MAX_VIDEO_PIXELS:
            raise ValueError(
                "Video resolution exceeds the "
                "supported pixel limit."
            )

        # Validate video duration when metadata
        # provides a reliable positive frame count.

        frame_count = 0

        if (
            math.isfinite(raw_frame_count)
            and raw_frame_count > 0
        ):
            frame_count = int(raw_frame_count)

        duration = (
            frame_count / fps
            if frame_count > 0
            else 0
        )

        if duration > max_duration:
            raise ValueError(
                f"Video must not exceed "
                f"{max_duration} seconds."
            )

        # Set decoding and sampling limits.

        max_decoded_frames = math.ceil(
            fps * max_duration
        )

        probability_sum = np.zeros(
            len(CLASS_NAMES),
            dtype=np.float64,
        )

        frame_number = 0
        sampled_frames = 0

        next_sample_time = 0.0

        # Process video frames.

        while True:

            elapsed = time.monotonic() - start_time

            if elapsed > MAX_PROCESSING_SECONDS:
                raise ValueError(
                    "Video processing time limit exceeded."
                )

            success, frame = cap.read()

            if not success:
                break

            if frame_number >= max_decoded_frames:
                raise ValueError(
                    f"Video must not exceed "
                    f"{max_duration} seconds."
                )

            # Check actual decoded frame dimensions.

            actual_height, actual_width = frame.shape[:2]

            if (
                actual_width * actual_height
                > MAX_VIDEO_PIXELS
            ):
                raise ValueError(
                    "Decoded video resolution is too large."
                )

            current_time = frame_number / fps

            if (
                current_time >= next_sample_time
                and sampled_frames < max_sampled_frames
            ):

                predictions = predict_frame(frame)

                probability_sum += predictions

                sampled_frames += 1

                next_sample_time += 1.0 / SAMPLE_FPS

            frame_number += 1

        # Use decoded frame count for the final result.

        frame_count = frame_number

        duration = frame_count / fps

        if duration > max_duration:
            raise ValueError(
                f"Video must not exceed "
                f"{max_duration} seconds."
            )

    finally:

        cap.release()

    if sampled_frames == 0:
        raise ValueError(
            "No frames could be processed."
        )

    average_probabilities = (
        probability_sum / sampled_frames
    )

    predicted_index = int(
        np.argmax(average_probabilities)
    )

    return {
        "emotion": CLASS_NAMES[predicted_index],

        "confidence": float(
            average_probabilities[predicted_index]
        ),

        "probabilities": {
            CLASS_NAMES[i]: float(
                average_probabilities[i]
            )
            for i in range(len(CLASS_NAMES))
        },

        "sampled_frames": sampled_frames,
        "video_fps": fps,
        "frame_count": frame_count,
        "duration": duration,
    }
