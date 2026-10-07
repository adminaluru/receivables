"""Provider-agnostic chat-model factory — the ONLY place that knows which vendor is in use.

Switching vendors = change LLM_PROVIDER / LLM_MODEL in .env and install that provider's
package (see requirements.txt). No agent or route code changes.

    LLM_PROVIDER      example LLM_MODEL                         package
    ollama            qwen2.5vl:7b  (or qwen2.5vl:3b)            langchain-ollama
    google_genai      a free-tier Gemini Flash model id         langchain-google-genai
    anthropic         a current Claude model id                 langchain-anthropic
    bedrock_converse  a Bedrock vision model id                 langchain-aws
    openai            a vision-capable GPT model id             langchain-openai

All models used here must accept images (vision).
"""
import logging
from functools import lru_cache
from typing import Any

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from app.config import get_settings

logger = logging.getLogger(__name__)

SUPPORTED_PROVIDERS = {"ollama", "google_genai", "anthropic", "bedrock_converse", "openai"}


def _provider_kwargs(provider: str) -> dict[str, Any]:
    """Timeouts/retries are named differently per vendor; normalise them here."""
    s = get_settings()
    if provider == "ollama":
        return {
            "base_url": s.ollama_base_url,
            "num_ctx": 8192,  # images consume many tokens; the 2048 default truncates them
            "client_kwargs": {"timeout": s.llm_timeout_seconds},
        }
    if provider == "bedrock_converse":
        # Bedrock uses boto3; region/credentials come from the standard AWS env/config.
        from botocore.config import Config  # imported lazily: only needed for Bedrock

        return {"config": Config(read_timeout=s.llm_timeout_seconds, retries={"max_attempts": s.llm_max_retries + 1})}
    # google_genai, anthropic, openai all accept these names
    return {"timeout": s.llm_timeout_seconds, "max_retries": s.llm_max_retries}


@lru_cache(maxsize=4)
def get_chat_model(model: str | None = None) -> BaseChatModel:
    """Build (once, then cache) a chat model for the configured provider."""
    s = get_settings()
    provider = s.llm_provider
    if provider not in SUPPORTED_PROVIDERS:
        raise ValueError(f"Unsupported LLM_PROVIDER '{provider}'. Choose one of {sorted(SUPPORTED_PROVIDERS)} or 'mock'.")
    model_name = model or s.llm_model
    logger.info("Initialising chat model provider=%s model=%s", provider, model_name)
    return init_chat_model(
        model_name,
        model_provider=provider,
        temperature=s.llm_temperature,
        **_provider_kwargs(provider),
    )
