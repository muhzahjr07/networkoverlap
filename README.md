<div align="center">

# NetworkOverlap

**A sleek, always-on-top Windows desktop HUD overlay displaying real-time network speed, latency, Wi-Fi signal, and adapter telemetry above every window.**

[![Latest Release](https://img.shields.io/github/v/release/muhzahjr07/networkoverlap?style=flat-square&color=38bdf8)](https://github.com/muhzahjr07/networkoverlap/releases/latest)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%20%2F%2011-0ea5e9?style=flat-square)](https://github.com/muhzahjr07/networkoverlap/releases)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![PySide6](https://img.shields.io/badge/UI-PySide6%20(Qt6)-41cd52?style=flat-square)](https://doc.qt.io/qtforpython-6/)
[![License: MIT](https://img.shields.io/badge/license-MIT-a855f7?style=flat-square)](LICENSE)
[![CI & Release](https://img.shields.io/github/actions/workflow/status/muhzahjr07/networkoverlap/ci-release.yml?style=flat-square&label=build)](https://github.com/muhzahjr07/networkoverlap/actions)

[Website](https://muhzahjr07.github.io/networkoverlap/) · [Download Latest `.exe`](https://github.com/muhzahjr07/networkoverlap/releases/latest) · [Report Bug](https://github.com/muhzahjr07/networkoverlap/issues/new?template=bug_report.md) · [Request Feature](https://github.com/muhzahjr07/networkoverlap/issues/new?template=feature_request.md)

<br />

![NetworkOverlap Expanded HUD and Compact Bar Showcase](docs/screenshots/hero-showcase.png)

</div>

---

## Features

- **True Always-On-Top Overlay** — Uses Qt frameless transparency reinforced by Win32 `SetWindowPos(HWND_TOPMOST, SWP_NOACTIVATE)` so it stays above normal applications without ever stealing keyboard focus.
- **Real-Time Throughput & Dual Sparklines** — Accurate per-second download and upload speeds with peak tracking and a smooth 60-second anti-aliased cyan/violet gradient chart.
- **Native ICMP Latency & Jitter** — Non-blocking Windows `IcmpSendEcho` ping (via `iphlpapi.dll`, zero console window flashes, with TCP fallback), color-coded latency, jitter, and packet-loss tracking.
- **Rich Connection Telemetry** — Live online/offline dot, connection type (Wi-Fi / Ethernet / VPN), Wi-Fi SSID and signal strength `%`, active adapter name, link speed, local IPv4 address, session download/upload totals, and active socket count.
- **Two Adaptive HUD Modes** — Switch instantly between the **Expanded HUD** and the ultra-slim **Compact Floating Bar** by double-clicking the overlay.
- **Click-Through (Ghost) Mode** — Toggle `WS_EX_TRANSPARENT` via the tray menu or global hotkey **`Ctrl+Alt+Shift+T`** so mouse clicks pass right through the overlay to windows underneath.
- **Run on Windows Startup** — Built-in **Run on Windows Startup** toggle in the right-click / tray menu (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`) paired with a single-instance mutex lock.
- **Drag, Edge Snap & Persistent Settings** — Drag anywhere to position, auto-snaps near screen edges, and remembers your position, opacity (`55%–100%`), speed units (`KB/s, MB/s` or `Kbps, Mbps`), active interface, and view mode.

---

## Screenshots

| Expanded HUD | Compact Floating Bar |
| :---: | :---: |
| ![Expanded HUD](docs/screenshots/expanded-hud.png) | ![Compact Bar](docs/screenshots/compact-bar.png) |
| Full speed cards, 60s dual sparkline, adapter, IP, link speed, ping/jitter, and session totals. | Minimal single-line pill with live speeds, mini sparkline, and color-coded ping. |

---

## Installation

### Option 1: Windows Setup Installer (Recommended for Any PC)

1. Download **`NetworkOverlap-Setup-1.1.0.exe`** from the [Latest Release](https://github.com/muhzahjr07/networkoverlap/releases/latest).
2. Run the Setup Wizard — installs cleanly for your user account (no admin required) or system-wide, creates Start Menu / optional Desktop shortcuts, optionally enables **Run on Windows Startup**, and registers a standard uninstaller in Windows **Installed Apps**.
3. For silent deployment across multiple PCs:
   ```powershell
   NetworkOverlap-Setup-1.1.0.exe /VERYSILENT /NORESTART
   ```

### Option 2: Portable Standalone Executable (No Install)

1. Download **`NetworkOverlap.exe`** from the [Latest Release](https://github.com/muhzahjr07/networkoverlap/releases/latest).
2. Double-click `NetworkOverlap.exe` to launch immediately (no Python installation required).
3. Right-click the overlay or system tray icon and check **Run on Windows Startup** to launch automatically on sign-in.

### Option 3: Run from Source

```powershell
git clone https://github.com/muhzahjr07/networkoverlap.git
cd networkoverlap
pip install -r requirements.txt
python app.py
```

Or double-click `launch.bat` to run silently via `pythonw.exe` without a terminal window.

### Option 4: Build Executable & Windows Setup Installer Locally

```powershell
pip install -r requirements.txt pyinstaller pillow
winget install JRSoftware.InnoSetup
python build_exe.py --installer --register-startup
```

This generates the multi-resolution icon (`assets/networkoverlap.ico`), builds `dist/NetworkOverlap.exe`, compiles `dist/NetworkOverlap-Setup-1.1.0.exe` via [installer/NetworkOverlap.iss](installer/NetworkOverlap.iss), and registers startup.

### Option 5: Headless Container Telemetry (GHCR Package)

```bash
docker run --rm --net=host ghcr.io/muhzahjr07/networkoverlap:latest
```

---

## Controls & Shortcuts

| Action | Control |
| :--- | :--- |
| Move overlay | Click and drag anywhere (auto-snaps to screen edges) |
| Toggle Compact / Expanded HUD | Double-click overlay or click `—` / `▾` |
| Open Settings Menu | Right-click overlay, click `⋯`, or right-click tray icon |
| Toggle Click-Through (Ghost Mode) | **`Ctrl+Alt+Shift+T`** (global hotkey) or tray menu |
| Hide / Restore from Tray | Click `×` on overlay or left-click the system tray icon |

---

## Project Structure

```text
networkoverlap/
├── app.py                     # Desktop HUD entry point & single-instance guard
├── overlay_window.py          # Frameless translucent HUD, compact mode, tray & menus
├── network_monitor.py         # Real-time psutil telemetry, Wi-Fi info & ping worker
├── sparkline.py               # Custom QPainter anti-aliased dual-trace sparkline widget
├── win32_utils.py             # Win32 HWND_TOPMOST, click-through, hotkeys, ICMP, startup
├── settings.py                # Persistent JSON config (%APPDATA% when frozen)
├── cli.py                     # Cross-platform terminal telemetry runner (for CLI / Docker)
├── build_exe.py               # Icon generator, PyInstaller EXE & Inno Setup builder
├── installer/NetworkOverlap.iss # Windows Setup Wizard script (Inno Setup 6)
├── test_monitor.py            # Automated unit & offscreen UI render tests
├── launch.bat                 # Silent Windows launcher (pythonw)
├── docs/                      # GitHub Pages landing page & screenshots
└── .github/workflows/         # CI, Windows EXE Release, Pages & GHCR Package workflows
```

---

## Running Tests

```powershell
python test_monitor.py
```

---

## License

Distributed under the **MIT License**. See [LICENSE](LICENSE) for details.
