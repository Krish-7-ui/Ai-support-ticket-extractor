import logging
import os
import time
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from google import genai
from google.genai import types
from google.genai import errors as genai_errors
from pydantic import BaseModel, Field, ValidationError

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s - %(message)s",
)
logger = logging.getLogger("extractor")

MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
API_KEY = os.getenv("GEMINI_API_KEY")

app = FastAPI(
    title="Messy Text to JSON Extractor",
    version="1.0.0",
    description="Extracts support-ticket fields from unstructured text.",
)

# Initialise lazily so the app can start and expose /health even if the key is absent.
client = genai.Client(api_key=API_KEY) if API_KEY else None


class ExtractRequest(BaseModel):
    raw_text: str = Field(min_length=5, max_length=20000)


class SupportTicket(BaseModel):
    customer: str = Field(description="Customer name, or 'Unknown' if absent.")
    issue: str = Field(description="Short description of the customer's issue.")
    priority: Literal["Low", "Medium", "High", "Unknown"]
    product: str = Field(description="Product or service name, or 'Unknown' if absent.")


SYSTEM_PROMPT = """
You extract support-ticket information from unstructured customer messages.
Use only information supported by the supplied text. Do not invent details.
If the customer or product is not stated, use "Unknown".
Choose priority as follows:
- High: explicit urgency, service outage, security/access blocked, or severe impact.
- Medium: a clear issue affecting normal use without explicit urgency.
- Low: general question, suggestion, or minor request.
- Unknown: there is not enough information to classify.
Return only data matching the supplied JSON schema.
"""


def generate_ticket(raw_text: str, validation_feedback: str | None = None):
    """Call Gemini once and return its response."""
    if client is None:
        raise RuntimeError("GEMINI_API_KEY is not configured.")

    prompt = f"Extract a support ticket from this message:\n\n{raw_text}"
    if validation_feedback:
        prompt += (
            "\n\nYour previous response failed validation. "
            "Correct it using this validation feedback:\n"
            f"{validation_feedback}"
        )

    return client.models.generate_content(
        model=MODEL_NAME,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            temperature=0.1,
            response_mime_type="application/json",
            response_schema=SupportTicket,
        ),
    )


@app.get("/health")
def health():
    return {"status": "ok", "model": MODEL_NAME, "api_key_configured": client is not None}


@app.post("/extract", response_model=SupportTicket)
def extract(request: ExtractRequest):
    if client is None:
        raise HTTPException(
            status_code=503,
            detail="Gemini API is not configured. Set GEMINI_API_KEY in your .env file.",
        )

    started = time.perf_counter()
    total_prompt_tokens = 0
    total_output_tokens = 0
    validation_feedback = None

    try:
        for attempt in range(2):  # Initial attempt + exactly one retry.
            response = generate_ticket(request.raw_text, validation_feedback)

            usage = response.usage_metadata
            if usage:
                total_prompt_tokens += usage.prompt_token_count or 0
                total_output_tokens += usage.candidates_token_count or 0

            try:
                # Validate locally even though the provider is asked for schema JSON.
                ticket = SupportTicket.model_validate_json(response.text or "")
                elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
                logger.info(
                    "extract_success latency_ms=%s attempts=%s input_tokens=%s output_tokens=%s",
                    elapsed_ms, attempt + 1, total_prompt_tokens, total_output_tokens,
                )
                return ticket
            except ValidationError as exc:
                validation_feedback = str(exc)
                if attempt == 1:
                    raise

        raise HTTPException(status_code=502, detail="Could not produce valid ticket JSON.")

    except genai_errors.APIError as exc:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        logger.exception("gemini_api_error latency_ms=%s code=%s", elapsed_ms, exc.code)
        status = 429 if exc.code == 429 else 502
        raise HTTPException(
            status_code=status,
            detail=f"Gemini API request failed (status {exc.code}). Check quota, model access, and API configuration.",
        ) from exc
    except ValidationError as exc:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        logger.error(
            "validation_failed latency_ms=%s input_tokens=%s output_tokens=%s",
            elapsed_ms, total_prompt_tokens, total_output_tokens,
        )
        raise HTTPException(
            status_code=502,
            detail="The model response did not match the required ticket schema after one retry.",
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        # Log failures too; token counts are totals across attempts when available.
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        logger.info(
            "extract_finished latency_ms=%s input_tokens=%s output_tokens=%s",
            elapsed_ms, total_prompt_tokens, total_output_tokens,
        )
