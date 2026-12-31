# Number & Chance Games API

A Flask REST API for five number/randomness games, JWT user accounts, live in-memory scores, multiplayer rooms, computer opponents, and optional AI hints powered by LangChain + Groq.

## What is included

- **Games:** Number Guess, Higher or Lower, Arithmetic Challenge, Missing Number Sequence, and Dice Sum.
- **Play styles:** Solo, versus a simple computer opponent, or turn-based two-player rooms.
- **Accounts:** Registration, password hashing, JWT access tokens (24-hour expiration), and user-specific game history.
- **Scoring:** Correct answers award scores; the leaderboard assigns gold (1st), silver (2nd–3rd), and bronze (4th–10th).
- **Hints:** Uses the Groq model configured by `GROQ_API_KEY` and `MODEL_NAME`. Without an API key, it returns a clearly labeled local strategy hint.
- **Persistence:** No SQL, MongoDB, or external database. Users, rooms, games, and scores are held in Python lists/dictionaries and are erased on process restart. Run one server process; separate workers do not share memory.
- **CORS:** All API routes allow any origin (`Access-Control-Allow-Origin: *`).
- **Console logs:** API requests and user/game/room/score/hint events print timestamped separator-style logs. Passwords, tokens, API keys, and hidden answers are never logged.

## Project structure

```text
.
├── app.py                       # Flask setup and all API routes
├── models/
│   ├── user_model.py            # User data model
│   └── game_model.py            # Game, participant, and room data models
├── services/
│   ├── auth_service.py          # Registration and password verification
│   ├── event_logger.py          # Timestamped separator-style console logs
│   ├── game_service.py          # Game challenges, turns, clues, and scoring
│   └── ai_service.py            # LangChain Groq hints and local fallback
├── storage/
│   └── in_memory_store.py       # User, game, and room lists
├── tests/
│   └── test_app.py              # API integration tests with dummy users/games
├── requirements.txt
└── .env.example
```

All route definitions stay in `app.py`; request handlers use the models and services for application behavior.

## Requirements and setup

Python 3.10 or later is recommended.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
```

Set strong, unique values for `SECRET_KEY` and `JWT_SECRET_KEY` in `.env`. Add a Groq API key to enable provider-backed hints. The default model is `llama-3.1-8b-instant`; set `MODEL_NAME` to a model available to your Groq account.

```dotenv
SECRET_KEY=replace-with-a-long-random-secret
JWT_SECRET_KEY=replace-with-another-long-random-secret
GROQ_API_KEY=
MODEL_NAME=llama-3.1-8b-instant
PORT=5000
```

Start the API:

```bash
python app.py
```

It listens at `http://localhost:5000`. Never commit `.env` or use the development secret values in production.

## Game rules

| Game id | Action | Rules |
|---|---|---|
| `number_guess` | `{"guess": 42}` | Guess a hidden integer from 1 to 100. Incorrect guesses return direction, temperature, parity, and decade clues. |
| `higher_lower` | `{"choice": "higher"}` | Predict whether the next random value (1–100) is above or below the current value. The game ends after five rounds per participant. |
| `arithmetic` | `{"answer": 42}` | Solve a randomly generated addition, subtraction, or multiplication expression. |
| `sequence` | `{"answer": 42}` | Find the missing fourth value in an arithmetic sequence. |
| `dice_sum` | `{"guess": 7}` | Guess the sum of two six-sided dice. |

For games with a numeric solution, send either `guess` or `answer`. A player wins by giving the correct answer. Solo attempts continue until a win or the attempt limit. In computer mode, the computer makes guesses between player turns. In rooms, players alternate turns and compete on the same challenge. A wrong answer never reveals a hidden answer.

## API

### Public

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/` | Home/API information and useful route links |
| `GET` | `/health` | Health status check |
| `GET` | `/games` | List all five games, their rules/action examples, and modes |
| `GET` | `/leaderboard` | Ranked all-time scores |
| `GET` | `/dashboard` | Global game catalog, all-time leaderboard, and user/game/score totals |

### Authentication

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/auth/register` | Register with `username`, `email`, and `password` (at least 8 characters) |
| `POST` | `/auth/login` | Login with `username` and `password`; returns `access_token` |
| `GET` | `/auth/me` | Get the authenticated user's profile |

Send `Authorization: Bearer <access_token>` on protected routes.

### Games and rooms

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/games/start` | Start a solo or computer game. JSON: `{"game":"number_guess","mode":"solo"}` |
| `GET` | `/games/<game_id>` | Get a participant's game state |
| `POST` | `/games/<game_id>/play` | Submit a guess/answer or higher/lower choice |
| `GET` | `/game/history?limit=10` | Get the authenticated user's latest games (limit 1–100) |
| `POST` | `/rooms` | Create a waiting multiplayer room. JSON: `{"game":"sequence"}` |
| `GET` | `/rooms/<room_code>` | Check room status |
| `POST` | `/rooms/<room_code>/join` | Join a waiting room; starts the two-player game |
| `POST` | `/ai/hint` | Get a hint; optional JSON: `{"game_id":"..."}` |

Game start returns the `id` and public challenge. Do not rely on an answer being present in a response; it remains private in server memory. Room creation returns a six-character `room_code`; share it with the other player. The room host is the first player to act.

### Example flow

```bash
curl -X POST http://localhost:5000/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"username":"alice","email":"alice@example.test","password":"example-pass-123"}'

curl -X POST http://localhost:5000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"alice","password":"example-pass-123"}'

# Substitute the access token returned by login:
curl -X POST http://localhost:5000/games/start \
  -H 'Authorization: Bearer <access_token>' \
  -H 'Content-Type: application/json' \
  -d '{"game":"number_guess","mode":"computer"}'

curl -X POST http://localhost:5000/games/<game_id>/play \
  -H 'Authorization: Bearer <access_token>' \
  -H 'Content-Type: application/json' \
  -d '{"guess":50}'
```

For Higher or Lower, submit `{"choice":"higher"}` or `{"choice":"lower"}` to the same `/play` endpoint.

## Testing with dummy data

Tests create an isolated in-memory store and register dummy users through the API. They exercise login, hashed passwords, clues/scoring, room joining and turn enforcement, all five distinct game listings, the global dashboard, wildcard CORS, offline hints, and invalid requests.

```bash
pytest -q
```

## Limitations

This is an in-memory development backend, not durable storage: restarting the process clears all state, and multiple worker processes have separate leaderboards and rooms. For production or public deployment, add persistent storage, HTTPS, rate limiting, stricter deployment secrets, and a shared session/game coordination layer.
