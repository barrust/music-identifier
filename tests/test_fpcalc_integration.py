"""Integration tests using generated audio and the real Chromaprint executable."""

import math
import os
import shutil
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from music_identifier import AcoustID


def create_audio(path: Path) -> None:
    sample_rate = 8000
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(sample_rate)
        samples = (
            int(12000 * math.sin(2 * math.pi * (300 + (i // sample_rate) * 40) * i / sample_rate))
            for i in range(sample_rate * 20)
        )
        audio.writeframes(b"".join(struct.pack("<h", sample) for sample in samples))


class FpcalcIntegrationTests(unittest.TestCase):
    def setUp(self):
        if shutil.which("fpcalc") is None:
            if os.environ.get("REQUIRE_FPCALC") == "1" or os.environ.get("ACOUSTID_LIVE_TEST") == "1":
                self.fail("fpcalc is required for the requested integration tests but is not on PATH")
            self.skipTest("fpcalc is not installed")
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "generated.wav"
        create_audio(self.path)

    def test_real_fingerprint_and_lookup_request(self):
        client = AcoustID("test-app-key", env_file=None)
        duration, fingerprint = client.fingerprint_file(self.path)
        self.assertAlmostEqual(duration, 20, places=1)
        self.assertIsInstance(fingerprint, str)
        self.assertTrue(fingerprint)
        with patch("music_identifier.providers.acoustid.client.requests.post") as post:
            post.return_value.json.return_value = {"status": "ok", "results": []}
            result = client.identify_file(self.path)
        self.assertEqual(result, {"status": "ok", "results": []})
        self.assertEqual(post.call_args.kwargs["data"]["duration"], 20)
        self.assertEqual(post.call_args.kwargs["data"]["fingerprint"], fingerprint)
        self.assertEqual(post.call_args.kwargs["headers"]["Acoustid-App-Key"], "test-app-key")

    @unittest.skipUnless(os.environ.get("ACOUSTID_LIVE_TEST") == "1", "set ACOUSTID_LIVE_TEST=1 to run")
    def test_live_acoustid_lookup(self):
        app_key = os.environ.get("ACOUSTID_API_KEY")
        if not app_key:
            self.fail("ACOUSTID_LIVE_TEST=1 requires ACOUSTID_API_KEY in the environment")
        client = AcoustID(app_key, user_key=os.environ.get("ACOUSTID_USER_KEY"), env_file=None)
        response = client.identify_file(self.path)
        self.assertEqual(response["status"], "ok")
        self.assertIsInstance(response["results"], list)


if __name__ == "__main__":
    unittest.main()
