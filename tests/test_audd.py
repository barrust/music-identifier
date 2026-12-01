import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from music_identifier import AudD, AudDAPIError, AudDError, AudDMatch, Match, MusicIdentifierError, audd_matches
from music_identifier.cli import main


def response(payload):
    result = Mock()
    result.json.return_value = payload
    return result


class AudDTests(unittest.TestCase):
    def setUp(self):
        self.client = AudD("test-key", env_file=None)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "track.ogg"
        self.path.write_bytes(b"audio")

    def test_key_sources_and_validation(self):
        env_file = Path(self.directory.name) / ".env"
        env_file.write_text("AUDD_API_KEY=file-key\n")
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(AudD(env_file=env_file)._api_key, "file-key")
            with patch.dict(os.environ, {"AUDD_API_KEY": "env-key"}):
                self.assertEqual(AudD(env_file=env_file)._api_key, "env-key")
                self.assertEqual(AudD("explicit", env_file=env_file)._api_key, "explicit")
            with self.assertRaisesRegex(ValueError, "AUDD_API_KEY"):
                AudD(env_file=None)
        with self.assertRaises(ValueError):
            AudD(" ", env_file=None)
        for timeout in (0, -1, float("inf"), float("nan")):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                AudD("key", env_file=None, request_timeout=timeout)

    @patch("music_identifier.providers.audd.client.requests.post")
    def test_upload_and_raw_response(self, post):
        payload = {"status": "success", "result": {"artist": "Artist", "title": "Song"}, "extra": True}
        post.return_value = response(payload)
        captured = {}

        def send(*args, **kwargs):
            captured.update(kwargs)
            prepared = requests.Request("POST", args[0], data=kwargs["data"], files=kwargs["files"]).prepare()
            captured["body"] = prepared.body
            captured["content_type"] = prepared.headers["Content-Type"]
            return post.return_value

        post.side_effect = send
        self.assertIs(self.client.identify_file(self.path), payload)
        self.assertEqual(post.call_args.args, ("https://api.audd.io/",))
        self.assertEqual(captured["data"], {"api_token": "test-key"})
        self.assertEqual(captured["files"]["file"][0], "track.ogg")
        self.assertIn("multipart/form-data; boundary=", captured["content_type"])
        self.assertIn(b'name="api_token"', captured["body"])
        self.assertIn(b'name="file"; filename="track.ogg"', captured["body"])
        self.assertIn(b"\r\n\r\naudio\r\n", captured["body"])
        self.assertTrue(captured["files"]["file"][1].closed)
        self.assertEqual(captured["timeout"], 30)

    def test_match_conversion(self):
        raw = {
            "status": "success",
            "result": {
                "artist": "Artist A & Artist B",
                "title": "Song",
                "album": "Album",
                "release_date": "2021-01-02",
                "label": "Label",
                "timecode": "00:42",
                "song_link": "https://lis.tn/example",
            },
        }
        match = audd_matches(raw)[0]
        self.assertIsInstance(match, AudDMatch)
        self.assertIsInstance(match, Match)
        self.assertEqual(
            (match.provider, match.title, match.artist, match.album), ("audd", "Song", "Artist A & Artist B", "Album")
        )
        self.assertEqual((match.artists, match.albums, match.duration), (("Artist A & Artist B",), ("Album",), None))
        self.assertEqual((match.release_date, match.label, match.timecode), ("2021-01-02", "Label", "00:42"))
        self.assertEqual(match.song_link, "https://lis.tn/example")
        self.assertEqual(audd_matches({"status": "success", "result": None}), [])
        self.assertEqual(audd_matches({"status": "success", "result": []}), [])
        self.assertEqual(audd_matches({"status": "success", "result": {}})[0].artists, ())
        for raw in (
            {"status": "success"},
            {"status": "success", "result": [1]},
            {"status": "success", "result": {"title": 42}},
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                audd_matches(raw)

    @patch("music_identifier.providers.audd.client.requests.post")
    def test_api_protocol_and_network_errors(self, post):
        post.return_value = response(
            {"status": "error", "error": {"error_code": 901, "error_message": "Invalid token"}}
        )
        with self.assertRaises(AudDAPIError) as caught:
            self.client.identify_file(self.path)
        self.assertIsInstance(caught.exception, MusicIdentifierError)
        self.assertEqual((caught.exception.code, caught.exception.message), (901, "Invalid token"))
        for payload in (
            {"status": "error", "error": {"error_code": True, "error_message": "bad"}},
            {"status": "error", "error": None},
            {"status": "success"},
            {"status": "success", "result": [1]},
            [],
        ):
            post.return_value = response(payload)
            with self.subTest(payload=payload), self.assertRaises(AudDError):
                self.client.identify_file(self.path)
        post.return_value = response(None)
        post.return_value.json.side_effect = ValueError()
        with self.assertRaisesRegex(AudDError, "invalid JSON"):
            self.client.identify_file(self.path)
        post.return_value.raise_for_status.side_effect = requests.HTTPError("HTTP 500")
        with self.assertRaisesRegex(AudDError, "HTTP 500"):
            self.client.identify_file(self.path)
        post.return_value = response({"status": "success", "result": None})
        post.return_value.raise_for_status.side_effect = requests.HTTPError("HTTP 500")
        with self.assertRaisesRegex(AudDError, "HTTP 500"):
            self.client.identify_file(self.path)
        post.side_effect = requests.ConnectionError("unavailable")
        with self.assertRaisesRegex(AudDError, "unavailable"):
            self.client.identify_file(self.path)

    @patch("music_identifier.providers.audd.client.requests.post")
    def test_recognize_and_invalid_metadata(self, post):
        post.return_value = response({"status": "success", "result": {"title": "Song"}})
        self.assertEqual(self.client.recognize(self.path)[0].title, "Song")
        for result in (None, []):
            post.return_value = response({"status": "success", "result": result})
            self.assertEqual(self.client.recognize(self.path), [])
        post.return_value = response({"status": "success", "result": {"title": 5}})
        with self.assertRaisesRegex(AudDError, "invalid recording metadata"):
            self.client.recognize(self.path)
        with self.assertRaises(FileNotFoundError):
            self.client.identify_file(self.path.with_name("missing"))

    def test_recognition_without_fpcalc(self):
        script = """
import sys
from unittest.mock import Mock, patch
from music_identifier import AudD

response = Mock()
response.json.return_value = {"status": "success", "result": {"title": "Song"}}
with patch("music_identifier.providers.audd.client.requests.post", return_value=response):
    assert AudD("key", env_file=None).recognize(sys.argv[1])[0].title == "Song"
"""
        env = os.environ.copy()
        env["PATH"] = self.directory.name
        result = subprocess.run([sys.executable, "-c", script, str(self.path)], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_cli_raw_clean_and_error(self):
        for format_name in ("raw", "clean"):
            output, error = io.StringIO(), io.StringIO()
            raw = {"status": "success", "result": {"artist": "Artist", "title": "Song", "album": "Album"}}
            with (
                patch("sys.argv", ["music-identify", "track.ogg", "--provider", "audd", "--format", format_name]),
                patch("music_identifier.cli.AudD") as client_class,
                patch("music_identifier.cli.AcoustID") as acoustid,
                contextlib.redirect_stdout(output),
                contextlib.redirect_stderr(error),
            ):
                client = client_class.return_value
                client.identify_file.return_value = raw
                client.recognize.side_effect = lambda path, client=client: AudD.recognize(client, path)
                self.assertEqual(main(), 0)
                acoustid.assert_not_called()
                client.identify_file.assert_called_once_with("track.ogg")
            data = json.loads(output.getvalue())
            self.assertEqual(error.getvalue(), "")
            if format_name == "raw":
                self.assertEqual(data, raw)
            else:
                self.assertEqual(data[0]["provider"], "audd")
                self.assertEqual((data[0]["artist"], data[0]["album"]), ("Artist", "Album"))
        with (
            patch("sys.argv", ["music-identify", "track.ogg", "--provider", "audd"]),
            patch("music_identifier.cli.AudD", side_effect=AudDError("failed")),
            contextlib.redirect_stderr(io.StringIO()) as error,
        ):
            self.assertEqual(main(), 1)
            self.assertIn("failed", error.getvalue())


if __name__ == "__main__":
    unittest.main()
