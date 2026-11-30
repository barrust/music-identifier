"""Convenient recording-level views of AcoustID lookup results."""

from dataclasses import dataclass
from typing import Any

from ...models import Match


@dataclass(frozen=True)
class RecordingMatch(Match):
    """An AcoustID candidate, possibly without recording metadata."""

    acoustid: str | None
    score: float | None
    recording_id: str | None


def _optional_string(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if value is not None and not isinstance(value, str):
        raise ValueError(f"Invalid {key} in AcoustID response")
    return value


def _objects(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ValueError(f"Invalid {key} in AcoustID response")
    return value


def recording_matches(response: dict[str, Any]) -> list[RecordingMatch]:
    """Flatten a successful lookup into recording candidates, preserving server order."""
    if not isinstance(response, dict) or response.get("status") != "ok" or "results" not in response:
        raise ValueError("Expected a successful AcoustID lookup response")
    matches = []
    for result in _objects(response, "results"):
        acoustid = _optional_string(result, "id")
        score = result.get("score")
        if score is not None and (isinstance(score, bool) or not isinstance(score, (int, float))):
            raise ValueError("Invalid score in AcoustID response")
        recordings = _objects(result, "recordings")
        for recording in recordings or [{}]:
            artists = tuple(
                name for item in _objects(recording, "artists") if (name := _optional_string(item, "name")) is not None
            )
            albums = tuple(
                dict.fromkeys(
                    title
                    for item in _objects(recording, "releases") + _objects(recording, "releasegroups")
                    if (title := _optional_string(item, "title")) is not None
                )
            )
            duration = recording.get("duration")
            if duration is not None and (isinstance(duration, bool) or not isinstance(duration, (int, float))):
                raise ValueError("Invalid duration in AcoustID response")
            matches.append(
                RecordingMatch(
                    provider="acoustid",
                    acoustid=acoustid,
                    score=float(score) if score is not None else None,
                    recording_id=_optional_string(recording, "id"),
                    title=_optional_string(recording, "title"),
                    artists=artists,
                    albums=albums,
                    duration=duration,
                )
            )
    return matches
