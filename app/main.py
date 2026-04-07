import csv
import io
import json
import os
import secrets
from contextlib import asynccontextmanager

import markdown
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import URLSafeTimedSerializer
from jinja2.sandbox import SandboxedEnvironment
from starlette.middleware.base import BaseHTTPMiddleware

from . import trueskill_service as ts
from .database import get_db, init_db

templates = Jinja2Templates(directory="app/templates")
sandbox_env = SandboxedEnvironment()

RANKLE_PASSWORD = os.environ.get("RANKLE_PASSWORD", "")
SECRET_KEY = os.environ.get("RANKLE_SECRET_KEY", secrets.token_hex(32))
SESSION_MAX_AGE = 60 * 60 * 24 * 30  # 30 days
signer = URLSafeTimedSerializer(SECRET_KEY)


class AuthMiddleware(BaseHTTPMiddleware):
    EXEMPT_PATHS = {"/login", "/static"}

    async def dispatch(self, request: Request, call_next):
        if not RANKLE_PASSWORD:
            return await call_next(request)

        path = request.url.path
        if any(path.startswith(p) for p in self.EXEMPT_PATHS):
            return await call_next(request)

        token = request.cookies.get("rankle_session")
        if token:
            try:
                signer.loads(token, max_age=SESSION_MAX_AGE)
                return await call_next(request)
            except Exception:
                pass

        return RedirectResponse(url="/login", status_code=302)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(lifespan=lifespan)
app.add_middleware(AuthMiddleware)
app.mount("/static", StaticFiles(directory="app/static"), name="static")


def render_item_template(template_str: str, item_data: dict, template_format: str = "html") -> str:
    """Render an item's display template safely using SandboxedEnvironment."""
    try:
        tmpl = sandbox_env.from_string(template_str)
        rendered = tmpl.render(item=item_data)
        if template_format == "markdown":
            rendered = markdown.markdown(rendered.replace("\r\n", "\n"), extensions=["nl2br"])
        return rendered
    except Exception:
        # fallback: show raw data
        return f"<pre>{json.dumps(item_data, indent=2)}</pre>"


def parse_items_file(content: bytes, filename: str) -> list[dict]:
    """Parse a CSV or JSON file into a list of item dicts."""
    text = content.decode("utf-8")
    if filename.endswith(".json"):
        data = json.loads(text)
        if isinstance(data, dict):
            data = [data]
        return data
    else:
        reader = csv.DictReader(io.StringIO(text))
        return list(reader)


# --- Auth ---


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, error: str = ""):
    return templates.TemplateResponse("login.html", {"request": request, "error": error})


@app.post("/login")
async def login_submit(request: Request, password: str = Form(...)):
    if secrets.compare_digest(password, RANKLE_PASSWORD):
        token = signer.dumps("authenticated")
        response = RedirectResponse(url="/", status_code=302)
        response.set_cookie("rankle_session", token, max_age=SESSION_MAX_AGE, httponly=True, samesite="lax")
        return response
    return templates.TemplateResponse("login.html", {"request": request, "error": "Wrong password."}, status_code=401)


# --- Home page ---


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    db = get_db()
    tournaments = db.execute("""
        SELECT t.*,
               COUNT(DISTINCT i.id) as item_count,
               COUNT(DISTINCT m.id) as matchup_count
        FROM tournaments t
        LEFT JOIN items i ON i.tournament_id = t.id AND i.excluded = 0
        LEFT JOIN matchups m ON m.tournament_id = t.id
        GROUP BY t.id
        ORDER BY t.updated_at DESC
    """).fetchall()
    db.close()
    return templates.TemplateResponse("home.html", {
        "request": request,
        "tournaments": tournaments,
    })


# --- Tournament CRUD ---


@app.get("/tournaments/new", response_class=HTMLResponse)
async def new_tournament(request: Request):
    return templates.TemplateResponse("tournament_new.html", {
        "request": request,
    })


@app.post("/tournaments")
async def create_tournament(
    name: str = Form(...),
    description: str = Form(""),
    display_template: str = Form(...),
    scoring_mode: str = Form("binary"),
    template_format: str = Form("markdown"),
    items_file: UploadFile = File(...),
):
    db = get_db()

    cursor = db.execute(
        "INSERT INTO tournaments (name, description, display_template, scoring_mode, template_format) VALUES (?, ?, ?, ?, ?)",
        (name, description, display_template, scoring_mode, template_format),
    )
    tournament_id = cursor.lastrowid

    # parse and insert items
    content = await items_file.read()
    items = parse_items_file(content, items_file.filename or "items.csv")
    _insert_items(db, tournament_id, items)

    db.commit()
    db.close()
    return RedirectResponse(f"/tournaments/{tournament_id}", status_code=303)


