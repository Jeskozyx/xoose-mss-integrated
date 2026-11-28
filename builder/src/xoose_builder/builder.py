"""
PyInstaller build orchestrator for Xoose Builder.

Supports persistent per-key PyInstaller cache with cross-process locking,
managed deterministic .spec files (ONEFILE & ONEDIR), Windows PATH sanitization,
secret redaction, and structured stage-by-stage telemetry.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from xoose_builder import __version__
from xoose_builder.cache import (
    DEFAULT_LOCK_TIMEOUT_SECONDS,
    SPEC_SCHEMA_VERSION,
    BuildCacheManager,
    compute_dependency_fingerprint,
)
from xoose_builder.exceptions import BuilderError
from xoose_builder.manifest import Manifest, assert_no_forbidden_secrets
from xoose_builder.signer import compute_sha256
from xoose_builder.spec_generator import (
    DEFAULT_EXCLUDES,
    DEFAULT_HIDDEN_IMPORTS,
    collect_workspace_datas,
    generate_managed_spec,
)

SECRET_PATTERNS = [
    re.compile(r"sb_publishable_[A-Za-z0-9_-]+"),
    re.compile(r"sb_secret_[A-Za-z0-9_-]+"),
    re.compile(r"xly_dev_[A-Za-z0-9]+"),
    re.compile(r"XLY-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}"),
    re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
]

PYINSTALLER_LOG_LINE_RE = re.compile(r"^\s*(\d+)\s+(INFO|WARNING|ERROR|DEBUG):\s*(.*)$")

# Internal LoveYou modules retained explicitly for dual-import compatibility (and static test verification)
LOVEYOU_HIDDEN_IMPORTS: Tuple[str, ...] = (
    "schemas",
    "schemas.service_schemas",
    "services",
    "services.base",
    "services.manager",
    "services.browser_capture",
    "services.screenshot",
    "services.tray",
    "services.sync",
    "services.notification",
    "services.ui",
    "services.game",
    "services.custom",
    "services.hotkey",
    "agent",
    "agent.identity",
    "agent.native_bridge",
    "agent.api_client",
    "agent.enrollment",
    "agent.command_executor",
    "agent.config_sync",
    "agent.realtime_listener",
    "agent.updater",
    "agent.runtime",
)


def sanitize_log_line(line: str) -> str:
    """Mask potential secret tokens in build output logs."""
    cleaned = line
    for pat in SECRET_PATTERNS:
        cleaned = pat.sub("[REDACTED_SECRET]", cleaned)
    return cleaned


def build_sanitized_windows_path(python_executable: str = sys.executable) -> str:
    """
    Construct a minimal clean Windows PATH containing ONLY the active Python
    environment and standard Windows OS directories.

    Prevents PyInstaller from scraping unrelated third-party UCRT/api-ms-win-*
    DLLs (e.g. emulator/MinGW folders present in developer PATH).
    """
    py_dir = Path(python_executable).resolve().parent
    sys_root = Path(os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\WINDOWS")

    candidates = [
        py_dir / "Scripts",
        py_dir,
        py_dir / "DLLs",
        py_dir / "Library" / "bin",
        sys_root / "system32",
        sys_root,
        sys_root / "System32" / "Wbem",
        sys_root / "System32" / "WindowsPowerShell" / "v1.0",
    ]
    seen: set[str] = set()
    kept: List[str] = []
    for p in candidates:
        p_str = str(p)
        key = p_str.lower()
        if key not in seen and p.exists():
            seen.add(key)
            kept.append(p_str)
    return os.pathsep.join(kept)


def parse_pyinstaller_log_metrics(
    log_lines: Sequence[str],
    pyinstaller_wall_ms: int,
) -> Dict[str, Any]:
    """
    Parse PyInstaller timestamped INFO logs into structured millisecond telemetry:
    - analysis_ms (startup + module graph analysis or Analysis cache check)
    - dependency_ms (hidden imports, post-graph hooks, dynamic library scan, warn/xref)
    - pyz_ms (PYZ archive check/build)
    - packaging_ms (PKG + EXE / COLLECT assembly)
    - teardown_ms (process teardown after final completed marker)
    - analysis_reused (True/False if detectable from log, else None)
    """
    t_checking_analysis: Optional[int] = None
    t_building_analysis: Optional[int] = None
    t_dep_start: Optional[int] = None
    t_analysis_done: Optional[int] = None
    t_checking_pyz: Optional[int] = None
    t_pyz_done: Optional[int] = None
    t_checking_pkg: Optional[int] = None
    t_checking_exe: Optional[int] = None
    t_checking_collect: Optional[int] = None
    t_packaging_done: Optional[int] = None

    in_analysis_phase = False

    for raw in log_lines:
        m = PYINSTALLER_LOG_LINE_RE.match(raw)
        if not m:
            continue
        ts = int(m.group(1))
        msg = m.group(3).strip()

        if msg == "checking Analysis" and t_checking_analysis is None:
            t_checking_analysis = ts
            in_analysis_phase = True
        elif (
            in_analysis_phase
            and t_building_analysis is None
            and (
                (msg.startswith("Building Analysis") and "completed successfully" not in msg)
                or msg.startswith("Building because ")
                or msg.startswith("Running Analysis ")
            )
        ):
            t_building_analysis = ts
        elif (
            in_analysis_phase
            and t_dep_start is None
            and t_analysis_done is None
            and (
                msg.startswith("Analyzing hidden import")
                or msg.startswith("Looking for ctypes DLLs")
                or msg.startswith("Looking for dynamic libraries")
                or msg.startswith("Processing module hooks")
                or msg.startswith("Running post-graph")
                or msg.startswith("Performing binary vs. data reclassification")
            )
        ):
            t_dep_start = ts
        elif msg.startswith("Building Analysis") and "completed successfully" in msg:
            t_analysis_done = ts
            in_analysis_phase = False
        elif msg == "checking PYZ" and t_checking_pyz is None:
            t_checking_pyz = ts
            in_analysis_phase = False
        elif msg.startswith("Building PYZ") and "completed successfully" in msg:
            t_pyz_done = ts
        elif msg == "checking PKG" and t_checking_pkg is None:
            t_checking_pkg = ts
        elif msg == "checking EXE" and t_checking_exe is None:
            t_checking_exe = ts
        elif msg == "checking COLLECT" and t_checking_collect is None:
            t_checking_collect = ts
        elif (
            (msg.startswith("Building PKG") or msg.startswith("Building EXE") or msg.startswith("Building COLLECT"))
            and "completed successfully" in msg
        ):
            t_packaging_done = ts

    analysis_reused: Optional[bool] = None
    if t_checking_analysis is not None:
        analysis_reused = t_building_analysis is None

    analysis_end = t_analysis_done if t_analysis_done is not None else t_checking_pyz
    if analysis_end is not None:
        if t_building_analysis is not None and t_dep_start is not None and t_dep_start <= analysis_end:
            analysis_ms = max(0, t_dep_start)
            dependency_ms = max(0, analysis_end - t_dep_start)
        else:
            analysis_ms = max(0, analysis_end)
            dependency_ms = 0
    else:
        analysis_ms = 0
        dependency_ms = 0

    pkg_start = t_checking_pkg if t_checking_pkg is not None else (
        t_checking_exe if t_checking_exe is not None else t_checking_collect
    )

    if t_checking_pyz is not None:
        pyz_end = pkg_start if pkg_start is not None else (t_pyz_done if t_pyz_done is not None else t_checking_pyz)
        pyz_ms = max(0, pyz_end - t_checking_pyz)
    else:
        pyz_ms = 0

    if pkg_start is not None and t_packaging_done is not None and t_packaging_done >= pkg_start:
        packaging_ms = max(0, t_packaging_done - pkg_start)
    else:
        packaging_ms = 0

    if t_packaging_done is not None and pyinstaller_wall_ms >= t_packaging_done:
        teardown_ms = max(0, pyinstaller_wall_ms - t_packaging_done)
    else:
        teardown_ms = 0

    return {
        "analysis_ms": int(analysis_ms),
        "dependency_ms": int(dependency_ms),
        "pyz_ms": int(pyz_ms),
        "packaging_ms": int(packaging_ms),
        "teardown_ms": int(teardown_ms),
        "analysis_reused": analysis_reused,
    }


def _compute_artifact_size_bytes(expected_exe: Path, build_format: str) -> Tuple[int, int]:
    """Return (artifact_size_bytes, exe_size_bytes). For onedir, artifact_size_bytes is full dist dir size."""
    exe_size = expected_exe.stat().st_size if expected_exe.is_file() else 0
    if build_format == "onefile":
        return exe_size, exe_size

    total_dir_size = 0
    dist_bundle_dir = expected_exe.parent
    if dist_bundle_dir.is_dir():
        for p in dist_bundle_dir.rglob("*"):
            if p.is_file():
                total_dir_size += p.stat().st_size
    return total_dir_size or exe_size, exe_size


class BuildEngine:
    """Orchestrates PyInstaller compilation with persistent cache, locking, and managed .spec."""

    def __init__(
        self,
        workspace_path: Path,
        output_dir: Path,
        logs_dir: Path,
        cache_dir: Optional[Path] = None,
        spec_dir: Optional[Path] = None,
        lock_timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
    ):
        self.workspace_path = Path(workspace_path).resolve()
        self.output_dir = Path(output_dir).resolve()
        self.logs_dir = Path(logs_dir).resolve()
        self.cache_dir = Path(cache_dir).resolve() if cache_dir is not None else (self.output_dir.parent / "cache").resolve()
        self.spec_dir = Path(spec_dir).resolve() if spec_dir is not None else (self.output_dir.parent / "specs").resolve()

        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.cache_manager = BuildCacheManager(
            cache_dir=self.cache_dir,
            spec_dir=self.spec_dir,
            lock_timeout_seconds=lock_timeout_seconds,
        )

    def resolve_icon_path(self, manifest: Manifest) -> Optional[Path]:
        """Resolve requested icon file inside workspace resources, workspace root, or fallback to heart.ico."""
        resources_dir = self.workspace_path / "backend" / "resources"
        selected_icon = str(getattr(manifest, "icon_file", "") or "").strip().replace("\\", "/")

        candidates: List[Path] = []
        if selected_icon:
            selected_p = Path(selected_icon)
            if selected_p.is_absolute():
                candidates.append(selected_p)
            else:
                candidates.append(resources_dir / selected_icon)
                if selected_p.name and selected_p.name != selected_icon:
                    candidates.append(resources_dir / selected_p.name)
                candidates.append(self.workspace_path / selected_icon)

        candidates.append(resources_dir / "heart.ico")

        for candidate in candidates:
            if candidate.is_file():
                return candidate.resolve()
        return None

    def build_pyinstaller_command(
        self,
        manifest: Manifest,
        dist_dir: Path,
        work_dir: Path,
        spec_dir: Path,
        build_format: str,
        clean_build: bool = False,
    ) -> Tuple[List[str], Optional[Path]]:
        """
        Assemble direct PyInstaller makespec/build CLI command (retained for backward compatibility).
        Normal builds via `build()` execute against the managed deterministic `.spec` file.
        """
        slug = manifest.app_slug
        entry_point_file = self.workspace_path / manifest.entry_point
        icon_path = self.resolve_icon_path(manifest)

        cmd = [
            sys.executable,
            "-m",
            "PyInstaller",
            f"--name={slug}",
            "--windowed",
            "--noconfirm",
            "--noupx",
            f"--paths={self.workspace_path}",
            f"--paths={self.workspace_path / 'backend'}",
            f"--distpath={dist_dir}",
            f"--workpath={work_dir}",
            f"--specpath={spec_dir}",
        ]
        if clean_build:
            cmd.append("--clean")

        if build_format == "onefile":
            cmd.append("--onefile")
        else:
            cmd.append("--onedir")

        if icon_path is not None and icon_path.is_file():
            cmd.append(f"--icon={icon_path}")

        for src, dst in collect_workspace_datas(self.workspace_path, icon_path=icon_path):
            cmd.append(f"--add-data={src};{dst}")

        for imp in DEFAULT_HIDDEN_IMPORTS:
            cmd.append(f"--hidden-import={imp}")

        for exc in DEFAULT_EXCLUDES:
            cmd.append(f"--exclude-module={exc}")

        cmd.append(str(entry_point_file))
        return cmd, icon_path

    def build_spec_command(
        self,
        *,
        spec_path: Path,
        dist_dir: Path,
        work_dir: Path,
        clean_build: bool = False,
    ) -> List[str]:
        """Assemble PyInstaller execution command targeting the managed deterministic .spec file."""
        cmd = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            f"--distpath={dist_dir}",
            f"--workpath={work_dir}",
        ]
        if clean_build:
            cmd.append("--clean")
        cmd.append(str(spec_path))
        return cmd

    def _prepare_build_env(self) -> Dict[str, str]:
        """Prepare clean subprocess environment for PyInstaller (safe for Apache/PHP workers and free of PATH DLL junk)."""
        build_env = os.environ.copy()
        if sys.platform == "win32":
            if not build_env.get("USERPROFILE"):
                user = build_env.get("USERNAME", "Jeskozyx")
                candidate = os.path.join(build_env.get("SystemDrive", "C:"), "Users", user)
                if not os.path.exists(candidate):
                    candidate = r"C:\Users\Jeskozyx"
                build_env["USERPROFILE"] = candidate
                build_env["HOMEDRIVE"] = os.path.splitdrive(candidate)[0] or "C:"
                build_env["HOMEPATH"] = os.path.splitdrive(candidate)[1] or f"\\Users\\{user}"
            up = build_env["USERPROFILE"]
            if not build_env.get("APPDATA"):
                build_env["APPDATA"] = os.path.join(up, "AppData", "Roaming")
            if not build_env.get("LOCALAPPDATA"):
                build_env["LOCALAPPDATA"] = os.path.join(up, "AppData", "Local")

            sanitized_path = build_sanitized_windows_path(sys.executable)
            if sanitized_path:
                build_env["PATH"] = sanitized_path
                build_env["Path"] = sanitized_path

        return build_env

    def build(
        self,
        manifest: Manifest,
        build_id: Optional[str] = None,
        format_override: Optional[str] = None,
        clean_build: Optional[bool] = None,
        workspace_ms: int = 0,
        extra_fingerprint_inputs: Optional[Dict[str, Any]] = None,
        lock_timeout_seconds: Optional[float] = None,
    ) -> Dict[str, Any]:
        build_start = time.perf_counter()

        build_format = (format_override or manifest.build_format).strip().lower()
        slug = manifest.app_slug
        b_id = build_id or "latest"
        effective_clean_build = bool(getattr(manifest, "clean_build", False) if clean_build is None else clean_build)

        # Keep unique output directory under builds/<slug>/build_<id>/dist (never auto-deletes old artifacts)
        target_build_dir = self.output_dir / slug / f"build_{b_id}"
        dist_dir = target_build_dir / "dist"
        dist_dir.mkdir(parents=True, exist_ok=True)

        log_file_path = self.logs_dir / f"{slug}_build_{b_id}.log"

        entry_point_file = self.workspace_path / manifest.entry_point
        if not entry_point_file.exists():
            raise BuilderError(f"Entry point not found in workspace: {entry_point_file}", code="ENTRY_POINT_NOT_FOUND")

        # Audit pra-build: pastikan tidak ada service_role key atau shared device_token di config.ini workspace
        config_ini = self.workspace_path / "backend" / "config.ini"
        if config_ini.exists():
            assert_no_forbidden_secrets(config_ini.read_text(encoding="utf-8"), path="workspace.backend.config.ini")

        icon_path = self.resolve_icon_path(manifest)
        tray_icon_name = str(getattr(manifest, "tray_icon_file", "") or manifest.icon_file).strip()
        tray_icon_path = self.workspace_path / "backend" / "resources" / Path(tray_icon_name).name
        merged_extra_inputs: Dict[str, Any] = dict(extra_fingerprint_inputs or {})
        merged_extra_inputs["tray_icon_name"] = tray_icon_name
        if tray_icon_path.is_file():
            merged_extra_inputs["tray_icon_sha256"] = compute_sha256(tray_icon_path)

        dependency_fingerprint = compute_dependency_fingerprint(
            spec_schema_version=SPEC_SCHEMA_VERSION,
            entry_point=manifest.entry_point,
            icon_path=icon_path,
            icon_name=manifest.icon_file,
            hidden_imports=DEFAULT_HIDDEN_IMPORTS,
            excludes=DEFAULT_EXCLUDES,
            upx=False,
            extra_inputs=merged_extra_inputs,
        )

        cache_entry = self.cache_manager.resolve_entry(
            project_slug=slug,
            build_format=build_format,
            dependency_fingerprint=dependency_fingerprint,
        )

        build_env = self._prepare_build_env()
        captured_log_lines: List[str] = []

        with self.cache_manager.acquire_lock(
            cache_entry,
            build_id=b_id,
            timeout_seconds=lock_timeout_seconds,
        ) as lock:
            cache_hit_pre, cache_status_pre = self.cache_manager.detect_cache_status(
                cache_entry,
                clean_build=effective_clean_build,
            )
            work_dir = self.cache_manager.prepare_work_dir(cache_entry, clean_build=effective_clean_build)

            spec_result = generate_managed_spec(
                spec_path=cache_entry.spec_path,
                app_slug=slug,
                build_format=build_format,
                workspace_path=self.workspace_path,
                entry_point_file=entry_point_file,
                icon_path=icon_path,
                hidden_imports=DEFAULT_HIDDEN_IMPORTS,
                excludes=DEFAULT_EXCLUDES,
                console=False,
                upx=False,
            )

            cmd = self.build_spec_command(
                spec_path=spec_result.spec_path,
                dist_dir=dist_dir,
                work_dir=work_dir,
                clean_build=effective_clean_build,
            )

            pyi_start = time.perf_counter()
            with open(log_file_path, "w", encoding="utf-8") as log_f:
                log_f.write(f"=== BUILD STARTED FOR {slug} (Format: {build_format}) ===\n")
                log_f.write(f"Workspace: {self.workspace_path}\n")
                log_f.write(f"Entry Point: {entry_point_file}\n")
                log_f.write(f"Managed Spec: {spec_result.spec_path} (Reused: {spec_result.spec_reused})\n")
                log_f.write(
                    f"Cache Key: {cache_entry.cache_key} | Status: {cache_status_pre.upper()} "
                    f"| Clean Build: {effective_clean_build} | Lock Wait: {lock.wait_ms}ms\n"
                )
                log_f.write(f"Workpath: {work_dir}\n")
                log_f.write(f"Icon Requested: {manifest.icon_file} | Resolved: {icon_path or 'NONE'}\n")
                if icon_path is None or (
                    Path(manifest.icon_file).name.lower() != icon_path.name.lower()
                ):
                    log_f.write(
                        f"[WARN] Requested icon '{manifest.icon_file}' not found in workspace; using fallback '{icon_path or 'NONE'}'.\n"
                    )
                log_f.write(f"Command: {' '.join(cmd)}\n\n")
                log_f.flush()

                process = subprocess.Popen(
                    cmd,
                    cwd=str(self.workspace_path / "backend"),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    env=build_env,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )

                assert process.stdout is not None
                for line in process.stdout:
                    sanitized = sanitize_log_line(line)
                    captured_log_lines.append(sanitized)
                    log_f.write(sanitized)
                    log_f.flush()

                process.wait()
                exit_code = process.returncode
                log_f.write(f"\n=== BUILD COMPLETED WITH EXIT CODE {exit_code} ===\n")

            pyinstaller_wall_ms = int(round((time.perf_counter() - pyi_start) * 1000.0))

            # Check executable existence & compute final artifact telemetry
            artifact_start = time.perf_counter()
            if build_format == "onefile":
                expected_exe = dist_dir / f"{slug}.exe"
            else:
                expected_exe = dist_dir / slug / f"{slug}.exe"

            parsed = parse_pyinstaller_log_metrics(captured_log_lines, pyinstaller_wall_ms)

            if effective_clean_build:
                final_cache_hit = False
                final_cache_status = "bypassed"
            elif parsed["analysis_reused"] is not None:
                final_cache_hit = bool(cache_hit_pre and parsed["analysis_reused"])
                final_cache_status = "hit" if final_cache_hit else "miss"
            else:
                final_cache_hit = cache_hit_pre
                final_cache_status = cache_status_pre

            build_ok = exit_code == 0 and expected_exe.exists()
            self.cache_manager.write_meta(
                cache_entry,
                build_id=b_id,
                clean_build=effective_clean_build,
                cache_hit=final_cache_hit,
                success=build_ok,
                spec_reused=spec_result.spec_reused,
            )

            if not build_ok:
                raise BuilderError(
                    f"PyInstaller build failed with exit code {exit_code}. Executable: {expected_exe}",
                    code="BUILD_EXECUTION_FAILED",
                )

            sha256_hex = compute_sha256(expected_exe)
            artifact_size_bytes, exe_size_bytes = _compute_artifact_size_bytes(expected_exe, build_format)
            post_artifact_ms = int(round((time.perf_counter() - artifact_start) * 1000.0))
            artifact_ms = post_artifact_ms + parsed["teardown_ms"]

            build_wall_ms = int(round((time.perf_counter() - build_start) * 1000.0))
            total_ms = int(workspace_ms) + build_wall_ms
            total_packaging_ms = parsed["pyz_ms"] + parsed["packaging_ms"]

            return {
                "success": True,
                "status": "succeeded",
                "project_slug": slug,
                "build_id": b_id,
                "format": build_format,
                "exit_code": exit_code,
                "engine_version": __version__,
                "artifact_path": str(expected_exe).replace("\\", "/"),
                "artifact_dir": str(expected_exe.parent).replace("\\", "/"),
                "artifact_size_bytes": artifact_size_bytes,
                "sha256_checksum": sha256_hex,
                "sha256": sha256_hex,
                "log_path": str(log_file_path).replace("\\", "/"),
                "duration_seconds": round(total_ms / 1000.0, 3),
                "clean_build": effective_clean_build,
                "cache_hit": final_cache_hit,
                "cache_status": final_cache_status,
                "cache_key": cache_entry.cache_key,
                "spec_path": str(spec_result.spec_path).replace("\\", "/"),
                "spec_reused": spec_result.spec_reused,
                "metrics": {
                    "build_mode": build_format,
                    "clean_build": effective_clean_build,
                    "cache_hit": final_cache_hit,
                    "cache_status": final_cache_status,
                    "cache_key": cache_entry.cache_key,
                    "dependency_fingerprint": dependency_fingerprint,
                    "spec_reused": spec_result.spec_reused,
                    "python_version": cache_entry.python_version,
                    "pyinstaller_version": cache_entry.pyinstaller_version,
                    "workspace_ms": int(workspace_ms),
                    "analysis_ms": parsed["analysis_ms"],
                    "dependency_ms": parsed["dependency_ms"],
                    "pyz_ms": parsed["pyz_ms"],
                    "packaging_ms": parsed["packaging_ms"],
                    "total_packaging_ms": total_packaging_ms,
                    "artifact_ms": artifact_ms,
                    "lock_wait_ms": lock.wait_ms,
                    "total_ms": total_ms,
                    "artifact_size_bytes": artifact_size_bytes,
                    "exe_size_bytes": exe_size_bytes,
                },
            }
