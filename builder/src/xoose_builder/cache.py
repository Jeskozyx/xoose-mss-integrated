"""
Persistent PyInstaller build cache management, deterministic cache keys,
dependency fingerprinting, and cross-process per-key file locking.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

from xoose_builder.exceptions import BuilderError

if sys.platform == "win32":
    import msvcrt
else:  # pragma: no cover - POSIX fallback
    import fcntl


SPEC_SCHEMA_VERSION = "3"
DEFAULT_CACHE_DIR = Path("D:/KULIAH/KODINGAN/xoose-loveyou/cache")
DEFAULT_SPEC_DIR = Path("D:/KULIAH/KODINGAN/xoose-loveyou/specs")
DEFAULT_LOCK_TIMEOUT_SECONDS = 1800.0

CORE_TRACKED_PACKAGES: Tuple[str, ...] = (
    "pyinstaller",
    "pyinstaller-hooks-contrib",
    "altgraph",
    "pefile",
    "pywin32-ctypes",
    "pywebview",
    "pythonnet",
    "clr-loader",
    "cffi",
    "bottle",
    "proxy-tools",
    "pillow",
    "mss",
    "pystray",
    "six",
    "supabase",
    "supabase-auth",
    "postgrest",
    "realtime",
    "storage3",
    "supabase-functions",
    "httpx",
    "httpcore",
    "h11",
    "h2",
    "anyio",
    "certifi",
    "idna",
    "sniffio",
    "pydantic",
    "pydantic-core",
    "typing-extensions",
    "websockets",
    "cryptography",
    "PyJWT",
    "yarl",
    "multidict",
    "xoose-builder",
)

_THREAD_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: Dict[str, threading.Lock] = {}


class CacheLockTimeoutError(BuilderError):
    """Raised when a per-cache-key exclusive lock cannot be acquired before timeout."""

    def __init__(self, message: str):
        super().__init__(message, code="CACHE_LOCK_TIMEOUT")


def _get_thread_lock(lock_path: Path) -> threading.Lock:
    key = str(lock_path.resolve()).lower()
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _THREAD_LOCKS[key] = lock
        return lock


def get_python_version() -> str:
    """Return exact Python major.minor.micro version string."""
    v = sys.version_info
    return f"{v.major}.{v.minor}.{v.micro}"


def get_pyinstaller_version() -> str:
    """Return installed PyInstaller version string."""
    try:
        return importlib.metadata.version("pyinstaller")
    except importlib.metadata.PackageNotFoundError:
        try:
            import PyInstaller  # type: ignore

            return str(getattr(PyInstaller, "__version__", "unknown"))
        except Exception:
            return "unknown"


def collect_installed_package_versions(
    packages: Sequence[str] = CORE_TRACKED_PACKAGES,
) -> Dict[str, str]:
    """Collect installed distribution versions for core runtime and build packages."""
    versions: Dict[str, str] = {}
    for pkg in sorted(set(packages)):
        try:
            versions[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            versions[pkg] = "not-installed"
    return versions


def compute_file_sha256(path: Optional[Path]) -> str:
    """Return SHA-256 hex digest of a file, or empty string if missing."""
    if path is None:
        return ""
    p = Path(path)
    if not p.is_file():
        return ""
    hasher = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def compute_dependency_fingerprint(
    *,
    package_versions: Optional[Dict[str, str]] = None,
    spec_schema_version: str = SPEC_SCHEMA_VERSION,
    entry_point: str = "backend/screenshot_service.py",
    icon_path: Optional[Path] = None,
    icon_name: str = "",
    hidden_imports: Sequence[str] = (),
    excludes: Sequence[str] = (),
    upx: bool = False,
    extra_inputs: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Compute deterministic SHA-256 dependency & build-config fingerprint.
    Changing installed package versions, spec schema, icon content, hidden imports,
    excludes, or extra inputs changes this digest and cleanly invalidates cache.
    """
    pkgs = (
        dict(sorted(package_versions.items()))
        if package_versions is not None
        else collect_installed_package_versions()
    )
    resolved_icon_name = icon_name or (icon_path.name if icon_path is not None else "")
    env_salt = os.environ.get("XOOSE_BUILDER_FINGERPRINT_SALT", "").strip()

    payload: Dict[str, Any] = {
        "spec_schema_version": str(spec_schema_version),
        "entry_point": str(entry_point).replace("\\", "/"),
        "icon_name": resolved_icon_name,
        "icon_sha256": compute_file_sha256(icon_path),
        "hidden_imports": sorted(set(str(x) for x in hidden_imports)),
        "excludes": sorted(set(str(x) for x in excludes)),
        "upx": bool(upx),
        "packages": pkgs,
    }
    if env_salt:
        payload["env_salt"] = env_salt
    if extra_inputs:
        payload["extra_inputs"] = extra_inputs

    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _sanitize_key_segment(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9._-]+", "-", str(value).strip().lower())
    return cleaned.strip("-") or "unknown"


