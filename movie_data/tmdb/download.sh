#!/bin/sh
# Refresh all matching US/GB productions using the TMDB API.
set -eu
cd "$(dirname "$0")"
# Replay daily releases after the historical export ends.
exec python3 export_csv.py --refresh "$@"
