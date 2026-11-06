"""Tests for the `wable run` command's client-side wiring.

The execution pipeline (lithops, splitting, upload) is stubbed; these pin
the contract between CLI flags and the config handed to run_command.
"""

import typer.testing

import wable.config
import wable.core.runtime as runtime_mod
from wable import cli


def _stub_run_pipeline(monkeypatch, tmp_path, cfg):
    monkeypatch.setattr(wable.config, "WABLE_DIR", tmp_path)
    monkeypatch.setattr(wable.config, "STATE_FILE", tmp_path / "state.json")
    wable.config.save_state(
        {"provider": "aws", "region": "us-east-1", "bucket_name": "wable-test"}, "aws"
    )

    class FakeProvider:
        def lithops_config(self, state):
            return cfg

    monkeypatch.setattr(
        cli, "_get_provider_config", lambda state, name="gcp": (FakeProvider(), cfg)
    )
    monkeypatch.setattr(runtime_mod, "ensure_runtime_deployed", lambda config: True)
    monkeypatch.setattr(cli, "split_file", lambda f, n: [b"example.com\nother.com\n"])

    seen = {}

    def fake_run_command(**kwargs):
        seen.update(kwargs)

    monkeypatch.setattr(cli, "run_command", fake_run_command)
    return seen


def test_run_workers_flag_sets_max_workers(monkeypatch, tmp_path):
    """-w/--workers was declared and documented but never read; it must reach
    the lithops config as max_workers instead of being a silent no-op."""
    cfg = {"lithops": {"backend": "aws_lambda"}, "aws_lambda": {}}
    seen = _stub_run_pipeline(monkeypatch, tmp_path, cfg)
    inp = tmp_path / "input.txt"
    inp.write_text("example.com\n")

    runner = typer.testing.CliRunner()
    result = runner.invoke(
        cli.app, ["run", "--aws", "-c", "httpx -l {INPUT}", "-i", str(inp), "-w", "50"]
    )

    assert result.exit_code == 0, result.output
    assert seen["config"]["aws_lambda"]["max_workers"] == 50


def test_run_max_workers_still_works(monkeypatch, tmp_path):
    cfg = {"lithops": {"backend": "aws_lambda"}, "aws_lambda": {}}
    seen = _stub_run_pipeline(monkeypatch, tmp_path, cfg)
    inp = tmp_path / "input.txt"
    inp.write_text("example.com\n")

    runner = typer.testing.CliRunner()
    result = runner.invoke(
        cli.app,
        [
            "run",
            "--aws",
            "-c",
            "httpx -l {INPUT}",
            "-i",
            str(inp),
            "--max-workers",
            "30",
        ],
    )

    assert result.exit_code == 0, result.output
    assert seen["config"]["aws_lambda"]["max_workers"] == 30


def test_run_without_worker_cap_leaves_config_untouched(monkeypatch, tmp_path):
    cfg = {"lithops": {"backend": "aws_lambda"}, "aws_lambda": {}}
    seen = _stub_run_pipeline(monkeypatch, tmp_path, cfg)
    inp = tmp_path / "input.txt"
    inp.write_text("example.com\n")

    runner = typer.testing.CliRunner()
    result = runner.invoke(
        cli.app, ["run", "--aws", "-c", "httpx -l {INPUT}", "-i", str(inp)]
    )

    assert result.exit_code == 0, result.output
    assert "max_workers" not in seen["config"]["aws_lambda"]
