"""Private NER service for the local profile; the production stand-in is SageMaker."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal, Protocol, cast

import spacy
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger("rag.ner_service")

DEFAULT_MODEL = "xx_ent_wiki_sm"
ENTITY_TYPES = frozenset({"PER", "ORG", "LOC"})
# spaCy's trained pipelines expose entity boundaries but no per-entity probability,
# so every span carries one fixed confidence until a scored model replaces it.
NER_SCORE = 0.85

EntityType = Literal["PER", "ORG", "LOC"]


class DetectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    texts: list[str] = Field(min_length=1)


class Span(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: int
    end: int
    type: EntityType
    score: float


class TextResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    spans: list[Span]


class DetectResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    results: list[TextResult]


class Detector(Protocol):
    def detect(self, texts: Sequence[str]) -> list[list[Span]]: ...


def entity_spans(entities: Sequence[Any]) -> list[Span]:
    spans: list[Span] = []
    for entity in entities:
        label = str(entity.label_)
        if label not in ENTITY_TYPES:
            continue
        spans.append(
            Span(
                start=int(entity.start_char),
                end=int(entity.end_char),
                type=cast(EntityType, label),
                score=NER_SCORE,
            )
        )
    return spans


class SpacyDetector:
    def __init__(self, model_name: str = DEFAULT_MODEL) -> None:
        self._nlp: Any = spacy.load(model_name)
        logger.info("ner_service model_loaded model=%s", model_name)

    def detect(self, texts: Sequence[str]) -> list[list[Span]]:
        documents = list(self._nlp.pipe(texts))
        return [entity_spans(document.ents) for document in documents]


def _detector_from_state(request: Request) -> Detector:
    detector = getattr(request.app.state, "detector", None)
    if detector is None:
        raise _not_ready()
    return cast(Detector, detector)


DetectorDep = Annotated[Detector, Depends(_detector_from_state)]


def _not_ready() -> HTTPException:
    return HTTPException(status_code=503, detail="model not ready")


def _validation_error(_request: Request, exc: Exception) -> JSONResponse:
    # FastAPI's default 422 body echoes the offending input, which may be PII.
    errors = exc.errors() if isinstance(exc, RequestValidationError) else []
    safe = [
        {
            "loc": list(error.get("loc", ())),
            "msg": error.get("msg", ""),
            "type": error.get("type", ""),
        }
        for error in errors
    ]
    return JSONResponse(status_code=422, content={"detail": safe})


def create_app(
    detector: Detector | None = None,
    detector_factory: Callable[[], Detector] | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if application.state.detector is None:
            factory = detector_factory or SpacyDetector
            application.state.detector = factory()
        yield

    application = FastAPI(title="rag-ner-service", lifespan=lifespan)
    application.state.detector = detector
    application.add_exception_handler(RequestValidationError, _validation_error)

    @application.get("/health")
    def health(request: Request) -> dict[str, str]:
        if getattr(request.app.state, "detector", None) is None:
            raise _not_ready()
        return {"status": "ok"}

    @application.post("/detect", response_model=DetectResponse)
    def detect(request: DetectRequest, contract_detector: DetectorDep) -> DetectResponse:
        results = contract_detector.detect(request.texts)
        return DetectResponse(results=[TextResult(spans=spans) for spans in results])

    return application


app = create_app()
