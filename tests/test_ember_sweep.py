"""Muse Ember 1.1 sweep: approval gate, levels, Standard-mode protocol, pin and budget stop."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/cii-v4-board"))
spec = importlib.util.spec_from_file_location(
    "ember_sweep", ROOT / "scripts/cii-v4-board/run_ember_sweep.py"
)
sweep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sweep)


def test_login_is_the_default_and_takes_no_spend_flags(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(sweep, "run", lambda *a: called.append(a))
    for extra in (["--budget", "10"], ["--accept-api-spend"]):
        with pytest.raises(SystemExit):
            sweep.main(["--out", str(tmp_path), *extra])
    assert not called
    sweep.main(["--out", str(tmp_path)])
    assert called[0][1:] == (sweep.LEVELS, "login", None)


def test_api_spend_needs_explicit_approval_and_a_budget(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(sweep, "run", lambda *a: called.append(a))
    api = ["--billing", "api", "--out", str(tmp_path)]
    for extra in ([], ["--budget", "10"], ["--accept-api-spend"]):
        with pytest.raises(SystemExit):
            sweep.main([*api, *extra])
    assert not called
    sweep.main([*api, "--budget", "10", "--accept-api-spend"])
    assert called[0][1:] == (sweep.LEVELS, "api", 10.0)


def test_levels_are_low_to_max_and_ultra_is_refused(tmp_path):
    assert sweep.LEVELS == ["low", "medium", "high", "extra-high", "max"]
    for bad in ("ultra", "minimal"):
        with pytest.raises(SystemExit):
            sweep.main(["--efforts", bad, "--out", str(tmp_path)])


def test_protocol_is_standard_mode_on_the_pinned_release(tmp_path, monkeypatch):
    settings = tmp_path / "settings.json"
    settings.write_text('{"plugins": {"skill-reminder": {"enabled": false}}}')
    monkeypatch.setattr(sweep, "MUSE_SETTINGS", settings)
    api = sweep.build_protocol(sweep.VERSION, {"t": "h"}, {"t": 1}, billing="api")
    assert api["model"] == "muse-code:muse-ember-1.1-api" and "API key" in api["boundary"]
    protocol = sweep.build_protocol(sweep.VERSION, {"t": "h"}, {"t": 1})
    assert protocol["model"] == "muse-code:muse-ember-1.1"
    assert "subscription" in protocol["billing"] and "API key" not in protocol["boundary"]
    assert protocol["cli_model"] == "muse-ember-1.1" and protocol["contributor_mode"] == "off"
    assert protocol["pricing_tier"] == "standard" and protocol["concurrency"] == 1
    assert protocol["harness_version"].startswith("Muse Code 1.4.28")
    assert protocol["binary_sha256"] == sweep.BINARY_SHA256 and len(sweep.BINARY_SHA256) == 64
    assert protocol["muse_settings_plugins"] == {"skill-reminder": {"enabled": False}}
    assert protocol["muse_settings_sha256"] == hashlib.sha256(settings.read_bytes()).hexdigest()
    assert set(protocol["source_hashes"]) == set(sweep.SOURCES)
    assert set(protocol["excluded_efforts"]) == {"minimal", "ultra"}
    # Muse Code 1.4.28 runs its observers on the main model, so any call on
    # another model fails the run instead of being counted.
    assert protocol["reminder_observer_models"] == []


def test_binary_pin_is_exported_for_the_adapter(tmp_path, monkeypatch):
    binary = tmp_path / "muse-bin"
    binary.write_bytes(b"\xcf\xfa\xed\xfe binary")
    binary.chmod(0o755)
    monkeypatch.setattr(sweep, "BINARY", binary)
    monkeypatch.setattr(sweep, "BINARY_SHA256", hashlib.sha256(binary.read_bytes()).hexdigest())
    for name in ("VULCANBENCH_MUSE_BINARY", "VULCANBENCH_MUSE_SHA256"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("VULCANBENCH_MUSE_REMINDER_MODELS", "muse-spark-1.3")
    path, digest = sweep.configure_binary()
    assert path == binary.resolve() and digest == sweep.BINARY_SHA256
    assert sweep.os.environ["VULCANBENCH_MUSE_REMINDER_MODELS"] == ""


def test_spend_reads_metered_receipts(tmp_path):
    for level, task, usd in (("low", "a", 0.25), ("low", "b", None), ("max", "a", 1.5)):
        run = tmp_path / level / f"{task}-1"
        run.mkdir(parents=True)
        (run / "summary.json").write_text(json.dumps({"economics": {"marginal_cash_usd": usd}}))
    assert sweep.spend(tmp_path, "low") == {"tasks": 2, "usd": 0.25}
    assert sweep.spend(tmp_path) == {"tasks": 3, "usd": 1.75}


def test_refuses_beside_another_sweep(tmp_path, monkeypatch):
    monkeypatch.setattr(sweep, "other_sweep_active", lambda: ["4242"])
    monkeypatch.setattr(sweep, "ROOT", tmp_path)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(AssertionError, match="sweeps stay serial"):
        sweep.run(tmp_path / "out", ["low"])


def test_api_billing_refuses_without_an_api_key(tmp_path, monkeypatch):
    monkeypatch.setattr(sweep, "other_sweep_active", list)
    monkeypatch.setattr(sweep, "ROOT", tmp_path)
    monkeypatch.chdir(tmp_path)
    for name in sweep.API_KEY_ENVS:
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(AssertionError, match="No Meta Model API key"):
        sweep.run(tmp_path / "out", ["low"], "api", 10.0)
