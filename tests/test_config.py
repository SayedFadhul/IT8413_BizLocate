"""Tests for F10 settings and credential handling (app/config.py). No API key is needed."""
import pytest

from app import config
from app.config import get_settings


def test_v1_settings_match_the_proposal():
    s = config.get_settings("v1")
    assert s.version == "v1"
    assert s.model == "gemini-3.1-flash-lite" and s.temperature == 1.0
    assert s.max_generation_calls == 3


def changed(a, b) -> set:
    """The settings that differ between two versions (the version label left out)."""
    return {k for k, v in b.as_dict().items() if a.as_dict()[k] != v} - {"version"}


def test_v2_changes_exactly_one_setting(monkeypatch):
    monkeypatch.setattr(config, "V2_CHANGE", {"temperature": 0.5})
    v1, v2 = config.get_settings("v1"), config.get_settings("v2")
    assert changed(v1, v2) == {"temperature"} and v2.version == "v2"
    assert config.describe_change("v2").startswith("temperature: 1.0 → 0.5")


def test_the_chosen_versions_each_change_one_setting_of_the_one_before():
    v1, v2, v3, v4 = (config.get_settings(v) for v in ("v1", "v2", "v3", "v4"))
    assert changed(v1, v2) == {"check_rule"} and v1.check_rule is False and v2.check_rule is True
    assert changed(v2, v3) == {"thinking_level"} and (v2.thinking_level, v3.thinking_level) == ("default", "low")
    assert v3.check_rule is True and v1.top_k == v2.top_k == v3.top_k
    assert config.describe_change("v3").startswith("thinking_level: default → low")
    assert changed(v3, v4) == {"area_note_in_description"}
    assert v3.area_note_in_description is True and v4.area_note_in_description is False
    assert v4.thinking_level == "low" and v4.check_rule is True
    assert config.describe_change("v4").startswith("area_note_in_description: True → False")
    assert config.ready_versions() == ["v1", "v2", "v3", "v4"]


def test_a_version_not_chosen_yet_is_refused(monkeypatch):
    monkeypatch.setattr(config, "V4_CHANGE", {})
    assert config.ready_versions() == ["v1", "v2", "v3"]
    with pytest.raises(ValueError, match="not chosen yet"):
        config.get_settings("v4")


def test_v2_with_two_changes_is_refused(monkeypatch):
    monkeypatch.setattr(config, "V2_CHANGE", {"top_k": 10, "temperature": 0.5})
    with pytest.raises(ValueError):
        config.get_settings("v2")
    with pytest.raises(ValueError):                          # every later version builds on v2
        config.get_settings("v3")


def test_unknown_setting_or_version_is_refused(monkeypatch):
    monkeypatch.setattr(config, "V2_CHANGE", {"no_such_setting": 1})
    with pytest.raises(ValueError):
        config.get_settings("v2")
    with pytest.raises(ValueError):
        config.get_settings("v9")


def test_api_key_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-value-not-a-key")
    assert config.get_api_key() == "test-value-not-a-key"


def test_cost_uses_the_spreadsheet_prices():
    # 1M input tokens at $0.25 + 1M output tokens at $1.50
    assert config.cost_usd(1_000_000, 1_000_000) == pytest.approx(1.75)
    assert config.cost_usd(0, 0, 1_000_000) == pytest.approx(config.PRICE_EMBED_PER_M)
    assert config.cost_usd(1_000_000, 1_000_000, model=get_settings("v1").model) == pytest.approx(1.75)


def test_a_backup_answer_is_priced_as_the_backup_model():
    # 1M input tokens at $0.30 + 1M output tokens at $2.50 (gemini-3.5-flash-lite)
    backup = get_settings("v1").fallback_model
    assert config.cost_usd(1_000_000, 1_000_000, model=backup) == pytest.approx(2.80)
