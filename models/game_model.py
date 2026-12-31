import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

from .user_model import User

GAME_TYPES = {
    "number_guess": "Number Guess",
    "higher_lower": "Higher or Lower",
    "arithmetic": "Arithmetic Challenge",
    "sequence": "Missing Number Sequence",
    "dice_sum": "Dice Sum",
}

GAME_DETAILS = {
    "number_guess": {
        "description": "Find the hidden integer from 1 to 100 using direction, distance, parity, and range clues.",
        "action": "Submit an integer guess.",
        "example": {"guess": 42},
    },
    "higher_lower": {
        "description": "Predict whether the next random number is higher or lower than the current number.",
        "action": "Choose higher or lower for five rounds.",
        "example": {"choice": "higher"},
    },
    "arithmetic": {
        "description": "Solve a randomly generated addition, subtraction, or multiplication problem.",
        "action": "Submit the integer answer.",
        "example": {"answer": 42},
    },
    "sequence": {
        "description": "Find the missing fourth number in a randomly generated arithmetic sequence.",
        "action": "Submit the missing integer.",
        "example": {"answer": 42},
    },
    "dice_sum": {
        "description": "Guess the sum from a random roll of two six-sided dice.",
        "action": "Submit a number from 2 to 12.",
        "example": {"guess": 7},
    },
}


@dataclass
class Participant:
    user_id: str
    username: str
    score: int = 0
    attempts: int = 0

    @classmethod
    def from_user(cls, user: User):
        return cls(user_id=user.id, username=user.username)

    def public(self):
        return {"username": self.username, "score": self.score, "attempts": self.attempts}


@dataclass
class Game:
    game: str
    mode: str
    participants: list[Participant]
    challenge: dict
    owner_id: str
    id: str = field(default_factory=lambda: str(uuid4()))
    status: str = "active"
    history: list[dict] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    started_at: float = field(default_factory=time.monotonic)
    current_turn: str | None = None
    winner: str | None = None
    score: int = 0
    completed_at: str | None = None

    def __post_init__(self):
        if self.current_turn is None:
            self.current_turn = self.participants[0].user_id

    def public(self):
        challenge = dict(self.challenge["public"])
        if self.game == "higher_lower":
            challenge["current"] = self.challenge["current"]
            challenge["rounds_played"] = self.challenge["rounds"]
        response = {
            "id": self.id,
            "game": self.game,
            "game_name": GAME_TYPES[self.game],
            "mode": self.mode,
            "status": self.status,
            "challenge": challenge,
            "participants": [participant.public() for participant in self.participants],
            "history": list(self.history),
            "created_at": self.created_at,
        }
        if self.status != "active":
            response.update({"winner": self.winner, "score": self.score})
        if self.mode in ("multiplayer", "computer") and self.status == "active":
            response["current_turn"] = next(
                (participant.username for participant in self.participants
                 if participant.user_id == self.current_turn),
                None,
            )
        return response


@dataclass
class Room:
    code: str
    game: str
    host_id: str
    host_name: str
    status: str = "waiting"
    game_id: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
