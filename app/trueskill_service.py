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
    item_ids: list[int],
    recent_pairs: list[tuple[int, int]] | None = None,
    max_recent: int = 20,
) -> tuple[int, int]:
    """Randomly select two items for a matchup, avoiding recent pairings."""
    recent_set = set()
    if recent_pairs:
        for a, b in recent_pairs[-max_recent:]:
            recent_set.add((min(a, b), max(a, b)))

    # try random pairs, fall back to any valid pair if all recent
    for _ in range(50):
        a, b = random.sample(item_ids, 2)
        pair = (min(a, b), max(a, b))
        if pair not in recent_set:
            return a, b

    # fallback: just pick any two different items
    a, b = random.sample(item_ids, 2)
    return a, b
