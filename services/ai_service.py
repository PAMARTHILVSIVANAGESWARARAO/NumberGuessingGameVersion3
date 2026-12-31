import json

from langchain_groq import ChatGroq


class AIHintError(Exception):
    """Raised when the configured hint provider returns an unusable response."""


class AIService:
    @staticmethod
    def _fallback(game, clues):
        if game and game.game == "number_guess" and game.status == "active":
            latest = next(
                (event for event in reversed(game.history) if event["username"] != "Computer"),
                None,
            )
            if latest:
                hint_clues = latest.get("clues", {})
                return (
                    f"Try a number {hint_clues.get('direction', 'near your last guess')}; "
                    f"the range clue is {hint_clues.get('digit_range', 'not available')}."
                )
            return "Start near the middle of the range, then use each clue to narrow it down."
        if clues.get("direction") in ("higher", "lower"):
            return f"Focus your next guess in the {clues['direction']} direction and avoid repeats."
        return "Use the known clues to narrow the possible answers; avoid repeating an old guess."

    def get_hint(self, game, api_key, model_name, game_name, clues, last_guess):
        fallback = self._fallback(game, clues)
        if not api_key:
            return fallback, "local"
        context = {
            "game": game.game if game else game_name,
            "challenge": game.challenge["public"] if game else clues,
            "history": game.history[-5:] if game else [],
            "last_guess": last_guess,
        }
        prompt = (
            "Give one brief, non-spoiling strategy hint (under 35 words) for this number game. "
            "Do not reveal or infer the hidden answer. Context: "
            f"{json.dumps(context, default=str)}"
        )
        model = ChatGroq(
            api_key=api_key,
            model=model_name,
            temperature=0.2,
            max_tokens=80,
        )
        response = model.invoke(prompt)
        hint = response.content
        if not isinstance(hint, str) or not hint.strip():
            raise AIHintError("The Groq hint provider returned an empty response.")
        return hint.strip(), "groq"
