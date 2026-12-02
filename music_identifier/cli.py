"""Command-line music identification."""

import argparse
import json
import sys
from dataclasses import asdict

from ._version import __version__
from .exceptions import MusicIdentifierError
from .providers.acoustid import AcoustID
from .providers.audd import AudD


def main() -> int:
    parser = argparse.ArgumentParser(description="Identify a local audio file")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("path", help="Path to the audio file")
    parser.add_argument(
        "--provider",
        choices=("acoustid", "audd"),
        default="acoustid",
        help="Recognition provider (default: acoustid)",
    )
    parser.add_argument(
        "--format",
        choices=("raw", "clean"),
        default="raw",
        help="Output raw provider JSON (default) or cleaned recording matches as JSON",
    )
    args = parser.parse_args()
    try:
        client = AcoustID() if args.provider == "acoustid" else AudD()
        if args.format == "clean":
            matches = client.recognize(args.path)
            result = [{**asdict(match), "artist": match.artist, "album": match.album} for match in matches]
        else:
            result = client.identify_file(args.path)
    except (MusicIdentifierError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
