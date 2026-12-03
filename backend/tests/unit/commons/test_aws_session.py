"""The AWS session factory builds offline boto sessions; no call leaves the process."""

from __future__ import annotations

import aioboto3

from rag.commons.aws import AwsSessionFactory
from rag.commons.settings import Settings


def test_session_kwargs_use_region_and_credentials() -> None:
    settings = Settings(
        aws_region="eu-central-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    factory = AwsSessionFactory(settings)

    kwargs = factory.build_session_kwargs()

    assert kwargs["region_name"] == "eu-central-1"
    assert kwargs["aws_access_key_id"] == "test"
    assert kwargs["aws_secret_access_key"] == "test"


def test_session_kwargs_omit_missing_credentials() -> None:
    factory = AwsSessionFactory(Settings())

    kwargs = factory.build_session_kwargs()

    assert "aws_access_key_id" not in kwargs
    assert "aws_secret_access_key" not in kwargs


def test_client_kwargs_use_local_endpoint_and_path_addressing() -> None:
    settings = Settings(
        aws_region="eu-central-1",
        aws_endpoint_url="http://localhost:4566",
        s3_addressing_style="path",
    )
    factory = AwsSessionFactory(settings)

    kwargs = factory.build_client_kwargs()

    assert kwargs["endpoint_url"] == "http://localhost:4566"
    assert kwargs["region_name"] == "eu-central-1"
    assert kwargs["config"].s3["addressing_style"] == "path"


def test_client_kwargs_omit_endpoint_when_not_configured() -> None:
    factory = AwsSessionFactory(Settings())

    kwargs = factory.build_client_kwargs()

    assert "endpoint_url" not in kwargs
    assert kwargs["config"].s3["addressing_style"] == "auto"


def test_session_is_aioboto3_session() -> None:
    factory = AwsSessionFactory(Settings(aws_region="eu-west-1"))

    session = factory.session()

    assert isinstance(session, aioboto3.Session)
    assert session.region_name == "eu-west-1"


def test_client_forwards_per_call_overrides() -> None:
    settings = Settings(aws_endpoint_url="http://localhost:4566")
    factory = AwsSessionFactory(settings)

    kwargs = factory.build_client_kwargs(use_ssl=False)

    assert kwargs["use_ssl"] is False
    assert kwargs["endpoint_url"] == "http://localhost:4566"
