"""Tests for the AWS ``--profile`` support.

Covers the provider layer:
- ``init`` passes ``-var aws_profile=...`` to terraform and persists the
  profile in the returned state dict.
- ``clean`` passes the profile from state to ``terraform destroy``.
- boto3 clients are created through a profile-aware session when a profile
  is recorded, and stay on the default chain otherwise.
"""

import sys
import types

import wable.config
from wable.providers import aws

_TF_OUTPUTS = {
    "region": "us-east-1",
    "bucket_name": "wable-test",
    "execution_role_arn": "arn:aws:iam::123456789012:role/wable-lambda-execution",
    "access_key_id": "AKIATEST",
    "secret_access_key": "secret",
}


def _use_tmp_wable_dir(monkeypatch, tmp_path):
    """Patch WABLE_DIR in both places it is bound (config module for deferred
    imports, aws provider module for its import-time binding), plus STATE_FILE
    which is bound at import time in config."""
    monkeypatch.setattr(wable.config, "WABLE_DIR", tmp_path)
    monkeypatch.setattr(wable.config, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(aws, "WABLE_DIR", tmp_path)
    return tmp_path


def _fake_tf(monkeypatch):
    """Capture terraform argv; each captured entry is the full arg list."""
    calls = []
    monkeypatch.setattr(aws, "_tf", lambda args, cwd: calls.append(args))
    return calls


def _var_pairs(call):
    """Parse '-var key=value' pairs from a captured terraform arg list."""
    pairs = {}
    for i, arg in enumerate(call):
        if arg == "-var":
            key, value = call[i + 1].split("=", 1)
            pairs[key] = value
    return pairs


def test_init_passes_profile_to_terraform_and_state(monkeypatch, tmp_path):
    _use_tmp_wable_dir(monkeypatch, tmp_path)
    calls = _fake_tf(monkeypatch)
    monkeypatch.setattr(aws, "_tf_outputs", lambda cwd: _TF_OUTPUTS)

    state = aws.AWSProvider().init(
        project_id="123456789012",
        region="us-east-1",
        bucket_name="wable-test",
        profile="work",
    )

    apply_call = next(c for c in calls if c[0] == "apply")
    assert _var_pairs(apply_call)["aws_profile"] == "work"
    assert state["aws_profile"] == "work"
    # Runner keys must not be world-readable.
    assert (tmp_path / "aws_credentials.json").stat().st_mode & 0o777 == 0o600


def test_init_without_profile_omits_var_and_state_key(monkeypatch, tmp_path):
    _use_tmp_wable_dir(monkeypatch, tmp_path)
    calls = _fake_tf(monkeypatch)
    monkeypatch.setattr(aws, "_tf_outputs", lambda cwd: _TF_OUTPUTS)

    state = aws.AWSProvider().init(
        project_id="123456789012", region="us-east-1", bucket_name="wable-test"
    )

    apply_call = next(c for c in calls if c[0] == "apply")
    assert "aws_profile" not in _var_pairs(apply_call)
    assert "aws_profile" not in state


def test_clean_passes_profile_to_destroy(monkeypatch, tmp_path):
    _use_tmp_wable_dir(monkeypatch, tmp_path)
    calls = _fake_tf(monkeypatch)
    monkeypatch.setattr(aws.AWSProvider, "_clean_bucket_data", lambda self, state: None)

    state = {
        "region": "us-east-1",
        "bucket_name": "wable-test",
        "aws_profile": "work",
    }
    aws.AWSProvider().clean(state)

    destroy_call = next(c for c in calls if c[0] == "destroy")
    assert _var_pairs(destroy_call)["aws_profile"] == "work"


def test_boto3_client_uses_profile_session_when_set(monkeypatch):
    sessions = []

    class FakeSession:
        def __init__(self, profile_name=None):
            sessions.append(profile_name)
            self.client = lambda service, region_name=None: (
                service,
                region_name,
                "profile-session",
            )

    fake_boto3 = types.ModuleType("boto3")
    fake_boto3.Session = FakeSession
    fake_boto3.client = lambda service, region_name=None: (
        service,
        region_name,
        "default-chain",
    )
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)

    provider = aws.AWSProvider()

    with_profile = provider._boto3_client(
        "s3", {"region": "us-east-1", "aws_profile": "work"}
    )
    assert with_profile == ("s3", "us-east-1", "profile-session")
    assert sessions == ["work"]

    without_profile = provider._boto3_client("ecr", {"region": "eu-west-1"})
    assert without_profile == ("ecr", "eu-west-1", "default-chain")
    assert sessions == ["work"]  # no extra Session created


def test_init_preserves_build_artifacts_from_previous_state(monkeypatch, tmp_path):
    """Re-init (e.g. to change profile) must not orphan the already-built
    image: runtime_image/ecr_repository_name survive."""
    _use_tmp_wable_dir(monkeypatch, tmp_path)
    _fake_tf(monkeypatch)
    monkeypatch.setattr(aws, "_tf_outputs", lambda cwd: _TF_OUTPUTS)
    wable.config.save_state(
        {"runtime_image": "wable:abc123def456", "ecr_repository_name": "wable"}, "aws"
    )

    state = aws.AWSProvider().init(
        project_id="123456789012", region="us-east-1", bucket_name="wable-test"
    )

    assert state["runtime_image"] == "wable:abc123def456"
    assert state["ecr_repository_name"] == "wable"
