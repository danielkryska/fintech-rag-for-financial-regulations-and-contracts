"""One aioboto3 session factory shared by the repositories.

Repositories own every external call, but they all build clients the same way:
region, optional MiniStack endpoint, local credentials, and path-style S3.
"""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from typing import Any, cast

import aioboto3
from botocore.config import Config

from rag.commons.settings import Settings


class AwsSessionFactory:
    """Builds boto sessions and clients from typed settings."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def build_session_kwargs(self) -> dict[str, Any]:
        """Session arguments; the endpoint belongs on the client, not the session."""
        kwargs: dict[str, Any] = {"region_name": self._settings.aws_region}
        if self._settings.aws_access_key_id is not None:
            kwargs["aws_access_key_id"] = self._settings.aws_access_key_id.get_secret_value()
        if self._settings.aws_secret_access_key is not None:
            kwargs["aws_secret_access_key"] = (
                self._settings.aws_secret_access_key.get_secret_value()
            )
        return kwargs

    def build_client_kwargs(self, **overrides: Any) -> dict[str, Any]:
        """Client arguments, including the local endpoint when configured."""
        config = Config(s3={"addressing_style": self._settings.s3_addressing_style})
        kwargs: dict[str, Any] = {
            "region_name": self._settings.aws_region,
            "config": config,
        }
        if self._settings.aws_endpoint_url is not None:
            kwargs["endpoint_url"] = self._settings.aws_endpoint_url
        kwargs.update(overrides)
        return kwargs

    def session(self) -> Any:
        """Create an aioboto3 session. No network call is made."""
        return aioboto3.Session(**self.build_session_kwargs())

    def client(
        self,
        service_name: str,
        **overrides: Any,
    ) -> AbstractAsyncContextManager[Any]:
        """Return an async client context manager for ``service_name``."""
        return cast(
            AbstractAsyncContextManager[Any],
            self.session().client(service_name, **self.build_client_kwargs(**overrides)),
        )
