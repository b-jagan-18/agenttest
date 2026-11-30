"""One place to talk to the LLM, so the rest of the code never touches API details."""

import os
import threading
from functools import lru_cache

from dotenv import find_dotenv, load_dotenv
from google import genai
from google.genai import types

# Read GEMINI_API_KEY / GEMINI_MODEL from the .env in the folder you run from (or a parent),
# so it also works when agenttest is pip-installed rather than run from this repo.
load_dotenv(find_dotenv(usecwd=True))

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")


_client_lock = threading.Lock()


def get_client() -> genai.Client:
    """Create the client once and reuse it. (If it gets garbage-collected,
    the library closes its connection and later calls fail.) The lock stops two
    threads from each creating a client when conversations run in parallel."""
    with _client_lock:
        return _create_client()


@lru_cache(maxsize=1)
def _create_client() -> genai.Client:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key or api_key == "paste-your-key-here":
        raise SystemExit(
            "No API key found. Copy .env.example to .env and paste your Gemini key into it."
        )
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=60_000,  # ms: give up on a single hung request after 60s
            # Retry busy/rate-limited/server errors with growing waits (1s, 2s, 4s...).
            # Timeouts (408/504) are NOT retried: an overloaded model that took 60s once
            # usually does again, and 5 retries would block for ~5 minutes.
            retry_options=types.HttpRetryOptions(
                attempts=5, initial_delay=1.0, max_delay=30.0,
                http_status_codes=[429, 500, 502, 503],
            ),
        ),
    )


def ask(prompt: str, model: str = DEFAULT_MODEL) -> str:
    """Send one prompt, get one text reply. No memory between calls."""
    response = get_client().models.generate_content(model=model, contents=prompt)
    return response.text or ""  # .text is None if the reply was blocked or empty
