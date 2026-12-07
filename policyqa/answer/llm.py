"""Model wrapper: Gemini by default, the local Ollama model as the backup.

Every call asks for structured output, so the reply is always a parsed Pydantic object,
never free text. Temperature is 0 so answers can be reproduced.
"""
import logging
import time

from pydantic import BaseModel

from policyqa import config

log = logging.getLogger(__name__)

# The local backup model. config.LOCAL_LLM (Person 4's file) wins if it exists.
LOCAL_LLM = getattr(config, "LOCAL_LLM", "qwen2.5:3b")


class ModelUnavailable(Exception):
    """Neither Gemini nor the local model gave a usable reply."""


def _gemini():
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(
        model=config.GEMINI_MODEL,
        temperature=0,
        google_api_key=config.GEMINI_API_KEY,
        max_retries=0,  # we retry once ourselves, then fall back
    )


def _ollama():
    from langchain_ollama import ChatOllama

    return ChatOllama(model=LOCAL_LLM, temperature=0)


def gemini_enabled() -> bool:
    return bool(config.GEMINI_API_KEY and config.GEMINI_MODEL) and not config.USE_LOCAL_MODELS


def call_structured(schema: type[BaseModel], messages: list) -> tuple[BaseModel, str]:
    """Send messages, get back an instance of schema plus the name of the model that answered.

    Gemini is tried twice. If both tries fail, or local models are forced, Ollama answers.
    Raises ModelUnavailable if no model gives a parsable reply.
    """
    if gemini_enabled():
        for attempt in (1, 2):
            try:
                reply = _gemini().with_structured_output(schema).invoke(messages)
                if reply is not None:
                    return reply, f"gemini:{config.GEMINI_MODEL}"
                log.warning("Gemini reply could not be parsed (attempt %d)", attempt)
            except Exception as error:
                # Log only the error type, so an API key in an error message never reaches the logs.
                log.warning("Gemini call failed (attempt %d): %s", attempt, type(error).__name__)
            if attempt == 1:
                time.sleep(1)

    try:
        reply = _ollama().with_structured_output(schema).invoke(messages)
    except Exception as error:
        raise ModelUnavailable(f"Local model failed: {type(error).__name__}") from error
    if reply is None:
        raise ModelUnavailable("Local model reply could not be parsed")
    return reply, f"ollama:{LOCAL_LLM}"
