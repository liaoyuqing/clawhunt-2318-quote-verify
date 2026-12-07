"""共享夹具：把 tests/fixtures/transcript_interview.json 读成纯数据结构。"""

from __future__ import annotations

import json
import pathlib

import pytest

from quote_verify import QuoteCandidate, Segment, Transcript

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "transcript_interview.json"


def load_fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def fixture_data() -> dict:
    return load_fixture()


@pytest.fixture(scope="session")
def transcript(fixture_data: dict) -> Transcript:
    segments = []
    for item in fixture_data["segments"]:
        stamps = item.get("char_timestamps")
        segments.append(
            Segment(
                seq=item["seq"],
                text=item["text"],
                start_ms=item["start_ms"],
                end_ms=item["end_ms"],
                char_timestamps=None if stamps is None else tuple((int(s), int(e)) for s, e in stamps),
            )
        )
    return Transcript(transcript_id=fixture_data["transcript_id"], segments=tuple(segments))


@pytest.fixture(scope="session")
def candidates(fixture_data: dict) -> list[QuoteCandidate]:
    return [
        QuoteCandidate(
            candidate_id=item["candidate_id"],
            text=item["text"],
            declared_seq=int(item["declared_seq"]),
            rank=float(item["rank"]),
        )
        for item in fixture_data["candidates"]
    ]
