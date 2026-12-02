# Contributing to NetworkOverlap

Contributions, bug reports, and feature ideas are welcome!

## Development Setup

```powershell
git clone https://github.com/muhzahjr07/networkoverlap.git
cd networkoverlap
pip install -r requirements.txt
python app.py
```

## Running Tests

```powershell
python test_monitor.py
```

## Guidelines

1. Keep the UI lightweight, non-blocking, and free of console-window popups on Windows.
2. Run all background network probes (ICMP ping, `netsh`, socket counts) off the Qt UI thread.
3. Add or update unit tests in `test_monitor.py` for any new telemetry or settings logic.
4. Open a Pull Request describing your changes clearly.