@app.get("/tournaments/{tournament_id}", response_class=HTMLResponse)
async def tournament_detail(request: Request, tournament_id: int):
    db = get_db()
    tournament = db.execute(
        "SELECT * FROM tournaments WHERE id = ?", (tournament_id,)
    ).fetchone()
    item_count = db.execute(
        "SELECT COUNT(*) as cnt FROM items WHERE tournament_id = ? AND excluded = 0", (tournament_id,)
    ).fetchone()["cnt"]
    matchup_count = db.execute(
        "SELECT COUNT(*) as cnt FROM matchups WHERE tournament_id = ?",
        (tournament_id,),
    ).fetchone()["cnt"]
    excluded_items = db.execute(
        "SELECT id, data FROM items WHERE tournament_id = ? AND excluded = 1 ORDER BY mu DESC",
        (tournament_id,),
    ).fetchall()
    excluded = []
    for item in excluded_items:
        data = json.loads(item["data"])
        name = next((v for v in data.values() if isinstance(v, str)), f"Item {item['id']}")
        excluded.append({"id": item["id"], "name": name})
    db.close()
    return templates.TemplateResponse("tournament_detail.html", {
        "request": request,
        "tournament": tournament,
        "item_count": item_count,
        "matchup_count": matchup_count,
        "excluded_items": excluded,
    })


@app.get("/tournaments/{tournament_id}/edit", response_class=HTMLResponse)
async def edit_tournament(request: Request, tournament_id: int):
    db = get_db()
    tournament = db.execute(
        "SELECT * FROM tournaments WHERE id = ?", (tournament_id,)
    ).fetchone()
    sample_items = db.execute(
        "SELECT data FROM items WHERE tournament_id = ? LIMIT 5", (tournament_id,)
    ).fetchall()
    db.close()
    sample_data = [json.loads(row["data"]) for row in sample_items]
    columns = list(sample_data[0].keys()) if sample_data else []
    return templates.TemplateResponse("tournament_edit.html", {
        "request": request,
        "tournament": tournament,
        "sample_data": sample_data,
        "columns": columns,
    })


@app.post("/tournaments/{tournament_id}/edit")
async def update_tournament(
    tournament_id: int,
    name: str = Form(...),
    description: str = Form(""),
    display_template: str = Form(...),
    template_format: str = Form("markdown"),
):
    db = get_db()
    db.execute(
        "UPDATE tournaments SET name = ?, description = ?, display_template = ?, template_format = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (name, description, display_template, template_format, tournament_id),
    )
    db.commit()
    db.close()
    return RedirectResponse(f"/tournaments/{tournament_id}", status_code=303)


@app.post("/tournaments/{tournament_id}/delete")
async def delete_tournament(tournament_id: int):
    db = get_db()
    db.execute("DELETE FROM tournaments WHERE id = ?", (tournament_id,))
    db.commit()
    db.close()
    return RedirectResponse("/", status_code=303)


@app.post("/tournaments/{tournament_id}/reset")
async def reset_tournament(tournament_id: int):
    db = get_db()
    db.execute("DELETE FROM matchups WHERE tournament_id = ?", (tournament_id,))

    # reset ratings, restoring starting_score if present
    items = db.execute(
        "SELECT id, data FROM items WHERE tournament_id = ?", (tournament_id,)
    ).fetchall()
    for item in items:
        data = json.loads(item["data"])
        starting_score = None
        try:
            starting_score = float(data.get("starting_score"))
        except (ValueError, TypeError):
            pass
        mu, sigma = ts.create_rating(starting_score)
        db.execute(
            "UPDATE items SET mu = ?, sigma = ?, matchup_count = 0 WHERE id = ?",
            (mu, sigma, item["id"]),
        )

    db.commit()
    db.close()
    return RedirectResponse(f"/tournaments/{tournament_id}", status_code=303)


@app.post("/tournaments/{tournament_id}/items")
async def add_items(tournament_id: int, items_file: UploadFile = File(...)):
    db = get_db()
    content = await items_file.read()
    items = parse_items_file(content, items_file.filename or "items.csv")
    _insert_items(db, tournament_id, items)
    db.commit()
    db.close()
    return RedirectResponse(f"/tournaments/{tournament_id}", status_code=303)


