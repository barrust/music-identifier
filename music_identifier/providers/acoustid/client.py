"""Identify audio using a local Chromaprint fingerprint and AcoustID."""

from __future__ import annotations

import json
import math
import os
import subprocess
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import requests
from dotenv import dotenv_values

from ...exceptions import MusicIdentifierError
from .models import RecordingMatch, recording_matches

API_URL = "https://api.acoustid.org/v2/lookup"
_request_lock = threading.Lock()
_last_request_time: float | None = None


class AcoustIDError(MusicIdentifierError):
    """A fingerprinting, API, protocol, or network error."""


class AcoustIDAPIError(AcoustIDError):
    """An error reported by the AcoustID service."""

    def __init__(self, message: str, code: int | None = None) -> None:
        self.message = message
        self.code = code
        code_text = f" (code {code})" if code is not None else ""
        super().__init__(f"AcoustID API error{code_text}: {message}")


class AcoustIDFingerprintError(AcoustIDError):
    """The local fingerprinting tool failed or returned invalid output."""


DEFAULT_METADATA = ("recordings", "releases")
VALID_METADATA = frozenset(
    {
        "recordings",
        "recordingids",
        "releases",
        "releaseids",
        "releasegroups",
        "releasegroupids",
        "tracks",
        "compress",
        "usermeta",
        "sources",
        "isrcs",
    }
)


def _metadata_fields(metadata: Iterable[str]) -> str:
    if isinstance(metadata, str):
        raise ValueError("metadata must be an iterable of field names, not a string")
    fields = tuple(metadata)
    if any(not isinstance(field, str) or field not in VALID_METADATA for field in fields):
        raise ValueError(f"metadata must contain only these fields: {', '.join(sorted(VALID_METADATA))}")
    return " ".join(fields)


