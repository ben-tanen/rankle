"""
Fetch the user's N most recently saved (liked) tracks from Spotify
and write them to a CSV for use as Rankle test data.

Usage:
    uv run --with spotipy testing/scripts/fetch_saved_tracks.py [--n 50] [--output testing/data/songs.csv]

Requires: spotipy
Auth: credentials are pulled from 1Password via `op read`.
"""

import argparse
import csv
import os
import subprocess
import sys

try:
    import spotipy
    from spotipy import SpotifyOAuth
except ImportError:
    print("spotipy not installed. Run: uv add --dev spotipy")
    sys.exit(1)

OP_PREFIX = "op://Private/ic64cobvofwgl5aed2zbjolmfy"

def op_read(ref: str) -> str:
    return subprocess.check_output(["op", "read", ref], text=True).strip()

def authenticate() -> spotipy.Spotify:
    os.environ["SPOTIPY_CLIENT_ID"] = op_read(f"{OP_PREFIX}/client-id")
    os.environ["SPOTIPY_CLIENT_SECRET"] = op_read(f"{OP_PREFIX}/client-secret")
    os.environ["SPOTIPY_REDIRECT_URI"] = op_read(f"{OP_PREFIX}/redirect-url")

    auth_manager = SpotifyOAuth(scope="user-library-read")
    return spotipy.Spotify(auth_manager=auth_manager)

def fetch_saved_tracks(sp: spotipy.Spotify, n: int) -> list[dict]:
    tracks = []
    limit = min(n, 50)  # Spotify API max per request
    offset = 0

    while len(tracks) < n:
        batch = sp.current_user_saved_tracks(limit=limit, offset=offset)
        if not batch["items"]:
            break

        for item in batch["items"]:
            track = item["track"]
            album = track["album"]

            # Largest available album image
            artwork_url = album["images"][0]["url"] if album["images"] else ""

            tracks.append({
                "track_name": track["name"],
                "artist_name": ", ".join(a["name"] for a in track["artists"]),
                "album_name": album["name"],
                "track_id": track["id"],
                "preview_url": track.get("preview_url", ""),
                "album_artwork_url": artwork_url,
            })

            if len(tracks) >= n:
                break

        offset += limit

    return tracks

def main():
    parser = argparse.ArgumentParser(description="Fetch saved Spotify tracks for Rankle test data")
    parser.add_argument("--n", type=int, default=50, help="Number of tracks to fetch (default: 50)")
    parser.add_argument("--output", type=str, default="testing/data/songs.csv", help="Output CSV path")
    args = parser.parse_args()

    print(f"Authenticating with Spotify via 1Password...")
    sp = authenticate()

    print(f"Fetching {args.n} most recently saved tracks...")
    tracks = fetch_saved_tracks(sp, args.n)
    print(f"Got {len(tracks)} tracks.")

    fieldnames = ["track_name", "artist_name", "album_name", "track_id", "preview_url", "album_artwork_url"]
    with open(args.output, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(tracks)

    print(f"Wrote {len(tracks)} tracks to {args.output}")

if __name__ == "__main__":
    main()