def build_cache_key(
    *,
    project_slug: str,
    build_format: str,
    python_version: str,
    pyinstaller_version: str,
    dependency_fingerprint: str,
    max_length: int = 120,
) -> str:
    """
    Construct a deterministic, filesystem-safe cache key (never includes build_id).
    Format: <slug>__<format>__py<python>__pyi<pyinstaller>__<fingerprint12>
    Guaranteed length <= max_length (default 120 for DB column compatibility).
    """
    slug_seg = _sanitize_key_segment(project_slug)
    fmt_seg = _sanitize_key_segment(build_format)
    py_seg = _sanitize_key_segment(python_version)
    pyi_seg = _sanitize_key_segment(pyinstaller_version)
    fp_seg = _sanitize_key_segment(dependency_fingerprint)[:12]

    suffix = f"__{fmt_seg}__py{py_seg}__pyi{pyi_seg}__{fp_seg}"
    max_slug_len = max(8, max_length - len(suffix))
    if len(slug_seg) > max_slug_len:
        slug_hash = hashlib.sha256(slug_seg.encode("utf-8")).hexdigest()[:6]
        slug_seg = f"{slug_seg[: max(1, max_slug_len - 7)]}-{slug_hash}"

    return f"{slug_seg}{suffix}"


def read_lock_metadata(lock_path: Path) -> Optional[Dict[str, Any]]:
    """Read JSON owner metadata stored after the locked guard byte (offset 1)."""
    if not lock_path.is_file():
        return None
    try:
        with open(lock_path, "rb") as f:
            f.seek(1)
            raw = f.read().decode("utf-8", errors="ignore").strip()
        if not raw:
            return None
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


