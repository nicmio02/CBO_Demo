"""
llm_config.py
-------------
The one place that knows how to reach Gemini: the API key, the model names and
a health check.

Gemini is used only by the AI checks (pipeline/ai_crosscheck.py). It never
produces a value that reaches extracted_parameters or a score: results must be
reproducible and explainable to clients, and a model is neither.

Model names come from the environment so a retired model can be swapped
without a code change; health_check() reports a configured model that Google
no longer lists.
"""

import os

DEFAULT_MODEL_CHECK = "gemini-2.5-flash"
DEFAULT_MODEL_CHECK_FALLBACK = "gemini-3.6-flash"
DEFAULT_MODEL_LITE = "gemini-3.5-flash-lite"


def get_gemini_key() -> str | None:
    """GEMINI_KEY, or GEMINI_API_KEY as an alias."""
    return os.environ.get("GEMINI_KEY") or os.environ.get("GEMINI_API_KEY") or None


def model_check() -> str:
    """Model that re-reads a whole document for a cross-check."""
    return os.environ.get("CBC_LLM_MODEL_CHECK") or DEFAULT_MODEL_CHECK


def model_check_fallback() -> str:
    """Model for the last cross-check attempt, when the first one keeps failing."""
    return os.environ.get("CBC_LLM_MODEL_CHECK_FALLBACK") or DEFAULT_MODEL_CHECK_FALLBACK


def model_lite() -> str:
    """Cheaper model for short tasks: name suggestions and the daily summary."""
    return os.environ.get("CBC_LLM_MODEL_LITE") or DEFAULT_MODEL_LITE


def configured_models() -> dict[str, str]:
    return {
        "check": model_check(),
        "check_fallback": model_check_fallback(),
        "lite": model_lite(),
    }


def make_client(api_key: str | None = None):
    """A Gemini client, or None when no key is configured."""
    key = api_key or get_gemini_key()
    if not key:
        return None
    from google import genai
    return genai.Client(api_key=key)


def health_check(api_key: str | None = None) -> dict:
    """Whether Gemini can actually be used, and which configured models are gone.

    Lists the models the key can see (no quota used), then sends one tiny prompt
    to the lite model. Never raises.
    """
    result = {
        "key_present": False,
        "reachable": False,
        "models": configured_models(),
        "models_missing": [],
        "error": None,
    }
    client = make_client(api_key)
    if client is None:
        result["error"] = "No Gemini API key configured (set GEMINI_KEY)."
        return result
    result["key_present"] = True

    try:
        available = {
            str(m.name).removeprefix("models/") for m in client.models.list()
        }
    except Exception as e:
        result["error"] = f"Listing models failed: {type(e).__name__}: {e}"[:300]
        return result
    result["models_missing"] = sorted(
        {m for m in result["models"].values() if m not in available}
    )

    from google.genai.types import GenerateContentConfig
    try:
        response = client.models.generate_content(
            model=model_lite(),
            contents="Reply with exactly: OK",
            config=GenerateContentConfig(temperature=0.0),
        )
        result["reachable"] = bool(response.text)
        if not result["reachable"]:
            result["error"] = "Gemini returned an empty reply."
    except Exception as e:
        result["error"] = f"Test call failed: {type(e).__name__}: {e}"[:300]
    return result
