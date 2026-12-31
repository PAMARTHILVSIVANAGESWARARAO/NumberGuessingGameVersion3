import random
import time
from datetime import datetime, timezone

from models.game_model import Game, Participant


class GameService:
    def __init__(self, store):
        self.store = store

    def new_challenge(self, game_type):
        if game_type == "number_guess":
            return {
                "target": random.randint(1, 100),
                "public": {"minimum": 1, "maximum": 100, "max_attempts": 10},
            }
        if game_type == "higher_lower":
            return {
                "current": random.randint(1, 100),
                "rounds": 0,
                "max_rounds": 5,
                "public": {"max_rounds": 5},
            }
        if game_type == "arithmetic":
            left, right = random.randint(2, 50), random.randint(2, 50)
            operation = random.choice(("+", "-", "*"))
            answer = {"+": left + right, "-": left - right, "*": left * right}[operation]
            return {
                "target": answer,
                "public": {"question": f"What is {left} {operation} {right}?", "max_attempts": 5},
            }
        if game_type == "sequence":
            start, step = random.randint(1, 20), random.randint(2, 12)
            terms = [start + step * index for index in range(4)]
            return {
                "target": terms[-1],
                "public": {"sequence": [terms[0], terms[1], terms[2], "?"], "max_attempts": 5},
            }
        first_die, second_die = random.randint(1, 6), random.randint(1, 6)
        return {
            "target": first_die + second_die,
            "public": {"question": "Guess the sum of two six-sided dice.", "minimum": 2, "maximum": 12},
        }

    def start_game(self, game_type, mode, users, include_computer=False):
        participants = [Participant.from_user(user) for user in users]
        if include_computer:
            participants.append(Participant(user_id="computer", username="Computer"))
        game = Game(
            game=game_type,
            mode=mode,
            participants=participants,
            challenge=self.new_challenge(game_type),
            owner_id=users[0].id,
        )
        self.store.games.append(game)
        return game

    @staticmethod
    def parse_action(game, payload):
        if game.game == "higher_lower":
            choice = payload.get("choice")
            if choice not in ("higher", "lower"):
                return None, "choice must be 'higher' or 'lower'."
            return choice, None
        value = payload.get("guess", payload.get("answer"))
        if isinstance(value, bool) or not isinstance(value, int):
            return None, "guess (or answer) must be an integer."
        return value, None

    @staticmethod
    def answer_bounds(game):
        return {
            "number_guess": (1, 100),
            "arithmetic": (-2500, 2500),
            "sequence": (1, 100),
            "dice_sum": (2, 12),
        }[game.game]

    def _finish(self, game, winner=None):
        game.status = "completed"
        game.winner = winner
        game.completed_at = datetime.now(timezone.utc).isoformat()
        elapsed = max(0, int(time.monotonic() - game.started_at))
        if game.game == "higher_lower":
            game.score = max(
                (participant.score for participant in game.participants
                 if participant.user_id != "computer"),
                default=0,
            ) * 200
        else:
            winner_participant = next(
                (participant for participant in game.participants
                 if participant.username == winner and participant.user_id != "computer"),
                None,
            )
            game.score = (
                max(0, 1000 - 30 * winner_participant.attempts - 2 * elapsed)
                if winner_participant else 0
            )
        if winner and winner != "draw":
            user = next(
                (user for user in self.store.users if user.username == winner),
                None,
            )
            if user:
                user.total_score += game.score

    @staticmethod
    def _attempt_limit(game):
        if game.game == "number_guess":
            return 10
        if game.game == "dice_sum":
            return 1
        return 5

    def _apply_action(self, game, participant, value):
        participant.attempts += 1
        event = {"username": participant.username, "attempt": participant.attempts}
        if game.game == "higher_lower":
            previous = game.challenge["current"]
            next_value = random.choice([number for number in range(1, 101) if number != previous])
            correct = (next_value > previous and value == "higher") or (
                next_value < previous and value == "lower"
            )
            game.challenge["current"] = next_value
            game.challenge["rounds"] += 1
            if correct:
                participant.score += 1
            event.update({
                "choice": value,
                "result": "correct" if correct else "incorrect",
                "draw": next_value,
            })
            game.history.append(event)
            if game.challenge["rounds"] >= game.challenge["max_rounds"] * len(game.participants):
                highest = max(player.score for player in game.participants)
                leaders = [player for player in game.participants if player.score == highest]
                self._finish(game, leaders[0].username if len(leaders) == 1 else "draw")
            return event

        guess = value
        target = game.challenge["target"]
        event["guess"] = guess
        if guess == target:
            event["result"] = "correct"
            game.history.append(event)
            self._finish(game, participant.username)
            return event
        event["result"] = "incorrect"
        if game.game == "number_guess":
            distance = abs(target - guess)
            event["clues"] = {
                "direction": "higher" if guess < target else "lower",
                "temperature": "hot" if distance <= 5 else ("warm" if distance <= 15 else "cold"),
                "parity": "even" if target % 2 == 0 else "odd",
                "digit_range": f"{target // 10 * 10}-{target // 10 * 10 + 9}",
            }
        game.history.append(event)
        return event

    def _computer_action(self, game):
        computer = next(player for player in game.participants if player.user_id == "computer")
        if game.game == "higher_lower":
            choice = "higher" if game.challenge["current"] < 50 else "lower"
            return self._apply_action(game, computer, choice)
        low, high = self.answer_bounds(game)
        already_tried = {
            entry.get("guess") for entry in game.history if entry["username"] == "Computer"
        }
        available = [guess for guess in range(low, high + 1) if guess not in already_tried]
        if available:
            return self._apply_action(game, computer, random.choice(available))
        return None

    def play(self, game, participant, value):
        event = self._apply_action(game, participant, value)
        if game.status != "active":
            return event

        limit = self._attempt_limit(game)
        humans = [player for player in game.participants if player.user_id != "computer"]
        if game.mode == "solo":
            if participant.attempts >= limit:
                self._finish(game)
        elif game.mode == "computer":
            self._computer_action(game)
            if game.status == "active" and participant.attempts >= limit:
                self._finish(game)
            if game.status == "active":
                game.current_turn = game.owner_id
        else:
            if all(player.attempts >= limit for player in humans):
                self._finish(game)
            else:
                current_index = game.participants.index(participant)
                for offset in range(1, len(game.participants) + 1):
                    next_player = game.participants[(current_index + offset) % len(game.participants)]
                    if next_player.attempts < limit:
                        game.current_turn = next_player.user_id
                        break
        return event

    def history_for(self, user_id, limit):
        return [
            game.public() for game in reversed(self.store.games)
            if any(player.user_id == user_id for player in game.participants)
        ][:limit]
