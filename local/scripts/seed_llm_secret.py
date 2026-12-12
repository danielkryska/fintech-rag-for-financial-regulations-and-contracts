"""Write the local LLM API key into the MiniStack secret.

The secret container is created by Terraform with no value, so the key never
enters Terraform state. ``make llm-secret`` passes the value from ``.env.local``.
"""

from __future__ import annotations

import json
import os
import sys

DEFAULT_PATH = "rag/local/llm/api-key"


def main() -> int:
    api_key = os.environ.get("LLM_API_KEY", "")
    if not api_key:
        print("seed_llm_secret: LLM_API_KEY is not set", file=sys.stderr)
        return 1

    import boto3  # noqa: PLC0415 - script-only dependency

    kwargs: dict[str, object] = {"region_name": os.environ.get("AWS_REGION", "eu-central-1")}
    endpoint = os.environ.get("AWS_ENDPOINT_URL")
    if endpoint:
        kwargs["endpoint_url"] = endpoint
    client = boto3.client("secretsmanager", **kwargs)
    client.put_secret_value(
        SecretId=os.environ.get("LLM_SECRET_ID", DEFAULT_PATH),
        SecretString=json.dumps({"api_key": api_key}),
    )
    print("seed_llm_secret: wrote api_key to the local LLM secret")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
