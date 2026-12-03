"""Representation: the API Gateway IAM policy returned by the authorizer.

The allow policy carries the signed claims as authorizer context. ``groups`` and
``roles`` are JSON arrays encoded as strings because API Gateway authorizer
context values are strings. The deny policy is generic and carries no claims.
"""

from __future__ import annotations

import json
from typing import Any

from rag.authorizer.models import AuthorizedCaller

POLICY_VERSION = "2012-10-17"
INVOKE_ACTION = "execute-api:Invoke"
ANONYMOUS_PRINCIPAL = "anonymous"


def build_allow(caller: AuthorizedCaller, method_arn: str) -> dict[str, Any]:
    """Return an Allow policy scoped to the invoked method ARN."""
    return {
        "principalId": caller.user_id,
        "policyDocument": _policy("Allow", method_arn),
        "context": {
            "userId": caller.user_id,
            "tenant": caller.tenant,
            "groups": _json_array(caller.groups),
            "roles": _json_array(caller.roles),
            "scope": caller.scope,
            "azp": caller.azp,
        },
    }


def build_deny(method_arn: str) -> dict[str, Any]:
    """Return a generic Deny policy; the token and decoder errors are never echoed."""
    return {
        "principalId": ANONYMOUS_PRINCIPAL,
        "policyDocument": _policy("Deny", method_arn or "*"),
    }


def _policy(effect: str, method_arn: str) -> dict[str, Any]:
    return {
        "Version": POLICY_VERSION,
        "Statement": [
            {
                "Action": INVOKE_ACTION,
                "Effect": effect,
                "Resource": method_arn,
            }
        ],
    }


def _json_array(values: tuple[str, ...]) -> str:
    return json.dumps(list(values), separators=(",", ":"))
