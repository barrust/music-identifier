"""Identify audio using the AudD standard recognition endpoint."""

import math
import os
from pathlib import Path
from typing import Any

import requests
from dotenv import dotenv_values

from ...exceptions import MusicIdentifierError
from .models import AudDMatch, audd_matches

API_URL = "https://api.audd.io/"


class AudDError(MusicIdentifierError):
    """An AudD API, protocol, or network error."""


class AudDAPIError(AudDError):
    """An error reported by the AudD service."""

    def __init__(self, message: str, code: int | None = None) -> None:
        self.message = message
        self.code = code
        code_text = f" (code {code})" if code is not None else ""
        super().__init__(f"AudD API error{code_text}: {message}")


class AudD:
    """Identify local audio using AudD's standard recognition endpoint."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        env_file: str | Path | None = ".env",
        request_timeout: float = 30,
    ) -> None:
        values = dotenv_values(env_file) if env_file is not None else {}
        self._api_key = (
            api_key if api_key is not None else (os.environ.get("AUDD_API_KEY") or values.get("AUDD_API_KEY"))
        )
        if not self._api_key or not self._api_key.strip():
            raise ValueError("Set AUDD_API_KEY to your AudD API token")
        if not math.isfinite(request_timeout) or request_timeout <= 0:
            raise ValueError("request_timeout must be positive and finite")
        self.request_timeout = request_timeout

    def identify_file(self, path: str | Path) -> dict[str, Any]:
        """Upload a local audio file and return the unmodified JSON response."""
        with Path(path).open("rb") as audio:
            try:
                response = requests.post(
                    API_URL,
                    data={"api_token": self._api_key},
                    files={"file": (Path(path).name, audio)},
                    timeout=self.request_timeout,
                )
            except requests.RequestException as exc:
                raise AudDError(f"AudD request failed: {exc}") from exc
        try:
            payload = response.json()
        except ValueError as exc:
            try:
                response.raise_for_status()
            except requests.RequestException as http_exc:
                raise AudDError(f"AudD request failed: {http_exc}") from http_exc
            raise AudDError("AudD returned invalid JSON") from exc
        if isinstance(payload, dict) and payload.get("status") == "error":
            error = payload.get("error")
            if not isinstance(error, dict) or not isinstance(error.get("error_message"), str):
                raise AudDError("AudD returned an invalid error response")
            code = error.get("error_code")
            if code is not None and (isinstance(code, bool) or not isinstance(code, int)):
                raise AudDError("AudD returned an invalid error response")
            raise AudDAPIError(error["error_message"], code)
        try:
            response.raise_for_status()
        except requests.RequestException as exc:
            raise AudDError(f"AudD request failed: {exc}") from exc
        if (
            not isinstance(payload, dict)
            or payload.get("status") != "success"
            or "result" not in payload
            or not (payload["result"] is None or isinstance(payload["result"], dict) or payload["result"] == [])
        ):
            raise AudDError("AudD returned an invalid response")
        return payload

    def recognize(self, path: str | Path) -> list[AudDMatch]:
        """Identify a file and return easy-to-use recording candidates."""
        response = self.identify_file(path)
        try:
            return audd_matches(response)
        except ValueError as exc:
            raise AudDError(f"AudD returned invalid recording metadata: {exc}") from exc
