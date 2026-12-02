# Security Policy

## Reporting a Vulnerability

If you discover a security issue in **NetworkOverlap**, please report it responsibly by emailing `frm.zaharan.jr@gmail.com` instead of opening a public issue.

## Scope & Privacy

- NetworkOverlap runs locally on your machine and does not collect or transmit analytics.
- Outbound network traffic is limited to periodic ICMP echo probes (`1.1.1.1` / `8.8.8.8`) to measure connection latency.
- Startup registration modifies only the current user's registry key (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`).