@app.post("/tournaments/{tournament_id}/items/{item_id}/exclude")
async def exclude_item(request: Request, tournament_id: int, item_id: int):
    db = get_db()
    db.execute("UPDATE items SET excluded = 1 WHERE id = ? AND tournament_id = ?", (item_id, tournament_id))
    db.commit()

    # if called from HTMX (matchup page), return next matchup
    if request.headers.get("HX-Request"):
        tournament = db.execute("SELECT * FROM tournaments WHERE id = ?", (tournament_id,)).fetchone()
        matchup_count = db.execute(
            "SELECT COUNT(*) as cnt FROM matchups WHERE tournament_id = ?", (tournament_id,)
        ).fetchone()["cnt"]
        item_a, item_b, rendered_a, rendered_b = _get_next_matchup(
            db, tournament_id, tournament["display_template"], tournament["template_format"]
        )
        convergence_pct = _convergence_pct(db, tournament_id)
        leaderboard = _mini_leaderboard(db, tournament_id)
        db.close()
        return templates.TemplateResponse("partials/matchup_content.html", {
            "request": request,
            "tournament": tournament,
            "item_a": item_a,
            "item_b": item_b,
            "rendered_a": rendered_a,
            "rendered_b": rendered_b,
            "matchup_count": matchup_count,
            "convergence_pct": convergence_pct,
            "leaderboard": leaderboard,
            "is_htmx": True,
        })

    db.close()
    return RedirectResponse(f"/tournaments/{tournament_id}", status_code=303)


@app.post("/tournaments/{tournament_id}/items/{item_id}/include")
async def include_item(tournament_id: int, item_id: int):
    db = get_db()
    db.execute("UPDATE items SET excluded = 0 WHERE id = ? AND tournament_id = ?", (item_id, tournament_id))
    db.commit()
    db.close()
    return RedirectResponse(f"/tournaments/{tournament_id}", status_code=303)


def _insert_items(db, tournament_id: int, items: list[dict]):
    """Insert items into the DB, handling optional starting_score."""
    for item in items:
        starting_score = None
        if "starting_score" in item:
            try:
                starting_score = float(item["starting_score"])
            except (ValueError, TypeError):
                pass

        mu, sigma = ts.create_rating(starting_score)
        db.execute(
            "INSERT INTO items (tournament_id, data, mu, sigma) VALUES (?, ?, ?, ?)",
            (tournament_id, json.dumps(item), mu, sigma),
        )


def _convergence_pct(db, tournament_id: int) -> int:
    """Compute rating confidence as a percentage based on average sigma reduction."""
    row = db.execute(
        "SELECT AVG(sigma) as avg_sigma FROM items WHERE tournament_id = ? AND excluded = 0",
        (tournament_id,),
    ).fetchone()
    avg_sigma = row["avg_sigma"] or ts.env.sigma
    return max(0, min(100, round((1 - avg_sigma / ts.env.sigma) * 100)))


def _mini_leaderboard(db, tournament_id: int, limit: int = 20) -> list[dict]:
    """Get top N items for the mini leaderboard."""
    items = db.execute(
        "SELECT * FROM items WHERE tournament_id = ? AND excluded = 0 ORDER BY mu DESC LIMIT ?",
        (tournament_id, limit),
    ).fetchall()
    leaderboard = []
    for rank, item in enumerate(items, 1):
        data = json.loads(item["data"])
        name = next((v for v in data.values() if isinstance(v, str)), f"Item {item['id']}")
        leaderboard.append({
            "rank": rank,
            "id": item["id"],
            "name": name,
            "score": round(item["mu"], 1),
        })
    return leaderboard


# --- Matchup flow ---


@app.get("/tournaments/{tournament_id}/matchup", response_class=HTMLResponse)
async def matchup_page(request: Request, tournament_id: int):
    db = get_db()
    tournament = db.execute(
        "SELECT * FROM tournaments WHERE id = ?", (tournament_id,)
    ).fetchone()
    matchup_count = db.execute(
        "SELECT COUNT(*) as cnt FROM matchups WHERE tournament_id = ?",
        (tournament_id,),
    ).fetchone()["cnt"]

    item_a, item_b, rendered_a, rendered_b = _get_next_matchup(db, tournament_id, tournament["display_template"], tournament["template_format"])
    convergence_pct = _convergence_pct(db, tournament_id)
    leaderboard = _mini_leaderboard(db, tournament_id)
    db.close()

    return templates.TemplateResponse("matchup.html", {
        "request": request,
        "tournament": tournament,
        "item_a": item_a,
        "item_b": item_b,
        "rendered_a": rendered_a,
        "rendered_b": rendered_b,
        "matchup_count": matchup_count,
        "convergence_pct": convergence_pct,
        "leaderboard": leaderboard,
    })


