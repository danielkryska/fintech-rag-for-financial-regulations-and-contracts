"""Seed the static glossary table from the committed fixture.

Run from ``backend`` with ``poetry run python scripts/seed_glossary.py``. The
table, version, region, and MiniStack endpoint come from the same environment
variables the workers read. A re-run overwrites the same version/acronym items,
so the seed is idempotent.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from rag.commons.aws import AwsSessionFactory
from rag.commons.settings import Settings
from rag.query_prep.repositories.glossary import GlossaryRepository

DEFAULT_FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "glossary.json"


def load_fixture(path: Path) -> tuple[int, dict[str, str]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    version = int(payload["version"])
    entries = {
        str(acronym).strip().upper(): str(definition).strip()
        for acronym, definition in payload["entries"].items()
    }
    if version < 1:
        raise SystemExit("the fixture version must be at least 1")
    if not entries or any(not acronym or not definition for acronym, definition in entries.items()):
        raise SystemExit("the fixture must carry non-empty acronyms and definitions")
    return version, entries


async def seed(settings: Settings, version: int, entries: dict[str, str]) -> int:
    repository = GlossaryRepository(
        AwsSessionFactory(settings),
        settings.glossary_table,
        version=version,
    )
    return await repository.put_entries(entries)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--version", type=int, default=None)
    args = parser.parse_args()
    fixture_version, entries = load_fixture(args.fixture)
    version = args.version or fixture_version
    settings = Settings.from_env()
    written = asyncio.run(seed(settings, version, entries))
    print(f"seeded {written} entries into {settings.glossary_table} version {version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
