"""Convenient views of AudioTag recognition results."""

from dataclasses import dataclass
from typing import Any

from ...models import Match


@dataclass(frozen=True)
class AudioTagMatch(Match):
    """An AudioTag candidate track."""

    year: int | None
    confidence: int | float | None
    time: str | None


def _optional_string(value: Any, name: str) -> str | None:
    if value is not None and not isinstance(value, str):
        raise ValueError(f"Invalid {name} in AudioTag response")
    return value or None


def _year(value: Any) -> int | None:
    """Return the year, treating missing values and AudioTag's placeholder 0 as unknown."""
    if value is None or value == "":
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value or None
    if isinstance(value, str) and value.isdecimal():
        return int(value) or None
    raise ValueError("Invalid year in AudioTag response")


def audiotag_matches(response: dict[str, Any]) -> list[AudioTagMatch]:
    """Flatten a completed recognition result into track candidates, preserving server order."""
    if (
        not isinstance(response, dict)
        or response.get("success") is not True
        or response.get("result") not in ("found", "not found")
    ):
        raise ValueError("Expected a completed AudioTag recognition response")
    if response["result"] == "not found":
        return []
    data = response.get("data")
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        raise ValueError("Invalid data in AudioTag response")
    matches = []
    for candidate in data:
        confidence = candidate.get("confidence")
        if confidence is not None and (isinstance(confidence, bool) or not isinstance(confidence, (int, float))):
            raise ValueError("Invalid confidence in AudioTag response")
        time = _optional_string(candidate.get("time"), "time")
        tracks = candidate.get("tracks")
        if not isinstance(tracks, list) or not all(isinstance(track, list) for track in tracks):
            raise ValueError("Invalid tracks in AudioTag response")
        for track in tracks:
            title, artist, album, year = (track + [None] * 4)[:4]
            artist = _optional_string(artist, "artist")
            album = _optional_string(album, "album")
            matches.append(
                AudioTagMatch(
                    provider="audiotag",
                    title=_optional_string(title, "title"),
                    artists=(artist,) if artist else (),
                    albums=(album,) if album else (),
                    duration=None,
                    year=_year(year),
                    confidence=confidence,
                    time=time,
                )
            )
    return matches
