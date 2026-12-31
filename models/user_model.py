from dataclasses import dataclass


@dataclass
class User:
    id: str
    username: str
    email: str
    password_hash: str
    total_score: int = 0

    def public(self):
        return {"id": self.id, "username": self.username, "email": self.email}
