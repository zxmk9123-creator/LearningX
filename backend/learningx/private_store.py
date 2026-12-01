"""Private, durable lesson artifacts on Neon S3-compatible Object Storage.

Only the API server has storage credentials. Every request downloads the
canonical document + signed faculty decision to an isolated scratch workspace.
Object data is never used as code or exposed as public URLs.
"""
import hashlib
import json
import mimetypes
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile

import boto3
from botocore.config import Config
from fastapi import HTTPException

REQUIRED = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_ENDPOINT_URL_S3",
            "AWS_REGION", "NIT_STORAGE_BUCKET")
PDF_UPLOAD_LIMIT = 60 * 1024 * 1024
PPTX_UPLOAD_LIMIT = 40 * 1024 * 1024
MAX_FILES = 300
MAX_TOTAL_BYTES = 180 * 1024 * 1024
MAX_MANIFEST_BYTES = 200 * 1024
MATERIAL_ID = re.compile(r"^[0-9a-f]{32}$")

# Verified artifacts are immutable and named by their SHA-256, so a local copy can be
# reused for every later request. Without it each coaching call, material list and
# approval downloaded the whole lesson bundle (source PDF included) again, which used up
# the storage provider's monthly network-transfer allowance.
CACHE_DIR = Path(os.getenv("NIT_ARTIFACT_CACHE_DIR", os.path.join(tempfile.gettempdir(), "learningx-artifact-cache")))
CACHE_MAX_BYTES = int(os.getenv("NIT_ARTIFACT_CACHE_BYTES", str(512 * 1024 * 1024)))


def available():
    """An incomplete configuration never falls back to serverless local storage."""
    return all(os.getenv(key, "").strip() for key in REQUIRED)


def serverless():
    return (os.getenv("NIT_SERVERLESS_RUNTIME") == "1" or os.getenv("VERCEL") == "1"
            or os.getenv("NIT_HOSTED_RUNTIME") == "1")


def require_store():
    if not available():
        raise HTTPException(503, "Private durable lesson storage is not configured")
    return PrivateArtifactStore()


def _safe_name(value):
    name = PurePosixPath(value)
    if (name.is_absolute() or not name.parts or ".." in name.parts
            or any(p in ("", ".") for p in name.parts)
            or "\\" in value or len(value) > 450):
        raise HTTPException(503, "Invalid private artifact manifest")
    s = str(name)
    if not (s.startswith("parsed/") or s in ("source.pdf", "source.pptx")):
        raise HTTPException(503, "Invalid private artifact name")
    return s


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _cache_path(digest):
    return CACHE_DIR / digest[:2] / digest


def _cache_evict(keep=None):
    """Drop the least recently used artifacts beyond the cap (never the one just stored)."""
    try:
        entries = sorted((p.stat().st_mtime, p.stat().st_size, p) for p in CACHE_DIR.glob("*/*") if p.is_file())
        total = sum(size for _, size, _ in entries)
        for _, size, path in entries:
            if total <= CACHE_MAX_BYTES:
                break
            if keep is not None and path == keep:
                continue
            path.unlink(missing_ok=True)
            total -= size
    except OSError:
        pass  # The cache only saves transfer; a full or read-only disk just skips it.


def _cache_store(digest, raw):
    """Keep a verified artifact by digest; drop the least recently used beyond the cap."""
    if CACHE_MAX_BYTES <= 0 or len(raw) > CACHE_MAX_BYTES // 4:
        return
    try:
        target = _cache_path(digest)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp = tempfile.mkstemp(dir=target.parent)
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
        os.replace(tmp, target)
    except OSError:
        return
    _cache_evict(keep=target)


def _place(source, target, immutable):
    """Place a cached file in a workspace without reading it into memory.

    Only the original upload (never rewritten by anything) is hard-linked. Every other file is
    copied in chunks, because an in-place rewrite through a link would corrupt the shared cache.
    """
    if immutable:
        try:
            os.link(source, target)
            return
        except OSError:
            pass
    shutil.copyfile(source, target)


