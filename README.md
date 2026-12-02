# Music Identifier

A Python client and command-line tool for identifying local audio using [AcoustID](https://acoustid.org/) [AudD](https://audd.io/), or [AudioTag](https://audiotag.info/).

AudioTag uploads audio and is charged according to its pricing; see its [site](https://audiotag.info/) before using it. AcoustID uses Chromaprint to generate a fingerprint locally; only the fingerprint and duration are sent, not the audio file. AudD uploads the audio file to its service and may charge for requests; see its [pricing and terms](https://audd.io/) before using it.

The public AcoustID service is free for **non-commercial use**. See its [usage guidelines](https://acoustid.org/webservice). Matches depend on the AcoustID and MusicBrainz databases.

The wrapper is licensed under the [MIT license](LICENSE); that license does not change the terms of third-party services.

## Setup

Python 3.10 or later is required. To use AcoustID, install Chromaprint's `fpcalc` and ensure it is on `PATH`. On Debian/Ubuntu:

```sh
sudo apt install libchromaprint-tools python3-venv
```

For other platforms, see [Chromaprint downloads](https://acoustid.org/chromaprint). Install the Python package from this directory:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

Chromaprint is only needed when fingerprinting a local file with AcoustID. Importing the package, constructing the client, and looking up an existing fingerprint or AcoustID do not require `fpcalc`. If it is unavailable when fingerprinting, the client raises `AcoustIDFingerprintError`. AudD does not require `fpcalc`.

Register an [AcoustID application](https://acoustid.org/new-application) for an application key. Obtain your separate user key from your [AcoustID API key page](https://acoustid.org/api-key). Add both to `.env` in the current working directory:

```dotenv
ACOUSTID_API_KEY=your_application_key
ACOUSTID_USER_KEY=your_user_key
```

AcoustID says the user key is optional until January 1, 2027, when it becomes required for lookups. Keep keys private; `.env` is ignored by Git. Environment variables take precedence over `.env`, and explicit constructor arguments take precedence over both.

For AudD, [obtain an API token](https://dashboard.audd.io/) and set `AUDD_API_KEY` in the environment or `.env`. The same precedence rules apply. You only need credentials for the provider you use.

For AudioTag, set `AUDIOTAG_API_KEY` the same way. By default the client uses `ffmpeg` (which must be on `PATH`) to extract the analyzed window as a small 8 kHz mono WAV before uploading. In testing, the service rejected uploads of roughly 2 MB or more with "no file received", despite larger documented limits, so this keeps uploads small. Pass `convert=False` in Python to upload the original file instead.

## Command line

```sh
music-identify ~/path/to/track.ogg --provider acoustid
music-identify ~/path/to/track.ogg --provider acoustid --format clean
music-identify ~/path/to/clip.ogg --provider audd --format clean
music-identify ~/path/to/track.ogg --provider audiotag --start-time 30 --time-len 25
music-identify --version
```

`--start-time` and `--time-len` (seconds; default 0 and 30) apply only to AudioTag. AudioTag results include `year` (omitted when unknown), `confidence` (which can exceed 100), and `time`.

AcoustID is the default provider. By default (or with `--format raw`), the command prints the service's unmodified JSON response; `"results": []` means no AcoustID match, while AudD returns `"result": null` for no match. With `--format clean`, it prints a JSON array with one object per recording candidate:

```json
[
  {
    "provider": "acoustid",
    "acoustid": "acoustid-uuid",
    "score": 0.98,
    "recording_id": "musicbrainz-uuid",
    "title": "Track",
    "artists": ["Artist"],
    "albums": ["Album"],
    "duration": 234,
    "artist": "Artist",
    "album": "Album"
  }
]
```

Clean output is `[]` for no match. A match without recording metadata remains in the array with `null` fields and empty lists. The first album is a convenience, not a definitive identification. Errors are printed to stderr with a nonzero exit status.

## Python API

```python
from music_identifier import AcoustID, AcoustIDError

client = AcoustID()  # Reads the environment or .env
try:
    matches = client.recognize("track.ogg")
    if not matches:
        print("No match")
    for match in matches:
        print(match.title, match.artist, match.album, match.score)
except AcoustIDError as exc:
    print("Identification failed:", exc)
```

`recognize(path)` returns AcoustID `RecordingMatch` objects in the service's order, with one entry per recording. These extend the shared `Match` type, whose attributes include `provider`, `title`, `artist`, `album`, `artists`, `albums`, and `duration`. AcoustID additionally provides `score`, `recording_id`, and `acoustid`. Provider scores are not necessarily comparable across services. `artists` and `albums` retain all available names as tuples. `artist` joins artist names for display; `album` is the first available release title, not a definitive identification. Optional fields are `None` when unavailable. A fingerprint match with no recording metadata remains in the list. An empty list means no match.

You can also work with the unmodified JSON dictionaries:

```python
from music_identifier import AcoustID, AcoustIDAPIError, AcoustIDFingerprintError, recording_matches

client = AcoustID("application-key", user_key="personal-user-key")

try:
    response = client.identify_file("track.ogg", metadata=("recordings", "isrcs"))
    candidates = recording_matches(response)
    duration, fingerprint = client.fingerprint_file("track.ogg")
    raw_ids = client.lookup(duration, fingerprint, metadata=("recordingids",))
    track = client.lookup_track("9ff43b6a-4f16-427c-93c2-92307ca505e0")
except AcoustIDAPIError as exc:
    print(exc.code, exc.message)
except AcoustIDFingerprintError as exc:
    print("Could not fingerprint:", exc)
```

`identify_file`, `lookup`, and `lookup_track` accept a `metadata` iterable; the default is `("recordings", "releases")`. Pass an empty iterable for IDs only. See the [AcoustID lookup documentation](https://acoustid.org/webservice#lookup) for available fields and response shapes. `recording_matches` converts successful lookup responses into candidate objects.

`fingerprint_file(path)` returns the full file duration and a fingerprint; `lookup` sends the duration as whole seconds. `fpcalc` normally fingerprints up to the first 120 seconds while reporting full duration. `AcoustIDAPIError` and `AcoustIDFingerprintError` are subclasses of `AcoustIDError`, itself a subclass of the shared `MusicIdentifierError`; HTTP, network, and malformed-response errors also raise `AcoustIDError`. Invalid configuration or arguments raise `ValueError`, and file access errors raise `OSError`. The client spaces lookup requests within the same Python process to honor AcoustID's three-requests-per-second limit. If multiple processes or other clients share your usage, coordinate their request rates too.

If AcoustID reports `invalid API key`, check that `ACOUSTID_API_KEY` is the application key, not your personal user key. Put the personal key in `ACOUSTID_USER_KEY`. Environment variables override values in `.env`, so also check for stale exported values without sharing them.

This wrapper covers fingerprint and track-ID lookups, not submissions or user-key linking.

### AudD

```python
from music_identifier import AudD, AudDAPIError

client = AudD()  # Reads AUDD_API_KEY from the environment or .env
try:
    matches = client.recognize("clip.ogg")
    for match in matches:
        print(match.title, match.artist, match.album, match.song_link)
except AudDAPIError as exc:
    print(exc.code, exc.message)
```

`AudD("token", env_file=None)` supplies a token explicitly and disables reading `.env`. `identify_file(path)` returns the original response dictionary, and `audd_matches(response)` converts a successful response to a list of `AudDMatch` objects (empty for no match). The standard endpoint returns at most one match. `AudDMatch` extends `Match` with `release_date`, `label`, `timecode`, and `song_link`. The service's artist string is retained as a single `artists` entry rather than splitting it; `duration` is `None` because the standard response does not provide it. The timecode is the position of the recognized fragment in the song, not its duration.

AudD uploads the supplied file; do not send audio you are not permitted to share. Its [standard endpoint](https://docs.audd.io/) accepts files up to 10 MB and is intended for short clips; it recognizes only the first 12 seconds. This client does not trim files or implement the enterprise or streaming endpoints. AudD can charge for requests; consult its current pricing. `AudDAPIError` exposes service error details and extends `AudDError`, which also covers network and malformed-response errors. Invalid configuration raises `ValueError`, and file access errors raise `OSError`.

### AudioTag

```python
from music_identifier import AudioTag, AudioTagAPIError

client = AudioTag()  # Reads AUDIOTAG_API_KEY from the environment or .env
try:
    for match in client.recognize("track.ogg", start_time=30, time_len=25):
        print(match.title, match.artist, match.album, match.year, match.confidence)
except AudioTagAPIError as exc:
    print(exc)
```

`identify_file(path, ...)` submits the file, polls until the result is ready, and returns the final response dictionary; `submit_file` and `get_result(token)` expose the two steps, and `audiotag_matches(response)` converts a response to `AudioTagMatch` objects (extending `Match` with `year`, `confidence`, and `time`; empty for no match). Each service candidate can list several alternative tracks, and all are returned. Polling is tuned with `poll_interval`, `poll_timeout`, and `convert_timeout` constructor options. `AudioTagAPIError` covers service errors, `AudioTagConversionError` covers ffmpeg problems, and both extend `AudioTagError`, which also covers network and malformed-response errors. The service documents a 5 second minimum, but in testing it rejected a 6 second window as too short; use 15 to 30 seconds.

## Tests

```sh
python -m unittest discover -s tests -v
```

Tests mock the network by default; they do not verify your key. When `fpcalc` is available, the integration test generates a WAV file and verifies real fingerprinting and the lookup request. It skips if `fpcalc` is missing; set `REQUIRE_FPCALC=1` to make its absence a failure, as CI does.

For an optional live AcoustID lookup, install `fpcalc`, set `ACOUSTID_LIVE_TEST=1`, and export `ACOUSTID_API_KEY` and, when required by AcoustID, `ACOUSTID_USER_KEY` in the environment. This sends a fingerprint of generated audio to the service; it does not assert that a match exists. The live test does not read keys from `.env` and is not run in CI:

```sh
ACOUSTID_LIVE_TEST=1 python -m unittest discover -s tests -p test_fpcalc_integration.py -v
```

## Release preparation

CI tests Python 3.10–3.14 and builds and checks both distributions. The package version is defined in `music_identifier/_version.py` and is also exposed as `music_identifier.__version__`. To validate a release locally:

```sh
python -m pip install -e ".[dev]"
python -m ruff check .
python -m ruff format --check .
python -m build
python -m twine check dist/*
```

Ruff uses a 120-character line length. Run `python -m ruff format .` to apply formatting.

Publishing is not configured or automatic. Before a first release, confirm the PyPI name is available and set up a PyPI project and [Trusted Publishing](https://docs.pypi.org/trusted-publishers/); the repository URLs currently point to a private GitHub repository.
See the [changelog](CHANGELOG.md) for release history.
