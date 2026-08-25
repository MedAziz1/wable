"""Tests for the stable Terraform working directory used by providers.

Terraform state must live under WABLE_DIR (~/.wable), not inside the
installed package, so that `wable clean` can find the state created by
`wable init` even after the package is reinstalled or upgraded.
"""

import wable.config
import wable.core.utils as utils


def _use_tmp_wable_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(wable.config, "WABLE_DIR", tmp_path)
    return tmp_path


def test_workdir_copies_module_files(monkeypatch, tmp_path):
    wable_dir = _use_tmp_wable_dir(monkeypatch, tmp_path)

    workdir = utils.terraform_workdir("aws")

    assert workdir == wable_dir / "terraform" / "aws"
    assert (workdir / "main.tf").exists()
    assert (workdir / "variables.tf").exists()
    assert (workdir / "outputs.tf").exists()
    # State and plugin cache from the package dir must not leak in
    assert not (workdir / ".terraform").exists()


def test_workdir_never_overwrites_existing_state(monkeypatch, tmp_path):
    wable_dir = _use_tmp_wable_dir(monkeypatch, tmp_path)
    workdir = wable_dir / "terraform" / "aws"
    workdir.mkdir(parents=True)
    state = workdir / "terraform.tfstate"
    state.write_text('{"sentinel": true}')

    assert utils.terraform_workdir("aws") == workdir
    assert state.read_text() == '{"sentinel": true}'


def test_workdir_migrates_legacy_package_state(monkeypatch, tmp_path):
    """Older versions wrote terraform.tfstate into the package dir; a fresh
    workdir should adopt it so `wable clean` can still destroy those
    resources."""
    _use_tmp_wable_dir(monkeypatch, tmp_path)
    pkg_dir = tmp_path / "pkg" / "terraform" / "aws"
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "main.tf").write_text("terraform {}")
    (pkg_dir / "terraform.tfstate").write_text('{"legacy": true}')
    monkeypatch.setattr(utils, "get_package_dir", lambda subdir: pkg_dir)

    workdir = utils.terraform_workdir("aws")

    assert (workdir / "terraform.tfstate").read_text() == '{"legacy": true}'


def test_clean_initializes_terraform_before_destroy(monkeypatch, tmp_path):
    """Regression: `wable clean` ran `terraform destroy` without `init`,
    which fails in a fresh workdir with 'Inconsistent dependency lock file'."""
    import sys
    import types

    import wable.providers.aws as aws

    _use_tmp_wable_dir(monkeypatch, tmp_path)

    tf_calls = []
    monkeypatch.setattr(aws, "_tf", lambda args, cwd: tf_calls.append(args[0]))

    fake_boto3 = types.ModuleType("boto3")
    fake_boto3.client = lambda *a, **k: None
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)
    monkeypatch.setattr(aws.AWSProvider, "_clean_bucket_data", lambda self, state: None)

    state = {"region": "us-east-1", "bucket_name": "wable-test"}
    aws.AWSProvider().clean(state)

    assert tf_calls == ["init", "destroy"]
