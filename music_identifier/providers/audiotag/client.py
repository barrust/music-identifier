"""Identify audio using the AudioTag upload API."""

import math
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import requests
from dotenv import dotenv_values

from ...exceptions import MusicIdentifierError
from .models import AudioTagMatch, audiotag_matches

API_URL = "https://audiotag.info/api"

# Uploads of about 2 MB were rejected with "no file received" despite the documented 100 MB limit.
SIZE_LIMIT_HINT = "AudioTag appears to reject uploads larger than about 2 MB; use conversion or a shorter clip"


class AudioTagError(MusicIdentifierError):
    """An AudioTag conversion, API, protocol, or network error."""


class AudioTagAPIError(AudioTagError):
    """An error reported by the AudioTag service."""

    def __init__(self, message: str, hint: str | None = None) -> None:
        self.message = message
        self.hint = hint
        hint_text = f" ({hint})" if hint else ""
        super().__init__(f"AudioTag API error: {message}{hint_text}")


class AudioTagConversionError(AudioTagError):
    """The local audio conversion tool failed."""


def _positive(value: float, name: str) -> None:
    if isinstance(value, bool) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be positive and finite")


class AudioTag:
    """Identify local audio using the AudioTag API."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        env_file: str | Path | None = ".env",
        request_timeout: float = 60,
        poll_interval: float = 1,
        poll_timeout: float = 120,
        convert_timeout: float = 120,
    ) -> None:
        values = dotenv_values(env_file) if env_file is not None else {}
        self._api_key = (
            api_key if api_key is not None else (os.environ.get("AUDIOTAG_API_KEY") or values.get("AUDIOTAG_API_KEY"))
        )
        if not self._api_key or not self._api_key.strip():
            raise ValueError("Set AUDIOTAG_API_KEY to your AudioTag API access key")
        for name, value in (
            ("request_timeout", request_timeout),
            ("poll_interval", poll_interval),
            ("poll_timeout", poll_timeout),
            ("convert_timeout", convert_timeout),
        ):
            _positive(value, name)
        self.request_timeout = request_timeout
        self.poll_interval = poll_interval
        self.poll_timeout = poll_timeout
        self.convert_timeout = convert_timeout

    def _post(self, data: dict[str, Any], files: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            response = requests.post(
                API_URL,
                data={"apikey": self._api_key, **data},
                files=files,
                timeout=self.request_timeout,
            )
        except requests.RequestException as exc:
            raise AudioTagError(f"AudioTag request failed: {exc}") from exc
        try:
            payload = response.json()
        except ValueError as exc:
            try:
                response.raise_for_status()
            except requests.RequestException as http_exc:
                raise AudioTagError(f"AudioTag request failed: {http_exc}") from http_exc
            raise AudioTagError("AudioTag returned invalid JSON") from exc
        if isinstance(payload, dict) and payload.get("success") is False:
            message = payload.get("error")
            if not isinstance(message, str) or not message:
                raise AudioTagError("AudioTag returned an invalid error response")
            raise AudioTagAPIError(message)
        try:
            response.raise_for_status()
        except requests.RequestException as exc:
            raise AudioTagError(f"AudioTag request failed: {exc}") from exc
        if not isinstance(payload, dict) or payload.get("success") is not True:
            raise AudioTagError("AudioTag returned an invalid response")
        return payload

    def _convert(self, path: Path, destination: Path, start_time: float, time_len: float) -> Path:
        """Write the requested window as AudioTag's native 8 kHz mono 16-bit WAV."""
        command = [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            str(start_time),
            "-t",
            str(time_len),
            "-i",
            str(path),
            "-vn",
            "-ar",
            "8000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(destination),
        ]
        try:
            subprocess.run(command, capture_output=True, text=True, timeout=self.convert_timeout, check=True)
        except FileNotFoundError as exc:
            raise AudioTagConversionError(
                "ffmpeg was not found on PATH; install it or pass convert=False to upload the file unchanged"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise AudioTagConversionError("Audio conversion timed out") from exc
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or "").strip() or f"exit status {exc.returncode}"
            raise AudioTagConversionError(f"Audio conversion failed: {detail}") from exc
        if not destination.exists() or destination.stat().st_size <= 44:
            raise AudioTagConversionError("Audio conversion produced no audio; check the start time")
        return destination

    def _upload(self, path: Path, options: dict[str, Any]) -> dict[str, Any]:
        with path.open("rb") as audio:
            try:
                return self._post({"action": "identify", **options}, files={"file": (path.name, audio)})
            except AudioTagAPIError as exc:
                if exc.message == "no file received" and path.stat().st_size > 1_500_000:
                    raise AudioTagAPIError(exc.message, SIZE_LIMIT_HINT) from exc
                raise

    def submit_file(
        self,
        path: str | Path,
        *,
        start_time: float = 0,
        time_len: float | None = 30,
        convert: bool = True,
    ) -> dict[str, Any]:
        """Upload a file and return the unmodified job response containing a token.

        With ``convert=True`` (the default), ffmpeg first extracts the requested window as AudioTag's native WAV
        format. With ``convert=False``, the file is uploaded unchanged and the window is selected by the service.
        """
        if isinstance(start_time, bool) or not math.isfinite(start_time) or start_time < 0:
            raise ValueError("start_time must be zero or positive and finite")
        if time_len is not None:
            _positive(time_len, "time_len")
        path = Path(path).resolve(strict=True)
        if convert:
            if time_len is None:
                raise ValueError("time_len is required when converting")
            with tempfile.TemporaryDirectory() as directory:
                converted = self._convert(path, Path(directory) / "audio.wav", start_time, time_len)
                return self._upload(converted, {})
        options: dict[str, Any] = {"start_time": start_time}
        if time_len is not None:
            options["time_len"] = time_len
        return self._upload(path, options)

    def get_result(self, token: str) -> dict[str, Any]:
        """Return the current unmodified result for a job token; the result may be ``wait``."""
        if not isinstance(token, str) or not token.strip():
            raise ValueError("An AudioTag job token is required")
        return self._post({"action": "get_result", "token": token})

    def identify_file(
        self,
        path: str | Path,
        *,
        start_time: float = 0,
        time_len: float | None = 30,
        convert: bool = True,
    ) -> dict[str, Any]:
        """Upload a file, wait for the job, and return the final unmodified result response."""
        job = self.submit_file(path, start_time=start_time, time_len=time_len, convert=convert)
        token = job.get("token")
        if not isinstance(token, str) or not token:
            raise AudioTagError("AudioTag did not return a job token")
        deadline = time.monotonic() + self.poll_timeout
        while True:
            time.sleep(self.poll_interval)
            result = self.get_result(token)
            if result.get("result") != "wait":
                return result
            if time.monotonic() >= deadline:
                raise AudioTagError(f"AudioTag did not finish within {self.poll_timeout:g} seconds")

    def recognize(
        self,
        path: str | Path,
        *,
        start_time: float = 0,
        time_len: float | None = 30,
        convert: bool = True,
    ) -> list[AudioTagMatch]:
        """Identify a file and return easy-to-use track candidates."""
        response = self.identify_file(path, start_time=start_time, time_len=time_len, convert=convert)
        try:
            return audiotag_matches(response)
        except ValueError as exc:
            raise AudioTagError(f"AudioTag returned an invalid result: {exc}") from exc
