from threading import RLock

from models.game_model import Game, Room
from models.user_model import User


class InMemoryStore:
    """Process-local lists; data is cleared when the server process stops."""

    def __init__(self):
        self.users: list[User] = []
        self.games: list[Game] = []
        self.rooms: list[Room] = []
        self.lock = RLock()

    def user_by_id(self, user_id):
        return next((user for user in self.users if user.id == user_id), None)

    def game_by_id(self, game_id):
        return next((game for game in self.games if game.id == game_id), None)

    def room_by_code(self, code):
        return next((room for room in self.rooms if room.code == code), None)

    def create_room(self, code, game_type, host):
        room = Room(code=code, game=game_type, host_id=host.id, host_name=host.username)
        self.rooms.append(room)
        return room
