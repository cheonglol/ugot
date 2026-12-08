# The robot on this LAN

Discovered 2026-12-08 from `cachyos-sdp480` on `wlan0 192.168.100.140/24`.

| Field | Value |
|---|---|
| IPv4 | 192.168.100.46 |
| mDNS name | UGOT0638.local |
| MAC | 64:82:14:8B:06:38 |
| Control channel | TCP 8800 (mDNS advertised) and TCP 50051 (SDK gRPC, both open) |
| Advertised version | `version=v1.15.2.1`, `model=box` |
| SSH | TCP 22, `SSH-2.0-dropbear_2024.86` |
| SFTP | advertised over mDNS by avahi |

## What this means

The controller is an embedded Linux box, not a microcontroller. Dropbear on 22
means there is a shell behind it if the credentials are known; nobody has tried,
and guessing them is not in scope without a decision.

The SDK does not speak a raw socket protocol. The `ugot` package depends on
`grpcio`, `protobuf` and `zeroconf`, so it finds the robot over mDNS, then opens a
gRPC stream to port 8800. `scan_device()` is mDNS discovery, which is why the
hostname resolves even when a port scan looks empty.

A port scan with the usual HTTP ports finds nothing. Do not read that as a dead
robot; 8800 is the only port that matters for control.

## Reproduce

```bash
getent hosts 192.168.100.46                 # UGOT_0638
avahi-browse -rt _uExplore_channel_server._tcp
timeout 10 bash -c 'exec 3<>/dev/tcp/192.168.100.46/22; head -c 40 <&3'
```
