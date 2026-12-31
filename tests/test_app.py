import pytest

from app import InMemoryStore, create_app


@pytest.fixture
def client():
    app = create_app(
        {
            "TESTING": True,
            "JWT_SECRET_KEY": "test-key-not-for-production-32bytes",
            "GROQ_API_KEY": "",
        },
        store=InMemoryStore(),
    )
    return app.test_client()


def register_and_login(client, username):
    registered = client.post(
        "/auth/register",
        json={"username": username, "email": f"{username}@example.test", "password": "test-pass-123"},
    )
    assert registered.status_code == 201
    response = client.post("/auth/login", json={"username": username, "password": "test-pass-123"})
    assert response.status_code == 200
    return response.json["access_token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_auth_and_seeded_in_memory_leaderboard(client):
    token = register_and_login(client, "alice")
    assert client.get("/auth/me", headers=auth(token)).json["username"] == "alice"
    store = client.application.extensions["game_store"]
    assert len(store.users) == 1
    assert store.users[0].password_hash != "test-pass-123"
    assert client.get("/leaderboard").json["leaderboard"][0]["total_score"] == 0


def test_number_guess_with_deterministic_dummy_target(client):
    token = register_and_login(client, "bob")
    started = client.post("/games/start", headers=auth(token), json={"game": "number_guess"})
    assert started.status_code == 201
    game_id = started.json["id"]
    store = client.application.extensions["game_store"]
    store.game_by_id(game_id).challenge["target"] = 42
    miss = client.post(f"/games/{game_id}/play", headers=auth(token), json={"guess": 30})
    assert miss.status_code == 200
    assert miss.json["result"]["clues"] == {
        "direction": "higher", "temperature": "warm", "parity": "even", "digit_range": "40-49"
    }
    win = client.post(f"/games/{game_id}/play", headers=auth(token), json={"guess": 42})
    assert win.json["game"]["status"] == "completed"
    assert win.json["game"]["winner"] == "bob"
    assert client.get("/leaderboard").json["leaderboard"][0]["total_score"] > 0


def test_room_join_and_turn_based_multiplayer(client):
    host_token = register_and_login(client, "host")
    guest_token = register_and_login(client, "guest")
    room_response = client.post(
        "/rooms", headers=auth(host_token), json={"game": "number_guess"}
    )
    assert room_response.status_code == 201
    code = room_response.json["room_code"]
    joined = client.post(f"/rooms/{code}/join", headers=auth(guest_token))
    assert joined.status_code == 201
    game_id = joined.json["game"]["id"]
    client.application.extensions["game_store"].game_by_id(game_id).challenge["target"] = 77
    assert joined.json["game"]["current_turn"] == "host"
    assert client.post(
        f"/games/{game_id}/play", headers=auth(guest_token), json={"guess": 50}
    ).status_code == 409
    turn = client.post(
        f"/games/{game_id}/play", headers=auth(host_token), json={"guess": 50}
    )
    assert turn.status_code == 200
    assert turn.json["game"]["current_turn"] == "guest"


def test_other_game_modes_and_correct_answers(client):
    token = register_and_login(client, "solver")
    store = client.application.extensions["game_store"]
    for game_type, dummy_answer, submitted in (
        ("arithmetic", 14, {"answer": 14}),
        ("sequence", 18, {"answer": 18}),
        ("dice_sum", 7, {"guess": 7}),
    ):
        started = client.post(
            "/games/start", headers=auth(token), json={"game": game_type, "mode": "solo"}
        )
        game = store.game_by_id(started.json["id"])
        game.challenge["target"] = dummy_answer
        result = client.post(
            f"/games/{game.id}/play", headers=auth(token), json=submitted
        )
        assert result.status_code == 200
        assert result.json["game"]["winner"] == "solver"

    started = client.post(
        "/games/start", headers=auth(token), json={"game": "higher_lower"}
    )
    game = store.game_by_id(started.json["id"])
    game.challenge.update({"current": 50, "rounds": 0})
    for _ in range(5):
        response = client.post(
            f"/games/{game.id}/play", headers=auth(token), json={"choice": "higher"}
        )
    assert response.json["game"]["status"] == "completed"


def test_computer_opponent_takes_turn_and_game_remains_playable(client, monkeypatch):
    token = register_and_login(client, "challenger")
    started = client.post(
        "/games/start",
        headers=auth(token),
        json={"game": "number_guess", "mode": "computer"},
    )
    game_id = started.json["id"]
    store = client.application.extensions["game_store"]
    game = store.game_by_id(game_id)
    game.challenge["target"] = 77
    monkeypatch.setattr("services.game_service.random.choice", lambda choices: choices[0])

    miss = client.post(
        f"/games/{game_id}/play", headers=auth(token), json={"guess": 50}
    )
    assert miss.status_code == 200
    assert miss.json["game"]["status"] == "active"
    assert [entry["username"] for entry in miss.json["game"]["history"]] == [
        "challenger", "Computer"
    ]
    assert miss.json["game"]["current_turn"] == "challenger"

    win = client.post(
        f"/games/{game_id}/play", headers=auth(token), json={"guess": 77}
    )
    assert win.json["game"]["winner"] == "challenger"


def test_all_five_games_are_listed_and_hint_has_offline_mode(client):
    token = register_and_login(client, "player")
    games = client.get("/games").json["games"]
    assert len(games) == 5
    assert len({game["id"] for game in games}) == 5
    assert all(game["description"] and game["example"] for game in games)
    response = client.post("/ai/hint", headers=auth(token), json={})
    assert response.status_code == 200
    assert response.json["source"] == "local"
    assert response.json["hint"]


def test_global_dashboard_scores_and_wildcard_cors(client):
    token = register_and_login(client, "global-player")
    started = client.post("/games/start", headers=auth(token), json={"game": "number_guess"})
    game_id = started.json["id"]
    client.application.extensions["game_store"].game_by_id(game_id).challenge["target"] = 33
    result = client.post(
        f"/games/{game_id}/play", headers=auth(token), json={"guess": 33}
    )
    assert result.json["game"]["status"] == "completed"

    dashboard = client.get("/dashboard", headers={"Origin": "https://any-site.example"})
    assert dashboard.headers["Access-Control-Allow-Origin"] == "*"
    assert len(dashboard.json["games"]) == 5
    assert dashboard.json["leaderboard"][0]["username"] == "global-player"
    assert dashboard.json["stats"]["games_completed"] == 1
    assert dashboard.json["stats"]["global_score"] > 0


def test_home_and_health_routes(client):
    home = client.get("/")
    health = client.get("/health")
    assert home.status_code == 200
    assert home.json["routes"]["health"] == "/health"
    assert health.status_code == 200
    assert health.json["status"] == "healthy"


def test_console_logs_user_events_without_logging_passwords(client, capsys):
    register_and_login(client, "log-player")
    output = capsys.readouterr().out
    assert "User Created" in output
    assert "User Logged In" in output
    assert "API Request Completed" in output
    assert "test-pass-123" not in output


def test_validation_and_authentication_errors(client):
    assert client.post("/games/start", json={}).status_code == 401
    token = register_and_login(client, "valid-user")
    invalid = client.post(
        "/games/start", headers=auth(token), json={"game": "not-a-game"}
    )
    assert invalid.status_code == 400
    game = client.post(
        "/games/start", headers=auth(token), json={"game": "dice_sum"}
    ).json
    bad_guess = client.post(
        f"/games/{game['id']}/play", headers=auth(token), json={"guess": "5"}
    )
    assert bad_guess.status_code == 400
