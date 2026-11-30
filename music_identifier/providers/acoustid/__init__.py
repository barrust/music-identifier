"""AcoustID recognition provider."""

from .client import (
    DEFAULT_METADATA,
    VALID_METADATA,
    AcoustID,
    AcoustIDAPIError,
    AcoustIDError,
    AcoustIDFingerprintError,
)
from .models import RecordingMatch, recording_matches

__all__ = [
    "AcoustID",
    "AcoustIDError",
    "AcoustIDAPIError",
    "AcoustIDFingerprintError",
    "RecordingMatch",
    "recording_matches",
    "DEFAULT_METADATA",
    "VALID_METADATA",
]