class CacheLock:
    """
    Exclusive cross-process and cross-thread per-cache-key file lock.

    Uses an OS-enforced byte-range lock on byte 0 (`msvcrt.locking` on Windows,
    `fcntl.flock` on POSIX) so crashes never leave stale wedged locks, while
    writing owner metadata (`pid`, `build_id`, `acquired_at`) starting at byte 1
    for diagnostics.
    """

    def __init__(
        self,
        lock_path: Path,
        *,
        cache_key: str,
        build_id: Optional[str] = None,
        timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
        poll_interval_seconds: float = 0.05,
    ):
        self.lock_path = Path(lock_path).resolve()
        self.cache_key = cache_key
        self.build_id = build_id or ""
        self.timeout_seconds = max(0.0, float(timeout_seconds))
        self.poll_interval_seconds = max(0.01, float(poll_interval_seconds))
        self._thread_lock = _get_thread_lock(self.lock_path)
        self._thread_acquired = False
        self._fd: Optional[int] = None
        self.wait_ms: int = 0

    def _try_os_lock(self, fd: int) -> bool:
        try:
            if sys.platform == "win32":
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:  # pragma: no cover - POSIX fallback
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def _release_os_lock(self, fd: int) -> None:
        try:
            if sys.platform == "win32":
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:  # pragma: no cover - POSIX fallback
                fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass

    def acquire(self) -> "CacheLock":
        start = time.monotonic()
        deadline = start + self.timeout_seconds
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)

        # 1. Acquire in-process thread lock first so same-process threads serialize cleanly
        remaining = max(0.0, deadline - time.monotonic())
        if not self._thread_lock.acquire(timeout=remaining if self.timeout_seconds > 0 else 0.0):
            raise CacheLockTimeoutError(
                f"Timed out waiting for cache lock (thread) on key '{self.cache_key}' after {self.timeout_seconds:.2f}s"
            )
        self._thread_acquired = True

        # 2. Acquire OS-level cross-process lock on byte 0
        fd: Optional[int] = None
        try:
            fd = os.open(str(self.lock_path), os.O_CREAT | os.O_RDWR)
            while True:
                if self._try_os_lock(fd):
                    break
                if time.monotonic() >= deadline:
                    owner = read_lock_metadata(self.lock_path)
                    owner_hint = f" (held by {owner})" if owner else ""
                    raise CacheLockTimeoutError(
                        f"Timed out waiting for cache lock on key '{self.cache_key}' "
                        f"after {self.timeout_seconds:.2f}s{owner_hint}"
                    )
                time.sleep(min(self.poll_interval_seconds, max(0.01, deadline - time.monotonic())))

            # Write guard byte (if file empty) + owner metadata starting at offset 1
            meta = {
                "pid": os.getpid(),
                "build_id": self.build_id,
                "cache_key": self.cache_key,
                "acquired_at": datetime.now(timezone.utc).isoformat(),
            }
            meta_bytes = (json.dumps(meta, ensure_ascii=True) + "\n").encode("utf-8")
            size = os.fstat(fd).st_size
            if size == 0:
                os.lseek(fd, 0, os.SEEK_SET)
                os.write(fd, b" " + meta_bytes)
            else:
                os.lseek(fd, 1, os.SEEK_SET)
                os.write(fd, meta_bytes)
                os.ftruncate(fd, 1 + len(meta_bytes))

            self._fd = fd
            self.wait_ms = int(round((time.monotonic() - start) * 1000.0))
            return self
        except Exception:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            if self._thread_acquired:
                self._thread_lock.release()
                self._thread_acquired = False
            raise

    def release(self) -> None:
        if self._fd is not None:
            fd = self._fd
            self._fd = None
            try:
                self._release_os_lock(fd)
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass
        if self._thread_acquired:
            self._thread_acquired = False
            self._thread_lock.release()

    def __enter__(self) -> "CacheLock":
        return self.acquire()

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.release()


@dataclass(frozen=True)
class CacheEntry:
    """Resolved persistent cache paths and identifiers for a build target."""

    project_slug: str
    build_format: str
    python_version: str
    pyinstaller_version: str
    dependency_fingerprint: str
    cache_key: str
    spec_name: str
    key_dir: Path
    work_dir: Path
    meta_path: Path
    lock_path: Path
    spec_path: Path


