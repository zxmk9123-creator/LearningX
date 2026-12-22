"""Generate an optional presentation PDF in the background ingestion worker."""
import ctypes
import gc
import logging
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import pymupdf

from .private_store import PPTX_UPLOAD_LIMIT

logger = logging.getLogger("learningx.pptx_preview")

# LibreOffice needs roughly 100-250 MB of private memory for a lesson deck. A worker that runs out
# of memory is killed whole (the job is retried from scratch and fails again), so the conversion
# is skipped when the container does not have that much room left. The live preview is optional:
# analysis finishes without it.
DEFAULT_MIN_FREE_MB = 200
# A shared 0.1-0.2 vCPU container needs far longer than a desktop for the first conversion.
DEFAULT_TIMEOUT_SECONDS = 120


def _env_int(name, default, low, high):
    try:
        return max(low, min(int(os.getenv(name, str(default))), high))
    except ValueError:
        return default


def _read_int(path):
    try:
        text = Path(path).read_text().strip()
        return None if text in ("", "max") else int(text)
    except (OSError, ValueError):
        return None


CGROUP_ROOT = "/sys/fs/cgroup"


def free_memory_mb():
    """Memory this container can still use for private data, in MB; None when it cannot be told.

    Page cache is left out of the usage (the kernel drops it before it kills anything), so only
    anonymous memory and unreclaimable kernel memory count as used.
    """
    root = Path(CGROUP_ROOT)
    limit = _read_int(root / "memory.max")
    stat_path, keys = root / "memory.stat", ("anon", "slab_unreclaimable", "kernel_stack", "sock")
    if limit is None:
        limit = _read_int(root / "memory" / "memory.limit_in_bytes")  # cgroup v1
        stat_path, keys = root / "memory" / "memory.stat", ("total_rss",)
        if limit is not None and limit > (1 << 50):
            return None  # v1 reports "no limit" as a huge number
    if limit is None:
        return None
    used = 0
    try:
        for line in stat_path.read_text().splitlines():
            key, _, value = line.partition(" ")
            if key in keys:
                used += int(value)
    except (OSError, ValueError):
        return None
    return (limit - used) / (1024 * 1024)


def _give_back_memory():
    """Return freed Python heap to the system so the converter has the room."""
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass


def generate_preview(original: Path, parsed: Path, page_count: int) -> bool:
    # The canonical numbering includes hidden slides. Access is restricted by
    # the original manifest when the API serves individual slides.
    _give_back_memory()
    free = free_memory_mb()
    if free is not None and free < _env_int("NIT_PPTX_PREVIEW_MIN_FREE_MB", DEFAULT_MIN_FREE_MB, 0, 8192):
        logger.warning("learningx_live_preview_skipped_low_memory free_mb=%d", int(free))
        return False
    with TemporaryDirectory(prefix="learningx-pptx-preview-") as tmp:
        root = Path(tmp)
        exported = root / original.with_suffix(".pdf").name
        try:
            subprocess.run([
                "soffice", f"-env:UserInstallation={(root / 'profile').as_uri()}",
                "--headless", "--convert-to",
                'pdf:impress_pdf_Export:{"ExportHiddenSlides":{"type":"boolean","value":"true"}}',
                "--outdir", tmp, str(original),
            ], env={"PATH": os.defpath, "HOME": tmp, "LANG": "C.UTF-8"}, timeout=_env_int("NIT_PPTX_PREVIEW_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS, 10, 900), check=True,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if exported.stat().st_size > PPTX_UPLOAD_LIMIT:
                return False
            with pymupdf.open(exported) as doc:
                if len(doc) != page_count:
                    return False
            exported.replace(parsed / "live-preview.pdf")
        except (OSError, subprocess.SubprocessError, pymupdf.FileDataError):
            return False
    return True
