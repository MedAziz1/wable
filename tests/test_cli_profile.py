"""CLI-level tests for the AWS ``--profile`` option on ``wable init``.

The profile must flow into the saved state, and ``--profile`` combined with
the GCP provider must fail fast with a clear error.
"""

import json

import typer.testing

import wable.config
from wable import cli


class FakeAWSProvider:
    def __init__(self):
        self.init_calls = []

    def init(self, project_id, region, bucket_name, profile=None):
        self.init_calls.append(
            {
                "project_id": project_id,
                "region": region,
                "bucket_name": bucket_name,
                "profile": profile,
            }
        )
        state = {
            "provider": "aws",
            "region": region or "us-east-1",
            "bucket_name": bucket_name,
            "credentials_path": "/tmp/fake",
        }
        if profile:
            state["aws_profile"] = profile
        return state

    def lithops_config(self, state):
        return {"lithops": {"backend": "aws_lambda"}}


def _run_init(monkeypatch, tmp_path, argv):
    # WABLE_DIR drives config paths resolved at call time; STATE_FILE is bound
    # at import time, so both must be patched for save_state isolation.
    monkeypatch.setattr(wable.config, "WABLE_DIR", tmp_path)
    monkeypatch.setattr(wable.config, "STATE_FILE", tmp_path / "state.json")
    fake = FakeAWSProvider()
    monkeypatch.setattr(cli, "_load_provider", lambda name: fake)

    runner = typer.testing.CliRunner()
    result = runner.invoke(cli.app, argv)
    return result, fake


def test_init_profile_persists_to_state(monkeypatch, tmp_path):
    result, fake = _run_init(
        monkeypatch,
        tmp_path,
        [
            "init",
            "--aws",
            "--id",
            "123456789012",
            "--bucket",
            "wable-cli-test",
            "--profile",
            "work",
        ],
    )

    assert result.exit_code == 0, result.output
    assert fake.init_calls[0]["profile"] == "work"
    assert "work" in result.output  # echoed in the init summary

    saved = json.loads((tmp_path / "state.json").read_text())
    assert saved["aws"]["aws_profile"] == "work"
    # Lithops config embeds runner credentials: must be owner-only.
    assert (tmp_path / "lithops-aws.yaml").stat().st_mode & 0o777 == 0o600


def test_init_without_profile_leaves_state_unset(monkeypatch, tmp_path):
    result, fake = _run_init(
        monkeypatch,
        tmp_path,
        ["init", "--aws", "--id", "123456789012", "--bucket", "wable-cli-test"],
    )

    assert result.exit_code == 0, result.output
    assert fake.init_calls[0]["profile"] is None

    saved = json.loads((tmp_path / "state.json").read_text())
    assert "aws_profile" not in saved["aws"]


def test_init_rejects_profile_with_gcp(monkeypatch, tmp_path):
    monkeypatch.setattr(wable.config, "WABLE_DIR", tmp_path)
    monkeypatch.setattr(wable.config, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(cli, "_load_provider", lambda name: FakeAWSProvider())

    runner = typer.testing.CliRunner()
    result = runner.invoke(
        cli.app, ["init", "--gcp", "--id", "my-proj", "--profile", "work"]
    )

    assert result.exit_code != 0
    assert "--profile is AWS-only" in result.output


def test_init_help_lists_profile(monkeypatch, tmp_path):
    result, _ = _run_init(monkeypatch, tmp_path, ["init", "--help"])

    assert result.exit_code == 0
    assert "--profile" in result.output


def test_init_aws_without_id_succeeds(monkeypatch, tmp_path):
    """--id is not required for AWS: the provider never uses the account id."""
    result, fake = _run_init(
        monkeypatch, tmp_path, ["init", "--aws", "--bucket", "wable-cli-test"]
    )

    assert result.exit_code == 0, result.output
    assert fake.init_calls[0]["project_id"] is None


def test_init_gcp_without_id_fails(monkeypatch, tmp_path):
    """--id (project ID) stays required for GCP."""
    monkeypatch.setattr(wable.config, "WABLE_DIR", tmp_path)
    monkeypatch.setattr(wable.config, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(cli, "_load_provider", lambda name: FakeAWSProvider())

    runner = typer.testing.CliRunner()
    result = runner.invoke(cli.app, ["init", "--gcp"])

    assert result.exit_code != 0
    assert "--id (GCP project ID) is required" in result.output
