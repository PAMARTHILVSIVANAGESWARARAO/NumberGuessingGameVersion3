import os
import secrets
import string

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from flask_cors import CORS
from flask_jwt_extended import JWTManager, create_access_token, get_jwt_identity, jwt_required
from groq import APIError

from models.game_model import GAME_DETAILS, GAME_TYPES
from services.ai_service import AIHintError, AIService
from services.auth_service import AuthService
from services.event_logger import log_event
from services.game_service import GameService
from storage.in_memory_store import InMemoryStore

load_dotenv()


def create_app(test_config=None, store=None):
    app = Flask(__name__)
    app.config.update(
        JWT_SECRET_KEY=os.getenv("JWT_SECRET_KEY") or os.getenv("SECRET_KEY") or secrets.token_hex(32),
        JWT_ACCESS_TOKEN_EXPIRES=24 * 60 * 60,
        GROQ_API_KEY=os.getenv("GROQ_API_KEY", ""),
        MODEL_NAME=os.getenv("MODEL_NAME", "llama-3.1-8b-instant"),
        TESTING=False,
    )
    if test_config:
        app.config.update(test_config)
    CORS(app, resources={r"/*": {"origins": "*"}}, send_wildcard=True)
    JWTManager(app)

    memory = store or InMemoryStore()
    app.extensions["game_store"] = memory
    auth_service = AuthService(memory)
    game_service = GameService(memory)
    ai_service = AIService()

    def error(message, status):
        return jsonify({"error": message}), status

    def json_body():
        if not request.data:
            return {}
        payload = request.get_json(silent=True)
        return payload if isinstance(payload, dict) else None

    def current_user():
        return memory.user_by_id(get_jwt_identity())

    @app.errorhandler(404)
    def not_found(_error):
        return error("Resource not found.", 404)

    @app.after_request
    def log_request(response):
        log_event(
            "API Request Completed",
            method=request.method,
            route=request.endpoint or "unmatched",
            status=response.status_code,
        )
        return response

    @app.get("/")
    def home():
        return jsonify({
            "name": "Number & Chance Games API",
            "message": "Welcome. Use the API routes below to explore and play.",
            "routes": {
                "health": "/health",
                "games": "/games",
                "dashboard": "/dashboard",
                "leaderboard": "/leaderboard",
            },
        })

    @app.get("/health")
    def health():
        return jsonify({"status": "healthy"})

    @app.post("/auth/register")
    def register():
        payload = json_body()
        if payload is None:
            return error("Request body must be a JSON object.", 400)
        username = payload.get("username")
        email = payload.get("email")
        password = payload.get("password")
        if not isinstance(username, str) or not isinstance(email, str) or not isinstance(password, str):
            return error("username, email, and password must be strings.", 400)
        username, email = username.strip(), email.strip().lower()
        if not username or "@" not in email or "." not in email.rsplit("@", 1)[-1] or len(password) < 8:
            return error("Provide a username, valid email, and password of at least 8 characters.", 400)
        user, message = auth_service.register(username, email, password)
        if not user:
            return error(message, 409)
        log_event("User Created", username=user.username)
        return jsonify({"message": "User registered.", "user": user.public()}), 201

    @app.post("/auth/login")
    def login():
        payload = json_body()
        if payload is None:
            return error("Request body must be a JSON object.", 400)
        username, password = payload.get("username"), payload.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            return error("username and password must be strings.", 400)
        user = auth_service.authenticate(username, password)
        if not user:
            log_event("User Login Failed", username=username)
            return error("Invalid username or password.", 401)
        token = create_access_token(identity=user.id)
        log_event("User Logged In", username=user.username)
        return jsonify({"access_token": token, "user": user.public()})

    @app.get("/auth/me")
    @jwt_required()
    def me():
        user = current_user()
        if not user:
            return error("User no longer exists in this server process.", 404)
        log_event("User Profile Viewed", username=user.username)
        return jsonify({**user.public(), "total_score": user.total_score})

    @app.get("/games")
    def list_games():
        log_event("Game Catalog Viewed")
        return jsonify({"games": [
            {
                "id": game_id,
                "name": name,
                **GAME_DETAILS[game_id],
                "modes": ["solo", "computer", "multiplayer"],
            }
            for game_id, name in GAME_TYPES.items()
        ]})

    @app.post("/games/start")
    @jwt_required()
    def start_game():
        user = current_user()
        if not user:
            return error("User no longer exists in this server process.", 404)
        payload = json_body()
        if payload is None:
            return error("Request body must be a JSON object.", 400)
        game_type = payload.get("game", "number_guess")
        mode = payload.get("mode", "solo")
        if not isinstance(game_type, str) or game_type not in GAME_TYPES:
            return error(f"game must be one of: {', '.join(GAME_TYPES)}.", 400)
        if not isinstance(mode, str) or mode not in ("solo", "computer"):
            return error("mode must be 'solo' or 'computer'; use a room for multiplayer.", 400)
        game = game_service.start_game(game_type, mode, [user], include_computer=mode == "computer")
        log_event(
            "Game Started",
            username=user.username,
            game=game_type,
            mode=mode,
            game_id=game.id,
        )
        return jsonify(game.public()), 201

    @app.get("/games/<game_id>")
    @jwt_required()
    def game_status(game_id):
        game = memory.game_by_id(game_id)
        user_id = get_jwt_identity()
        if not game or not any(player.user_id == user_id for player in game.participants):
            return error("Game not found.", 404)
        log_event("Game Viewed", game_id=game.id, game=game.game)
        return jsonify(game.public())

    @app.post("/games/<game_id>/play")
    @jwt_required()
    def play_game(game_id):
        game = memory.game_by_id(game_id)
        if not game:
            return error("Game not found.", 404)
        user_id = get_jwt_identity()
        participant = next((p for p in game.participants if p.user_id == user_id), None)
        if not participant:
            return error("You are not a participant in this game.", 403)
        if game.status != "active":
            return error("This game has already ended.", 409)
        if game.mode in ("multiplayer", "computer") and game.current_turn != user_id:
            return error("It is not your turn.", 409)
        payload = json_body()
        if payload is None:
            return error("Request body must be a JSON object.", 400)
        value, validation_error = game_service.parse_action(game, payload)
        if validation_error:
            return error(validation_error, 400)
        if game.game != "higher_lower":
            low, high = game_service.answer_bounds(game)
            if not low <= value <= high:
                return error(f"guess must be between {low} and {high}.", 400)
        was_active = game.status == "active"
        with memory.lock:
            event = game_service.play(game, participant, value)
        log_event(
            "Game Action",
            username=participant.username,
            game_id=game.id,
            game=game.game,
            action=value,
            result=event["result"],
        )
        if was_active and game.status == "completed":
            log_event("Game Completed", game_id=game.id, winner=game.winner, score=game.score)
        return jsonify({"result": event, "game": game.public()})

    @app.post("/rooms")
    @jwt_required()
    def create_room():
        user = current_user()
        if not user:
            return error("User no longer exists in this server process.", 404)
        payload = json_body()
        if payload is None:
            return error("Request body must be a JSON object.", 400)
        game_type = payload.get("game", "number_guess")
        if not isinstance(game_type, str) or game_type not in GAME_TYPES:
            return error(f"game must be one of: {', '.join(GAME_TYPES)}.", 400)
        alphabet = string.ascii_uppercase + string.digits
        with memory.lock:
            code = "".join(secrets.choice(alphabet) for _ in range(6))
            while memory.room_by_code(code):
                code = "".join(secrets.choice(alphabet) for _ in range(6))
            room = memory.create_room(code, game_type, user)
        log_event("Multiplayer Room Created", username=user.username, game=game_type)
        return jsonify({"room_code": room.code, "game": room.game, "status": room.status}), 201

    @app.get("/rooms/<code>")
    @jwt_required()
    def room_status(code):
        room = memory.room_by_code(code.upper())
        if not room:
            return error("Room not found.", 404)
        response = {
            "room_code": room.code,
            "game": room.game,
            "status": room.status,
            "host": room.host_name,
        }
        if room.game_id:
            response["game_id"] = room.game_id
        log_event("Multiplayer Room Viewed", room_code=room.code, status=room.status)
        return jsonify(response)

    @app.post("/rooms/<code>/join")
    @jwt_required()
    def join_room(code):
        room = memory.room_by_code(code.upper())
        if not room or room.status != "waiting":
            return error("Waiting room not found.", 404)
        user = current_user()
        if not user:
            return error("User no longer exists in this server process.", 404)
        if user.id == room.host_id:
            return error("The room host cannot join their own room.", 400)
        host = memory.user_by_id(room.host_id)
        if not host:
            return error("Room host no longer exists in this server process.", 404)
        with memory.lock:
            game = game_service.start_game(room.game, "multiplayer", [host, user])
            room.game_id = game.id
            room.status = "active"
        log_event(
            "Multiplayer Room Joined",
            username=user.username,
            game=room.game,
            game_id=game.id,
        )
        return jsonify({"room_code": room.code, "game": game.public()}), 201

    @app.post("/ai/hint")
    @jwt_required()
    def ai_hint():
        payload = json_body()
        if payload is None:
            return error("Request body must be a JSON object.", 400)
        game_id = payload.get("game_id")
        game = memory.game_by_id(game_id) if game_id else None
        if game_id and not game:
            return error("Game not found.", 404)
        if game and not any(p.user_id == get_jwt_identity() for p in game.participants):
            return error("You are not a participant in this game.", 403)
        try:
            hint, source = ai_service.get_hint(
                game=game,
                api_key=app.config["GROQ_API_KEY"],
                model_name=app.config["MODEL_NAME"],
                game_name=payload.get("game", "number guessing"),
                clues=payload.get("clues", {}),
                last_guess=payload.get("last_guess"),
            )
        except APIError:
            app.logger.exception("Groq hint request failed.")
            return error("The configured Groq hint provider is unavailable.", 502)
        except AIHintError as exc:
            return error(str(exc), 502)
        user = current_user()
        log_event("AI Hint Provided", username=user.username if user else "unknown", source=source)
        return jsonify({"hint": hint, "source": source, **(
            {"model": app.config["MODEL_NAME"]} if source == "groq" else {}
        )})

    def leaderboard_entries():
        users = sorted(memory.users, key=lambda user: (-user.total_score, user.username.casefold()))
        entries = []
        for rank, user in enumerate(users, start=1):
            medal = "gold" if rank == 1 else ("silver" if rank <= 3 else ("bronze" if rank <= 10 else None))
            entries.append({
                "rank": rank,
                "username": user.username,
                "total_score": user.total_score,
                "medal": medal,
            })
        return entries

    @app.get("/leaderboard")
    def leaderboard():
        log_event("Global Leaderboard Viewed")
        return jsonify({"leaderboard": leaderboard_entries()})

    @app.get("/dashboard")
    def dashboard():
        completed_games = sum(game.status == "completed" for game in memory.games)
        log_event("Global Dashboard Viewed")
        return jsonify({
            "games": [
                {
                    "id": game_id,
                    "name": name,
                    **GAME_DETAILS[game_id],
                    "modes": ["solo", "computer", "multiplayer"],
                }
                for game_id, name in GAME_TYPES.items()
            ],
            "leaderboard": leaderboard_entries(),
            "stats": {
                "registered_users": len(memory.users),
                "games_started": len(memory.games),
                "games_completed": completed_games,
                "games_active": len(memory.games) - completed_games,
                "global_score": sum(user.total_score for user in memory.users),
            },
        })

    @app.get("/game/history")
    @jwt_required()
    def game_history():
        try:
            limit = int(request.args.get("limit", 10))
        except ValueError:
            return error("limit must be an integer from 1 to 100.", 400)
        if not 1 <= limit <= 100:
            return error("limit must be an integer from 1 to 100.", 400)
        user_id = get_jwt_identity()
        games = [
            game.public() for game in reversed(memory.games)
            if any(player.user_id == user_id for player in game.participants)
        ][:limit]
        user = current_user()
        log_event("Game History Viewed", username=user.username if user else "unknown", count=len(games))
        return jsonify({"games": games})

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=False)
