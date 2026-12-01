"""Music identification clients and shared result types."""

from ._version import __version__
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
from .providers.audd import AudD, AudDAPIError, AudDError, AudDMatch, audd_matches

__all__ = [
    "__version__",
    "AcoustID",
    "Match",
    "RecordingMatch",
    "recording_matches",
    "MusicIdentifierError",
    "AcoustIDError",
    "AcoustIDAPIError",
    "AcoustIDFingerprintError",
    "AudD",
    "AudDError",
    "AudDAPIError",
    "AudDMatch",
    "audd_matches",
]
