"""Choose and build the model provider from settings and available credentials."""

from __future__ import annotations

import os
from pathlib import Path

from cos_agent.config import Settings
from cos_agent.core.llm.base import LLMProvider
from cos_agent.core.llm.claude import ClaudeProvider
from cos_agent.core.llm.openai_chat import OpenAIProvider

_CLAUDE_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_FEDERATION_RULE_ID")


class ProviderConfigError(RuntimeError):
    pass


def claude_configured() -> bool:
    """True if the Anthropic SDK will find credentials: an env var or an `ant auth login`
    profile on disk."""
    if any(os.environ.get(name) for name in _CLAUDE_ENV):
        return True
    profile_dir = Path(os.environ.get("XDG_CONFIG_HOME", "~/.config")).expanduser() / "anthropic"
    return profile_dir.is_dir() and any(profile_dir.iterdir())


def openai_configured() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY"))


def resolve_provider_name(settings: Settings) -> str:
    """`auto` prefers Claude and falls back to OpenAI only when Claude has no credentials."""
    choice = settings.llm_provider
    if choice != "auto":
        return choice
    if claude_configured():
        return "claude"
    if openai_configured():
        return "openai"
    raise ProviderConfigError(
        "No model credentials found. Set ANTHROPIC_API_KEY (or run `ant auth login`), "
        "or set OPENAI_API_KEY and COS_OPENAI_MODEL."
    )


def build_provider(settings: Settings) -> LLMProvider:
    name = resolve_provider_name(settings)

    if name == "claude":
        import anthropic

        # Zero-arg client: ANTHROPIC_API_KEY, or an `ant auth login` profile locally.
        return ClaudeProvider(
            client=anthropic.AsyncAnthropic(max_retries=3),
            model=settings.model,
            effort=settings.effort,
            max_tokens=settings.max_tokens,
            refusal_fallback=settings.refusal_fallback,
        )

    if not settings.openai_model:
        raise ProviderConfigError("Set COS_OPENAI_MODEL to the OpenAI model to use.")
    try:
        import openai
    except ImportError as exc:
        raise ProviderConfigError(
            "OpenAI support isn't installed: pip install 'cos-agent[openai]'"
        ) from exc
    return OpenAIProvider(
        client=openai.AsyncOpenAI(max_retries=3),
        model=settings.openai_model,
        max_tokens=settings.max_tokens,
        reasoning_effort=settings.openai_reasoning_effort,
    )
