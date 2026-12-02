"""Build standalone Windows executable (dist/NetworkOverlap.exe) with custom multi-res icon."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

from PIL import Image

ROOT = Path(__file__).resolve().parent
ASSETS_DIR = ROOT / "assets"
ICON_PATH = ASSETS_DIR / "networkoverlap.ico"
DIST_EXE = ROOT / "dist" / "NetworkOverlap.exe"
ISS_SCRIPT = ROOT / "installer" / "NetworkOverlap.iss"
APP_VERSION = "1.1.0"


def generate_ico(output_path: Path) -> Path:
    """Render a crisp multi-resolution .ico file using Qt's vector renderer + Pillow."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    _ = app

    output_path.parent.mkdir(parents=True, exist_ok=True)
    png_tmp = output_path.with_suffix(".png")

    size = 256
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    bg = QPainterPath()
    bg.addRoundedRect(14, 14, size - 28, size - 28, 56, 56)
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#0f172a"))
    grad.setColorAt(1.0, QColor("#1e293b"))
    p.fillPath(bg, grad)
    p.setPen(QPen(QColor("#38bdf8"), 8.0))
    p.drawPath(bg)

    pulse = QPainterPath()
    pulse.moveTo(46, 144)
    pulse.lineTo(86, 144)
    pulse.lineTo(112, 74)
    pulse.lineTo(144, 182)
    pulse.lineTo(172, 112)
    pulse.lineTo(208, 112)
    pen = QPen(QColor("#38bdf8"), 14.0)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawPath(pulse)

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#22c55e"))
    p.drawEllipse(188, 92, 32, 32)
    p.end()

    pm.save(str(png_tmp), "PNG")

    img = Image.open(png_tmp).convert("RGBA")
    img.save(
        output_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    png_tmp.unlink(missing_ok=True)
    return output_path


def build_executable() -> Path:
    icon = generate_ico(ICON_PATH)
    print(f"Generated icon: {icon}")

    # Exclude unused heavy Qt modules to keep the executable lean and fast to launch
    excluded_modules = [
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineQuick",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "PySide6.Qt3DInput",
        "PySide6.Qt3DLogic",
        "PySide6.Qt3DExtras",
        "PySide6.Qt3DAnimation",
        "PySide6.QtQuick",
        "PySide6.QtQuickWidgets",
        "PySide6.QtQuick3D",
        "PySide6.QtQml",
        "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
        "PySide6.QtGraphs",
        "PySide6.QtGraphsWidgets",
        "PySide6.QtBluetooth",
        "PySide6.QtNfc",
        "PySide6.QtPositioning",
        "PySide6.QtLocation",
        "PySide6.QtSensors",
        "PySide6.QtSerialPort",
        "PySide6.QtSql",
        "PySide6.QtSvg",
        "PySide6.QtSvgWidgets",
        "PySide6.QtTest",
        "PySide6.QtDesigner",
        "PySide6.QtHelp",
        "PySide6.QtNetwork",
        "PySide6.QtOpenGL",
        "PySide6.QtOpenGLWidgets",
        "PySide6.QtPrintSupport",
        "PySide6.QtWebChannel",
        "PySide6.QtWebSockets",
        "PySide6.QtXml",
        "numpy",
        "PIL",
        "tkinter",
        "unittest",
    ]

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "NetworkOverlap",
        "--icon",
        str(icon),
    ]
    for mod in excluded_modules:
        cmd.extend(["--exclude-module", mod])
    cmd.append(str(ROOT / "app.py"))

    print("Running PyInstaller...")
    subprocess.run(cmd, cwd=str(ROOT), check=True)
    if not DIST_EXE.exists():
        raise FileNotFoundError(f"Expected executable not found at {DIST_EXE}")
    size_mb = DIST_EXE.stat().st_size / (1024 * 1024)
    print(f"Built {DIST_EXE} ({size_mb:.1f} MB)")
    return DIST_EXE


def find_iscc() -> Path | None:
    """Locate Inno Setup compiler (ISCC.exe) on PATH or standard install locations."""
    import shutil

    on_path = shutil.which("ISCC.exe") or shutil.which("iscc")
    if on_path:
        return Path(on_path)
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Inno Setup 6" / "ISCC.exe",
    ]
    for cand in candidates:
        if cand.exists():
            return cand
    return None


def build_installer(version: str = APP_VERSION) -> Path:
    """Compile the Windows Setup Wizard EXE using Inno Setup 6."""
    if not DIST_EXE.exists():
        raise FileNotFoundError(f"Cannot build installer; build {DIST_EXE} first.")
    iscc = find_iscc()
    if iscc is None:
        raise RuntimeError(
            "Inno Setup 6 (ISCC.exe) not found. Install via: winget install JRSoftware.InnoSetup"
        )
    cmd = [str(iscc), f"/DMyAppVersion={version}", str(ISS_SCRIPT)]
    print(f"Running Inno Setup: {' '.join(cmd)}")
    subprocess.run(cmd, cwd=str(ROOT), check=True)
    setup_exe = ROOT / "dist" / f"NetworkOverlap-Setup-{version}.exe"
    if not setup_exe.exists():
        raise FileNotFoundError(f"Expected installer not found at {setup_exe}")
    size_mb = setup_exe.stat().st_size / (1024 * 1024)
    print(f"Built installer: {setup_exe} ({size_mb:.1f} MB)")
    return setup_exe


if __name__ == "__main__":
    import argparse
    from win32_utils import get_startup_command, set_startup_enabled

    parser = argparse.ArgumentParser(description="Build NetworkOverlap.exe and optional Windows Setup installer.")
    parser.add_argument("--register-startup", action="store_true", help="Register dist/NetworkOverlap.exe on Windows startup.")
    parser.add_argument("--skip-build", action="store_true", help="Skip PyInstaller build.")
    parser.add_argument("--installer", action="store_true", help="Also build Windows Setup wizard EXE via Inno Setup.")
    parser.add_argument("--version", default=APP_VERSION, help=f"Version string for installer (default: {APP_VERSION}).")
    args = parser.parse_args()

    exe_path = DIST_EXE if args.skip_build else build_executable()
    if args.installer:
        build_installer(version=args.version)
    if args.register_startup:
        if not exe_path.exists():
            raise FileNotFoundError(f"Executable not found: {exe_path}")
        ok = set_startup_enabled(True, command=f'"{exe_path.resolve()}"')
        if not ok:
            raise RuntimeError("Failed to register Windows startup entry.")
        print(f"Registered Windows startup: {get_startup_command()}")
