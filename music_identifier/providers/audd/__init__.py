"""AudD recognition provider."""

from .client import AudD, AudDAPIError, AudDError
from .models import AudDMatch, audd_matches

__all__ = ["AudD", "AudDError", "AudDAPIError", "AudDMatch", "audd_matches"]
