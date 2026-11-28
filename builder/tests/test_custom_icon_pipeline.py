"""
Automated tests for the custom .ico pipeline across Manifest, WorkspaceManager, and BuildEngine.
"""

from __future__ import annotations

import configparser
import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

from xoose_builder.builder import BuildEngine
from xoose_builder.exceptions import PathTraversalError
from xoose_builder.manifest import Manifest
from xoose_builder.workspace import WorkspaceManager


def _make_synthetic_ico_bytes(rgba: tuple[int, int, int, int] = (20, 108, 67, 255)) -> bytes:
    """Generate a valid multi-size Windows .ico in memory via Pillow."""
    img = Image.new("RGBA", (64, 64), rgba)
    buf = io.BytesIO()
    img.save(buf, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
    return buf.getvalue()


class TestCustomIconPipeline(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.root = Path(self.temp_dir)

        self.template_dir = self.root / "template"
        (self.template_dir / "backend" / "resources").mkdir(parents=True)
        (self.template_dir / "frontend" / "src").mkdir(parents=True)

        (self.template_dir / "backend" / "screenshot_service.py").write_text("# entry\n", encoding="utf-8")
        (self.template_dir / "backend" / "config.ini").write_text(
            "[STARTUP]\napp_name = Default\n\n[TRAY]\nnotifications = false\nicon = heart.ico\n",
            encoding="utf-8",
        )
        (self.template_dir / "backend" / "resources" / "heart.ico").write_bytes(
            _make_synthetic_ico_bytes((244, 63, 94, 255))
        )

        self.workspace_root = self.root / "workspace"
        self.output_dir = self.root / "builds"
        self.logs_dir = self.root / "logs"

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _manifest_dict(
        self,
        *,
        slug: str = "my-custom-app",
        app_name: str = "My Custom App",
        build_icon=...,
        config_icon=...,
        build_format: str = "onefile",
    ) -> dict:
        build_section = {
            "platform": "windows",
            "format": build_format,
            "entry_point": "backend/screenshot_service.py",
        }
        if build_icon is not ...:
            build_section["icon"] = build_icon

        config_section = {}
        if config_icon is not ...:
            config_section["icon"] = config_icon

        return {
            "template": {
                "id": "loveyou",
                "name": "LoveYou",
                "version": "1.0.0",
                "source_path": str(self.template_dir),
            },
            "application": {
                "name": app_name,
                "slug": slug,
                "version": "1.0.0",
            },
            "build": build_section,
            "features": {},
            "configuration": config_section,
        }

    def test_manifest_icon_resolution_and_fallbacks(self) -> None:
        # 1. Explicit build.icon wins
        m1 = Manifest(self._manifest_dict(build_icon="my-custom-app-custom.ico", config_icon="my-custom-app-custom.ico"))
        self.assertEqual(m1.icon_file, "my-custom-app-custom.ico")

        # 2. Missing, None, or empty build.icon falls back to configuration.icon
        for raw_build_icon in (..., None, "", "   "):
            m = Manifest(self._manifest_dict(build_icon=raw_build_icon, config_icon="fallback-custom.ico"))
            self.assertEqual(m.icon_file, "fallback-custom.ico")

        # 3. Default build.icon=heart.ico yields to explicit custom configuration.icon
        m_default_override = Manifest(self._manifest_dict(build_icon="heart.ico", config_icon="override-custom.ico"))
        self.assertEqual(m_default_override.icon_file, "override-custom.ico")

        # 4. Both missing/empty default cleanly to heart.ico
        m_default = Manifest(self._manifest_dict(build_icon=None, config_icon=""))
        self.assertEqual(m_default.icon_file, "heart.ico")

        # 5. Path traversal in icon is rejected
        with self.assertRaises(PathTraversalError):
            Manifest(self._manifest_dict(build_icon="../../escape.ico"))

    def test_workspace_writes_custom_icon_and_preserves_across_force(self) -> None:
        custom_name = "my-custom-app-custom.ico"
        custom_bytes = _make_synthetic_ico_bytes((15, 118, 110, 255))

        manifest = Manifest(
            self._manifest_dict(
                build_icon=f"backend/resources/{custom_name}",
                config_icon=custom_name,
            )
        )
        manager = WorkspaceManager(str(self.workspace_root))
        ws_path = manager.create_workspace(manifest, force=True)

        # config.ini stores clean basename under [TRAY] icon
        parser = configparser.ConfigParser()
        parser.read(ws_path / "backend" / "config.ini", encoding="utf-8")
        self.assertEqual(parser["TRAY"]["icon"], custom_name)

        # Simulate Laravel copying persisted custom .ico into workspace resources
        ws_custom_ico = ws_path / "backend" / "resources" / custom_name
        ws_custom_ico.write_bytes(custom_bytes)

        # Re-running create_workspace(..., force=True) preserves active custom .ico
        ws_recreated = manager.create_workspace(manifest, force=True)
        preserved = ws_recreated / "backend" / "resources" / custom_name
        self.assertTrue(preserved.is_file())
        self.assertEqual(preserved.read_bytes(), custom_bytes)

        # Switching manifest back to heart.ico purges stale custom .ico on force=True
        heart_manifest = Manifest(self._manifest_dict(build_icon="heart.ico", config_icon="heart.ico"))
        ws_heart = manager.create_workspace(heart_manifest, force=True)
        self.assertFalse((ws_heart / "backend" / "resources" / custom_name).exists())

        parser_heart = configparser.ConfigParser()
        parser_heart.read(ws_heart / "backend" / "config.ini", encoding="utf-8")
        self.assertEqual(parser_heart["TRAY"]["icon"], "heart.ico")

    def test_builder_pyinstaller_args_include_custom_ico_and_resources(self) -> None:
        custom_name = "my-custom-app-custom.ico"
        custom_bytes = _make_synthetic_ico_bytes((37, 99, 235, 255))

        manifest = Manifest(self._manifest_dict(build_icon=custom_name, config_icon=custom_name))
        manager = WorkspaceManager(str(self.workspace_root))
        ws_path = manager.create_workspace(manifest, force=True)

        resources_dir = ws_path / "backend" / "resources"
        custom_ico_path = resources_dir / custom_name
        custom_ico_path.write_bytes(custom_bytes)

        engine = BuildEngine(ws_path, self.output_dir, self.logs_dir)
        dist_dir = self.output_dir / manifest.app_slug / "build_1" / "dist"
        work_dir = self.output_dir / manifest.app_slug / "build_1" / "work"
        spec_dir = self.output_dir / manifest.app_slug / "build_1"

        cmd, resolved_icon = engine.build_pyinstaller_command(
            manifest=manifest,
            dist_dir=dist_dir,
            work_dir=work_dir,
            spec_dir=spec_dir,
            build_format="onefile",
        )

        self.assertEqual(resolved_icon, custom_ico_path.resolve())
        self.assertIn(f"--icon={custom_ico_path.resolve()}", cmd)
        self.assertIn(f"--add-data={resources_dir};resources", cmd)
        self.assertIn(f"--add-data={ws_path / 'backend' / 'config.ini'};.", cmd)
        # Should not duplicate --add-data for an icon already inside backend/resources
        self.assertNotIn(f"--add-data={custom_ico_path.resolve()};resources", cmd)

    def test_builder_bundles_external_icon_and_falls_back_when_missing(self) -> None:
        # Case A: custom icon in workspace root (outside backend/resources)
        manifest_ext = Manifest(self._manifest_dict(build_icon="root-custom.ico", config_icon="root-custom.ico"))
        manager = WorkspaceManager(str(self.workspace_root))
        ws_path = manager.create_workspace(manifest_ext, force=True)

        root_ico = ws_path / "root-custom.ico"
        root_ico.write_bytes(_make_synthetic_ico_bytes((124, 58, 237, 255)))

        engine = BuildEngine(ws_path, self.output_dir, self.logs_dir)
        dist_dir = self.output_dir / manifest_ext.app_slug / "build_ext" / "dist"
        work_dir = self.output_dir / manifest_ext.app_slug / "build_ext" / "work"
        spec_dir = self.output_dir / manifest_ext.app_slug / "build_ext"

        cmd_ext, resolved_ext = engine.build_pyinstaller_command(
            manifest=manifest_ext,
            dist_dir=dist_dir,
            work_dir=work_dir,
            spec_dir=spec_dir,
            build_format="onedir",
        )
        self.assertEqual(resolved_ext, root_ico.resolve())
        self.assertIn(f"--icon={root_ico.resolve()}", cmd_ext)
        self.assertIn(f"--add-data={root_ico.resolve()};resources", cmd_ext)

        # Case B: missing custom icon falls back cleanly to heart.ico
        manifest_missing = Manifest(
            self._manifest_dict(build_icon="missing-custom.ico", config_icon="missing-custom.ico")
        )
        resolved_fallback = engine.resolve_icon_path(manifest_missing)
        self.assertEqual(resolved_fallback, (ws_path / "backend" / "resources" / "heart.ico").resolve())

    def test_build_invokes_pyinstaller_with_custom_icon_flag(self) -> None:
        custom_name = "my-custom-app-custom.ico"
        manifest = Manifest(self._manifest_dict(build_icon=custom_name, config_icon=custom_name))
        manager = WorkspaceManager(str(self.workspace_root))
        ws_path = manager.create_workspace(manifest, force=True)

        custom_ico = ws_path / "backend" / "resources" / custom_name
        custom_ico.write_bytes(_make_synthetic_ico_bytes((20, 108, 67, 255)))

        engine = BuildEngine(ws_path, self.output_dir, self.logs_dir)
        captured_cmds: list[list[str]] = []

        def fake_popen(cmd, **kwargs):
            captured_cmds.append(list(cmd))
            expected_exe = self.output_dir / manifest.app_slug / "build_42" / "dist" / f"{manifest.app_slug}.exe"
            expected_exe.parent.mkdir(parents=True, exist_ok=True)
            expected_exe.write_bytes(b"MOCK_EXE")
            proc = MagicMock()
            proc.stdout = iter(["PyInstaller OK\n"])
            proc.returncode = 0
            proc.wait.return_value = 0
            return proc

        with patch("xoose_builder.builder.subprocess.Popen", side_effect=fake_popen):
            result = engine.build(manifest, build_id="42", format_override="onefile")

        self.assertTrue(result["success"])
        self.assertEqual(len(captured_cmds), 1)
        spec_arg = captured_cmds[0][-1]
        self.assertTrue(spec_arg.endswith(f"{manifest.app_slug}_onefile.spec"))
        spec_text = Path(spec_arg).read_text(encoding="utf-8")
        self.assertIn(repr(str(custom_ico.resolve())), spec_text)
        self.assertIn(repr(str((ws_path / "backend" / "resources").resolve())), spec_text)
        self.assertNotIn("--clean", captured_cmds[0])

    def test_dual_app_and_tray_icons_preserved_separated_and_tracked_in_spec(self) -> None:
        app_ico_name = "desktop-brand-11223344.ico"
        tray_ico_name = "tray-mini-55667788.ico"
        app_bytes = _make_synthetic_ico_bytes((14, 116, 144, 255))
        tray_bytes = _make_synthetic_ico_bytes((217, 119, 6, 255))

        raw_manifest = self._manifest_dict(build_icon=app_ico_name, config_icon=app_ico_name)
        raw_manifest["build"]["tray_icon"] = tray_ico_name
        raw_manifest["configuration"]["tray_icon"] = tray_ico_name

        manifest = Manifest(raw_manifest)
        self.assertEqual(manifest.icon_file, app_ico_name)
        self.assertEqual(manifest.tray_icon_file, tray_ico_name)
        self.assertEqual(manifest.to_dict()["build"]["tray_icon"], tray_ico_name)

        manager = WorkspaceManager(str(self.workspace_root))
        ws_path = manager.create_workspace(manifest, force=True)

        # config.ini separates app_icon (desktop/taskbar/window) vs icon (system tray)
        parser = configparser.ConfigParser()
        parser.read(ws_path / "backend" / "config.ini", encoding="utf-8")
        self.assertEqual(parser["TRAY"]["app_icon"], app_ico_name)
        self.assertEqual(parser["TRAY"]["icon"], tray_ico_name)

        # Write both custom icons into workspace resources and verify force=True preserves BOTH
        (ws_path / "backend" / "resources" / app_ico_name).write_bytes(app_bytes)
        (ws_path / "backend" / "resources" / tray_ico_name).write_bytes(tray_bytes)

        ws_resynced = manager.create_workspace(manifest, force=True)
        self.assertEqual((ws_resynced / "backend" / "resources" / app_ico_name).read_bytes(), app_bytes)
        self.assertEqual((ws_resynced / "backend" / "resources" / tray_ico_name).read_bytes(), tray_bytes)

        # BuildEngine uses App Icon (#1) for PyInstaller EXE icon while bundling resources/ (containing tray icon #2)
        engine = BuildEngine(ws_resynced, self.output_dir, self.logs_dir)
        captured_cmds: list[list[str]] = []

        def fake_popen(cmd, **kwargs):
            captured_cmds.append(list(cmd))
            expected_exe = self.output_dir / manifest.app_slug / "build_77" / "dist" / f"{manifest.app_slug}.exe"
            expected_exe.parent.mkdir(parents=True, exist_ok=True)
            expected_exe.write_bytes(b"MOCK_DUAL_EXE")
            proc = MagicMock()
            proc.stdout = iter(["PyInstaller OK\n"])
            proc.returncode = 0
            proc.wait.return_value = 0
            return proc

        with patch("xoose_builder.builder.subprocess.Popen", side_effect=fake_popen):
            res = engine.build(manifest, build_id="77", format_override="onefile")

        self.assertTrue(res["success"])
        spec_text = Path(captured_cmds[0][-1]).read_text(encoding="utf-8")
        self.assertIn(repr(str((ws_resynced / "backend" / "resources" / app_ico_name).resolve())), spec_text)
        self.assertNotIn(f"icon={repr(str((ws_resynced / 'backend' / 'resources' / tray_ico_name).resolve()))}", spec_text)

        # Changing tray_icon produces a distinct cache key so tray icon updates never serve stale cache
        raw_manifest_v2 = self._manifest_dict(build_icon=app_ico_name, config_icon=app_ico_name)
        raw_manifest_v2["build"]["tray_icon"] = "heart.ico"
        raw_manifest_v2["configuration"]["tray_icon"] = "heart.ico"
        manifest_v2 = Manifest(raw_manifest_v2)

        def fake_popen_v2(cmd, **kwargs):
            expected_exe = self.output_dir / manifest_v2.app_slug / "build_78" / "dist" / f"{manifest_v2.app_slug}.exe"
            expected_exe.parent.mkdir(parents=True, exist_ok=True)
            expected_exe.write_bytes(b"MOCK_DUAL_EXE_V2")
            proc = MagicMock()
            proc.stdout = iter(["PyInstaller OK\n"])
            proc.returncode = 0
            proc.wait.return_value = 0
            return proc

        with patch("xoose_builder.builder.subprocess.Popen", side_effect=fake_popen_v2):
            res_v2 = engine.build(manifest_v2, build_id="78", format_override="onefile")

        self.assertTrue(res_v2["success"])
        self.assertNotEqual(res["cache_key"], res_v2["cache_key"])
        self.assertFalse(res_v2["cache_hit"])


if __name__ == "__main__":
    unittest.main()
