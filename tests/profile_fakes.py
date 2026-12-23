"""Synthetic extractor used only by the test entrypoints."""

import json
from functools import lru_cache

from app.profiles.extractor import ExtractorSpec


class FakeExtractor:
    spec = ExtractorSpec("synthetic", "deterministic")

    def __init__(self) -> None:
        self.failed_once = False

    def extract(self, text: str, timeout: float) -> bytes:
        if "Synthetic retry" in text and not self.failed_once:
            self.failed_once = True
            return b'{"invalid":true}'
        return json.dumps(
            {
                "current_role": {"value": "Synthetic Engineer", "excerpt": "Synthetic Engineer"},
                "experience_years": None,
                "skills": [{"value": "Python", "excerpt": "Used Python"}],
                "projects": [],
                "domains": [],
                "achievements": [],
                "seniority_signals": [],
            }
        ).encode()


@lru_cache(maxsize=1)
def fake_extractor() -> FakeExtractor:
    return FakeExtractor()
