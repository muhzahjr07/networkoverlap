"""Cross-platform headless real-time network telemetry CLI (also used in the GHCR container)."""

from __future__ import annotations

import argparse
import sys
import time

from network_monitor import NetworkMonitor, format_bytes, format_speed


def main() -> int:
    parser = argparse.ArgumentParser(description="NetworkOverlap real-time CLI telemetry monitor")
    parser.add_argument("--interval", type=float, default=1.0, help="Refresh interval in seconds (default: 1.0)")
    parser.add_argument("--bits", action="store_true", help="Display speed in bps/Kbps/Mbps instead of B/s")
    parser.add_argument("--interface", default="AUTO", help="Interface name, AUTO, or ALL (default: AUTO)")
    parser.add_argument("--count", type=int, default=0, help="Number of samples before exiting (0 = infinite)")
    args = parser.parse_args()

    monitor = NetworkMonitor()
    monitor.set_interface(args.interface)
    seen = 0
    try:
        while True:
            time.sleep(max(0.25, args.interval))
            snap = monitor.sample()
            dl_v, dl_u = format_speed(snap.download_bps, use_bits=args.bits)
            ul_v, ul_u = format_speed(snap.upload_bps, use_bits=args.bits)
            ping_txt = f"{snap.ping_ms:.1f}ms" if snap.ping_ms is not None else "n/a"
            status = "ONLINE" if snap.is_online else "OFFLINE"
            print(
                f"[{status}] {snap.active_interface} ({snap.local_ip}) | "
                f"DOWN {dl_v} {dl_u} | UP {ul_v} {ul_u} | PING {ping_txt} | "
                f"SESSION ↓{format_bytes(snap.session_download_bytes)} ↑{format_bytes(snap.session_upload_bytes)}",
                flush=True,
            )
            seen += 1
            if args.count > 0 and seen >= args.count:
                return 0
    except KeyboardInterrupt:
        return 0
    finally:
        monitor.stop()


if __name__ == "__main__":
    raise SystemExit(main())
