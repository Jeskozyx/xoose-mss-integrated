"""
Comprehensive tests for Tahap 1 (Persistent Cache & Locking),
Tahap 2 (Evidence-Driven Dependency Optimization & PATH Sanitization),
and Tahap 3 (Managed Deterministic .spec, Workspace mtime Stability & Log Telemetry).
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from xoose_builder.builder import (
    BuildEngine,
    build_sanitized_windows_path,
    parse_pyinstaller_log_metrics,
)
from xoose_builder.cache import (
    SPEC_SCHEMA_VERSION,
    BuildCacheManager,
    CacheLock,
    CacheLockTimeoutError,
    build_cache_key,
    compute_dependency_fingerprint,
    read_lock_metadata,
)
from xoose_builder.cli import build_parser
from xoose_builder.manifest import Manifest
from xoose_builder.spec_generator import (
    DEFAULT_EXCLUDES,
    DEFAULT_HIDDEN_IMPORTS,
    generate_managed_spec,
    render_spec_content,
)
from xoose_builder.workspace import WorkspaceManager


def _create_mock_template(root: Path) -> Path:
    tpl = root / "template"
    (tpl / "backend" / "resources").mkdir(parents=True)
    (tpl / "frontend" / "src").mkdir(parents=True)
    (tpl / "backend" / "screenshot_service.py").write_text("# entry point\n", encoding="utf-8")
    (tpl / "backend" / "config.ini").write_text(
        "[SUPABASE]\nurl = https://example.supabase.co\n"
        "[CAPTURE]\ninterval_seconds = 5\nimage_format = webp\n"
        "[STARTUP]\nauto_start = false\napp_name = Default\n"
        "[TRAY]\nnotifications = false\nicon = heart.ico\n",
        encoding="utf-8",
    )
    (tpl / "backend" / "resources" / "heart.ico").write_bytes(b"\x00\x00\x01\x00\x01\x00MOCK_HEART_ICO")
    (tpl / "backend" / "resources" / "chrome.ico").write_bytes(b"\x00\x00\x01\x00\x01\x00MOCK_CHROME_ICO")
    (tpl / "frontend" / "src" / "invite.html").write_text(
        '<span id="inviteDateText">SABTU, 5 DESEMBER 2026</span>',
        encoding="utf-8",
    )
    (tpl / "frontend" / "src" / "yes.html").write_text(
        "const TARGET = new Date('2026-12-05T12:00:00Z');",
        encoding="utf-8",
    )
    return tpl


def _make_manifest(template_dir: Path, *, slug: str = "demo-app", fmt: str = "onefile", icon: str = "heart.ico", clean_build: bool = False) -> Manifest:
    return Manifest(
        {
            "template": {
                "id": "loveyou",
                "name": "LoveYou",
                "version": "1.0.0",
                "source_path": str(template_dir),
            },
            "application": {
                "name": "Demo App",
                "slug": slug,
                "version": "1.0.0",
            },
            "build": {
                "platform": "windows",
                "format": fmt,
                "entry_point": "backend/screenshot_service.py",
                "icon": icon,
                "clean_build": clean_build,
            },
            "features": {"auto_start": False},
            "configuration": {
                "supabase_url": "https://example.supabase.co",
                "interval_seconds": 5,
                "image_format": "webp",
            },
        }
    )


class TestCacheKeyAndFingerprinting(unittest.TestCase):
    def test_cache_key_deterministic_excludes_build_id_and_respects_length_limit(self) -> None:
        fp1 = compute_dependency_fingerprint(
            package_versions={"pillow": "13.0.0", "pyinstaller": "6.22.3"},
            hidden_imports=("webview", "PIL"),
            excludes=("pygments", "rich"),
        )
        fp2 = compute_dependency_fingerprint(
            package_versions={"pyinstaller": "6.22.3", "pillow": "13.0.0"},
            hidden_imports=("PIL", "webview"),
            excludes=("rich", "pygments"),
        )
        self.assertEqual(fp1, fp2)
        self.assertEqual(len(fp1), 64)

        k1 = build_cache_key(
            project_slug="my-app",
            build_format="onefile",
            python_version="3.14.10",
            pyinstaller_version="6.22.3",
            dependency_fingerprint=fp1,
        )
        k2 = build_cache_key(
            project_slug="my-app",
            build_format="onefile",
            python_version="3.14.10",
            pyinstaller_version="6.22.3",
            dependency_fingerprint=fp2,
        )
        self.assertEqual(k1, k2)
        self.assertIn("my-app", k1)
        self.assertIn("onefile", k1)
        self.assertIn("py3.14.10", k1)
        self.assertIn("pyi6.22.3", k1)

        # Even max-length 64-char slug stays <= 120 chars (fits Laravel string(120) column)
        long_slug = "a" * 64
        k_long = build_cache_key(
            project_slug=long_slug,
            build_format="onefile",
            python_version="3.14.10",
            pyinstaller_version="6.22.3",
            dependency_fingerprint=fp1,
        )
        self.assertLessEqual(len(k_long), 120)

    def test_dependency_fingerprint_invalidates_on_package_or_icon_or_config_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ico_a = Path(tmp) / "a.ico"
            ico_b = Path(tmp) / "b.ico"
            ico_a.write_bytes(b"ICON_BYTES_A")
            ico_b.write_bytes(b"ICON_BYTES_B")

            base = compute_dependency_fingerprint(
                package_versions={"pillow": "13.0.0", "pywebview": "6.2.1"},
                icon_path=ico_a,
                hidden_imports=DEFAULT_HIDDEN_IMPORTS,
                excludes=DEFAULT_EXCLUDES,
            )
            pkg_changed = compute_dependency_fingerprint(
                package_versions={"pillow": "13.1.0", "pywebview": "6.2.1"},
                icon_path=ico_a,
                hidden_imports=DEFAULT_HIDDEN_IMPORTS,
                excludes=DEFAULT_EXCLUDES,
            )
            icon_changed = compute_dependency_fingerprint(
                package_versions={"pillow": "13.0.0", "pywebview": "6.2.1"},
                icon_path=ico_b,
                hidden_imports=DEFAULT_HIDDEN_IMPORTS,
                excludes=DEFAULT_EXCLUDES,
            )
            schema_changed = compute_dependency_fingerprint(
                package_versions={"pillow": "13.0.0", "pywebview": "6.2.1"},
                spec_schema_version="999",
                icon_path=ico_a,
                hidden_imports=DEFAULT_HIDDEN_IMPORTS,
                excludes=DEFAULT_EXCLUDES,
            )

            self.assertNotEqual(base, pkg_changed)
            self.assertNotEqual(base, icon_changed)
            self.assertNotEqual(base, schema_changed)


class TestCacheLocking(unittest.TestCase):
    def test_cross_thread_exclusion_serializes_same_cache_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "shared-key.lock"
            events: list[str] = []
            wait_ms_holder: list[int] = []

            def worker_first():
                with CacheLock(lock_path, cache_key="shared-key", build_id="1", timeout_seconds=5.0):
                    events.append("t1_enter")
                    time.sleep(0.25)
                    events.append("t1_exit")

            def worker_second():
                time.sleep(0.05)
                with CacheLock(lock_path, cache_key="shared-key", build_id="2", timeout_seconds=5.0) as lk:
                    wait_ms_holder.append(lk.wait_ms)
                    events.append("t2_enter")
                    events.append("t2_exit")

            t1 = threading.Thread(target=worker_first)
            t2 = threading.Thread(target=worker_second)
            t1.start()
            t2.start()
            t1.join(timeout=5)
            t2.join(timeout=5)

            self.assertEqual(events, ["t1_enter", "t1_exit", "t2_enter", "t2_exit"])
            self.assertTrue(wait_ms_holder and wait_ms_holder[0] >= 100)

    def test_cross_process_lock_blocks_and_recovers_after_release_or_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "proc-key.lock"
            src_path = str(Path(__file__).resolve().parent.parent / "src")
            env = os.environ.copy()
            env["PYTHONPATH"] = src_path + os.pathsep + env.get("PYTHONPATH", "")

            holder_code = "\n".join(
                [
                    "import sys, time",
                    "from pathlib import Path",
                    "from xoose_builder.cache import CacheLock",
                    "p = Path(sys.argv[1])",
                    "with CacheLock(p, cache_key='proc-key', build_id='subproc', timeout_seconds=5.0):",
                    "    print('LOCKED', flush=True)",
                    "    time.sleep(float(sys.argv[2]))",
                ]
            )

            # 1. Subprocess holds lock for 0.6s -> short timeout raises CacheLockTimeoutError, metadata readable
            proc = subprocess.Popen(
                [sys.executable, "-c", holder_code, str(lock_path), "0.6"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            try:
                assert proc.stdout is not None
                ready = proc.stdout.readline().strip()
                self.assertEqual(ready, "LOCKED")

                meta = read_lock_metadata(lock_path)
                self.assertIsNotNone(meta)
                self.assertEqual(meta["pid"], proc.pid)
                self.assertEqual(meta["build_id"], "subproc")

                with self.assertRaises(CacheLockTimeoutError):
                    with CacheLock(lock_path, cache_key="proc-key", build_id="parent", timeout_seconds=0.12):
                        pass

                # Waiting longer acquires cleanly after subprocess exits
                with CacheLock(lock_path, cache_key="proc-key", build_id="parent", timeout_seconds=3.0) as lk:
                    self.assertGreaterEqual(lk.wait_ms, 50)
            finally:
                proc.wait(timeout=5)

            # 2. Abrupt crash (kill) of lock holder releases OS lock immediately (no stale wedge)
            proc2 = subprocess.Popen(
                [sys.executable, "-c", holder_code, str(lock_path), "30.0"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            try:
                assert proc2.stdout is not None
                self.assertEqual(proc2.stdout.readline().strip(), "LOCKED")
                proc2.kill()
                proc2.wait(timeout=5)

                with CacheLock(lock_path, cache_key="proc-key", build_id="recovery", timeout_seconds=1.0):
                    recovered = read_lock_metadata(lock_path)
                    self.assertIsNotNone(recovered)
                    self.assertEqual(recovered["pid"], os.getpid())
            finally:
                if proc2.poll() is None:
                    proc2.kill()
                    proc2.wait(timeout=5)


class TestManagedSpecAndDependencyOptimization(unittest.TestCase):
    def test_spec_generation_supports_onefile_onedir_and_write_if_changed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = _create_mock_template(root)
            ws = WorkspaceManager(str(root / "workspace")).create_workspace(_make_manifest(tpl), force=True)
            spec_dir = root / "specs"
            entry = ws / "backend" / "screenshot_service.py"
            icon = ws / "backend" / "resources" / "heart.ico"

            onefile_spec = spec_dir / "demo-app_onefile.spec"
            r1 = generate_managed_spec(
                spec_path=onefile_spec,
                app_slug="demo-app",
                build_format="onefile",
                workspace_path=ws,
                entry_point_file=entry,
                icon_path=icon,
            )
            self.assertFalse(r1.spec_reused)
            self.assertTrue(onefile_spec.is_file())
            mtime1 = onefile_spec.stat().st_mtime_ns
            text1 = onefile_spec.read_text(encoding="utf-8")

            # Valid Python syntax
            compile(text1, str(onefile_spec), "exec")
            self.assertIn("upx=False", text1)
            self.assertIn("console=False", text1)
            self.assertNotIn("COLLECT(", text1)
            self.assertNotIn("collect_all", text1)
            self.assertIn(f"spec_schema_version: {SPEC_SCHEMA_VERSION}", text1)

            # Second identical write reuses spec without bumping mtime
            time.sleep(0.02)
            r2 = generate_managed_spec(
                spec_path=onefile_spec,
                app_slug="demo-app",
                build_format="onefile",
                workspace_path=ws,
                entry_point_file=entry,
                icon_path=icon,
            )
            self.assertTrue(r2.spec_reused)
            self.assertEqual(r1.content_sha256, r2.content_sha256)
            self.assertEqual(onefile_spec.stat().st_mtime_ns, mtime1)

            # ONEDIR spec compiles cleanly and includes COLLECT + exclude_binaries=True
            onedir_spec = spec_dir / "demo-app_onedir.spec"
            r_dir = generate_managed_spec(
                spec_path=onedir_spec,
                app_slug="demo-app",
                build_format="onedir",
                workspace_path=ws,
                entry_point_file=entry,
                icon_path=icon,
            )
            self.assertFalse(r_dir.spec_reused)
            text_dir = onedir_spec.read_text(encoding="utf-8")
            compile(text_dir, str(onedir_spec), "exec")
            self.assertIn("exclude_binaries=True", text_dir)
            self.assertIn("COLLECT(", text_dir)

    def test_dependency_lists_and_spec_filters_remove_verified_bloat_and_keep_runtime_assets(self) -> None:
        # Verified bloat absent from hidden imports and present in excludes
        self.assertNotIn("requests", DEFAULT_HIDDEN_IMPORTS)
        for bloat in (
            "pygments",
            "rich",
            "click",
            "httpx._main",
            "PyInstaller",
            "pefile",
            "altgraph",
            "win32ctypes",
            "pytest",
            "unittest",
            "tkinter",
            "matplotlib",
            "scipy",
            "numpy",
            "requests",
            "PIL._avif",
            "PIL.AvifImagePlugin",
        ):
            self.assertIn(bloat, DEFAULT_EXCLUDES)

        # Verify generated spec filter functions directly
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = _create_mock_template(root)
            ws = WorkspaceManager(str(root / "workspace")).create_workspace(_make_manifest(tpl), force=True)
            spec_text = render_spec_content(
                app_slug="demo-app",
                build_format="onefile",
                workspace_path=ws,
                entry_point_file=ws / "backend" / "screenshot_service.py",
                icon_path=ws / "backend" / "resources" / "heart.ico",
            )
            # Extract and execute only the filter functions from spec_text
            ns: dict = {}
            start_idx = spec_text.index("def _keep_binary(")
            end_idx = spec_text.index("a.binaries =")
            exec(spec_text[start_idx:end_idx], ns)
            keep_binary = ns["_keep_binary"]
            keep_data = ns["_keep_data"]

            # Bloat dropped
            self.assertFalse(keep_data(("webview/lib/pywebview-android.jar", "x", "DATA")))
            self.assertFalse(keep_data(("pythonnet/runtime/Python.Runtime.xml", "x", "DATA")))
            self.assertFalse(keep_binary(("webview/lib/WebBrowserInterop.x86.dll", "x", "BINARY")))
            self.assertFalse(keep_binary(("clr_loader/ffi/dlls/x86/ClrLoader.dll", "x", "BINARY")))
            self.assertFalse(keep_data(("clr_loader/ffi/dlls/amd64/ClrLoader.pdb", "x", "DATA")))
            self.assertFalse(keep_binary(("api-ms-win-core-file-l1-1-0.dll", r"D:\Program Files\Netease\MuMuPlayer\nx_main\api-ms-win-core-file-l1-1-0.dll", "BINARY")))
            self.assertFalse(keep_binary(("ucrtbase.dll", r"D:\Program Files\Netease\MuMuPlayer\nx_main\ucrtbase.dll", "BINARY")))

            # Essential runtime files kept (including all 3 WebView2 runtime dirs required by pywebview edgechromium.py)
            self.assertTrue(keep_binary(("webview/lib/runtimes/win-x64/native/WebView2Loader.dll", "x", "BINARY")))
            self.assertTrue(keep_binary(("webview/lib/runtimes/win-arm64/native/WebView2Loader.dll", "x", "BINARY")))
            self.assertTrue(keep_binary(("webview/lib/runtimes/win-x86/native/WebView2Loader.dll", "x", "BINARY")))
            self.assertTrue(keep_binary(("webview/lib/Microsoft.Web.WebView2.Core.dll", "x", "BINARY")))
            self.assertTrue(keep_binary(("pythonnet/runtime/Python.Runtime.dll", "x", "BINARY")))
            self.assertTrue(keep_data(("pythonnet/runtime/Python.Runtime.deps.json", "x", "DATA")))
            self.assertTrue(keep_binary(("clr_loader/ffi/dlls/amd64/ClrLoader.dll", "x", "BINARY")))
            self.assertTrue(keep_data(("certifi/cacert.pem", "x", "DATA")))
            self.assertTrue(keep_data(("resources/heart.ico", "x", "DATA")))
            self.assertTrue(keep_data(("config.ini", "x", "DATA")))
            self.assertIn("'__main__'", spec_text)

    def test_sanitized_windows_path_excludes_third_party_dll_dirs(self) -> None:
        sanitized = build_sanitized_windows_path(sys.executable)
        lower = sanitized.lower()
        self.assertNotIn("mumuplayer", lower)
        self.assertNotIn("llvm-mingw", lower)
        self.assertIn(str(Path(sys.executable).resolve().parent).lower(), lower)


class TestBuildEngineCacheLifecycleAndTelemetry(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.root = Path(self.temp_dir)
        self.tpl = _create_mock_template(self.root)
        self.ws_root = self.root / "workspace"
        self.builds_dir = self.root / "builds"
        self.logs_dir = self.root / "logs"
        self.cache_dir = self.root / "cache"
        self.spec_dir = self.root / "specs"

    def tearDown(self) -> None:
        import shutil

        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_cache_miss_then_hit_then_clean_build_preserves_other_keys_and_old_builds(self) -> None:
        manifest = _make_manifest(self.tpl, slug="cache-demo", fmt="onefile")
        ws = WorkspaceManager(str(self.ws_root)).create_workspace(manifest, force=True)
        engine = BuildEngine(ws, self.builds_dir, self.logs_dir, cache_dir=self.cache_dir, spec_dir=self.spec_dir)

        # Create an unrelated cache key that clean_build MUST NOT delete
        other_work = self.cache_dir / "other-project__onefile__py3.14__pyi6__deadbeef1234" / "work"
        other_work.mkdir(parents=True, exist_ok=True)
        (other_work / "keep.txt").write_text("keep", encoding="utf-8")

        captured_cmds: list[list[str]] = []

        def make_fake_popen(sim_log: list[str], build_id: str, create_toc: bool = True):
            def fake_popen(cmd, **kwargs):
                captured_cmds.append(list(cmd))
                work_arg = next(a.split("=", 1)[1] for a in cmd if a.startswith("--workpath="))
                dist_arg = next(a.split("=", 1)[1] for a in cmd if a.startswith("--distpath="))
                spec_arg = Path(cmd[-1])
                if create_toc:
                    toc = Path(work_arg) / spec_arg.stem / "Analysis-00.toc"
                    toc.parent.mkdir(parents=True, exist_ok=True)
                    toc.write_text("# mock toc\n", encoding="utf-8")
                exe = Path(dist_arg) / f"{manifest.app_slug}.exe"
                exe.parent.mkdir(parents=True, exist_ok=True)
                exe.write_bytes(f"EXE_{build_id}".encode("utf-8"))
                proc = MagicMock()
                proc.stdout = iter(sim_log)
                proc.returncode = 0
                proc.wait.return_value = 0
                return proc

            return fake_popen

        cold_log = [
            "150 INFO: PyInstaller: 6.22.3\n",
            "200 INFO: checking Analysis\n",
            "210 INFO: Building Analysis because Analysis-00.toc is non existent\n",
            "4200 INFO: Analyzing hidden import 'webview'\n",
            "6000 INFO: Building Analysis Analysis-00.toc completed successfully.\n",
            "6010 INFO: checking PYZ\n",
            "6510 INFO: Building PYZ completed successfully.\n",
            "6520 INFO: checking PKG\n",
            "8520 INFO: Building PKG completed successfully.\n",
            "8530 INFO: checking EXE\n",
            "9020 INFO: Building EXE from EXE-00.toc completed successfully.\n",
        ]
        warm_log = [
            "140 INFO: PyInstaller: 6.22.3\n",
            "200 INFO: checking Analysis\n",
            "260 INFO: checking PYZ\n",
            "280 INFO: checking PKG\n",
            "300 INFO: checking EXE\n",
            "800 INFO: Building EXE from EXE-00.toc completed successfully.\n",
        ]

        # Run 1: cold build -> cache miss, no --clean
        with patch("xoose_builder.builder.subprocess.Popen", side_effect=make_fake_popen(cold_log, "101")):
            r1 = engine.build(manifest, build_id="101", format_override="onefile", workspace_ms=42)

        self.assertTrue(r1["success"])
        self.assertFalse(r1["cache_hit"])
        self.assertEqual(r1["cache_status"], "miss")
        self.assertFalse(r1["clean_build"])
        self.assertNotIn("--clean", captured_cmds[0])
        self.assertEqual(r1["metrics"]["workspace_ms"], 42)
        self.assertEqual(r1["metrics"]["analysis_ms"], 4200)
        self.assertEqual(r1["metrics"]["dependency_ms"], 1800)
        self.assertEqual(r1["metrics"]["pyz_ms"], 510)
        self.assertEqual(r1["metrics"]["packaging_ms"], 2500)
        self.assertEqual(r1["metrics"]["total_packaging_ms"], 3010)
        self.assertEqual(r1["metrics"]["artifact_size_bytes"], len(b"EXE_101"))
        self.assertTrue((self.cache_dir / r1["cache_key"] / "meta.json").is_file())
        build_101_exe = Path(r1["artifact_path"])
        self.assertTrue(build_101_exe.is_file())

        # Run 2: warm build -> cache hit, spec reused, same cache_key despite different build_id!
        with patch("xoose_builder.builder.subprocess.Popen", side_effect=make_fake_popen(warm_log, "102")):
            r2 = engine.build(manifest, build_id="102", format_override="onefile", workspace_ms=10)

        self.assertTrue(r2["cache_hit"])
        self.assertEqual(r2["cache_status"], "hit")
        self.assertTrue(r2["spec_reused"])
        self.assertEqual(r2["cache_key"], r1["cache_key"])
        self.assertEqual(r2["metrics"]["analysis_ms"], 260)
        self.assertEqual(r2["metrics"]["dependency_ms"], 0)
        self.assertNotIn("--clean", captured_cmds[1])

        # Place a sentinel file inside this key's work dir to confirm clean_build wipes ONLY this key's work
        sentinel = self.cache_dir / r1["cache_key"] / "work" / "stale_marker.txt"
        sentinel.write_text("stale", encoding="utf-8")

        # Run 3: explicit clean_build=True -> passes --clean, wipes ONLY this key's work, keeps other keys & old builds!
        with patch("xoose_builder.builder.subprocess.Popen", side_effect=make_fake_popen(cold_log, "103")):
            r3 = engine.build(manifest, build_id="103", format_override="onefile", clean_build=True)

        self.assertFalse(r3["cache_hit"])
        self.assertEqual(r3["cache_status"], "bypassed")
        self.assertTrue(r3["clean_build"])
        self.assertIn("--clean", captured_cmds[2])
        self.assertFalse(sentinel.exists())
        self.assertTrue((other_work / "keep.txt").is_file())
        self.assertTrue(build_101_exe.is_file())
        self.assertTrue(Path(r2["artifact_path"]).is_file())

    def test_workspace_force_sync_preserves_mtimes_when_unchanged(self) -> None:
        manifest = _make_manifest(self.tpl, slug="mtime-demo", fmt="onefile")
        mgr = WorkspaceManager(str(self.ws_root))
        ws = mgr.create_workspace(manifest, force=True)

        tracked_files = [
            ws / "backend" / "screenshot_service.py",
            ws / "backend" / "config.ini",
            ws / "frontend" / "src" / "invite.html",
            ws / "frontend" / "src" / "yes.html",
            ws / ".xoose-manifest.json",
        ]
        mtimes_before = {p: p.stat().st_mtime_ns for p in tracked_files}

        # Add a rogue stale file to confirm force sync still cleans stale files
        rogue = ws / "backend" / "stale_leftover.txt"
        rogue.write_text("stale", encoding="utf-8")

        time.sleep(0.03)
        mgr.create_workspace(manifest, force=True)

        self.assertFalse(rogue.exists())
        for p in tracked_files:
            self.assertEqual(p.stat().st_mtime_ns, mtimes_before[p], f"mtime unexpectedly changed for {p.name}")

    def test_cli_build_parser_supports_cache_spec_and_clean_build_flags(self) -> None:
        parser = build_parser()
        args = parser.parse_args(
            [
                "build",
                "--manifest",
                "m.json",
                "--cache-dir",
                "D:/tmp/cache",
                "--spec-dir",
                "D:/tmp/specs",
                "--clean-build",
                "--format",
                "onefile",
            ]
        )
        self.assertEqual(args.command, "build")
        self.assertEqual(args.cache_dir, "D:/tmp/cache")
        self.assertEqual(args.spec_dir, "D:/tmp/specs")
        self.assertTrue(args.clean_build)
        self.assertEqual(args.format, "onefile")

    def test_parse_pyinstaller_log_metrics_handles_onedir_collect(self) -> None:
        lines = [
            "100 INFO: checking Analysis\n",
            "150 INFO: checking PYZ\n",
            "170 INFO: checking PKG\n",
            "200 INFO: checking EXE\n",
            "450 INFO: Building EXE from EXE-00.toc completed successfully.\n",
            "460 INFO: checking COLLECT\n",
            "970 INFO: Building COLLECT COLLECT-00.toc completed successfully.\n",
        ]
        parsed = parse_pyinstaller_log_metrics(lines, pyinstaller_wall_ms=1100)
        self.assertTrue(parsed["analysis_reused"])
        self.assertEqual(parsed["analysis_ms"], 150)
        self.assertEqual(parsed["dependency_ms"], 0)
        self.assertEqual(parsed["pyz_ms"], 20)
        self.assertEqual(parsed["packaging_ms"], 800)
        self.assertEqual(parsed["teardown_ms"], 130)


    def test_parse_pyinstaller_log_metrics_detects_gut_rebuild_miss(self) -> None:
        lines = [
            "200 INFO: checking Analysis\n",
            "215 INFO: Building because excludes changed\n",
            "220 INFO: Running Analysis Analysis-00.toc\n",
            "8000 INFO: Analyzing hidden import 'PIL._webp'\n",
            "9500 INFO: checking PYZ\n",
            "9600 INFO: checking PKG\n",
            "11000 INFO: Building EXE from EXE-00.toc completed successfully.\n",
        ]
        parsed = parse_pyinstaller_log_metrics(lines, pyinstaller_wall_ms=11200)
        self.assertFalse(parsed["analysis_reused"])
        self.assertEqual(parsed["analysis_ms"], 8000)
        self.assertEqual(parsed["dependency_ms"], 1500)
        self.assertEqual(parsed["pyz_ms"], 100)
        self.assertEqual(parsed["packaging_ms"], 1400)


if __name__ == "__main__":
    unittest.main()