class BuildCacheManager:
    """Manages persistent PyInstaller workpaths, metadata, invalidation, and locks."""

    def __init__(
        self,
        cache_dir: Path | str = DEFAULT_CACHE_DIR,
        spec_dir: Path | str = DEFAULT_SPEC_DIR,
        lock_timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
    ):
        self.cache_dir = Path(cache_dir).resolve()
        self.spec_dir = Path(spec_dir).resolve()
        self.lock_timeout_seconds = float(lock_timeout_seconds)

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.spec_dir.mkdir(parents=True, exist_ok=True)

    def resolve_entry(
        self,
        *,
        project_slug: str,
        build_format: str,
        dependency_fingerprint: str,
        python_version: Optional[str] = None,
        pyinstaller_version: Optional[str] = None,
    ) -> CacheEntry:
        py_ver = python_version or get_python_version()
        pyi_ver = pyinstaller_version or get_pyinstaller_version()
        cache_key = build_cache_key(
            project_slug=project_slug,
            build_format=build_format,
            python_version=py_ver,
            pyinstaller_version=pyi_ver,
            dependency_fingerprint=dependency_fingerprint,
        )
        spec_name = f"{project_slug}_{build_format}"
        key_dir = self.cache_dir / cache_key
        work_dir = key_dir / "work"
        meta_path = key_dir / "meta.json"
        lock_path = self.cache_dir / f"{cache_key}.lock"
        spec_path = self.spec_dir / f"{spec_name}.spec"

        return CacheEntry(
            project_slug=project_slug,
            build_format=build_format,
            python_version=py_ver,
            pyinstaller_version=pyi_ver,
            dependency_fingerprint=dependency_fingerprint,
            cache_key=cache_key,
            spec_name=spec_name,
            key_dir=key_dir,
            work_dir=work_dir,
            meta_path=meta_path,
            lock_path=lock_path,
            spec_path=spec_path,
        )

    def acquire_lock(
        self,
        entry: CacheEntry,
        *,
        build_id: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
    ) -> CacheLock:
        timeout = self.lock_timeout_seconds if timeout_seconds is None else float(timeout_seconds)
        return CacheLock(
            entry.lock_path,
            cache_key=entry.cache_key,
            build_id=build_id,
            timeout_seconds=timeout,
        )

    def get_analysis_toc_path(self, entry: CacheEntry) -> Path:
        """Primary path where PyInstaller writes Analysis-00.toc for a spec build."""
        return entry.work_dir / entry.spec_name / "Analysis-00.toc"

    def has_analysis_cache(self, entry: CacheEntry) -> bool:
        """Return True if Analysis-00.toc exists for this cache key."""
        primary = self.get_analysis_toc_path(entry)
        if primary.is_file():
            return True
        # Fallback if a legacy/custom workpath wrote Analysis-00.toc directly in work_dir
        direct = entry.work_dir / "Analysis-00.toc"
        return direct.is_file()

    def read_meta(self, entry: CacheEntry) -> Optional[Dict[str, Any]]:
        if not entry.meta_path.is_file():
            return None
        try:
            data = json.loads(entry.meta_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def detect_cache_status(self, entry: CacheEntry, *, clean_build: bool = False) -> Tuple[bool, str]:
        """
        Determine whether this build starts with a valid reusable Analysis cache.
        Returns (cache_hit, cache_status) where cache_status in {'hit', 'miss', 'bypassed'}.
        """
        if clean_build:
            return False, "bypassed"
        if not self.has_analysis_cache(entry):
            return False, "miss"
        meta = self.read_meta(entry)
        if meta is not None:
            if meta.get("cache_key") and meta.get("cache_key") != entry.cache_key:
                return False, "miss"
            if meta.get("dependency_fingerprint") and meta.get("dependency_fingerprint") != entry.dependency_fingerprint:
                return False, "miss"
            if meta.get("valid") is False:
                return False, "miss"
        return True, "hit"

    def prepare_work_dir(self, entry: CacheEntry, *, clean_build: bool = False) -> Path:
        """
        Prepare persistent work directory for this cache key (caller MUST hold cache lock).
        When clean_build=True, safely removes ONLY this key's work directory; never touches
        other cache keys or user build outputs under builds/.
        """
        entry.key_dir.mkdir(parents=True, exist_ok=True)
        if clean_build and entry.work_dir.exists():
            shutil.rmtree(entry.work_dir)
        entry.work_dir.mkdir(parents=True, exist_ok=True)
        return entry.work_dir

    def write_meta(
        self,
        entry: CacheEntry,
        *,
        build_id: str,
        clean_build: bool,
        cache_hit: bool,
        success: bool,
        spec_reused: bool = False,
    ) -> Dict[str, Any]:
        """Atomically persist cache metadata at <cache_dir>/<cache_key>/meta.json."""
        existing = self.read_meta(entry) or {}
        now_iso = datetime.now(timezone.utc).isoformat()
        hit_count = int(existing.get("hit_count", 0))
        if success and cache_hit:
            hit_count += 1

        meta: Dict[str, Any] = {
            "cache_key": entry.cache_key,
            "project_slug": entry.project_slug,
            "build_format": entry.build_format,
            "python_version": entry.python_version,
            "pyinstaller_version": entry.pyinstaller_version,
            "dependency_fingerprint": entry.dependency_fingerprint,
            "spec_schema_version": SPEC_SCHEMA_VERSION,
            "spec_path": str(entry.spec_path).replace("\\", "/"),
            "work_dir": str(entry.work_dir).replace("\\", "/"),
            "created_at": existing.get("created_at") or now_iso,
            "last_used_at": now_iso,
            "last_build_id": str(build_id),
            "last_clean_build": bool(clean_build),
            "last_cache_hit": bool(cache_hit),
            "last_spec_reused": bool(spec_reused),
            "hit_count": hit_count,
            "valid": bool(success and self.has_analysis_cache(entry)),
        }

        entry.key_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = entry.key_dir / f".meta.{os.getpid()}.{time.monotonic_ns()}.tmp"
        tmp_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp_path, entry.meta_path)
        return meta
