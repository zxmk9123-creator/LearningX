"""Who is connected to a class right now, kept in memory and counted in seconds.

Every student live poll (about every 2.5 s) calls ``touch``; a student counts as online while the
last one is at most ``TTL`` seconds old (6 s covers one slow poll), and ``leave`` removes the student at once when the page
closes. Nothing here is stored: a restart empties it and the next poll fills it again.
One API process serves the class, so the registry lives in that process.
"""
import threading
import time

TTL = 6.0
FORGET_AFTER = 6 * 3600
_lock = threading.Lock()
_seen: dict[str, dict[str, float]] = {}


def touch(session_id, user_id, now=None):
    with _lock:
        _seen.setdefault(session_id, {})[user_id] = time.monotonic() if now is None else now


def leave(session_id, user_id):
    with _lock:
        _seen.get(session_id, {}).pop(user_id, None)


def online(session_id, now=None):
    """User ids connected right now."""
    now = time.monotonic() if now is None else now
    with _lock:
        seen = _seen.get(session_id, {})
        for user_id in [u for u, t in seen.items() if now - t > FORGET_AFTER]:
            del seen[user_id]
        return {u for u, t in seen.items() if now - t <= TTL}


def forget_session(session_id):
    with _lock:
        _seen.pop(session_id, None)
