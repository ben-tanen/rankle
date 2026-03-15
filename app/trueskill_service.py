import random

import trueskill

# use default TrueSkill environment
env = trueskill.TrueSkill(draw_probability=0.0)


def create_rating(starting_score: float | None = None) -> tuple[float, float]:
    if starting_score is not None:
        return (starting_score, env.sigma)
    return (env.mu, env.sigma)


def process_matchup(
    mu_a: float,
    sigma_a: float,
    mu_b: float,
    sigma_b: float,
    outcome: float,
) -> dict:
    """Process a matchup and return updated ratings.

    outcome: 1.0 = A wins, 0.0 = B wins,
             0.75 = weak A win, 0.25 = weak B win, 0.5 = draw.
    For non-draw partial scores, we interpolate between win and draw results.
    """
    rating_a = env.create_rating(mu=mu_a, sigma=sigma_a)
    rating_b = env.create_rating(mu=mu_b, sigma=sigma_b)

    if outcome == 1.0:
        new_a, new_b = trueskill.rate_1vs1(rating_a, rating_b, env=env)
    elif outcome == 0.0:
        new_b, new_a = trueskill.rate_1vs1(rating_b, rating_a, env=env)
    elif outcome == 0.5:
        new_a, new_b = trueskill.rate_1vs1(rating_a, rating_b, drawn=True, env=env)
    else:
        # partial scores: interpolate between win and draw
        if outcome > 0.5:
            win_a, win_b = trueskill.rate_1vs1(rating_a, rating_b, env=env)
            draw_a, draw_b = trueskill.rate_1vs1(
                rating_a, rating_b, drawn=True, env=env
            )
            # weight: outcome=0.75 -> 50% win, 50% draw
            w = (outcome - 0.5) * 2  # maps 0.75 -> 0.5
            new_a = env.create_rating(
                mu=w * win_a.mu + (1 - w) * draw_a.mu,
                sigma=w * win_a.sigma + (1 - w) * draw_a.sigma,
            )
            new_b = env.create_rating(
                mu=w * win_b.mu + (1 - w) * draw_b.mu,
                sigma=w * win_b.sigma + (1 - w) * draw_b.sigma,
            )
        else:
            win_b, win_a = trueskill.rate_1vs1(rating_b, rating_a, env=env)
            draw_a, draw_b = trueskill.rate_1vs1(
                rating_a, rating_b, drawn=True, env=env
            )
            w = (0.5 - outcome) * 2  # maps 0.25 -> 0.5
            new_a = env.create_rating(
                mu=w * win_a.mu + (1 - w) * draw_a.mu,
                sigma=w * win_a.sigma + (1 - w) * draw_a.sigma,
            )
            new_b = env.create_rating(
                mu=w * win_b.mu + (1 - w) * draw_b.mu,
                sigma=w * win_b.sigma + (1 - w) * draw_b.sigma,
            )

    return {
        "mu_a_after": new_a.mu,
        "sigma_a_after": new_a.sigma,
        "mu_b_after": new_b.mu,
        "sigma_b_after": new_b.sigma,
    }


def select_matchup(
    items: list[dict],
    recent_pairs: list[tuple[int, int]] | None = None,
    max_recent: int = 20,
) -> tuple[int, int]:
    """Select an informative matchup using a hybrid scoring strategy.

    Each item dict must have: id, mu, sigma, matchup_count.

    Candidate pairs are scored by combining:
    - Sigma: prefer pairs where at least one item is uncertain
    - Mu proximity: prefer close skill matchups (more informative)
    - Coverage: boost items with few matchups so everything gets seen
    - Recency: penalize recently seen pairs
    """
    if len(items) < 2:
        raise ValueError("Need at least 2 items")

    recent_set: set[tuple[int, int]] = set()
    if recent_pairs:
        for a, b in recent_pairs[-max_recent:]:
            recent_set.add((min(a, b), max(a, b)))

    # precompute normalization ranges
    all_sigma = [it["sigma"] for it in items]
    all_mu = [it["mu"] for it in items]
    all_mc = [it["matchup_count"] for it in items]

    sigma_max = max(all_sigma)
    sigma_min = min(all_sigma)
    sigma_range = sigma_max - sigma_min if sigma_max != sigma_min else 1.0

    mu_range = max(all_mu) - min(all_mu) if max(all_mu) != min(all_mu) else 1.0

    mc_max = max(all_mc)

    def score_pair(a: dict, b: dict) -> float:
        pair_key = (min(a["id"], b["id"]), max(a["id"], b["id"]))

        # uncertainty: average sigma of the pair, normalized 0-1
        avg_sigma = (a["sigma"] + b["sigma"]) / 2
        sigma_score = (avg_sigma - sigma_min) / sigma_range

        # mu proximity: closer mu = higher score, normalized 0-1
        mu_diff = abs(a["mu"] - b["mu"])
        proximity_score = 1.0 - (mu_diff / mu_range)

        # coverage: boost under-compared items, normalized 0-1
        min_mc = min(a["matchup_count"], b["matchup_count"])
        coverage_score = 1.0 - (min_mc / (mc_max + 1)) if mc_max > 0 else 1.0

        # recency: hard penalty for recently seen pairs
        recency_penalty = -2.0 if pair_key in recent_set else 0.0

        # weighted combination
        return (
            0.35 * sigma_score
            + 0.30 * proximity_score
            + 0.25 * coverage_score
            + recency_penalty
            + random.uniform(0, 0.10)  # small jitter to avoid determinism
        )

    # score a sample of candidate pairs (cap for large item sets)
    from itertools import combinations

    all_pairs = list(combinations(items, 2))
    if len(all_pairs) > 200:
        candidates = random.sample(all_pairs, 200)
    else:
        candidates = all_pairs

    best_pair = max(candidates, key=lambda p: score_pair(p[0], p[1]))
    return best_pair[0]["id"], best_pair[1]["id"]
