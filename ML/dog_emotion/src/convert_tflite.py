
from pathlib import Path
import tensorflow as tf

BASE_DIR = Path(__file__).resolve().parent.parent

MODEL_PATH = (
    BASE_DIR / "models"
    / "dog_emotion_mobilenetv3_best.keras"
)

OUTPUT_PATH = (
    BASE_DIR / "models"
    / "dog_emotion_mobilenetv3_best.tflite"
)

print("Loading original Keras model...")

model = tf.keras.models.load_model(
    MODEL_PATH,
    compile=False
)

print("Converting model to TensorFlow Lite...")

converter = tf.lite.TFLiteConverter.from_keras_model(model)

tflite_model = converter.convert()

OUTPUT_PATH.write_bytes(tflite_model)

print("\nConversion successful!")
print(f"Original model: {MODEL_PATH}")
print(f"Converted model: {OUTPUT_PATH}")

original_size = MODEL_PATH.stat().st_size / (1024 ** 2)
converted_size = OUTPUT_PATH.stat().st_size / (1024 ** 2)

print(f"Original size: {original_size:.2f} MB")
print(f"Converted size: {converted_size:.2f} MB")
print(
    f"Size reduction: "
    f"{(1 - converted_size / original_size) * 100:.2f}%"
)
