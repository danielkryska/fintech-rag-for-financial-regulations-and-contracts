from __future__ import annotations

from rag.commons.settings import Settings
from rag.pdf_worker.app import build_application


def test_build_application_wires_the_pdf_worker() -> None:
    application = build_application(Settings.from_env({}))

    assert application.worker is not None
