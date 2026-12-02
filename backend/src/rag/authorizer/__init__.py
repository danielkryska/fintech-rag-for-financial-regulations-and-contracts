"""API Gateway REST REQUEST authorizer: authentication only, 60 s allow cache."""

from __future__ import annotations

from rag.authorizer.main import lambda_handler

__all__ = ["lambda_handler"]
