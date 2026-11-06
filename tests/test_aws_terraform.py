"""Guard on the AWS Terraform module: wable must provision using inline
policies only.

Some operators hold ``iam:CreateRole``/``iam:CreateUser`` but are denied
``iam:CreatePolicy`` (managed-policy creation is commonly locked down because
editing a shared managed policy can affect other principals). Inline policies
need only ``PutRolePolicy``/``PutUserPolicy`` and avoid the account-global
policy-name collision that made ``CreatePolicy`` fail with
``EntityAlreadyExists`` on partially-provisioned accounts.
"""

from wable.core.utils import get_package_dir


def _main_tf() -> str:
    return (get_package_dir("terraform/aws") / "main.tf").read_text()


def test_no_customer_managed_policy_resources():
    main_tf = _main_tf()
    for resource in (
        "aws_iam_policy",
        "aws_iam_role_policy_attachment",
        "aws_iam_user_policy_attachment",
    ):
        assert f'resource "{resource}"' not in main_tf, (
            f"{resource} requires iam:CreatePolicy/Attach*Policy; "
            "use an inline policy instead"
        )


def test_runtime_permissions_are_inline():
    main_tf = _main_tf()
    assert 'resource "aws_iam_role_policy"' in main_tf
    assert 'resource "aws_iam_user_policy"' in main_tf
    # The Lambda role and the runner user share one policy document.
    assert main_tf.count("local.runtime_policy_doc") == 2
