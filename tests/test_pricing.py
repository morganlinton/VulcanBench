"""Tests for per-model pricing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness import pricing


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    pricing.reset_cache()


def test_known_model_cost() -> None:
    # gpt-4o: input 2.50/1M, output 10.00/1M -> 1000*2.5/1e6 + 500*10/1e6
    assert pricing.cost_usd("openai:gpt-4o", 1000, 500) == 0.0075


def test_gpt_56_sol_cost_uses_cached_input_rate() -> None:
    # 1M total input, 800K cache reads: 200K*$4 + 800K*$0.40 + 100K*$20 (list of 2026-09-11).
    assert (
        pricing.cost_usd(
            "openai:gpt-5.6-sol",
            1_000_000,
            100_000,
            cached_input_tokens=800_000,
        )
        == 3.12
    )
    assert pricing.has_cached_input_price("codex:gpt-5.6-sol") is True


def test_cached_count_is_clamped_to_total_input() -> None:
    assert pricing.cost_usd("openai:gpt-5.6-sol", 100, 0, cached_input_tokens=1_000) == 0.00004


def test_unknown_model_is_none() -> None:
    assert pricing.cost_usd("openai:does-not-exist-9000", 1000, 500) is None
    assert pricing.is_priced("foo:bar") is False


def test_mock_is_free() -> None:
    assert pricing.cost_usd("mock:synthetic", 1_000_000, 1_000_000) == 0.0
    assert pricing.is_priced("mock:anything") is True


def test_env_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    override = tmp_path / "prices.json"
    override.write_text(json.dumps({"custom:model": {"input": 1.0, "output": 2.0}}))
    monkeypatch.setenv("VULCANBENCH_PRICING", str(override))
    pricing.reset_cache()
    # 1M input @ $1 + 1M output @ $2 = $3
    assert pricing.cost_usd("custom:model", 1_000_000, 1_000_000) == 3.0


def test_env_override_merges_fields_into_builtin_rate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    override = tmp_path / "prices.json"
    override.write_text(json.dumps({"openai:gpt-5.6-sol": {"input": 6.0}}))
    monkeypatch.setenv("VULCANBENCH_PRICING", str(override))
    pricing.reset_cache()
    # The local input override must not erase the official cached-input field.
    assert (
        pricing.cost_usd("openai:gpt-5.6-sol", 1_000_000, 0, cached_input_tokens=1_000_000) == 0.4
    )


def test_provider_prefix_fallback() -> None:
    # mock: prefix matches any mock model even without an exact entry.
    assert pricing.cost_usd("mock:whatever", 100, 100) == 0.0


def test_zai_glm_priced() -> None:
    assert pricing.is_priced("zai:glm-5.2")
    assert pricing.cost_usd("zai:glm-5.2", 1_000_000, 1_000_000) == 5.80
    # GLM 5.3: input 1.40/1M, output 4.40/1M -> 5.80 (same headline as 5.2).
    assert pricing.is_priced("zai:glm-5.3")
    assert pricing.cost_usd("zai:glm-5.3", 1_000_000, 1_000_000) == 5.80


def test_kimi_k3_priced() -> None:
    # Moonshot list price: input 3.00/1M (cache miss), output 15.00/1M -> 18.00.
    assert pricing.is_priced("kimi:kimi-k3")
    assert pricing.cost_usd("kimi:kimi-k3", 1_000_000, 1_000_000) == 18.0


def test_qwen_plus_priced() -> None:
    # DashScope intl list (≤256K): input 0.40/1M, output 1.60/1M -> 2.00.
    assert pricing.is_priced("qwen:qwen3.7-plus")
    assert pricing.cost_usd("qwen:qwen3.7-plus", 1_000_000, 1_000_000) == 2.0


def test_deepseek_v4_flash_priced() -> None:
    # Public-beta list: input 0.14/1M, output 0.28/1M -> 1M+1M = 0.42.
    assert pricing.is_priced("deepseek:deepseek-v4-flash")
    assert pricing.cost_usd("deepseek:deepseek-v4-flash", 1_000_000, 1_000_000) == 0.42


def test_grok_46_priced_with_cached_input() -> None:
    # 1M in + 1M out at the <200K tier: $2 + $6.
    assert pricing.cost_usd("xai:grok-4.6", 1_000_000, 1_000_000) == 8.00
    # Cache reads bill at $0.50/M.
    assert pricing.cost_usd("xai:grok-4.6", 1_000_000, 0, cached_input_tokens=1_000_000) == 0.50


def test_ollama_local_runs_are_free_not_unknown() -> None:
    # $0 (a real, known cost), not None (cost unknown), which would exclude
    # local runs from cost reporting entirely.
    assert pricing.cost_usd("ollama:muse-glimmer:30b", 1_000_000, 1_000_000) == 0.0
    assert pricing.is_priced("ollama:muse-glimmer:30b")


def test_muse_spark_12_tiers_priced() -> None:
    assert pricing.cost_usd("meta:muse-spark-1.2", 1_000_000, 1_000_000) == 5.50
    assert pricing.cost_usd("meta:muse-spark-1.2-contributor", 1_000_000, 1_000_000) == 0.30


def test_muse_spark_13_contributor_cache_aware_subscription_estimate() -> None:
    assert pricing.cost_usd("muse-code:muse-spark-1.3-contributor", 1_000_000, 1_000_000) == 0.30
    assert (
        pricing.cost_usd(
            "muse-code:muse-spark-1.3-contributor",
            1_000_000,
            1_000_000,
            cached_input_tokens=1_000_000,
        )
        == 0.202
    )


def test_anthropic_frontier_models_priced() -> None:
    # Sonnet 5 standard pricing: input 3.00/1M, output 15.00/1M -> 1M+1M = 18.00.
    assert pricing.is_priced("anthropic:claude-sonnet-5")
    assert pricing.cost_usd("anthropic:claude-sonnet-5", 1_000_000, 1_000_000) == 18.0
    # Opus 4.8: input 5.00/1M, output 25.00/1M -> 30.00. Both are needed for the
    # effort-sweep cost/Pareto axis; an unpriced model silently yields cost=None.
    assert pricing.cost_usd("anthropic:claude-opus-4-8", 1_000_000, 1_000_000) == 30.0
    # Opus 5: input 5.00/1M, output 25.00/1M -> 30.00 (Report No. 10 pricing).
    assert pricing.is_priced("anthropic:claude-opus-5")
    assert pricing.cost_usd("anthropic:claude-opus-5", 1_000_000, 1_000_000) == 30.0
    # Fable 5: input 10.00/1M, output 50.00/1M -> 60.00.
    assert pricing.is_priced("anthropic:claude-fable-5")
    assert pricing.cost_usd("anthropic:claude-fable-5", 1_000_000, 1_000_000) == 60.0


def test_muse_wonder_prices_and_unpriced_full() -> None:
    # 1M uncached input + 1M cached input + 1M output at Wonder Standard list rates.
    assert (
        pricing.cost_usd(
            "meta:muse-wonder-1.0", 2_000_000, 1_000_000, cached_input_tokens=1_000_000
        )
        == 24.2
    )
    # Contributor has no published Wonder rate; the estimate uses the Standard one.
    assert pricing.cost_usd("muse-code:muse-wonder-1.0-contributor", 1_000_000, 0) == 4.0
    # Wonder Full has no API price, so no API-equivalent number is invented.
    assert pricing.cost_usd("muse-code:muse-wonder-full-1.0-contributor", 1_000_000, 0) is None


def test_muse_ember_11_prices_one_rate_at_any_length() -> None:
    # 1M uncached input + 1M cached input + 1M output at Ember 1.1 Standard list rates.
    for spec in ("meta:muse-ember-1.1", "muse-code:muse-ember-1.1-api"):
        assert pricing.cost_usd(
            spec, 2_000_000, 1_000_000, cached_input_tokens=1_000_000
        ) == pytest.approx(0.422)


def test_gpt_63_astra_priced_like_gpt_62_astra() -> None:
    # 1M uncached input + 1M cached input + 1M output at GPT-6.3 Astra list rates
    # ($8.00, $0.40, $40.00; checked 2026-12-14), the same as GPT-6.2 Astra.
    for spec in ("openai:gpt-6.3-astra", "codex:gpt-6.3-astra"):
        assert pricing.cost_usd(
            spec, 2_000_000, 1_000_000, cached_input_tokens=1_000_000
        ) == pytest.approx(48.4)
    assert pricing.cost_usd(
        "openai:gpt-6.3-astra", 2_000_000, 1_000_000, cached_input_tokens=1_000_000
    ) == pricing.cost_usd(
        "openai:gpt-6.2-astra", 2_000_000, 1_000_000, cached_input_tokens=1_000_000
    )
