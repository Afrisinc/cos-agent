"""Provider selection and provider-aware sessions."""

from __future__ import annotations

from pathlib import Path

import pytest

from cos_agent.config import Settings
from cos_agent.core.llm import build_provider, resolve_provider_name
from cos_agent.core.llm.factory import ProviderConfigError
from cos_agent.storage.db import Database
from cos_agent.storage.repositories import SessionRepository


@pytest.fixture(autouse=True)
def no_credentials(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_FEDERATION_RULE_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "empty-config"))  # no ant profile


def test_auto_prefers_claude(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert resolve_provider_name(settings) == "claude"


def test_auto_falls_back_to_openai(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert resolve_provider_name(settings) == "openai"


def test_auto_detects_ant_profile(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, tmp_path: Path
) -> None:
    profile = tmp_path / "cfg" / "anthropic"
    profile.mkdir(parents=True)
    (profile / "profile.json").write_text("{}")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert resolve_provider_name(settings) == "claude"


def test_no_credentials_is_a_clear_error(settings: Settings) -> None:
    with pytest.raises(ProviderConfigError, match="No model credentials"):
        resolve_provider_name(settings)


def test_explicit_choice_wins(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    forced = settings.model_copy(update={"llm_provider": "openai"})
    assert resolve_provider_name(forced) == "openai"


def test_openai_requires_model(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    with pytest.raises(ProviderConfigError, match="COS_OPENAI_MODEL"):
        build_provider(settings)
    provider = build_provider(settings.model_copy(update={"openai_model": "some-model"}))
    assert provider.name == "openai"


async def test_switching_provider_starts_fresh_session(db: Database) -> None:
    repo = SessionRepository(db)
    claude_session = await repo.get_active("telegram", "1", "claude", 30, 6)
    await repo.save_turn(claude_session.id, [{"role": "user", "content": "hi"}])

    same = await repo.get_active("telegram", "1", "claude", 30, 6)
    assert same.id == claude_session.id

    switched = await repo.get_active("telegram", "1", "openai", 30, 6)
    assert switched.id != claude_session.id and switched.messages == []
    assert switched.provider == "openai"


def test_empty_env_values_mean_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COS_TELEGRAM_OWNER_CHAT_ID", "")
    monkeypatch.setenv("COS_OPENAI_PRICE_INPUT", "")
    monkeypatch.setenv("COS_GITHUB_TOKEN", "")
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.telegram_owner_chat_id is None
    assert s.openai_price_input is None
    assert s.github_token is None
