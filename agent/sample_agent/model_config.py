"""Model selection shared by the sample agent's environment configuration."""

import os
from collections.abc import Mapping

from langchain_openai import ChatOpenAI

OLLAMA_DEFAULT_BASE_URL = "http://127.0.0.1:11434/v1"


def create_chat_model(environ: Mapping[str, str] | None = None) -> ChatOpenAI:
    """Use Ollama when configured; otherwise keep the sample's OpenAI default."""
    settings = os.environ if environ is None else environ
    ollama_model = settings.get("OLLAMA_MODEL")
    if ollama_model:
        return ChatOpenAI(
            model=ollama_model,
            base_url=settings.get("OLLAMA_BASE_URL") or OLLAMA_DEFAULT_BASE_URL,
            api_key="ollama",
        )
    return ChatOpenAI(model="gpt-4o", api_key=settings.get("OPENAI_API_KEY"))
