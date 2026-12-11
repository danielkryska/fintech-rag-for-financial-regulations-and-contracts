# Local stand-in for the edge ECS task: the same ASGI package the answer slice
# ships, installed from the backend source in this repository.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml ./
COPY src ./src

RUN pip install .

EXPOSE 8080

CMD ["python", "-m", "rag.edge_stream.main"]
