"""
Managed deterministic PyInstaller .spec generator for Xoose Builder (Tahap 2 & 3).

Generates stable, human-readable .spec files for both ONEFILE and ONEDIR formats
with evidence-driven hidden imports, verified excludes, hook-respecting binary/data
filters, and write-if-changed semantics so PyInstaller Analysis caches stay warm.
"""

from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from xoose_builder.cache import SPEC_SCHEMA_VERSION

# Core runtime hidden imports required by LoveYou's 8 verified capabilities
RUNTIME_HIDDEN_IMPORTS: Tuple[str, ...] = (
    # 1. PyWebView UI + pythonnet / clr_loader (Windows EdgeChromium + WinForms)
    "webview",
    "webview.platforms.winforms",
    "webview.platforms.edgechromium",
    "webview.platforms.win32",
    "clr",
    "pythonnet",
    "clr_loader",
    "bottle",
    "proxy_tools",
    # 2. System Tray (pystray Windows backend)
    "pystray",
    "pystray._win32",
    "pystray._util.win32",
    # 3. MSS Screenshot (Windows GDI)
    "mss",
    "mss.windows",
    "mss.tools",
    # 4. Pillow image processing (WebP/JPEG/PNG/ICO/BMP + ImageDraw fallback icon)
    "PIL",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL._imaging",
    "PIL._webp",
    "PIL.WebPImagePlugin",
    "PIL.JpegImagePlugin",
    "PIL.PngImagePlugin",
    "PIL.IcoImagePlugin",
    "PIL.BmpImagePlugin",
    # 5. Supabase client + HTTPX + Pydantic + Auth + Realtime
    "supabase",
    "supabase_auth",
    "postgrest",
    "storage3",
    "realtime",
    "supabase_functions",
    "httpx",
    "httpcore",
    "anyio",
    "certifi",
    "pydantic",
    "pydantic_core",
    "websockets",
    "cryptography",
    "jwt",
)

