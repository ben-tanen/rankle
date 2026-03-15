from pydantic import BaseModel


class TournamentCreate(BaseModel):
    name: str
    description: str = ""
    display_template: str
    scoring_mode: str = "binary"


class MatchupResult(BaseModel):
    item_a_id: int
    item_b_id: int
    outcome: float  # 1.0, 0.75, 0.5, 0.25, 0.0
