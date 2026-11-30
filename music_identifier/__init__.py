"""Music identification clients and shared result types."""

from .exceptions import MusicIdentifierError
from .models import Match
from .providers.acoustid import (
    AcoustID,
    AcoustIDAPIError,
    AcoustIDError,
    AcoustIDFingerprintError,
    RecordingMatch,
    recording_matches,
)

__all__ = [
    "AcoustID",
    "Match",
    "RecordingMatch",
    "recording_matches",
    "MusicIdentifierError",
    "AcoustIDError",
    "AcoustIDAPIError",
    "AcoustIDFingerprintError",
]
