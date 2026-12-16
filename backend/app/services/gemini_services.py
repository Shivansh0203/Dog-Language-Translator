
import os
import time
import json
import logging

from pathlib import Path
from functools import lru_cache

from dotenv import load_dotenv
from google import genai
from google.genai import types


load_dotenv()

logger = logging.getLogger(__name__)

MODEL_NAME = os.getenv(
    "GEMINI_MODEL",
    "gemini-flash-latest",
)

PROCESSING_TIMEOUT = 90


# --------------------------------------------------
# Initialize Gemini only when required
# --------------------------------------------------

@lru_cache(maxsize=1)
def get_client():

    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is not configured"
        )

    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=60000
        ),
    )


# --------------------------------------------------
# Build interpretation prompt
# --------------------------------------------------

def build_prompt(ml_result: dict) -> str:

    primary_emotion = ml_result.get(
        "emotion", "unknown"
    )

    confidence = float(
        ml_result.get("confidence", 0)
    )

    probabilities = ml_result.get(
        "probabilities", {}
    )

    return f"""
You are PawBot, the AI dog assistant inside PawAI.

Analyze the supplied dog video together with the
following machine learning prediction.

ML PREDICTION:
Primary emotion: {primary_emotion}
Model confidence: {confidence * 100:.2f}%
Emotion probabilities: {json.dumps(probabilities)}

INSTRUCTIONS:

- Focus on the dog's visible behavior and body language.
- Use the ML prediction as supporting evidence.
- Do not treat the ML prediction as certain.
- Mention uncertainty when the evidence is unclear.
- Provide a concise natural-language interpretation.
- Explain what the dog might be feeling or needing.
- Do not invent behavior that is not visible.
- Do not claim to translate actual animal speech.
- Do not diagnose medical conditions.
- Recommend veterinary assistance if serious symptoms
  are visible.
- Reply in clear, simple English.
- Keep the response within 2 to 5 sentences.
- Do not use emojis or markdown headings.

""".strip()


# --------------------------------------------------
# Generate interpretation
# --------------------------------------------------

def generate_sentence(
    video_path: Path,
    ml_result: dict,
) -> str:

    video_path = Path(video_path)

    if not video_path.is_file():
        raise FileNotFoundError(
            "Video file not found"
        )

    client = get_client()

    prompt = build_prompt(ml_result)

    video_file = None

    try:

        # Upload video

        video_file = client.files.upload(
            file=str(video_path)
        )

        deadline = (
            time.monotonic()
            + PROCESSING_TIMEOUT
        )

        # Wait for Gemini processing

        while True:

            state = getattr(
                video_file.state,
                "name",
                None,
            )

            if state == "ACTIVE":
                break

            if state == "FAILED":
                raise RuntimeError(
                    "Gemini failed to process the video"
                )

            if time.monotonic() >= deadline:
                raise TimeoutError(
                    "Gemini video processing timed out"
                )

            time.sleep(3)

            video_file = client.files.get(
                name=video_file.name
            )

        # Generate interpretation

        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=[
                video_file,
                prompt,
            ],
        )

        if not response.text:
            raise RuntimeError(
                "Gemini returned an empty response"
            )

        return response.text.strip()

    finally:

        # Remove uploaded video from Gemini

        if video_file is not None:

            try:

                client.files.delete(
                    name=video_file.name
                )

            except Exception:

                logger.warning(
                    "Could not delete Gemini video",
                    exc_info=True,
                )
