"""
Fetch the user's latest N diary entries from Letterboxd via RSS
and write them to a CSV for use as Rankle test data.

Usage:
    uv run --with httpx testing/scripts/fetch_letterboxd_diary.py [--n 50] [--output testing/data/films.csv]

Uses the public RSS feed — no API key needed.
"""

import argparse
import csv
import re
import sys
from xml.etree import ElementTree

try:
    import httpx
except ImportError:
    print("Missing dependency. Run: uv run --with httpx <script>")
    sys.exit(1)

USERNAME = "btanen"
RSS_URL = f"https://letterboxd.com/{USERNAME}/rss/"

# XML namespaces used in the Letterboxd RSS feed
NS = {
    "letterboxd": "https://letterboxd.com",
    "dc": "http://purl.org/dc/elements/1.1/",
}


def fetch_diary(n: int) -> list[dict]:
    """Fetch diary entries from the RSS feed."""
    resp = httpx.get(RSS_URL)
    resp.raise_for_status()

    root = ElementTree.fromstring(resp.content)
    items = root.findall(".//item")

    entries = []
    for item in items:
        if len(entries) >= n:
            break

        # Only include diary entries (items with a watched date)
        watched_date = item.findtext("letterboxd:watchedDate", namespaces=NS)
        if not watched_date:
            continue

        film_title = item.findtext("letterboxd:filmTitle", namespaces=NS) or ""
        film_year = item.findtext("letterboxd:filmYear", namespaces=NS) or ""
        rating = item.findtext("letterboxd:memberRating", namespaces=NS) or ""
        letterboxd_url = item.findtext("link") or ""

        # Extract poster URL from the CDATA description
        description = item.findtext("description") or ""
        poster_match = re.search(r'<img src="([^"]+)"', description)
        poster_url = poster_match.group(1) if poster_match else ""

        entries.append({
            "film_name": film_title,
            "year": film_year,
            "rating": rating,
            "watched_date": watched_date,
            "poster_url": poster_url,
            "letterboxd_url": letterboxd_url,
        })

    return entries


def main():
    parser = argparse.ArgumentParser(description="Fetch Letterboxd diary entries for Rankle test data")
    parser.add_argument("--n", type=int, default=50, help="Number of entries to fetch (default: 50)")
    parser.add_argument("--output", type=str, default="testing/data/films.csv", help="Output CSV path")
    args = parser.parse_args()

    print(f"Fetching {args.n} most recent diary entries for {USERNAME}...")
    entries = fetch_diary(args.n)
    print(f"Got {len(entries)} entries.")

    fieldnames = ["film_name", "year", "rating", "watched_date", "poster_url", "letterboxd_url"]
    with open(args.output, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(entries)

    print(f"Wrote {len(entries)} entries to {args.output}")


if __name__ == "__main__":
    main()
