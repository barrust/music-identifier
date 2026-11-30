"""Provider-independent music recognition results."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Match:
    """Common recording information returned by a music identification provider."""

    provider: str
    title: str | None
    artists: tuple[str, ...]
    albums: tuple[str, ...]
    duration: int | float | None

    @property
    def artist(self) -> str | None:
        """Artist names joined for display, or None when unavailable."""
        return ", ".join(self.artists) if self.artists else None

    @property
    def album(self) -> str | None:
        """First available release title, or None."""
        return self.albums[0] if self.albums else None