@app.get("/tournaments/{tournament_id}/next-matchup", response_class=HTMLResponse)
async def next_matchup(request: Request, tournament_id: int):
    """HTMX endpoint: returns just the matchup partial."""
    db = get_db()
    tournament = db.execute(
        "SELECT * FROM tournaments WHERE id = ?", (tournament_id,)
    ).fetchone()
    matchup_count = db.execute(
        "SELECT COUNT(*) as cnt FROM matchups WHERE tournament_id = ?",
        (tournament_id,),
    ).fetchone()["cnt"]

    item_a, item_b, rendered_a, rendered_b = _get_next_matchup(db, tournament_id, tournament["display_template"], tournament["template_format"])
    convergence_pct = _convergence_pct(db, tournament_id)
    leaderboard = _mini_leaderboard(db, tournament_id)
    db.close()

    return templates.TemplateResponse("partials/matchup_content.html", {
        "request": request,
        "tournament": tournament,
        "item_a": item_a,
        "item_b": item_b,
        "rendered_a": rendered_a,
        "rendered_b": rendered_b,
        "matchup_count": matchup_count,
        "convergence_pct": convergence_pct,
        "leaderboard": leaderboard,
        "is_htmx": True,
    })


@app.post("/tournaments/{tournament_id}/matchups", response_class=HTMLResponse)
async def record_matchup(
    request: Request,
    tournament_id: int,
    item_a_id: int = Form(...),
    item_b_id: int = Form(...),
    outcome: float = Form(...),
):
    db = get_db()

    # get current ratings
    item_a = db.execute("SELECT * FROM items WHERE id = ?", (item_a_id,)).fetchone()
    item_b = db.execute("SELECT * FROM items WHERE id = ?", (item_b_id,)).fetchone()

    # process through TrueSkill
    result = ts.process_matchup(
        item_a["mu"], item_a["sigma"],
        item_b["mu"], item_b["sigma"],
        outcome,
    )

    # record matchup
    db.execute(
        """INSERT INTO matchups
           (tournament_id, item_a_id, item_b_id, outcome,
            mu_a_before, mu_a_after, mu_b_before, mu_b_after,
            sigma_a_before, sigma_a_after, sigma_b_before, sigma_b_after)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            tournament_id, item_a_id, item_b_id, outcome,
            item_a["mu"], result["mu_a_after"],
            item_b["mu"], result["mu_b_after"],
            item_a["sigma"], result["sigma_a_after"],
            item_b["sigma"], result["sigma_b_after"],
        ),
    )

    # update item ratings
    db.execute(
        "UPDATE items SET mu = ?, sigma = ?, matchup_count = matchup_count + 1 WHERE id = ?",
        (result["mu_a_after"], result["sigma_a_after"], item_a_id),
    )
    db.execute(
        "UPDATE items SET mu = ?, sigma = ?, matchup_count = matchup_count + 1 WHERE id = ?",
        (result["mu_b_after"], result["sigma_b_after"], item_b_id),
    )
    db.execute(
        "UPDATE tournaments SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (tournament_id,),
    )
    db.commit()

    # return next matchup
    tournament = db.execute(
        "SELECT * FROM tournaments WHERE id = ?", (tournament_id,)
    ).fetchone()
    matchup_count = db.execute(
        "SELECT COUNT(*) as cnt FROM matchups WHERE tournament_id = ?",
        (tournament_id,),
    ).fetchone()["cnt"]

    item_a_new, item_b_new, rendered_a, rendered_b = _get_next_matchup(
        db, tournament_id, tournament["display_template"], tournament["template_format"]
    )
    convergence_pct = _convergence_pct(db, tournament_id)
    leaderboard = _mini_leaderboard(db, tournament_id)
    db.close()

    return templates.TemplateResponse("partials/matchup_content.html", {
        "request": request,
        "tournament": tournament,
        "item_a": item_a_new,
        "item_b": item_b_new,
        "rendered_a": rendered_a,
        "rendered_b": rendered_b,
        "matchup_count": matchup_count,
        "convergence_pct": convergence_pct,
        "leaderboard": leaderboard,
        "is_htmx": True,
    })


def _get_next_matchup(db, tournament_id: int, display_template: str, template_format: str = "html"):
    """Select next matchup and render both items."""
    items = [
        {"id": row["id"], "mu": row["mu"], "sigma": row["sigma"], "matchup_count": row["matchup_count"]}
        for row in db.execute(
            "SELECT id, mu, sigma, matchup_count FROM items WHERE tournament_id = ? AND excluded = 0", (tournament_id,)
        ).fetchall()
    ]

    # get recent pairs to avoid repeats
    recent = db.execute(
        "SELECT item_a_id, item_b_id FROM matchups WHERE tournament_id = ? ORDER BY id DESC LIMIT 20",
        (tournament_id,),
    ).fetchall()
    recent_pairs = [(r["item_a_id"], r["item_b_id"]) for r in recent]

    a_id, b_id = ts.select_matchup(items, recent_pairs)

    item_a = db.execute("SELECT * FROM items WHERE id = ?", (a_id,)).fetchone()
    item_b = db.execute("SELECT * FROM items WHERE id = ?", (b_id,)).fetchone()

    data_a = json.loads(item_a["data"])
    data_b = json.loads(item_b["data"])

    rendered_a = render_item_template(display_template, data_a, template_format)
    rendered_b = render_item_template(display_template, data_b, template_format)

    return item_a, item_b, rendered_a, rendered_b


# --- Delete matchup ---


@app.post("/tournaments/{tournament_id}/matchups/{matchup_id}/delete")
async def delete_matchup(request: Request, tournament_id: int, matchup_id: int):
    db = get_db()

    # verify matchup exists and belongs to this tournament
    matchup = db.execute(
        "SELECT * FROM matchups WHERE id = ? AND tournament_id = ?",
        (matchup_id, tournament_id),
    ).fetchone()
    if not matchup:
        db.close()
        return RedirectResponse(f"/tournaments/{tournament_id}", status_code=303)

    # check if this is the most recent matchup (fast path)
    latest = db.execute(
        "SELECT id FROM matchups WHERE tournament_id = ? ORDER BY id DESC LIMIT 1",
        (tournament_id,),
    ).fetchone()

    if latest and latest["id"] == matchup_id:
        # fast path: restore before values
        db.execute(
            "UPDATE items SET mu = ?, sigma = ?, matchup_count = matchup_count - 1 WHERE id = ?",
            (matchup["mu_a_before"], matchup["sigma_a_before"], matchup["item_a_id"]),
        )
        db.execute(
            "UPDATE items SET mu = ?, sigma = ?, matchup_count = matchup_count - 1 WHERE id = ?",
            (matchup["mu_b_before"], matchup["sigma_b_before"], matchup["item_b_id"]),
        )
        db.execute("DELETE FROM matchups WHERE id = ?", (matchup_id,))
    else:
        # slow path: delete and replay all remaining matchups
        db.execute("DELETE FROM matchups WHERE id = ?", (matchup_id,))
        _replay_all_matchups(db, tournament_id)

    db.execute(
        "UPDATE tournaments SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (tournament_id,),
    )
    db.commit()

    # return refreshed stats overlay content if HTMX request
    if request.headers.get("HX-Request"):
        db.close()
        # re-fetch by calling the stats overlay logic
        return await stats_overlay(request, tournament_id)

    db.close()
    return RedirectResponse(f"/tournaments/{tournament_id}", status_code=303)


def _replay_all_matchups(db, tournament_id: int):
    """Reset all item ratings and replay all matchups from scratch."""
    # reset all items to starting ratings
    items = db.execute(
        "SELECT id, data FROM items WHERE tournament_id = ?", (tournament_id,)
    ).fetchall()
    for item in items:
        data = json.loads(item["data"])
        starting_score = None
        try:
            starting_score = float(data.get("starting_score"))
        except (ValueError, TypeError):
            pass
        mu, sigma = ts.create_rating(starting_score)
        db.execute(
            "UPDATE items SET mu = ?, sigma = ?, matchup_count = 0 WHERE id = ?",
            (mu, sigma, item["id"]),
        )

    # replay all remaining matchups in order
    matchups = db.execute(
        "SELECT * FROM matchups WHERE tournament_id = ? ORDER BY id ASC",
        (tournament_id,),
    ).fetchall()

    # build current ratings lookup
    current_mu = {}
    current_sigma = {}
    for item in items:
        data = json.loads(item["data"])
        starting_score = None
        try:
            starting_score = float(data.get("starting_score"))
        except (ValueError, TypeError):
            pass
        mu, sigma = ts.create_rating(starting_score)
        current_mu[item["id"]] = mu
        current_sigma[item["id"]] = sigma

    for m in matchups:
        mu_a = current_mu[m["item_a_id"]]
        sigma_a = current_sigma[m["item_a_id"]]
        mu_b = current_mu[m["item_b_id"]]
        sigma_b = current_sigma[m["item_b_id"]]

        result = ts.process_matchup(mu_a, sigma_a, mu_b, sigma_b, m["outcome"])

        # update matchup row with new before/after values
        db.execute(
            """UPDATE matchups SET
               mu_a_before = ?, mu_a_after = ?,
               mu_b_before = ?, mu_b_after = ?,
               sigma_a_before = ?, sigma_a_after = ?,
               sigma_b_before = ?, sigma_b_after = ?
               WHERE id = ?""",
            (
                mu_a, result["mu_a_after"],
                mu_b, result["mu_b_after"],
                sigma_a, result["sigma_a_after"],
                sigma_b, result["sigma_b_after"],
                m["id"],
            ),
        )

        current_mu[m["item_a_id"]] = result["mu_a_after"]
        current_sigma[m["item_a_id"]] = result["sigma_a_after"]
        current_mu[m["item_b_id"]] = result["mu_b_after"]
        current_sigma[m["item_b_id"]] = result["sigma_b_after"]

        # increment matchup counts
        db.execute(
            "UPDATE items SET matchup_count = matchup_count + 1 WHERE id = ?",
            (m["item_a_id"],),
        )
        db.execute(
            "UPDATE items SET matchup_count = matchup_count + 1 WHERE id = ?",
            (m["item_b_id"],),
        )

    # set final ratings on items
    for item_id in current_mu:
        db.execute(
            "UPDATE items SET mu = ?, sigma = ? WHERE id = ?",
            (current_mu[item_id], current_sigma[item_id], item_id),
        )


# --- Stats ---


@app.get("/tournaments/{tournament_id}/stats", response_class=HTMLResponse)
async def stats_overlay(request: Request, tournament_id: int):
    db = get_db()
    tournament = db.execute(
        "SELECT * FROM tournaments WHERE id = ?", (tournament_id,)
    ).fetchone()

    # current rankings
    items = db.execute(
        "SELECT * FROM items WHERE tournament_id = ? AND excluded = 0 ORDER BY mu DESC",
        (tournament_id,),
    ).fetchall()
    rankings = []
    for rank, item in enumerate(items, 1):
        data = json.loads(item["data"])
        # use first string value as display name
        name = next((v for v in data.values() if isinstance(v, str)), f"Item {item['id']}")
        rankings.append({
            "rank": rank,
            "id": item["id"],
            "name": name,
            "score": round(item["mu"], 1),
            "sigma": round(item["sigma"], 2),
            "matchup_count": item["matchup_count"],
        })

    # convergence metrics
    matchup_counts = db.execute(
        "SELECT MIN(matchup_count) as min_mc, AVG(matchup_count) as avg_mc, MAX(matchup_count) as max_mc FROM items WHERE tournament_id = ? AND excluded = 0",
        (tournament_id,),
    ).fetchone()

    # rank stability: compare current top K to top K from 50 matchups ago
    k = min(len(items), max(10, len(items) // 4))  # top 25% or at least 10
    stability = _compute_rank_stability(db, tournament_id, k, window=50)

    # biggest movers in last 20 matchups
    movers = _compute_biggest_movers(db, tournament_id, last_n=20)

    # unique pairs coverage
    n_items = len(items)
    total_pairs = n_items * (n_items - 1) // 2
    unique_pairs_seen = db.execute(
        """SELECT COUNT(DISTINCT CASE WHEN item_a_id < item_b_id
           THEN item_a_id || '-' || item_b_id
           ELSE item_b_id || '-' || item_a_id END) as cnt
           FROM matchups WHERE tournament_id = ?""",
        (tournament_id,),
    ).fetchone()["cnt"]
    pairs_pct = round(unique_pairs_seen / total_pairs * 100) if total_pairs > 0 else 0

    convergence_pct = _convergence_pct(db, tournament_id)

    # decisiveness: % of matchups with a clear winner (non-draw)
    total_matchups = db.execute(
        "SELECT COUNT(*) as cnt FROM matchups WHERE tournament_id = ?",
        (tournament_id,),
    ).fetchone()["cnt"]
    decisive_count = db.execute(
        "SELECT COUNT(*) as cnt FROM matchups WHERE tournament_id = ? AND outcome != 0.5",
        (tournament_id,),
    ).fetchone()["cnt"]
    decisiveness_pct = round(decisive_count / total_matchups * 100) if total_matchups > 0 else 0

    # score spread: difference between #1 and last place mu
    score_spread = round(rankings[0]["score"] - rankings[-1]["score"], 1) if len(rankings) >= 2 else 0

    # matchup history (last 50)
    history_rows = db.execute(
        """SELECT m.id, m.item_a_id, m.item_b_id, m.outcome, m.created_at,
                  ia.data as data_a, ib.data as data_b
           FROM matchups m
           JOIN items ia ON ia.id = m.item_a_id
           JOIN items ib ON ib.id = m.item_b_id
           WHERE m.tournament_id = ?
           ORDER BY m.id DESC LIMIT 50""",
        (tournament_id,),
    ).fetchall()
    latest_matchup_id = history_rows[0]["id"] if history_rows else None

    history = []
    for row in history_rows:
        data_a = json.loads(row["data_a"])
        data_b = json.loads(row["data_b"])
        name_a = next((v for v in data_a.values() if isinstance(v, str)), f"Item {row['item_a_id']}")
        name_b = next((v for v in data_b.values() if isinstance(v, str)), f"Item {row['item_b_id']}")
        outcome = row["outcome"]
        if outcome >= 0.75:
            result_text = name_a
            result_class = "result-a"
        elif outcome <= 0.25:
            result_text = name_b
            result_class = "result-b"
        else:
            result_text = "Draw"
            result_class = "result-draw"
        history.append({
            "id": row["id"],
            "name_a": name_a,
            "name_b": name_b,
            "result_text": result_text,
            "result_class": result_class,
            "outcome": outcome,
            "created_at": row["created_at"],
            "is_latest": row["id"] == latest_matchup_id,
        })

    db.close()
    return templates.TemplateResponse("partials/stats_overlay.html", {
        "request": request,
        "tournament": tournament,
        "rankings": rankings,
        "matchup_counts": matchup_counts,
        "stability": stability,
        "top_k": k,
        "movers": movers,
        "unique_pairs_seen": unique_pairs_seen,
        "total_pairs": total_pairs,
        "pairs_pct": pairs_pct,
        "convergence_pct": convergence_pct,
        "decisiveness_pct": decisiveness_pct,
        "score_spread": score_spread,
        "history": history,
    })


@app.get("/api/tournaments/{tournament_id}/rank-history")
async def rank_history_api(tournament_id: int):
    """Return rank history data for the bump chart."""
    db = get_db()

    items = db.execute(
        "SELECT id, data, mu, sigma FROM items WHERE tournament_id = ? AND excluded = 0", (tournament_id,)
    ).fetchall()
    matchups = db.execute(
        "SELECT * FROM matchups WHERE tournament_id = ? ORDER BY id ASC",
        (tournament_id,),
    ).fetchall()

    # build item name lookup
    item_names = {}
    for item in items:
        data = json.loads(item["data"])
        name = next((v for v in data.values() if isinstance(v, str)), f"Item {item['id']}")
        item_names[item["id"]] = name

    # rebuild from scratch using before/after in matchup records
    initial_mu = {}
    initial_sigma = {}
    first_seen = {}
    for m in matchups:
        if m["item_a_id"] not in first_seen:
            initial_mu[m["item_a_id"]] = m["mu_a_before"]
            initial_sigma[m["item_a_id"]] = m["sigma_a_before"]
            first_seen[m["item_a_id"]] = True
        if m["item_b_id"] not in first_seen:
            initial_mu[m["item_b_id"]] = m["mu_b_before"]
            initial_sigma[m["item_b_id"]] = m["sigma_b_before"]
            first_seen[m["item_b_id"]] = True

    # items that never appeared in a matchup: use their current values
    for item in items:
        if item["id"] not in initial_mu:
            initial_mu[item["id"]] = item["mu"]
            initial_sigma[item["id"]] = item["sigma"]

    # build snapshots
    snapshots = []
    mu_state = dict(initial_mu)
    sigma_state = dict(initial_sigma)

    # snapshot 0: initial state
    ranked = sorted(mu_state.items(), key=lambda x: x[1], reverse=True)
    snapshots.append({
        "matchup_num": 0,
        "rankings": {item_id: rank + 1 for rank, (item_id, _) in enumerate(ranked)},
        "mu": dict(mu_state),
        "sigma": dict(sigma_state),
    })

    for i, m in enumerate(matchups):
        mu_state[m["item_a_id"]] = m["mu_a_after"]
        mu_state[m["item_b_id"]] = m["mu_b_after"]
        sigma_state[m["item_a_id"]] = m["sigma_a_after"]
        sigma_state[m["item_b_id"]] = m["sigma_b_after"]
        ranked = sorted(mu_state.items(), key=lambda x: x[1], reverse=True)
        snapshots.append({
            "matchup_num": i + 1,
            "rankings": {item_id: rank + 1 for rank, (item_id, _) in enumerate(ranked)},
            "mu": dict(mu_state),
            "sigma": dict(sigma_state),
        })

    db.close()

    # restructure for D3: array of {item_id, name, ranks: [{matchup_num, rank, mu, sigma}]}
    result = []
    for item_id, name in item_names.items():
        ranks = [
            {
                "matchup_num": s["matchup_num"],
                "rank": s["rankings"].get(item_id, len(items)),
                "mu": round(s["mu"].get(item_id, 25.0), 2),
                "sigma": round(s["sigma"].get(item_id, 8.333), 2),
            }
            for s in snapshots
        ]
        result.append({"item_id": item_id, "name": name, "ranks": ranks})

    return result


# --- CSV Export ---


@app.get("/tournaments/{tournament_id}/export")
async def export_csv(tournament_id: int):
    db = get_db()
    tournament = db.execute(
        "SELECT * FROM tournaments WHERE id = ?", (tournament_id,)
    ).fetchone()
    items = db.execute(
        "SELECT * FROM items WHERE tournament_id = ? AND excluded = 0 ORDER BY mu DESC",
        (tournament_id,),
    ).fetchall()
    db.close()

    output = io.StringIO()
    if not items:
        output.write("No items found")
    else:
        # collect all data keys across items
        all_keys = set()
        item_datas = []
        for item in items:
            data = json.loads(item["data"])
            all_keys.update(data.keys())
            item_datas.append(data)

        fieldnames = ["rank", "score", "sigma", "matchup_count"] + sorted(all_keys)
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()

        for rank, (item, data) in enumerate(zip(items, item_datas), 1):
            row = {
                "rank": rank,
                "score": round(item["mu"], 2),
                "sigma": round(item["sigma"], 3),
                "matchup_count": item["matchup_count"],
                **data,
            }
            writer.writerow(row)

    from fastapi.responses import Response

    safe_name = tournament["name"].replace(" ", "_").lower()
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}_rankings.csv"'},
    )


# --- Helper functions for stats ---


def _compute_rank_stability(db, tournament_id: int, k: int, window: int = 50) -> dict:
    """Compute what % of top-K items have been stable over last `window` matchups."""
    total_matchups = db.execute(
        "SELECT COUNT(*) as cnt FROM matchups WHERE tournament_id = ?",
        (tournament_id,),
    ).fetchone()["cnt"]

    if total_matchups < window:
        return {"stable_pct": None, "message": f"Need at least {window} matchups for stability metric"}

    # current top K
    current_top = db.execute(
        "SELECT id FROM items WHERE tournament_id = ? AND excluded = 0 ORDER BY mu DESC LIMIT ?",
        (tournament_id, k),
    ).fetchall()
    current_top_ids = {row["id"] for row in current_top}

    # reconstruct ratings at (total_matchups - window)
    items = db.execute(
        "SELECT id, mu FROM items WHERE tournament_id = ? AND excluded = 0", (tournament_id,)
    ).fetchall()
    mu_at_cutoff = {item["id"]: item["mu"] for item in items}

    # replay matchups in reverse from most recent to (total - window)
    recent_matchups = db.execute(
        "SELECT * FROM matchups WHERE tournament_id = ? ORDER BY id DESC LIMIT ?",
        (tournament_id, window),
    ).fetchall()

    for m in recent_matchups:
        mu_at_cutoff[m["item_a_id"]] = m["mu_a_before"]
        mu_at_cutoff[m["item_b_id"]] = m["mu_b_before"]

    past_top_ids = set(
        sorted(mu_at_cutoff.keys(), key=lambda x: mu_at_cutoff[x], reverse=True)[:k]
    )

    overlap = len(current_top_ids & past_top_ids)
    stable_pct = round(overlap / k * 100)

    return {
        "stable_pct": stable_pct,
        "message": f"Your top {k} has been {stable_pct}% stable over the last {window} matchups",
    }


def _compute_biggest_movers(db, tournament_id: int, last_n: int = 20) -> list[dict]:
    """Find items with biggest rank changes in last N matchups."""
    items = db.execute(
        "SELECT id, data, mu FROM items WHERE tournament_id = ? AND excluded = 0", (tournament_id,)
    ).fetchall()

    total = db.execute(
        "SELECT COUNT(*) as cnt FROM matchups WHERE tournament_id = ?",
        (tournament_id,),
    ).fetchone()["cnt"]

    if total < last_n:
        return []

    # current rankings
    current_ranked = sorted(items, key=lambda x: x["mu"], reverse=True)
    current_rank = {item["id"]: i + 1 for i, item in enumerate(current_ranked)}

    # reconstruct past rankings
    mu_past = {item["id"]: item["mu"] for item in items}
    recent = db.execute(
        "SELECT * FROM matchups WHERE tournament_id = ? ORDER BY id DESC LIMIT ?",
        (tournament_id, last_n),
    ).fetchall()
    for m in recent:
        mu_past[m["item_a_id"]] = m["mu_a_before"]
        mu_past[m["item_b_id"]] = m["mu_b_before"]

    past_ranked = sorted(mu_past.keys(), key=lambda x: mu_past[x], reverse=True)
    past_rank = {item_id: i + 1 for i, item_id in enumerate(past_ranked)}

    # compute rank changes
    movers = []
    name_lookup = {}
    for item in items:
        data = json.loads(item["data"])
        name = next((v for v in data.values() if isinstance(v, str)), f"Item {item['id']}")
        name_lookup[item["id"]] = name

    for item_id in current_rank:
        change = past_rank.get(item_id, len(items)) - current_rank[item_id]
        if change != 0:
            movers.append({
                "name": name_lookup[item_id],
                "current_rank": current_rank[item_id],
                "change": change,  # positive = moved up
            })

    movers.sort(key=lambda x: abs(x["change"]), reverse=True)
    return movers[:5]
