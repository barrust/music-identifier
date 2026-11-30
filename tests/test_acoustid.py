import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import music_identifier.providers.acoustid.client as acoustid_client
from music_identifier import (
    AcoustID,
    AcoustIDAPIError,
    AcoustIDError,
    AcoustIDFingerprintError,
    Match,
    MusicIdentifierError,
    recording_matches,
)


def response(payload):
    result = Mock()
    result.json.return_value = payload
    return result


class AcoustIDTests(unittest.TestCase):
    def setUp(self):
        self.client = AcoustID("app-key", user_key="user-key")
        acoustid_client._last_request_time = None

    def test_import_and_fingerprint_without_fpcalc(self):
        script = """
import sys
from music_identifier import AcoustID, AcoustIDFingerprintError
from music_identifier.providers.acoustid import AcoustID as Provider

assert AcoustID is Provider
client = AcoustID("app-key", env_file=None)
try:
    client.fingerprint_file(sys.argv[1])
except AcoustIDFingerprintError as exc:
    assert "fpcalc was not found on PATH" in str(exc)
else:
    raise AssertionError("Expected a missing fpcalc error")
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clip.ogg"
            path.write_bytes(b"audio")
            env = os.environ.copy()
            env["PATH"] = directory
            result = subprocess.run(
                [sys.executable, "-c", script, str(path)],
                env=env,
                capture_output=True,
                text=True,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_key_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("ACOUSTID_API_KEY=file-app\nACOUSTID_USER_KEY=file-user\n")
            with patch.dict(os.environ, {}, clear=True):
                client = AcoustID(env_file=path)
                self.assertEqual((client._api_key, client._user_key), ("file-app", "file-user"))
                with patch.dict(os.environ, {"ACOUSTID_API_KEY": "env-app", "ACOUSTID_USER_KEY": "env-user"}):
                    client = AcoustID(env_file=path)
                    self.assertEqual((client._api_key, client._user_key), ("env-app", "env-user"))
                    client = AcoustID("explicit-app", user_key="explicit-user", env_file=path)
                    self.assertEqual((client._api_key, client._user_key), ("explicit-app", "explicit-user"))
                with self.assertRaises(ValueError):
                    AcoustID(env_file=None)

    @patch("music_identifier.providers.acoustid.client.subprocess.run")
    @patch("music_identifier.providers.acoustid.client.requests.post")
    def test_identify_file(self, post, run):
        run.return_value = subprocess.CompletedProcess([], 0, '{"duration": 234.5, "fingerprint": "encoded"}', "")
        post.return_value = response({"status": "ok", "results": [{"id": "track", "recordings": []}]})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "-audio.ogg"
            path.write_bytes(b"audio")
            result = self.client.identify_file(path)
        self.assertEqual(result["results"][0]["id"], "track")
        self.assertEqual(run.call_args.args[0], ["fpcalc", "-json", "--", str(path)])
        self.assertEqual(
            post.call_args.kwargs["headers"],
            {
                "Acoustid-App-Key": "app-key",
                "Acoustid-User-Key": "user-key",
            },
        )
        self.assertEqual(
            post.call_args.kwargs["data"],
            {
                "duration": 234,
                "fingerprint": "encoded",
                "meta": "recordings releases",
                "format": "json",
            },
        )

    @patch("music_identifier.providers.acoustid.client.requests.post")
    def test_empty_result_and_optional_user_key(self, post):
        post.return_value = response({"status": "ok", "results": []})
        client = AcoustID("app", env_file=None)
        self.assertEqual(client.lookup(120, "fp")["results"], [])
        self.assertEqual(post.call_args.kwargs["headers"], {"Acoustid-App-Key": "app"})
        with self.assertRaises(ValueError):
            client.lookup(0.5, "fp")

    @patch("music_identifier.providers.acoustid.client.requests.post")
    def test_api_errors(self, post):
        post.return_value = response({"status": "error", "error": {"code": 21, "message": "user_key_required"}})
        with self.assertRaisesRegex(AcoustIDError, "user_key_required"):
            self.client.lookup(120, "fp")
        post.return_value = response({"status": "ok"})
        with self.assertRaisesRegex(AcoustIDError, "invalid response"):
            self.client.lookup(120, "fp")
        post.return_value.json.side_effect = ValueError()
        with self.assertRaisesRegex(AcoustIDError, "invalid JSON"):
            self.client.lookup(120, "fp")
        post.side_effect = requests.ConnectionError("unavailable")
        with self.assertRaisesRegex(AcoustIDError, "request failed"):
            self.client.lookup(120, "fp")

    @patch("music_identifier.providers.acoustid.client.requests.post")
    def test_public_api_track_lookup_and_metadata(self, post):
        post.return_value = response({"status": "ok", "results": [{"id": "test-id"}]})
        result = self.client.lookup_track("test-id", metadata=("recordingids", "sources"))
        self.assertEqual(result["results"][0]["id"], "test-id")
        self.assertEqual(
            post.call_args.kwargs["data"],
            {
                "trackid": "test-id",
                "meta": "recordingids sources",
                "format": "json",
            },
        )
        self.client.lookup(120, "fp", metadata=())
        self.assertNotIn("meta", post.call_args.kwargs["data"])
        with self.assertRaises(ValueError):
            self.client.lookup_track("")
        with self.assertRaises(ValueError):
            self.client.lookup(120, "fp", metadata="recordings")
        with self.assertRaises(ValueError):
            self.client.identify_file("not-a-file", metadata=("invalid",))

    @patch("music_identifier.providers.acoustid.client.requests.post")
    @patch.object(AcoustID, "fingerprint_file", return_value=(200.5, "fp"))
    def test_identify_file_passes_metadata_generator(self, fingerprint, post):
        post.return_value = response({"status": "ok", "results": []})
        self.client.identify_file("recording.ogg", metadata=(x for x in ["isrcs", "recordings"]))
        self.assertEqual(post.call_args.kwargs["data"]["meta"], "isrcs recordings")

    @patch("music_identifier.providers.acoustid.client.requests.post")
    def test_typed_api_error_preserves_code_and_message(self, post):
        post.return_value = response({"status": "error", "error": {"code": 6, "message": "invalid user API key"}})
        with self.assertRaises(AcoustIDAPIError) as caught:
            self.client.lookup(120, "fp")
        self.assertEqual(caught.exception.code, 6)
        self.assertEqual(caught.exception.message, "invalid user API key")
        self.assertIsInstance(caught.exception, AcoustIDError)

    @patch.object(AcoustID, "identify_file")
    def test_recognize_returns_recording_candidates(self, identify):
        identify.return_value = {
            "status": "ok",
            "results": [
                {
                    "id": "acoustid-1",
                    "score": 0.98,
                    "recordings": [
                        {
                            "id": "recording-1",
                            "title": "Track",
                            "duration": 234,
                            "artists": [{"name": "Artist A"}, {"name": "Artist B"}],
                            "releases": [{"title": "Album A"}, {"title": "Album B"}, {"title": "Album A"}],
                        },
                        {"id": "recording-2", "title": "Other Version"},
                    ],
                },
                {"id": "acoustid-2", "score": 0.8},
            ],
        }
        matches = self.client.recognize("track.ogg")
        self.assertEqual(len(matches), 3)
        first = matches[0]
        self.assertIsInstance(first, Match)
        self.assertEqual(first.provider, "acoustid")
        self.assertEqual((first.title, first.artist, first.album), ("Track", "Artist A, Artist B", "Album A"))
        self.assertEqual(first.artists, ("Artist A", "Artist B"))
        self.assertEqual(first.albums, ("Album A", "Album B"))
        self.assertEqual(
            (first.acoustid, first.recording_id, first.score, first.duration), ("acoustid-1", "recording-1", 0.98, 234)
        )
        self.assertEqual(matches[1].title, "Other Version")
        self.assertIsNone(matches[2].title)
        self.assertEqual(matches[2].acoustid, "acoustid-2")
        self.assertEqual(recording_matches({"status": "ok", "results": []}), [])
        self.assertTrue(issubclass(AcoustIDError, MusicIdentifierError))
        identify.assert_called_once_with("track.ogg")

    def test_parse_recording_matches_validates_shape(self):
        response_data = {
            "status": "ok",
            "results": [
                {"id": "id", "recordings": [{"title": "Song", "releasegroups": [{"title": "Album"}]}]},
            ],
        }
        self.assertEqual(recording_matches(response_data)[0].album, "Album")
        for invalid in (
            {},
            {"status": "error", "results": []},
            {"status": "ok", "results": [{"recordings": "invalid"}]},
            {"status": "ok", "results": [{"recordings": [{"artists": [None]}]}]},
            {"status": "ok", "results": [{"score": "bad"}]},
        ):
            with self.assertRaises(ValueError):
                recording_matches(invalid)
        with (
            patch.object(self.client, "identify_file", return_value={"status": "ok", "results": [None]}),
            self.assertRaisesRegex(AcoustIDError, "invalid recording metadata"),
        ):
            self.client.recognize("song")

    @patch("music_identifier.providers.acoustid.client.requests.post")
    def test_http_error_preserves_service_error_and_fallback(self, post):
        http_response = requests.Response()
        http_response.status_code = 400
        http_response.url = "https://api.acoustid.org/v2/lookup"
        http_response._content = b'{"error":{"code":4,"message":"invalid API key"},"status":"error"}'
        post.return_value = http_response
        with self.assertRaisesRegex(AcoustIDError, r"API error \(code 4\): invalid API key"):
            self.client.lookup(120, "fp")
        http_response._content = b"Bad Request"
        with self.assertRaisesRegex(AcoustIDError, "400 Client Error"):
            self.client.lookup(120, "fp")
        http_response._content = b'{"status":"ok","results":[]}'
        with self.assertRaisesRegex(AcoustIDError, "400 Client Error"):
            self.client.lookup(120, "fp")

    @patch("music_identifier.providers.acoustid.client.subprocess.run")
    def test_fpcalc_errors(self, run):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clip.ogg"
            path.write_bytes(b"audio")
            run.side_effect = FileNotFoundError()
            with self.assertRaisesRegex(AcoustIDFingerprintError, "fpcalc was not found"):
                self.client.fingerprint_file(path)
            run.side_effect = subprocess.TimeoutExpired("fpcalc", 1)
            with self.assertRaisesRegex(AcoustIDError, "timed out"):
                self.client.fingerprint_file(path)
            run.side_effect = subprocess.CalledProcessError(1, "fpcalc", stderr="bad audio")
            with self.assertRaisesRegex(AcoustIDError, "bad audio"):
                self.client.fingerprint_file(path)
            run.side_effect = None
            for output in ("bad json", json.dumps({"duration": 0, "fingerprint": "fp"}), "{}"):
                run.return_value = subprocess.CompletedProcess([], 0, output, "")
                with self.assertRaises(AcoustIDError):
                    self.client.fingerprint_file(path)
            with self.assertRaises(FileNotFoundError):
                self.client.fingerprint_file(path.parent / "missing.ogg")

    @patch("music_identifier.providers.acoustid.client.time.sleep")
    @patch("music_identifier.providers.acoustid.client.time.monotonic", side_effect=[10, 10.1, 10.34])
    @patch("music_identifier.providers.acoustid.client.requests.post")
    def test_rate_limit_across_clients(self, post, monotonic, sleep):
        post.return_value = response({"status": "ok", "results": []})
        self.client.lookup(120, "fp")
        AcoustID("other", env_file=None).lookup(120, "fp")
        self.assertAlmostEqual(sleep.call_args.args[0], 1 / 3 - 0.1)


if __name__ == "__main__":
    unittest.main()