class AcoustID:
    """Look up local audio files using the AcoustID public web service."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        user_key: str | None = None,
        env_file: str | Path | None = ".env",
        request_timeout: float = 30,
        fingerprint_timeout: float = 120,
    ) -> None:
        values = dotenv_values(env_file) if env_file is not None else {}
        self._api_key = (
            api_key if api_key is not None else (os.environ.get("ACOUSTID_API_KEY") or values.get("ACOUSTID_API_KEY"))
        )
        self._user_key = (
            user_key
            if user_key is not None
            else (os.environ.get("ACOUSTID_USER_KEY") or values.get("ACOUSTID_USER_KEY"))
        )
        if not self._api_key or not self._api_key.strip():
            raise ValueError("Set ACOUSTID_API_KEY to your AcoustID application key")
        if self._user_key is not None and not self._user_key.strip():
            raise ValueError("The AcoustID user key must not be empty")
        if not math.isfinite(request_timeout) or request_timeout <= 0:
            raise ValueError("request_timeout must be positive and finite")
        if not math.isfinite(fingerprint_timeout) or fingerprint_timeout <= 0:
            raise ValueError("fingerprint_timeout must be positive and finite")
        self.request_timeout = request_timeout
        self.fingerprint_timeout = fingerprint_timeout

    def fingerprint_file(self, path: str | Path) -> tuple[float, str]:
        """Return the full duration in seconds and a compressed Chromaprint."""
        path = Path(path).resolve(strict=True)
        try:
            result = subprocess.run(
                ["fpcalc", "-json", "--", str(path)],
                capture_output=True,
                text=True,
                timeout=self.fingerprint_timeout,
                check=True,
            )
        except FileNotFoundError as exc:
            raise AcoustIDFingerprintError("Chromaprint's fpcalc was not found on PATH") from exc
        except subprocess.TimeoutExpired as exc:
            raise AcoustIDFingerprintError("Fingerprint generation timed out") from exc
        except subprocess.CalledProcessError as exc:
            detail = exc.stderr.strip() or f"exit status {exc.returncode}"
            raise AcoustIDFingerprintError(f"Fingerprint generation failed: {detail}") from exc
        try:
            payload = json.loads(result.stdout)
        except ValueError as exc:
            raise AcoustIDFingerprintError("fpcalc returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise AcoustIDFingerprintError("fpcalc returned an invalid fingerprint")
        duration, fingerprint = payload.get("duration"), payload.get("fingerprint")
        if (
            isinstance(duration, bool)
            or not isinstance(duration, (int, float))
            or not math.isfinite(duration)
            or duration <= 0
            or not isinstance(fingerprint, str)
            or not fingerprint
        ):
            raise AcoustIDFingerprintError("fpcalc returned an invalid fingerprint or duration")
        return float(duration), fingerprint

    def _lookup(self, fields: dict[str, Any], metadata: Iterable[str]) -> dict[str, Any]:
        data = {"format": "json", **fields}
        meta = _metadata_fields(metadata)
        if meta:
            data["meta"] = meta
        headers = {"Acoustid-App-Key": self._api_key}
        if self._user_key:
            headers["Acoustid-User-Key"] = self._user_key
        global _last_request_time
        try:
            with _request_lock:
                if _last_request_time is not None:
                    delay = 1 / 3 - (time.monotonic() - _last_request_time)
                    if delay > 0:
                        time.sleep(delay)
                _last_request_time = time.monotonic()
                response = requests.post(
                    API_URL,
                    headers=headers,
                    data=data,
                    timeout=self.request_timeout,
                )
        except requests.RequestException as exc:
            raise AcoustIDError(f"AcoustID request failed: {exc}") from exc
        try:
            payload = response.json()
        except ValueError as exc:
            try:
                response.raise_for_status()
            except requests.RequestException as http_exc:
                raise AcoustIDError(f"AcoustID request failed: {http_exc}") from http_exc
            raise AcoustIDError("AcoustID returned invalid JSON") from exc
        if isinstance(payload, dict) and payload.get("status") == "error":
            error = payload.get("error")
            message = error.get("message", "unknown error") if isinstance(error, dict) else "unknown error"
            code = error.get("code") if isinstance(error, dict) else None
            if not isinstance(message, str):
                raise AcoustIDError("AcoustID returned an invalid error response")
            if not isinstance(code, int) or isinstance(code, bool):
                code = None
            raise AcoustIDAPIError(message, code)
        try:
            response.raise_for_status()
        except requests.RequestException as exc:
            raise AcoustIDError(f"AcoustID request failed: {exc}") from exc
        if (
            not isinstance(payload, dict)
            or payload.get("status") != "ok"
            or not isinstance(payload.get("results"), list)
        ):
            raise AcoustIDError("AcoustID returned an invalid response")
        return payload

    def lookup(
        self, duration: float, fingerprint: str, *, metadata: Iterable[str] = DEFAULT_METADATA
    ) -> dict[str, Any]:
        """Look up a fingerprint, returning the unmodified JSON response."""
        if not math.isfinite(duration) or duration < 1 or not isinstance(fingerprint, str) or not fingerprint:
            raise ValueError("A duration of at least one second and non-empty fingerprint are required")
        return self._lookup({"duration": int(duration), "fingerprint": fingerprint}, metadata)

    def lookup_track(self, track_id: str, *, metadata: Iterable[str] = DEFAULT_METADATA) -> dict[str, Any]:
        """Look up a known AcoustID track ID."""
        if not isinstance(track_id, str) or not track_id.strip():
            raise ValueError("An AcoustID track ID is required")
        return self._lookup({"trackid": track_id}, metadata)

    def identify_file(self, path: str | Path, *, metadata: Iterable[str] = DEFAULT_METADATA) -> dict[str, Any]:
        """Fingerprint a local file and look it up in AcoustID."""
        metadata = tuple(metadata) if not isinstance(metadata, str) else metadata
        _metadata_fields(metadata)
        duration, fingerprint = self.fingerprint_file(path)
        return self.lookup(duration, fingerprint, metadata=metadata)

    def recognize(self, path: str | Path) -> list[RecordingMatch]:
        """Identify a file and return easy-to-use recording candidates."""
        response = self.identify_file(path)
        try:
            return recording_matches(response)
        except ValueError as exc:
            raise AcoustIDError(f"AcoustID returned invalid recording metadata: {exc}") from exc
