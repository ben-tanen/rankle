# Rankle

A web-based tool for ranking anything through pairwise matchups, powered by TrueSkill ratings. Upload a list of items (songs, movies, baby names, etc.), define how they're displayed, and iteratively rank them by picking winners in head-to-head comparisons.

## Features

- **Generic item support** — upload any CSV or JSON, define a per-tournament display template (Markdown or HTML with Jinja2 syntax)
- **TrueSkill ratings** — Bayesian rating system that tracks both skill estimate (mu) and uncertainty (sigma)
- **Binary or granular scoring** — simple left/right picks, or a 5-point scale (strong win, lean, draw)
- **Warm start** — include a `starting_score` column in your data to seed initial ratings
- **Stats overlay** — rankings table, D3 bump chart showing rank changes over time, convergence metrics
- **CSV export** — download current rankings with all original data columns
- **Keyboard shortcuts** — arrow keys for binary mode, number keys (1-5) for granular mode

## Setup

Requires Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```bash
# clone the repo
git clone <repo-url>
cd rankle

# install dependencies
uv sync
```

## Running

```bash
uv run uvicorn app.main:app --reload --port 8787
```

Then open [http://localhost:8787](http://localhost:8787).

The SQLite database (`rankle.db`) is created automatically on first run.

## Usage

1. Click **New Tournament** and fill in a name, scoring mode, and display template
2. Upload a CSV or JSON file with your items — the template auto-generates from your column names
3. Click **Start Matchups** and pick winners (or use keyboard shortcuts)
4. Open the **Stats** overlay to see rankings, the bump chart, and convergence metrics
5. Export rankings as CSV when you're happy with the results

### Display Templates

Templates use Jinja2 syntax to reference item data columns. For example, if your CSV has `name`, `artist`, and `album` columns:

**Markdown format:**
```
### {{ item.name }}
_{{ item.artist }}_ — {{ item.album }}
```

**HTML format:**
```html
<h3>{{ item.name }}</h3>
<p>{{ item.artist }} — {{ item.album }}</p>
```

You can include any HTML, including embedded players (Spotify iframes, images, etc.).

## Tech Stack

- **Backend:** FastAPI + SQLite
- **Frontend:** Jinja2 templates + HTMX + D3.js
- **Rating system:** TrueSkill (via `trueskill` Python package)
