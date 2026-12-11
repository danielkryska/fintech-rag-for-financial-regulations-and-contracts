"""Representation: the Lambda entry point for the answer worker.

The worker consumes one ``rag-answer.fifo`` record per unit of work. A
transient failure is reported as a batch item failure; a permanent failure is
acknowledged. Logs carry the message id, tenant, outcome, counts, and codes
only, never the prompt or answer text.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import traceback
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from rag.answer_worker.app import Application, build_application
from rag.commons.errors import AppError
from rag.commons.messaging import IncomingMessage
from rag.commons.settings import Settings
from rag.commons.telemetry import bind_log_fields, setup_logging
from rag.contracts.dtos import AnswerRequested

logger = logging.getLogger(__name__)

_application: Application | None = None
_application_lock = threading.Lock()


def build_from_settings(settings: Settings) -> Application:
    setup_logging(settings.log_level, json_output=True)
    return build_application(settings)


def _get_application() -> Application:
    global _application  # noqa: PLW0603 - one lazy singleton per warm Lambda
    if _application is None:
        with _application_lock:
            if _application is None:
                _application = build_from_settings(Settings.from_env())
    return _application


def lambda_handler(event: Any, context: Any) -> dict[str, Any]:
    application = _get_application()
    return asyncio.run(_handle(event, application))


async def _handle(event: Any, application: Application) -> dict[str, Any]:
    if not _is_sqs_event(event):
        logger.info("answer_worker outcome=ignored")
        return {}
    failures: list[dict[str, str]] = []
    for record in event["Records"]:
        if not isinstance(record, Mapping):
            continue
        message = IncomingMessage.from_sqs(record)
        started = time.monotonic()
        with bind_log_fields(**_message_log_fields(message)):
            try:
                await application.worker.handle_message(message)
            except AppError as exc:
                outcome = "retry" if exc.is_transient else "ack"
                logger.info(
                    "answer_worker message_id=%s outcome=%s code=%s latency_ms=%.2f",
                    message.message_id,
                    outcome,
                    exc.code,
                    (time.monotonic() - started) * 1000.0,
                )
                if exc.is_transient:
                    failures.append({"itemIdentifier": message.message_id})
            except Exception as exc:  # an unexpected failure is retried, then redriven
                with bind_log_fields(error=type(exc).__name__, stack=_stack(exc)):
                    logger.error(
                        "answer_worker message_id=%s outcome=retry code=INTERNAL latency_ms=%.2f",
                        message.message_id,
                        (time.monotonic() - started) * 1000.0,
                    )
                failures.append({"itemIdentifier": message.message_id})
            else:
                logger.info(
                    "answer_worker message_id=%s outcome=ok latency_ms=%.2f",
                    message.message_id,
                    (time.monotonic() - started) * 1000.0,
                )
    return {"batchItemFailures": failures} if failures else {}


def _is_sqs_event(event: Any) -> bool:
    return isinstance(event, dict) and isinstance(event.get("Records"), list)


def _stack(exc: BaseException) -> str:
    """Frame locations only: the exception message may carry prompt content."""
    frames = traceback.extract_tb(exc.__traceback__)[-8:]
    if not frames:
        return "-"
    return " <- ".join(
        f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}" for frame in frames
    )


def _message_log_fields(message: IncomingMessage) -> dict[str, Any]:
    try:
        job = message.parse_body(AnswerRequested)
    except Exception:  # metadata logging must never change the message outcome
        return {"stage": "answer"}
    return {"stage": "answer", "msgId": job.msgId, "tenant": job.tenant}
