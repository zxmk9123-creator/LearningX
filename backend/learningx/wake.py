"""Wake markers: let an idle worker skip the database instead of polling it all day.

The Northflank worker used to query Neon every few seconds, around the clock, so the
database compute could never scale to zero and used up the monthly compute allowance.
Now the API writes a tiny marker object whenever it queues work, and an idle worker only
checks that marker (an object-store HEAD request, no database connection). It still looks
at the database when the marker changed, and once in a while on its own so that a lost
marker or an expired lease delays work but never loses it.

The marker holds only a timestamp. It never carries lesson, student or model text.
Every failure is non-fatal: sending a marker never fails the request that queued work,
and an unreadable marker makes the worker poll the database like before.
"""
import os
import time

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from . import private_store

KINDS = ("ingest", "suitability")
SAFETY_POLL_SECONDS = 1800  # a worker with no marker change still polls this often


def _key(kind):
    if kind not in KINDS:
        raise ValueError("unknown wake kind")
    return "wake/" + kind


_client = None


def _s3():
    """Short timeouts and no retries: a slow object store must not slow a request or a poll."""
    global _client
    if _client is None:
        _client = boto3.client(
            "s3",
            endpoint_url=os.environ["AWS_ENDPOINT_URL_S3"],
            region_name=os.environ["AWS_REGION"],
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"},
                          connect_timeout=2, read_timeout=3, retries={"max_attempts": 1}),
        )
    return _client


def signal(kind):
    """Record that work of this kind was queued. Returns False when the marker was not written."""
    if not private_store.available():
        return False
    try:
        _s3().put_object(Bucket=os.environ["NIT_STORAGE_BUCKET"], Key=_key(kind),
                         Body=str(time.time()).encode("ascii"), ContentType="text/plain")
        return True
    except Exception:
        return False


def read(kind):
    """The marker's current version, "" when none was written yet, None when it cannot be read."""
    try:
        head = _s3().head_object(Bucket=os.environ["NIT_STORAGE_BUCKET"], Key=_key(kind))
    except ClientError as exc:
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        return "" if status == 404 else None
    except Exception:
        return None
    return str(head.get("ETag", "")) + "|" + str(head.get("LastModified", ""))


class IdleGate:
    """Decides, for one worker loop, whether this cycle should query the database."""

    def __init__(self, kind, safety_seconds=None, clock=time.monotonic, reader=None):
        self.kind = kind
        self.clock = clock
        self.reader = reader or (lambda name: read(name))
        if safety_seconds is None:
            try:
                safety_seconds = int(os.getenv("NIT_WORKER_SAFETY_POLL_SECONDS", str(SAFETY_POLL_SECONDS)))
            except ValueError:
                safety_seconds = SAFETY_POLL_SECONDS
        # 0 turns the gate off: the worker always polls the database.
        self.safety = max(0, safety_seconds)
        self.seen = None
        self.polled_at = self.clock()

    def should_poll(self, idle):
        if not idle or self.safety == 0:
            return True
        current = self.reader(self.kind)
        if current is None or current != self.seen:
            # First look, a changed marker, or an unreadable one: ask the database.
            self.seen = current
            return True
        return self.clock() - self.polled_at >= self.safety

    def polled(self):
        self.polled_at = self.clock()
