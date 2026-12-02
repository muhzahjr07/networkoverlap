# Changelog

All notable changes to **NetworkOverlap** will be documented in this file.

## [1.1.0] - 2026-12-02

### Added
- Native Windows Setup Wizard installer (`installer/NetworkOverlap.iss` → `NetworkOverlap-Setup-1.1.0.exe`) built with Inno Setup 6:
  - Per-user (no admin required) or system-wide installation with Start Menu & optional Desktop shortcuts.
  - Built-in **Run on Windows Startup** checkbox during installation, with automatic registry cleanup on uninstall.
  - Registered in Windows **Installed Apps** (Add/Remove Programs) with clean uninstaller and running-instance detection (`AppMutex`).
  - Supports silent deployment (`/VERYSILENT /NORESTART`) across multiple PCs.
- Added `--installer` and `--version` flags to `build_exe.py` and automated Setup `.exe` publishing in GitHub Releases CI.

## [1.0.0] - 2026-12-02

### Added
- Frameless, translucent always-on-top Windows network HUD (`PySide6` + Win32 `HWND_TOPMOST` / `SWP_NOACTIVATE`).
- Expanded HUD and Compact Floating Bar modes with double-click toggling and screen-edge snapping.
- Real-time download/upload throughput, peak speed tracking, session totals, and 60-second anti-aliased dual-trace sparkline graph.
- Native Windows `IcmpSendEcho` background ping, jitter, and packet-loss monitoring with TCP fallback.
- Active adapter detection, local IPv4, link speed, Wi-Fi SSID & signal percentage, and active socket count.
- Click-Through (Ghost) mode toggleable via tray menu and global hotkey `Ctrl+Alt+Shift+T`.
- System tray integration with live telemetry tooltip, opacity presets, `Bytes/s` vs `Bits/s` unit switcher, interface selector, clipboard copy, and session reset.
- Standalone Windows executable builder (`build_exe.py`) with multi-resolution `.ico` generation, `%APPDATA%` config persistence, single-instance lock, and **Run on Windows Startup** toggle.
- Headless CLI mode (`cli.py`) and GitHub Actions pipelines for CI, automated Windows `.exe` Releases, GitHub Pages, and GHCR container packaging.