class PrivateArtifactStore:
    def __init__(self, client=None):
        self.bucket = os.environ["NIT_STORAGE_BUCKET"]
        self.client = client or boto3.client(
            "s3",
            endpoint_url=os.environ["AWS_ENDPOINT_URL_S3"],
            region_name=os.environ["AWS_REGION"],
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )

    def prefix(self, course_id, material_id):
        if not MATERIAL_ID.fullmatch(course_id) or not MATERIAL_ID.fullmatch(material_id):
            raise HTTPException(503, "Invalid material storage identity")
        return f"materials/{course_id}/{material_id}"

    def ref(self, prefix):
        return f"s3://{self.bucket}/{prefix}"

    def parse_ref(self, record):
        prefix = self.prefix(record.course_id, record.id)
        if record.out_dir != self.ref(prefix):
            raise HTTPException(503, "Invalid material storage reference")
        return prefix

    def _put(self, key, data, content_type):
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data,
                               ContentType=content_type)

    def _get(self, key, max_bytes):
        body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"]
        raw = body.read(max_bytes + 1)
        body.close()
        if len(raw) > max_bytes:
            raise HTTPException(503, "Private artifact exceeds permitted size")
        return raw

    def _fetch_to_cache(self, key, size, digest):
        """Path of one verified immutable artifact, streamed to disk and never held in memory.

        A 40-60 MB source PDF read whole into RAM, once per student question, is what let a
        few simultaneous students push the 256 MB container into an out-of-memory kill.
        """
        cached = _cache_path(digest)
        try:
            if cached.stat().st_size == size:
                os.utime(cached)
                return cached
        except OSError:
            pass
        cached.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"]
        hasher = hashlib.sha256()
        received = 0
        fd, tmp = tempfile.mkstemp(dir=cached.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                for chunk in body.iter_chunks(chunk_size=1024 * 1024):
                    received += len(chunk)
                    if received > size:
                        raise HTTPException(503, "Private artifact exceeds permitted size")
                    hasher.update(chunk)
                    handle.write(chunk)
            if received != size or hasher.hexdigest() != digest:
                raise HTTPException(503, "Private artifact integrity check failed")
            os.replace(tmp, cached)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        finally:
            body.close()
        _cache_evict(keep=cached)
        return cached

    def _get_verified(self, key, size, digest):
        """One immutable artifact as bytes. Only for small artifacts; large ones use a path."""
        for _ in range(2):
            try:
                return self._fetch_to_cache(key, size, digest).read_bytes()
            except FileNotFoundError:
                continue  # evicted by a concurrent request between fetch and read
        raise HTTPException(503, "Private artifact cache unavailable")

    def _manifest(self, prefix):
        try:
            raw = self._get(prefix + "/manifest.json", MAX_MANIFEST_BYTES)
            doc = json.loads(raw)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(503, "Private artifact manifest unavailable") from exc
        if doc.get("schema") != "learningx-artifacts-v1" or not isinstance(doc.get("files"), list):
            raise HTTPException(503, "Invalid private artifact manifest")
        files = doc["files"]
        if not 1 <= len(files) <= MAX_FILES:
            raise HTTPException(503, "Invalid private artifact count")
        seen = set()
        total = 0
        for item in files:
            try:
                relative = _safe_name(item["path"])
                key = item["key"]
                size = item["size"]
                digest = item["sha256"]
                assert isinstance(key, str) and key.startswith(prefix + "/")
                assert isinstance(size, int) and 0 <= size <= MAX_TOTAL_BYTES
                assert re.fullmatch(r"[0-9a-f]{64}", digest)
            except (AssertionError, TypeError, KeyError, ValueError):
                raise HTTPException(503, "Invalid private artifact manifest") from None
            if relative in seen:
                raise HTTPException(503, "Duplicate private artifact name")
            seen.add(relative)
            total += size
        if total > MAX_TOTAL_BYTES:
            raise HTTPException(503, "Private artifact bundle too large")
        return doc

    def _save_manifest(self, prefix, manifest):
        body = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode()
        if len(body) > MAX_MANIFEST_BYTES:
            raise HTTPException(503, "Private artifact manifest too large")
        self._put(prefix + "/manifest.json", body, "application/json")

    def _garbage_collect_partial(self, keys):
        # On first-commit failures only. Never delete a previously signed ref.
        for key in keys:
            try:
                self.client.delete_object(Bucket=self.bucket, Key=key)
            except Exception:
                pass

    def publish_new(self, folder: Path, course_id: str, material_id: str):
        """Publish immutable files, then commit the manifest as the last object."""
        prefix = self.prefix(course_id, material_id)
        files = sorted(p for p in folder.rglob("*") if p.is_file())
        if len(files) < 2 or len(files) > MAX_FILES:
            raise HTTPException(503, "Invalid parsed material file count")
        artifacts = []
        for path in files:
            if path.is_symlink():
                raise HTTPException(503, "Symlink in parsed material")
            relative = _safe_name(path.relative_to(folder).as_posix())
            artifacts.append((path, relative, path.stat().st_size))
        names = {relative for _, relative, _ in artifacts}
        if not names.intersection({"source.pdf", "source.pptx"}) or "parsed/document.json" not in names:
            raise HTTPException(503, "Missing required canonical artifacts")
        if sum(size for _, _, size in artifacts) > MAX_TOTAL_BYTES:
            raise HTTPException(503, "Material exceeds private storage limit")

        def upload(artifact):
            path, relative, size = artifact
            key = prefix + "/files/" + relative
            kind = mimetypes.guess_type(relative)[0] or "application/octet-stream"
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
                stream.seek(0)
                self._put(key, stream, kind)
            return {"path": relative, "key": key, "size": size, "sha256": digest}

        try:
            # Bound concurrent uploads; streams avoid extra copies of large files.
            # The manifest is published only after every upload has completed.
            with ThreadPoolExecutor(max_workers=3) as pool:
                entries = list(pool.map(upload, artifacts))
            self._save_manifest(prefix, {"schema": "learningx-artifacts-v1", "files": entries})
        except Exception:
            self._garbage_collect_partial([prefix + "/files/" + name for name in names])
            raise
        return self.ref(prefix)

    def clone_material(self, course_id, source_id, material_id,
                       exclude=("parsed/approved_evidence.json",)):
        """Copy a published lesson to a new material id inside the store (no download).

        Faculty-signed evidence is left out: every new material starts unapproved.
        """
        source, target = self.prefix(course_id, source_id), self.prefix(course_id, material_id)
        entries = [e for e in self._manifest(source)["files"] if e["path"] not in exclude]
        names = {e["path"] for e in entries}
        if not names.intersection({"source.pdf", "source.pptx"}) or "parsed/document.json" not in names:
            raise HTTPException(503, "Missing required canonical artifacts")

        def copy(item):
            key = target + "/files/" + item["path"]
            self.client.copy_object(Bucket=self.bucket, Key=key,
                                    CopySource={"Bucket": self.bucket, "Key": item["key"]})
            return dict(item, key=key)

        try:
            with ThreadPoolExecutor(max_workers=8) as pool:
                copied = list(pool.map(copy, entries))
            self._save_manifest(target, {"schema": "learningx-artifacts-v1", "files": copied})
        except Exception:
            self._garbage_collect_partial([target + "/files/" + name for name in names])
            raise
        return self.ref(target)

    @contextmanager
    def workspace(self, record):
        """Verify all immutable artifacts before letting NIT read any of them."""
        prefix = self.parse_ref(record)
        manifest = self._manifest(prefix)
        with tempfile.TemporaryDirectory(prefix="learningx-private-") as folder:
            root = Path(folder)
            for item in manifest["files"]:
                rel = _safe_name(item["path"])
                if rel in ("parsed/live-preview.pdf", "parsed/live-text.pdf") or rel.startswith("parsed/live-pages/"):
                    continue
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                for _ in range(2):
                    try:
                        _place(self._fetch_to_cache(item["key"], item["size"], item["sha256"]), target,
                               immutable=rel in ("source.pdf", "source.pptx"))
                        break
                    except FileNotFoundError:
                        target.unlink(missing_ok=True)  # evicted concurrently; fetch again
                else:
                    raise HTTPException(503, "Private artifact cache unavailable")
            yield root / "parsed"

    def publish_signed(self, record, parsed: Path):
        """Commit a new immutable signed-evidence version, then flip manifest."""
        prefix = self.parse_ref(record)
        signed = parsed / "approved_evidence.json"
        if not signed.is_file():
            raise HTTPException(503, "No faculty signed evidence was generated")
        raw = signed.read_bytes()
        if len(raw) > MAX_MANIFEST_BYTES * 10:
            raise HTTPException(503, "Signed evidence is too large")
        digest = _sha(raw)
        key = prefix + "/signed/" + digest + ".json"
        self._put(key, raw, "application/json")
        manifest = self._manifest(prefix)
        entry = {"path": "parsed/approved_evidence.json", "key": key,
                 "size": len(raw), "sha256": digest}
        manifest["files"] = [x for x in manifest["files"] if x["path"] != entry["path"]] + [entry]
        self._save_manifest(prefix, manifest)


@contextmanager
def material_workspace(record):
    """Resolve only authenticated, DB-selected material refs."""
    if record.out_dir.startswith("s3://"):
        with require_store().workspace(record) as path:
            yield path
    elif serverless():
        # Even if an old DB row contains a /tmp path, never read it on Vercel.
        raise HTTPException(503, "Durable material migration required")
    else:
        with nullcontext(Path(record.out_dir)) as path:
            yield path


def durable_upload_enabled():
    return available()


def store_after_ingest(folder: Path, course_id: str, material_id: str):
    return require_store().publish_new(folder, course_id, material_id)


def persist_approval(record, parsed: Path):
    if record.out_dir.startswith("s3://"):
        require_store().publish_signed(record, parsed)


def read_material_artifact(record, name, limit):
    """Read one verified immutable artifact without downloading the lesson bundle."""
    name = _safe_name(name)
    if record.out_dir.startswith("s3://"):
        store = require_store()
        prefix = store.parse_ref(record)
        for item in store._manifest(prefix)["files"]:
            if item["path"] != name:
                continue
            if item["size"] > limit:
                raise HTTPException(413, "Artifact is too large")
            return store._get_verified(item["key"], item["size"], item["sha256"])
    else:
        with material_workspace(record) as out:
            path = out.parent / name if name.startswith("source.") else out / name.removeprefix("parsed/")
            if path.is_file():
                with path.open("rb") as handle:
                    raw = handle.read(limit + 1)
                if len(raw) > limit:
                    raise HTTPException(413, "Artifact is too large")
                return raw
    raise HTTPException(404, "Artifact not found")



def material_artifact_path(record, name, limit):
    """Path of one verified artifact on disk, for large files that must not be read into memory.

    The file belongs to the shared cache (or the local material folder): read it, never write it.
    """
    name = _safe_name(name)
    if record.out_dir.startswith("s3://"):
        store = require_store()
        for item in store._manifest(store.parse_ref(record))["files"]:
            if item["path"] != name:
                continue
            if item["size"] > limit:
                raise HTTPException(413, "Artifact is too large")
            return store._fetch_to_cache(item["key"], item["size"], item["sha256"])
    else:
        base = Path(record.out_dir)
        path = base.parent / name if name.startswith("source.") else base / name.removeprefix("parsed/")
        if path.is_file():
            if path.stat().st_size > limit:
                raise HTTPException(413, "Artifact is too large")
            return path
    raise HTTPException(404, "Artifact not found")


def has_material_artifact(record, name):
    name = _safe_name(name)
    if record.out_dir.startswith("s3://"):
        store = require_store()
        return any(item["path"] == name for item in store._manifest(store.parse_ref(record))["files"])
    with material_workspace(record) as out:
        return (out / name.removeprefix("parsed/")).is_file()
