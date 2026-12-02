"""AudioTag recognition provider."""

from .client import AudioTag, AudioTagAPIError, AudioTagConversionError, AudioTagError
from .models import AudioTagMatch, audiotag_matches

__all__ = [
    "AudioTag",
    "AudioTagError",
    "AudioTagAPIError",
    "AudioTagConversionError",
    "AudioTagMatch",
    "audiotag_matches",
]
