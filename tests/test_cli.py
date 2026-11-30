import contextlib
import io
import json
import unittest
from unittest.mock import patch

from music_identifier import AcoustIDError, __version__
from music_identifier.cli import main


class CommandLineTests(unittest.TestCase):
    def test_version_without_credentials(self):
        stdout = io.StringIO()
        with (
            patch("sys.argv", ["music-identify", "--version"]),
            patch("music_identifier.cli.AcoustID") as client_class,
            contextlib.redirect_stdout(stdout),
            self.assertRaises(SystemExit) as caught,
        ):
            main()
        self.assertEqual(caught.exception.code, 0)
        self.assertEqual(stdout.getvalue().strip(), f"music-identify {__version__}")
        client_class.assert_not_called()

    def run_cli(self, args, response=None, error=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch("sys.argv", ["music-identify", *args]),
            patch("music_identifier.cli.AcoustID") as client_class,
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            client = client_class.return_value
            client.identify_file.return_value = response
            client.identify_file.side_effect = error
            # Use the real conversion path while keeping the lookup mocked.
            from music_identifier import AcoustID

            client.recognize.side_effect = lambda path: AcoustID.recognize(client, path)
            exit_code = main()
        return exit_code, stdout.getvalue(), stderr.getvalue(), client

    def test_default_and_explicit_raw_output(self):
        raw = {"status": "ok", "results": [], "extra": "unchanged"}
        for args in (["track.ogg"], ["--provider", "acoustid", "--format", "raw", "track.ogg"]):
            with self.subTest(args=args):
                code, out, err, client = self.run_cli(args, raw)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(json.loads(out), raw)
                client.identify_file.assert_called_once_with("track.ogg")

    def test_clean_output_preserves_candidates_and_missing_fields(self):
        raw = {
            "status": "ok",
            "results": [
                {
                    "id": "id-1",
                    "score": 0.9,
                    "recordings": [
                        {
                            "id": "rec-1",
                            "title": "Song",
                            "duration": 230,
                            "artists": [{"name": "Artist A"}, {"name": "Artist B"}],
                            "releases": [{"title": "Album"}],
                        },
                        {"id": "rec-2", "title": "Alternative"},
                    ],
                },
                {"id": "id-2", "score": 0.5},
            ],
        }
        code, out, err, client = self.run_cli(["track.ogg", "--format", "clean"], raw)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            json.loads(out),
            [
                {
                    "provider": "acoustid",
                    "acoustid": "id-1",
                    "score": 0.9,
                    "recording_id": "rec-1",
                    "title": "Song",
                    "artists": ["Artist A", "Artist B"],
                    "albums": ["Album"],
                    "duration": 230,
                    "artist": "Artist A, Artist B",
                    "album": "Album",
                },
                {
                    "provider": "acoustid",
                    "acoustid": "id-1",
                    "score": 0.9,
                    "recording_id": "rec-2",
                    "title": "Alternative",
                    "artists": [],
                    "albums": [],
                    "duration": None,
                    "artist": None,
                    "album": None,
                },
                {
                    "provider": "acoustid",
                    "acoustid": "id-2",
                    "score": 0.5,
                    "recording_id": None,
                    "title": None,
                    "artists": [],
                    "albums": [],
                    "duration": None,
                    "artist": None,
                    "album": None,
                },
            ],
        )
        client.identify_file.assert_called_once_with("track.ogg")

    def test_clean_no_results(self):
        code, out, err, _ = self.run_cli(["--format", "clean", "track.ogg"], {"status": "ok", "results": []})
        self.assertEqual((code, json.loads(out), err), (0, [], ""))

    def test_error_and_malformed_response(self):
        code, out, err, _ = self.run_cli(["track.ogg", "--format", "clean"], error=AcoustIDError("API error"))
        self.assertEqual((code, out, err), (1, "", "Error: API error\n"))
        code, out, err, _ = self.run_cli(["track.ogg", "--format", "clean"], {"status": "ok", "results": [None]})
        self.assertEqual((code, out), (1, ""))
        self.assertIn("invalid recording metadata", err)

    def test_unknown_provider_is_rejected(self):
        stderr = io.StringIO()
        with (
            patch("sys.argv", ["music-identify", "track.ogg", "--provider", "other"]),
            patch("music_identifier.cli.AcoustID") as client_class,
            contextlib.redirect_stderr(stderr),
            self.assertRaises(SystemExit) as caught,
        ):
            main()
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("invalid choice", stderr.getvalue())
        client_class.assert_not_called()


if __name__ == "__main__":
    unittest.main()
