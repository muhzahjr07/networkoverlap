"""Real-time network telemetry collector using psutil, sockets, and Windows APIs."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import re
import socket
import subprocess
import sys
import threading
import time
from typing import Deque, Dict, List, Optional, Tuple

import psutil

from win32_utils import icmp_ping_ms


@dataclass
class InterfaceInfo:
    name: str
    is_up: bool
    speed_mbps: int
    ipv4: str
    ipv6: str
    mac: str
    kind: str  # "Wi-Fi", "Ethernet", "VPN", "Loopback", "Other"


@dataclass
class NetworkSnapshot:
    timestamp: float
    is_online: bool
    active_interface: str
    connection_type: str  # "Wi-Fi", "Ethernet", "VPN", "Offline", "All"
    ssid: str
    wifi_signal: Optional[int]  # 0-100 or None
    local_ip: str
    link_speed_mbps: int
    download_bps: float  # bytes per second
    upload_bps: float  # bytes per second
    peak_download_bps: float
    peak_upload_bps: float
    session_download_bytes: int
    session_upload_bytes: int
    ping_ms: Optional[float]
    jitter_ms: Optional[float]
    packet_loss_pct: float
    active_connections: int
    interfaces: List[str] = field(default_factory=list)
    download_history: List[float] = field(default_factory=list)
    upload_history: List[float] = field(default_factory=list)


def format_speed(bytes_per_sec: float, use_bits: bool = False) -> Tuple[str, str]:
    """Return (value_str, unit_str) formatted cleanly for HUD display."""
    if use_bits:
        val = max(0.0, bytes_per_sec) * 8.0
        units = ["bps", "Kbps", "Mbps", "Gbps"]
        step = 1000.0
    else:
        val = max(0.0, bytes_per_sec)
        units = ["B/s", "KB/s", "MB/s", "GB/s"]
        step = 1024.0

    idx = 0
    while val >= step and idx < len(units) - 1:
        val /= step
        idx += 1

    if idx == 0:
        return f"{val:.0f}", units[idx]
    if val >= 100:
        return f"{val:.0f}", units[idx]
    if val >= 10:
        return f"{val:.1f}", units[idx]
    return f"{val:.2f}", units[idx]


def format_bytes(num_bytes: int) -> str:
    """Format byte totals cleanly (e.g., 142.6 MB)."""
    val = float(max(0, num_bytes))
    units = ["B", "KB", "MB", "GB", "TB"]
    idx = 0
    while val >= 1024.0 and idx < len(units) - 1:
        val /= 1024.0
        idx += 1
    if idx == 0:
        return f"{val:.0f} {units[idx]}"
    if val >= 100:
        return f"{val:.1f} {units[idx]}"
    return f"{val:.2f} {units[idx]}"


def _classify_interface(name: str) -> str:
    low = name.lower()
    if "loopback" in low or low == "lo":
        return "Loopback"
    if any(k in low for k in ("wi-fi", "wifi", "wlan", "wireless")):
        return "Wi-Fi"
    if any(k in low for k in ("vpn", "wireguard", "tailscale", "zerotier", "tun", "tap", "wintun", "nordlynx", "proton")):
        return "VPN"
    if any(k in low for k in ("ethernet", "eth", "lan", "realtek", "intel")):
        return "Ethernet"
    return "Network"


def _detect_primary_local_ip() -> str:
    """Determine the local IPv4 address used for outbound internet routing without sending packets."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("1.1.1.1", 80))
        return sock.getsockname()[0]
    except OSError:
        return ""
    finally:
        sock.close()


def _query_windows_wifi() -> Tuple[str, Optional[int]]:
    """Query current Windows Wi-Fi SSID and signal strength without popping up a console window."""
    if sys.platform != "win32":
        return "", None
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["netsh", "wlan", "show", "interfaces"],
            capture_output=True,
            text=True,
            timeout=2.0,
            creationflags=creationflags,
        )
        if proc.returncode != 0:
            return "", None

        ssid = ""
        signal: Optional[int] = None
        state_connected = False
        for line in proc.stdout.splitlines():
            stripped = line.strip()
            if re.match(r"^State\s*:", stripped, re.IGNORECASE):
                if "connected" in stripped.lower() and "disconnected" not in stripped.lower():
                    state_connected = True
            elif re.match(r"^SSID\s*:", stripped, re.IGNORECASE):
                parts = stripped.split(":", 1)
                if len(parts) == 2:
                    ssid = parts[1].strip()
            elif re.match(r"^Signal\s*:", stripped, re.IGNORECASE):
                m = re.search(r"(\d+)\s*%", stripped)
                if m:
                    signal = int(m.group(1))
        if not state_connected:
            return "", None
        return ssid, signal
    except Exception:
        return "", None


