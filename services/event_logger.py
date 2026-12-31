from datetime import datetime, timezone


def log_event(event, **details):
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print(f"\n{'=' * 40}{event}{'=' * 40}", flush=True)
    print(f"time: {timestamp}", flush=True)
    for key, value in details.items():
        safe_value = str(value).replace("\r", " ").replace("\n", " ")
        print(f"{key}: {safe_value}", flush=True)
