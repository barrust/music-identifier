"""Convenient views of AudD standard recognition results."""

from dataclasses import dataclass
from typing import Any

from ...models import Match


@dataclass(frozen=True)
class AudDMatch(Match):
    """An AudD recognition result."""

    release_date: str | None
    label: str | None
    timecode: str | None
    song_link: str | None


def _optional_string(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if value is not None and not isinstance(value, str):
        raise ValueError(f"Invalid {key} in AudD response")
    return value


def audd_matches(response: dict[str, Any]) -> list[AudDMatch]:
    """Convert a successful standard recognition response into matches."""
    if not isinstance(response, dict) or response.get("status") != "success" or "result" not in response:
        raise ValueError("Expected a successful AudD recognition response")
    result = response["result"]
    if result is None or result == []:
        return []
    if not isinstance(result, dict):
        raise ValueError("Invalid result in AudD response")
    artist = _optional_string(result, "artist")
    album = _optional_string(result, "album")
    return [
        AudDMatch(
            provider="audd",
            title=_optional_string(result, "title"),
            artists=(artist,) if artist else (),
            albums=(album,) if album else (),
            duration=None,
            release_date=_optional_string(result, "release_date"),
            label=_optional_string(result, "label"),
            timecode=_optional_string(result, "timecode"),
            song_link=_optional_string(result, "song_link"),
        )
    ]