class NetworkMonitor:
    """Thread-safe real-time network monitor with background ping and Wi-Fi probing."""

    HISTORY_LEN = 60

    def __init__(self, ping_host: str = "1.1.1.1") -> None:
        self._ping_host = ping_host
        self._lock = threading.Lock()
        self._stop_event = threading.Event()

        self._selected_interface: str = "AUTO"  # "AUTO", "ALL", or exact NIC name
        self._last_time: float = time.monotonic()
        self._last_counters: Dict[str, Tuple[int, int]] = {}

        self._session_rx: int = 0
        self._session_tx: int = 0
        self._peak_rx: float = 0.0
        self._peak_tx: float = 0.0

        self._rx_history: Deque[float] = deque([0.0] * self.HISTORY_LEN, maxlen=self.HISTORY_LEN)
        self._tx_history: Deque[float] = deque([0.0] * self.HISTORY_LEN, maxlen=self.HISTORY_LEN)

        # Background probe state
        self._ping_ms: Optional[float] = None
        self._ping_window: Deque[Optional[float]] = deque(maxlen=15)
        self._wifi_ssid: str = ""
        self._wifi_signal: Optional[int] = None
        self._active_conns: int = 0

        # Initialize counter baseline
        self._capture_raw_counters()

        self._probe_thread = threading.Thread(target=self._probe_loop, name="NetProbeWorker", daemon=True)
        self._probe_thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def set_interface(self, interface_name: str) -> None:
        with self._lock:
            self._selected_interface = interface_name
            self._rx_history = deque([0.0] * self.HISTORY_LEN, maxlen=self.HISTORY_LEN)
            self._tx_history = deque([0.0] * self.HISTORY_LEN, maxlen=self.HISTORY_LEN)
            self._peak_rx = 0.0
            self._peak_tx = 0.0

    def get_selected_interface(self) -> str:
        with self._lock:
            return self._selected_interface

    def reset_session(self) -> None:
        with self._lock:
            self._session_rx = 0
            self._session_tx = 0
            self._peak_rx = 0.0
            self._peak_tx = 0.0

    def _capture_raw_counters(self) -> Dict[str, Tuple[int, int]]:
        raw = psutil.net_io_counters(pernic=True) or {}
        result = {name: (c.bytes_recv, c.bytes_sent) for name, c in raw.items()}
        self._last_counters = result
        self._last_time = time.monotonic()
        return result

    def _probe_loop(self) -> None:
        """Periodically run ICMP ping, Wi-Fi status, and connection count off the UI thread."""
        tick = 0
        while not self._stop_event.is_set():
            rtt = icmp_ping_ms(self._ping_host, timeout_ms=1100)
            if rtt is None and self._ping_host != "8.8.8.8":
                rtt = icmp_ping_ms("8.8.8.8", timeout_ms=1100)

            wifi_ssid = None
            wifi_signal = None
            if tick % 2 == 0:
                wifi_ssid, wifi_signal = _query_windows_wifi()

            conns = None
            if tick % 2 == 0:
                try:
                    conns = len(psutil.net_connections(kind="inet"))
                except Exception:
                    conns = 0

            with self._lock:
                self._ping_ms = rtt
                self._ping_window.append(rtt)
                if wifi_ssid is not None:
                    self._wifi_ssid = wifi_ssid
                    self._wifi_signal = wifi_signal
                if conns is not None:
                    self._active_conns = conns

            tick += 1
            self._stop_event.wait(2.0)

    def _list_interfaces(self) -> Dict[str, InterfaceInfo]:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
        infos: Dict[str, InterfaceInfo] = {}

        for name, st in stats.items():
            kind = _classify_interface(name)
            if kind == "Loopback":
                continue
            ipv4 = ""
            ipv6 = ""
            mac = ""
            for addr in addrs.get(name, []):
                if addr.family == socket.AF_INET and not addr.address.startswith("127."):
                    ipv4 = addr.address
                elif addr.family == socket.AF_INET6 and not addr.address.startswith("::1"):
                    if not ipv6:
                        ipv6 = addr.address.split("%")[0]
                elif getattr(psutil, "AF_LINK", -1) == addr.family:
                    mac = addr.address

            infos[name] = InterfaceInfo(
                name=name,
                is_up=st.isup,
                speed_mbps=st.speed,
                ipv4=ipv4,
                ipv6=ipv6,
                mac=mac,
                kind=kind,
            )
        return infos

    def sample(self) -> NetworkSnapshot:
        """Collect an instantaneous network snapshot. Intended to be called every ~1s."""
        now = time.monotonic()
        raw_io = psutil.net_io_counters(pernic=True) or {}
        if_infos = self._list_interfaces()
        primary_ip = _detect_primary_local_ip()

        with self._lock:
            dt = max(0.05, now - self._last_time)
            prev = self._last_counters
            selected = self._selected_interface

            # Compute per-interface deltas
            deltas: Dict[str, Tuple[int, int]] = {}
            for name, c in raw_io.items():
                if name in prev:
                    drx = max(0, c.bytes_recv - prev[name][0])
                    dtx = max(0, c.bytes_sent - prev[name][1])
                else:
                    drx, dtx = 0, 0
                deltas[name] = (drx, dtx)

            self._last_counters = {name: (c.bytes_recv, c.bytes_sent) for name, c in raw_io.items()}
            self._last_time = now

            # Resolve active interface
            active_info: Optional[InterfaceInfo] = None
            if selected not in ("AUTO", "ALL") and selected in if_infos:
                active_info = if_infos[selected]
            else:
                # 1. Match interface owning the default-route local IP
                if primary_ip:
                    for info in if_infos.values():
                        if info.is_up and info.ipv4 == primary_ip:
                            active_info = info
                            break
                # 2. Fallback: up interface with IPv4 and highest recent traffic
                if active_info is None:
                    candidates = [i for i in if_infos.values() if i.is_up and i.ipv4]
                    if candidates:
                        candidates.sort(
                            key=lambda i: (sum(deltas.get(i.name, (0, 0))), i.speed_mbps),
                            reverse=True,
                        )
                        active_info = candidates[0]

            # Calculate throughput for chosen scope
            if selected == "ALL":
                rx_bytes = sum(deltas.get(name, (0, 0))[0] for name in if_infos)
                tx_bytes = sum(deltas.get(name, (0, 0))[1] for name in if_infos)
                iface_label = "All Interfaces"
                conn_type = active_info.kind if active_info else "Offline"
                local_ip = primary_ip or (active_info.ipv4 if active_info else "—")
                link_speed = active_info.speed_mbps if active_info else 0
            elif active_info is not None:
                rx_bytes, tx_bytes = deltas.get(active_info.name, (0, 0))
                iface_label = active_info.name
                conn_type = active_info.kind
                local_ip = active_info.ipv4 or primary_ip or "—"
                link_speed = active_info.speed_mbps
            else:
                rx_bytes, tx_bytes = 0, 0
                iface_label = "Disconnected"
                conn_type = "Offline"
                local_ip = "—"
                link_speed = 0

            rx_bps = rx_bytes / dt
            tx_bps = tx_bytes / dt

            self._session_rx += rx_bytes
            self._session_tx += tx_bytes
            if rx_bps > self._peak_rx:
                self._peak_rx = rx_bps
            if tx_bps > self._peak_tx:
                self._peak_tx = tx_bps

            self._rx_history.append(rx_bps)
            self._tx_history.append(tx_bps)

            # Compute jitter & packet loss from recent ping window
            valid_pings = [p for p in self._ping_window if p is not None]
            jitter_ms: Optional[float] = None
            if len(valid_pings) >= 2:
                diffs = [abs(valid_pings[i] - valid_pings[i - 1]) for i in range(1, len(valid_pings))]
                jitter_ms = round(sum(diffs) / len(diffs), 1)
            loss_pct = 0.0
            if self._ping_window:
                lost = sum(1 for p in self._ping_window if p is None)
                loss_pct = round((lost / len(self._ping_window)) * 100.0, 1)

            is_online = (active_info is not None and active_info.is_up) and (
                self._ping_ms is not None or bool(primary_ip)
            )

            ssid = self._wifi_ssid if conn_type == "Wi-Fi" else ""
            wifi_sig = self._wifi_signal if conn_type == "Wi-Fi" else None

            # Sort interface list: up interfaces with IP first
            sorted_ifaces = sorted(
                if_infos.keys(),
                key=lambda n: (not if_infos[n].is_up, not bool(if_infos[n].ipv4), n.lower()),
            )

            return NetworkSnapshot(
                timestamp=now,
                is_online=is_online,
                active_interface=iface_label,
                connection_type=conn_type if is_online else "Offline",
                ssid=ssid,
                wifi_signal=wifi_sig,
                local_ip=local_ip,
                link_speed_mbps=link_speed,
                download_bps=rx_bps,
                upload_bps=tx_bps,
                peak_download_bps=self._peak_rx,
                peak_upload_bps=self._peak_tx,
                session_download_bytes=self._session_rx,
                session_upload_bytes=self._session_tx,
                ping_ms=self._ping_ms,
                jitter_ms=jitter_ms,
                packet_loss_pct=loss_pct,
                active_connections=self._active_conns,
                interfaces=sorted_ifaces,
                download_history=list(self._rx_history),
                upload_history=list(self._tx_history),
            )
