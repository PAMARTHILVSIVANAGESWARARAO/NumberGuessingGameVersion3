from uuid import uuid4

from werkzeug.security import check_password_hash, generate_password_hash

from models.user_model import User


class AuthService:
    def __init__(self, store):
        self.store = store

    def register(self, username, email, password):
        with self.store.lock:
            if any(user.username.casefold() == username.casefold() for user in self.store.users):
                return None, "Username is already registered."
            if any(user.email == email for user in self.store.users):
                return None, "Email is already registered."
            user = User(
                id=str(uuid4()),
                username=username,
                email=email,
                password_hash=generate_password_hash(password),
            )
            self.store.users.append(user)
        return user, None

    def authenticate(self, username, password):
        user = next(
            (item for item in self.store.users if item.username.casefold() == username.casefold()),
            None,
        )
        if not user or not check_password_hash(user.password_hash, password):
            return None
        return user
