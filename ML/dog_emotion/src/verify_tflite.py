
from pathlib import Path
import random
import numpy as np
import tensorflow as tf
import cv2

BASE_DIR = Path(__file__).resolve().parent.parent

KERAS_PATH = (
    BASE_DIR / "models"
    / "dog_emotion_mobilenetv3_best.keras"
)

TFLITE_PATH = (
    BASE_DIR / "models"
    / "dog_emotion_mobilenetv3_best.tflite"
)

DATA_DIR = (
    BASE_DIR / "data" / "raw"
    / "train_images_5_class"
)

CLASS_NAMES = [
    "alert",
    "angry",
    "frown",
    "happy",
    "relax",
]

random.seed(42)

print("Loading Keras model...")

keras_model = tf.keras.models.load_model(
    KERAS_PATH,
    compile=False
)

print("Loading TFLite model...")

interpreter = tf.lite.Interpreter(
    model_path=str(TFLITE_PATH),
    num_threads=2
)

interpreter.allocate_tensors()

input_details = interpreter.get_input_details()
output_details = interpreter.get_output_details()

print("Input shape:", input_details[0]["shape"])
print("Input dtype:", input_details[0]["dtype"])
print("Output shape:", output_details[0]["shape"])
print("Output dtype:", output_details[0]["dtype"])

if not DATA_DIR.is_dir():
    raise FileNotFoundError(
        f"Dataset directory not found: {DATA_DIR}"
    )

total = 0
matches = 0
differences = []

print("\nComparing predictions...")
print("-" * 60)

for class_name in CLASS_NAMES:

    class_dir = DATA_DIR / class_name

    images = [
        p for p in class_dir.rglob("*")
        if p.suffix.lower() in
        (".jpg", ".jpeg", ".png", ".webp")
    ]

    selected = random.sample(
        images,
        min(20, len(images))
    )

    class_total = 0
    class_matches = 0

    for image_path in selected:

        image = cv2.imread(str(image_path))

        if image is None:
            continue

        image = cv2.cvtColor(
            image, cv2.COLOR_BGR2RGB
        )

        image = cv2.resize(
            image, (224, 224)
        )

        image = np.array(
            image, dtype=np.float32
        )

        image = (
            tf.keras.applications
            .mobilenet_v3.preprocess_input(image)
        )

        image = np.expand_dims(image, axis=0)

        # Original Keras prediction
        keras_pred = keras_model(
            image, training=False
        ).numpy()[0]

        # Converted TFLite prediction
        interpreter.set_tensor(
            input_details[0]["index"],
            image
        )

        interpreter.invoke()

        tflite_pred = interpreter.get_tensor(
            output_details[0]["index"]
        )[0]

        keras_index = int(np.argmax(keras_pred))
        tflite_index = int(np.argmax(tflite_pred))

        difference = float(
            np.max(
                np.abs(keras_pred - tflite_pred)
            )
        )

        differences.append(difference)

        total += 1
        class_total += 1

        if keras_index == tflite_index:
            matches += 1
            class_matches += 1

    print(
        f"{class_name:>8}: "
        f"{class_matches}/{class_total} matching"
    )

if total == 0:
    raise RuntimeError("No images were tested.")

print("\n" + "=" * 60)
print("MODEL VERIFICATION RESULTS")
print("=" * 60)

print(f"Images tested: {total}")
print(f"Matching predictions: {matches}")

print(
    f"Prediction agreement: "
    f"{matches / total * 100:.2f}%"
)

print(
    f"Average maximum probability difference: "
    f"{np.mean(differences):.8f}"
)

print(
    f"Largest probability difference: "
    f"{np.max(differences):.8f}"
)

print("=" * 60)

