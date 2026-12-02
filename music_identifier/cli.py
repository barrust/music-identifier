"""Command-line music identification."""

import argparse
import json
import sys
from dataclasses import asdict

from ._version import __version__
from .exceptions import MusicIdentifierError
from .providers.acoustid import AcoustID
from .providers.audd import AudD
from .providers.audiotag import AudioTag


def main() -> int:
    parser = argparse.ArgumentParser(description="Identify a local audio file")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("path", help="Path to the audio file")
    parser.add_argument(
        "--provider",
        choices=("acoustid", "audd", "audiotag"),
        default="acoustid",
        help="Recognition provider (default: acoustid)",
    )
    parser.add_argument(
        "--format",
        choices=("raw", "clean"),
        default="raw",
        help="Output raw provider JSON (default) or cleaned recording matches as JSON",
    )
    parser.add_argument(
        "--start-time", type=float, help="AudioTag only: seconds to skip before identifying (default: 0)"
    )
    parser.add_argument("--time-len", type=float, help="AudioTag only: seconds of audio to identify (default: 30)")
    args = parser.parse_args()
    options = {
        name: value
        for name, value in (("start_time", args.start_time), ("time_len", args.time_len))
        if value is not None
    }
    if options and args.provider != "audiotag":
        parser.error("--start-time and --time-len are only supported with --provider audiotag")
    try:
        if args.provider == "acoustid":
            client = AcoustID()
        elif args.provider == "audd":
            client = AudD()
        else:
            client = AudioTag()
        if args.format == "clean":
            matches = client.recognize(args.path, **options)
            result = [{**asdict(match), "artist": match.artist, "album": match.album} for match in matches]
        else:
            result = client.identify_file(args.path, **options)
    except (MusicIdentifierError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
