import contextlib
import io
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from music_identifier import (
    AudioTag,
    AudioTagAPIError,
    AudioTagConversionError,
    AudioTagError,
    AudioTagMatch,
    Match,
    MusicIdentifierError,
    audiotag_matches,
)
from music_identifier.cli import main

CLIENT = "music_identifier.providers.audiotag.client"
FOUND = {
    "success": True,
    "error": "",
    "result": "found",
    "data": [
        {
            "tracks": [
                ["Song", "Artist", "Album", 2001],
                ["Song (Remix)", "Artist, Guest", "Compilation", "2002"],
            ],
            "confidence": 321,
            "time": "100 - 200",
        },
        {"tracks": [["Other"]], "confidence": 285.5, "time": "10 - 20"},
    ],
}


def response(payload):
    result = Mock()
    result.json.return_value = payload
    return result


def fake_ffmpeg(command, **kwargs):
    Path(command[-1]).write_bytes(b"RIFF" + b"\0" * 100)
    return subprocess.CompletedProcess(command, 0, "", "")


class AudioTagTests(unittest.TestCase):
    def setUp(self):
        self.client = AudioTag("test-key", env_file=None, poll_interval=0.01)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "-track.ogg"
        self.path.write_bytes(b"audio")

    def test_key_sources_and_validation(self):
        env_file = Path(self.directory.name) / ".env"
        env_file.write_text("AUDIOTAG_API_KEY=file-key\n")
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(AudioTag(env_file=env_file)._api_key, "file-key")
            with patch.dict(os.environ, {"AUDIOTAG_API_KEY": "env-key"}):
                self.assertEqual(AudioTag(env_file=env_file)._api_key, "env-key")
                self.assertEqual(AudioTag("explicit", env_file=env_file)._api_key, "explicit")
            with self.assertRaisesRegex(ValueError, "AUDIOTAG_API_KEY"):
                AudioTag(env_file=None)
        with self.assertRaises(ValueError):
            AudioTag(" ", env_file=None)
        for name in ("request_timeout", "poll_interval", "poll_timeout", "convert_timeout"):
            for value in (0, -1, float("inf"), float("nan")):
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    AudioTag("key", env_file=None, **{name: value})

    @patch(f"{CLIENT}.requests.post")
    @patch(f"{CLIENT}.subprocess.run", side_effect=fake_ffmpeg)
    def test_submit_converts_window_to_native_wav(self, run, post):
        post.return_value = response({"success": True, "token": "abc", "job_status": "wait"})
        captured = {}

        def send(*args, **kwargs):
            captured["file"] = kwargs["files"]["file"][1].read()
            return post.return_value

        post.side_effect = send
        job = self.client.submit_file(self.path, start_time=12.5, time_len=20)
        self.assertEqual(job["token"], "abc")
        command = run.call_args.args[0]
        self.assertEqual(command[0], "ffmpeg")
        self.assertEqual(command[command.index("-ss") + 1], "12.5")
        self.assertEqual(command[command.index("-t") + 1], "20")
        self.assertEqual(command[command.index("-i") + 1], str(self.path.resolve()))
        self.assertEqual((command[command.index("-ar") + 1], command[command.index("-ac") + 1]), ("8000", "1"))
        self.assertEqual(command[command.index("-c:a") + 1], "pcm_s16le")
        self.assertIn("-vn", command)
        self.assertEqual(post.call_args.args, ("https://audiotag.info/api",))
        self.assertEqual(post.call_args.kwargs["data"], {"apikey": "test-key", "action": "identify"})
        self.assertEqual(post.call_args.kwargs["files"]["file"][0], "audio.wav")
        self.assertTrue(captured["file"].startswith(b"RIFF"))
        self.assertEqual(post.call_args.kwargs["timeout"], 60)
        self.assertFalse(Path(command[-1]).exists())

    @patch(f"{CLIENT}.requests.post")
    @patch(f"{CLIENT}.subprocess.run")
    def test_submit_without_conversion_sends_window_options(self, run, post):
        post.return_value = response({"success": True, "token": "abc"})
        self.client.submit_file(self.path, start_time=5, time_len=None, convert=False)
        run.assert_not_called()
        self.assertEqual(post.call_args.kwargs["data"], {"apikey": "test-key", "action": "identify", "start_time": 5})
        self.assertEqual(post.call_args.kwargs["files"]["file"][0], "-track.ogg")
        self.client.submit_file(self.path, convert=False)
        self.assertEqual(post.call_args.kwargs["data"]["time_len"], 30)

    def test_argument_validation(self):
        for kwargs in ({"start_time": -1}, {"start_time": float("nan")}, {"time_len": 0}, {"time_len": None}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.client.submit_file(self.path, **kwargs)
        with self.assertRaises(FileNotFoundError):
            self.client.submit_file(self.path.with_name("missing.ogg"))
        with self.assertRaises(ValueError):
            self.client.get_result(" ")

    @patch(f"{CLIENT}.subprocess.run")
    def test_conversion_errors(self, run):
        run.side_effect = FileNotFoundError()
        with self.assertRaisesRegex(AudioTagConversionError, "ffmpeg was not found"):
            self.client.submit_file(self.path)
        run.side_effect = subprocess.TimeoutExpired("ffmpeg", 1)
        with self.assertRaisesRegex(AudioTagConversionError, "timed out"):
            self.client.submit_file(self.path)
        run.side_effect = subprocess.CalledProcessError(1, "ffmpeg", stderr="bad input\n")
        with self.assertRaisesRegex(AudioTagConversionError, "bad input"):
            self.client.submit_file(self.path)
        run.side_effect = lambda command, **kwargs: subprocess.CompletedProcess(command, 0, "", "")
        with self.assertRaisesRegex(AudioTagConversionError, "no audio"):
            self.client.submit_file(self.path)

    def test_ffmpeg_missing_from_path(self):
        script = """
import sys
from music_identifier import AudioTag, AudioTagConversionError

client = AudioTag("key", env_file=None)
try:
    client.submit_file(sys.argv[1])
except AudioTagConversionError as exc:
    assert "ffmpeg was not found" in str(exc)
else:
    raise AssertionError("Expected a missing ffmpeg error")
"""
        env = os.environ.copy()
        env["PATH"] = self.directory.name
        result = subprocess.run([sys.executable, "-c", script, str(self.path)], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not installed")
    def test_real_ffmpeg_conversion(self):
        source = Path(self.directory.name) / "source.wav"
        with wave.open(str(source), "wb") as audio:
            audio.setnchannels(2)
            audio.setsampwidth(2)
            audio.setframerate(44100)
            frames = (
                struct.pack("<hh", *(int(8000 * math.sin(2 * math.pi * 440 * i / 44100)),) * 2)
                for i in range(44100 * 20)
            )
            audio.writeframes(b"".join(frames))
        destination = Path(self.directory.name) / "out.wav"
        self.client._convert(source, destination, 5, 8)
        with wave.open(str(destination), "rb") as audio:
            self.assertEqual((audio.getnchannels(), audio.getsampwidth(), audio.getframerate()), (1, 2, 8000))
            self.assertAlmostEqual(audio.getnframes() / audio.getframerate(), 8, places=1)

    @patch(f"{CLIENT}.time.sleep")
    @patch(f"{CLIENT}.requests.post")
    @patch(f"{CLIENT}.subprocess.run", side_effect=fake_ffmpeg)
    def test_identify_polls_until_complete(self, run, post, sleep):
        post.side_effect = [
            response({"success": True, "token": "abc", "job_status": "wait"}),
            response({"success": True, "error": None, "result": "wait"}),
            response({"success": True, "error": None, "result": "wait"}),
            response(FOUND),
        ]
        self.assertIs(self.client.identify_file(self.path), FOUND)
        polls = [call.kwargs["data"] for call in post.call_args_list[1:]]
        self.assertEqual(polls, [{"apikey": "test-key", "action": "get_result", "token": "abc"}] * 3)
        self.assertEqual(sleep.call_count, 3)
        sleep.assert_called_with(0.01)

    @patch(f"{CLIENT}.time.monotonic", side_effect=[0, 1, 200])
    @patch(f"{CLIENT}.time.sleep")
    @patch(f"{CLIENT}.requests.post")
    @patch(f"{CLIENT}.subprocess.run", side_effect=fake_ffmpeg)
    def test_poll_timeout(self, run, post, sleep, monotonic):
        post.side_effect = [response({"success": True, "token": "abc"})] + [
            response({"success": True, "result": "wait"})
        ] * 5
        with self.assertRaisesRegex(AudioTagError, "did not finish within 120 seconds"):
            self.client.identify_file(self.path)

    @patch(f"{CLIENT}.requests.post")
    def test_missing_token_and_service_errors(self, post):
        post.return_value = response({"success": True, "job_status": "wait"})
        with self.assertRaisesRegex(AudioTagError, "job token"):
            self.client.identify_file(self.path, convert=False)
        post.return_value = response({"success": False, "error": "audio is too short", "token": None})
        with self.assertRaises(AudioTagAPIError) as caught:
            self.client.identify_file(self.path, convert=False)
        self.assertIsInstance(caught.exception, MusicIdentifierError)
        self.assertEqual(caught.exception.message, "audio is too short")
        self.assertIsNone(caught.exception.hint)

    @patch(f"{CLIENT}.requests.post")
    def test_large_upload_hint(self, post):
        post.return_value = response({"success": False, "error": "no file received"})
        with self.assertRaises(AudioTagAPIError) as caught:
            self.client.submit_file(self.path, convert=False)
        self.assertIsNone(caught.exception.hint)
        large = Path(self.directory.name) / "large.ogg"
        large.write_bytes(b"\0" * 1_600_000)
        with self.assertRaisesRegex(AudioTagAPIError, "no file received.*about 2 MB"):
            self.client.submit_file(large, convert=False)

    @patch(f"{CLIENT}.requests.post")
    def test_protocol_and_network_errors(self, post):
        for payload in (
            {"success": False, "error": None},
            {"success": False},
            {"result": "found"},
            {"success": "true"},
            [],
        ):
            post.return_value = response(payload)
            with self.subTest(payload=payload), self.assertRaises(AudioTagError):
                self.client.get_result("abc")
        post.return_value = response(None)
        post.return_value.json.side_effect = ValueError()
        with self.assertRaisesRegex(AudioTagError, "invalid JSON"):
            self.client.get_result("abc")
        post.return_value.raise_for_status.side_effect = requests.HTTPError("HTTP 502")
        with self.assertRaisesRegex(AudioTagError, "HTTP 502"):
            self.client.get_result("abc")
        post.return_value = response({"success": True, "result": "wait"})
        post.return_value.raise_for_status.side_effect = requests.HTTPError("HTTP 502")
        with self.assertRaisesRegex(AudioTagError, "HTTP 502"):
            self.client.get_result("abc")
        post.side_effect = requests.ConnectionError("unavailable")
        with self.assertRaisesRegex(AudioTagError, "unavailable"):
            self.client.get_result("abc")

    def test_match_conversion(self):
        matches = audiotag_matches(FOUND)
        self.assertEqual(len(matches), 3)
        first = matches[0]
        self.assertIsInstance(first, AudioTagMatch)
        self.assertIsInstance(first, Match)
        self.assertEqual(
            (first.provider, first.title, first.artist, first.album), ("audiotag", "Song", "Artist", "Album")
        )
        self.assertEqual((first.year, first.confidence, first.time, first.duration), (2001, 321, "100 - 200", None))
        self.assertEqual((matches[1].title, matches[1].year, matches[1].confidence), ("Song (Remix)", 2002, 321))
        self.assertEqual(
            (matches[2].title, matches[2].artists, matches[2].albums, matches[2].year), ("Other", (), (), None)
        )
        self.assertEqual(matches[2].confidence, 285.5)
        unknown_years = {
            "success": True,
            "result": "found",
            "data": [{"tracks": [["A", "B", "C", 0], ["A", "B", "C", "0"]]}],
        }
        self.assertEqual([match.year for match in audiotag_matches(unknown_years)], [None, None])
        self.assertEqual(audiotag_matches({"success": True, "result": "not found"}), [])
        self.assertEqual(audiotag_matches({"success": True, "result": "found", "data": []}), [])
        invalid = (
            {"success": True, "result": "wait"},
            {"success": True, "result": "no recognition result found for the token"},
            {"success": True, "result": "found"},
            {"success": True, "result": "found", "data": [1]},
            {"success": True, "result": "found", "data": [{"tracks": "x"}]},
            {"success": True, "result": "found", "data": [{"tracks": ["x"]}]},
            {"success": True, "result": "found", "data": [{"tracks": [[5]]}]},
            {"success": True, "result": "found", "data": [{"tracks": [["a", "b", "c", "year"]]}]},
            {"success": True, "result": "found", "data": [{"tracks": [], "confidence": True}]},
            {"success": True, "result": "found", "data": [{"tracks": [], "time": 5}]},
        )
        for raw in invalid:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                audiotag_matches(raw)

    @patch(f"{CLIENT}.time.sleep")
    @patch(f"{CLIENT}.requests.post")
    def test_recognize(self, post, sleep):
        post.side_effect = [response({"success": True, "token": "abc"}), response(FOUND)]
        self.assertEqual(len(self.client.recognize(self.path, convert=False)), 3)
        post.side_effect = [
            response({"success": True, "token": "abc"}),
            response({"success": True, "result": "not found"}),
        ]
        self.assertEqual(self.client.recognize(self.path, convert=False), [])
        post.side_effect = [
            response({"success": True, "token": "abc"}),
            response({"success": True, "result": "found", "data": [1]}),
        ]
        with self.assertRaisesRegex(AudioTagError, "invalid result"):
            self.client.recognize(self.path, convert=False)

    def run_cli(self, args, response=None, error=None, key_error=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch("sys.argv", ["music-identify", *args]),
            patch("music_identifier.cli.AudioTag", side_effect=key_error) as client_class,
            patch("music_identifier.cli.AcoustID") as acoustid,
            patch("music_identifier.cli.AudD") as audd,
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            client = client_class.return_value
            client.identify_file.return_value = response
            client.identify_file.side_effect = error
            client.recognize.side_effect = lambda path, client=client, **kw: AudioTag.recognize(client, path, **kw)
            try:
                code = main()
            except SystemExit as exc:
                code = exc.code
            acoustid.assert_not_called()
            audd.assert_not_called()
        return code, stdout.getvalue(), stderr.getvalue(), client

    def test_cli_raw_and_clean_with_options(self):
        code, out, err, client = self.run_cli(["track.ogg", "--provider", "audiotag"], FOUND)
        self.assertEqual((code, err, json.loads(out)), (0, "", FOUND))
        client.identify_file.assert_called_once_with("track.ogg")
        code, out, err, client = self.run_cli(
            ["track.ogg", "--provider", "audiotag", "--start-time", "10", "--time-len", "15"], FOUND
        )
        self.assertEqual((code, err), (0, ""))
        client.identify_file.assert_called_once_with("track.ogg", start_time=10.0, time_len=15.0)
        code, out, err, client = self.run_cli(["track.ogg", "--provider", "audiotag", "--format", "clean"], FOUND)
        data = json.loads(out)
        self.assertEqual((code, err, len(data)), (0, "", 3))
        self.assertEqual(
            (data[0]["provider"], data[0]["year"], data[0]["artist"], data[0]["album"]),
            ("audiotag", 2001, "Artist", "Album"),
        )
        self.assertEqual(data[0]["confidence"], 321)

    def test_cli_errors_and_provider_specific_options(self):
        code, out, err, _ = self.run_cli(["track.ogg", "--provider", "audiotag"], error=AudioTagError("failed"))
        self.assertEqual((code, out, err), (1, "", "Error: failed\n"))
        code, out, err, _ = self.run_cli(["track.ogg", "--provider", "audiotag"], key_error=ValueError("Set key"))
        self.assertEqual((code, out, err), (1, "", "Error: Set key\n"))
        code, out, err, _ = self.run_cli(["track.ogg", "--provider", "audd", "--time-len", "10"])
        self.assertEqual((code, out), (2, ""))
        self.assertIn("only supported with --provider audiotag", err)


if __name__ == "__main__":
    unittest.main()