# LoveYou internal modular packages (Milestone 1 services/schemas + Milestone 2 agent)
LOVEYOU_INTERNAL_HIDDEN_IMPORTS: Tuple[str, ...] = (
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

DEFAULT_HIDDEN_IMPORTS: Tuple[str, ...] = RUNTIME_HIDDEN_IMPORTS + LOVEYOU_INTERNAL_HIDDEN_IMPORTS

# Evidence-driven excludes verified against docs/build-performance-audit.md and frozen EXE tests
DEFAULT_EXCLUDES: Tuple[str, ...] = (
    # CLI/terminal/dev/test/scientific bloat never used by LoveYou runtime
    "pygments",
    "rich",
    "click",
    "httpx._main",
    "PyInstaller",
    "pefile",
    "altgraph",
    "win32ctypes",
    "pytest",
    "_pytest",
    "unittest",
    "tkinter",
    "_tkinter",
    "matplotlib",
    "scipy",
    "numpy",
    "IPython",
    "jedi",
    "sphinx",
    "docutils",
    "pydoc_data",
    # Build-time packaging tools (cffi uses compile-time only; runtime clr_loader uses ffi.dlopen)
    "setuptools",
    "pkg_resources",
    "pip",
    "wheel",
    # Unused HTTP library (0 imports in LoveYou or any runtime dependency)
    "requests",
    # Non-Windows platform backends
    "mss.darwin",
    "mss.linux",
    "pystray._darwin",
    "pystray._xorg",
    "pystray._gtk",
    "pystray._appindicator",
    "webview.platforms.android",
    "webview.platforms.cocoa",
    "webview.platforms.gtk",
    "webview.platforms.qt",
    "webview.platforms.cef",
    "webview.platforms.mshtml",
    "webview.__pyinstaller",
    "pythonnet._pyinstaller",
    # Heavy unused Pillow native plugins (WebP/JPEG/PNG/ICO/BMP + geometric ImageDraw kept intact)
    "PIL.AvifImagePlugin",
    "PIL._avif",
    "PIL._imagingft",
    "PIL.ImageCms",
    "PIL._imagingcms",
    "PIL.ImageTk",
    "PIL._imagingtk",
    "PIL.ImageQt",
    "PIL._imagingmath",
    "PIL._imagingmorph",
    # Required by PyInstaller 6.x initialize_modgraph() which mutates list excludes in-place with
    # `excludes += ("__main__",)` during assemble(); pre-including prevents false cache misses on rebuild!
    "__main__",
)


@dataclass(frozen=True)
class SpecGenerationResult:
    """Result of rendering and conditionally writing a managed .spec file."""

    spec_path: Path
    content_sha256: str
    spec_reused: bool


def collect_workspace_datas(
    workspace_path: Path,
    icon_path: Optional[Path] = None,
) -> List[Tuple[str, str]]:
    """Build deterministic list of (source_path, dest_dir) data tuples for Analysis."""
    ws = Path(workspace_path).resolve()
    resources_dir = ws / "backend" / "resources"
    frontend_src_dir = ws / "frontend" / "src"
    config_ini = ws / "backend" / "config.ini"

    datas: List[Tuple[str, str]] = []

    if icon_path is not None and Path(icon_path).is_file():
        resolved_icon = Path(icon_path).resolve()
        in_resources = False
        if resources_dir.exists():
            try:
                in_resources = resolved_icon.is_relative_to(resources_dir.resolve())
            except Exception:
                in_resources = False
        if not in_resources:
            datas.append((str(resolved_icon), "resources"))

    if resources_dir.exists():
        datas.append((str(resources_dir.resolve()), "resources"))

    if frontend_src_dir.exists():
        datas.append((str(frontend_src_dir.resolve()), "frontend/src"))

    if config_ini.exists():
        datas.append((str(config_ini.resolve()), "."))

    return datas


def _format_string_list(items: Sequence[str], indent: str = "    ") -> str:
    if not items:
        return "[]"
    lines = ["["]
    for item in items:
        lines.append(f"{indent}{repr(item)},")
    lines.append("]")
    return "\n".join(lines)


def _format_tuple_list(items: Sequence[Tuple[str, str]], indent: str = "    ") -> str:
    if not items:
        return "[]"
    lines = ["["]
    for src, dst in items:
        lines.append(f"{indent}({repr(src)}, {repr(dst)}),")
    lines.append("]")
    return "\n".join(lines)


def render_spec_content(
    *,
    app_slug: str,
    build_format: str,
    workspace_path: Path,
    entry_point_file: Path,
    icon_path: Optional[Path] = None,
    hidden_imports: Sequence[str] = DEFAULT_HIDDEN_IMPORTS,
    excludes: Sequence[str] = DEFAULT_EXCLUDES,
    datas: Optional[Sequence[Tuple[str, str]]] = None,
    binaries: Optional[Sequence[Tuple[str, str]]] = None,
    runtime_hooks: Sequence[str] = (),
    console: bool = False,
    upx: bool = False,
) -> str:
    """Render deterministic, human-readable PyInstaller .spec content for onefile or onedir."""
    fmt = str(build_format).strip().lower()
    if fmt not in ("onefile", "onedir"):
        raise ValueError(f"Unsupported build_format for spec: {build_format}")

    ws = Path(workspace_path).resolve()
    entry_abs = Path(entry_point_file).resolve()
    pathex = [str(ws), str((ws / "backend").resolve())]
    resolved_datas = list(datas) if datas is not None else collect_workspace_datas(ws, icon_path=icon_path)
    resolved_binaries = list(binaries) if binaries is not None else []
    icon_repr = repr(str(Path(icon_path).resolve())) if (icon_path is not None and Path(icon_path).is_file()) else "None"

    hidden_block = _format_string_list(list(hidden_imports))
    effective_excludes = list(excludes)
    if "__main__" not in effective_excludes:
        effective_excludes.append("__main__")
    excludes_block = _format_string_list(effective_excludes)
    datas_block = _format_tuple_list(resolved_datas)
    binaries_block = _format_tuple_list(resolved_binaries)
    rthooks_block = _format_string_list(list(runtime_hooks))
    pathex_block = _format_string_list(pathex)

    if fmt == "onefile":
        packaging_section = f"""exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name={repr(app_slug)},
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx={repr(bool(upx))},
    upx_exclude=[],
    runtime_tmpdir=None,
    console={repr(bool(console))},
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon={icon_repr},
)
"""
    else:
        packaging_section = f"""exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name={repr(app_slug)},
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx={repr(bool(upx))},
    console={repr(bool(console))},
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon={icon_repr},
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx={repr(bool(upx))},
    upx_exclude=[],
    name={repr(app_slug)},
)
"""

    return f"""# -*- mode: python ; coding: utf-8 -*-
# Managed deterministic PyInstaller spec generated by Xoose Builder
# spec_schema_version: {SPEC_SCHEMA_VERSION}
# project_slug: {app_slug}
# build_format: {fmt}

block_cipher = None

ENTRY_SCRIPTS = [{repr(str(entry_abs))}]
PATHEX = {pathex_block}
INPUT_BINARIES = {binaries_block}
INPUT_DATAS = {datas_block}
HIDDEN_IMPORTS = {hidden_block}
EXCLUDES = {excludes_block}
RUNTIME_HOOKS = {rthooks_block}

a = Analysis(
    ENTRY_SCRIPTS,
    pathex=PATHEX,
    binaries=INPUT_BINARIES,
    datas=INPUT_DATAS,
    hiddenimports=HIDDEN_IMPORTS,
    hookspath=[],
    hooksconfig={{}},
    runtime_hooks=RUNTIME_HOOKS,
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)


def _keep_binary(entry):
    dest_norm = str(entry[0]).replace("\\\\", "/").lower()
    src_norm = str(entry[1]).replace("\\\\", "/").lower()
    base = dest_norm.rsplit("/", 1)[-1]
    # Note: keep webview/lib/runtimes/win-{{arm64,x64,x86}} because pywebview edgechromium.py
    # calls interop_dll_path() for all three architectures unconditionally at import time.
    if "/ffi/dlls/x86/" in dest_norm:
        return False
    if base in ("webbrowserinterop.x86.dll", "python.runtime.xml", "pywebview-android.jar"):
        return False
    if base.endswith(".pdb"):
        return False
    if (base.startswith("api-ms-win-") or base == "ucrtbase.dll") and "python" not in src_norm:
        return False
    return True


def _keep_data(entry):
    dest_norm = str(entry[0]).replace("\\\\", "/").lower()
    base = dest_norm.rsplit("/", 1)[-1]
    if "/ffi/dlls/x86/" in dest_norm:
        return False
    if base in ("webbrowserinterop.x86.dll", "python.runtime.xml", "pywebview-android.jar"):
        return False
    if base.endswith(".pdb"):
        return False
    return True


a.binaries = [b for b in a.binaries if _keep_binary(b)]
a.datas = [d for d in a.datas if _keep_data(d)]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

{packaging_section}"""


def write_spec_if_changed(spec_path: Path, content: str) -> SpecGenerationResult:
    """
    Write .spec file ONLY if content hash changed, preserving mtime on unchanged specs
    for deterministic PyInstaller cache reuse.
    """
    target = Path(spec_path).resolve()
    encoded = content.encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()

    if target.is_file():
        existing_bytes = target.read_bytes()
        if hashlib.sha256(existing_bytes).hexdigest() == digest:
            return SpecGenerationResult(spec_path=target, content_sha256=digest, spec_reused=True)

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".{target.name}.{os.getpid()}.{time.monotonic_ns()}.tmp"
    tmp_path.write_bytes(encoded)
    os.replace(tmp_path, target)
    return SpecGenerationResult(spec_path=target, content_sha256=digest, spec_reused=False)


def generate_managed_spec(
    *,
    spec_path: Path,
    app_slug: str,
    build_format: str,
    workspace_path: Path,
    entry_point_file: Path,
    icon_path: Optional[Path] = None,
    hidden_imports: Sequence[str] = DEFAULT_HIDDEN_IMPORTS,
    excludes: Sequence[str] = DEFAULT_EXCLUDES,
    datas: Optional[Sequence[Tuple[str, str]]] = None,
    binaries: Optional[Sequence[Tuple[str, str]]] = None,
    runtime_hooks: Sequence[str] = (),
    console: bool = False,
    upx: bool = False,
) -> SpecGenerationResult:
    """Render and write-if-changed a managed deterministic PyInstaller .spec file."""
    content = render_spec_content(
        app_slug=app_slug,
        build_format=build_format,
        workspace_path=workspace_path,
        entry_point_file=entry_point_file,
        icon_path=icon_path,
        hidden_imports=hidden_imports,
        excludes=excludes,
        datas=datas,
        binaries=binaries,
        runtime_hooks=runtime_hooks,
        console=console,
        upx=upx,
    )
    return write_spec_if_changed(spec_path, content)
