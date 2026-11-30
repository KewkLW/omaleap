#!/usr/bin/env python3
"""omaleap shared helpers."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import socket
import subprocess
from pathlib import Path
from typing import Any

CONFIG_DIR = Path.home() / ".config" / "omaleap"
CONFIG_PATH = CONFIG_DIR / "config.toml"
LAN_MOUSE_DIR = Path.home() / ".config" / "lan-mouse"
LAN_MOUSE_CERT = LAN_MOUSE_DIR / "lan-mouse.pem"
RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "omaleap"
PENDING_PATH = RUNTIME_DIR / "pending.json"

MCAST_GRP = "239.255.42.43"
PAIR_PORT = 4243
KVM_PORT = 4242
VERSION = "0.1.0"

OPPOSITE_EDGE = {
    "right": "left",
    "left": "right",
    "top": "bottom",
    "bottom": "top",
}

VALID_EDGES = ("right", "left", "top", "bottom")
FP_RE = re.compile(r"^([0-9a-f]{2}:){31}[0-9a-f]{2}$")
HOST_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def sanitize_label(value: str, max_len: int = 48) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9 ._-]", "", value or "").strip()
    return (cleaned or "omarchy")[:max_len]


def valid_fingerprint(fp: str) -> bool:
    return bool(FP_RE.match((fp or "").strip().lower()))


def valid_ip(ip: str) -> bool:
    try:
        socket.inet_pton(socket.AF_INET, ip)
        return True
    except OSError:
        return False


def load_config() -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "mode": "lan",
        "paused": False,
        "clipboard": True,
        "receive_dir": str(Path.home() / "Downloads"),
        "pair_port": PAIR_PORT,
        "kvm_port": KVM_PORT,
    }
    if not CONFIG_PATH.exists():
        return cfg
    try:
        import tomllib
        data = tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if data.get("mode") in ("lan", "tailscale-only"):
            cfg["mode"] = data["mode"]
        if isinstance(data.get("paused"), bool):
            cfg["paused"] = data["paused"]
        if isinstance(data.get("clipboard"), bool):
            cfg["clipboard"] = data["clipboard"]
        if isinstance(data.get("receive_dir"), str) and data["receive_dir"].strip():
            cfg["receive_dir"] = str(Path(data["receive_dir"]).expanduser())
        if isinstance(data.get("pair_port"), int):
            cfg["pair_port"] = data["pair_port"]
        if isinstance(data.get("kvm_port"), int):
            cfg["kvm_port"] = data["kvm_port"]
    except Exception:
        pass
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    mode = cfg.get("mode", "lan")
    if mode not in ("lan", "tailscale-only"):
        mode = "lan"
    paused = "true" if cfg.get("paused") else "false"
    clipboard = "true" if cfg.get("clipboard", True) else "false"
    receive_dir = str(cfg.get("receive_dir") or (Path.home() / "Downloads")).replace('"', "")
    pair_port = int(cfg.get("pair_port", PAIR_PORT))
    kvm_port = int(cfg.get("kvm_port", KVM_PORT))
    text = (
        f'mode = "{mode}"\n'
        f"paused = {paused}\n"
        f"clipboard = {clipboard}\n"
        f'receive_dir = "{receive_dir}"\n'
        f"pair_port = {pair_port}\n"
        f"kvm_port = {kvm_port}\n"
    )
    tmp = CONFIG_PATH.with_suffix(".toml.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(CONFIG_PATH)


def get_hostname() -> str:
    return sanitize_label(socket.gethostname(), 48)


def get_lan_ip() -> str | None:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.168.1.1", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127.") and not ip.startswith("100."):
            return ip
    except OSError:
        pass
    try:
        out = subprocess.check_output(["ip", "-4", "-o", "addr", "show"], text=True, timeout=3)
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 4:
                iface = parts[1]
                ip = parts[3].split("/")[0]
                if iface not in ("lo", "tailscale0") and not iface.startswith(("docker", "br-", "veth")):
                    if valid_ip(ip) and not ip.startswith("127."):
                        return ip
    except Exception:
        pass
    return None


def get_tailscale_info() -> dict[str, Any]:
    installed = shutil.which("tailscale") is not None
    info: dict[str, Any] = {
        "installed": installed,
        "connected": False,
        "ip": None,
        "self_name": None,
        "peers": [],
    }
    if not installed:
        return info
    try:
        out = subprocess.check_output(["tailscale", "status", "--json"], text=True, timeout=3, stderr=subprocess.DEVNULL)
        data = json.loads(out)
        backend_state = data.get("BackendState", "")
        info["connected"] = backend_state == "Running"
        self_node = data.get("Self") or {}
        ts_ips = [ip for ip in (self_node.get("TailscaleIPs") or []) if valid_ip(ip)]
        if ts_ips:
            info["ip"] = ts_ips[0]
        info["self_name"] = sanitize_label((self_node.get("HostName") or "").split(".")[0])
        peers = []
        for peer in (data.get("Peer") or {}).values():
            if not peer.get("Online"):
                continue
            p_ips = [ip for ip in (peer.get("TailscaleIPs") or []) if valid_ip(ip)]
            if not p_ips:
                continue
            peers.append({
                "hostname": sanitize_label(peer.get("HostName") or "peer"),
                "tailscale_ip": p_ips[0],
                "os": sanitize_label(peer.get("OS") or ""),
            })
        info["peers"] = peers
    except Exception:
        pass
    return info


def get_fingerprint() -> str | None:
    if not LAN_MOUSE_CERT.exists():
        return None
    try:
        out = subprocess.check_output(
            ["openssl", "x509", "-in", str(LAN_MOUSE_CERT), "-noout", "-fingerprint", "-sha256"],
            text=True,
            timeout=3,
            stderr=subprocess.DEVNULL,
        )
        fp = out.strip().split("=", 1)[-1].strip().lower()
        return fp if valid_fingerprint(fp) else None
    except Exception:
        return None


def pairing_code(fp_a: str, fp_b: str) -> str:
    pair = "|".join(sorted([fp_a.lower(), fp_b.lower()]))
    digest = hashlib.sha256(pair.encode("utf-8")).digest()
    num = int.from_bytes(digest[:4], "big") % 1_000_000
    return f"{num // 1000:03d}-{num % 1000:03d}"


def authorized_fingerprints() -> dict[str, str]:
    cfg_file = LAN_MOUSE_DIR / "config.toml"
    if not cfg_file.exists():
        return {}
    try:
        import tomllib
        data = tomllib.loads(cfg_file.read_text(encoding="utf-8"))
        fps = data.get("authorized_fingerprints") or {}
        return {str(k).lower(): str(v) for k, v in fps.items() if valid_fingerprint(str(k))}
    except Exception:
        return {}


def clipboard_hmac(fp_a: str, fp_b: str, ts: int, text_sha256: str) -> str:
    key = "|".join(sorted([fp_a.lower(), fp_b.lower()])).encode("utf-8")
    msg = f"{ts}:{text_sha256}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def transfer_hmac(fp_a: str, fp_b: str, ts: int, kind: str, name: str, size: int) -> str:
    key = "|".join(sorted([fp_a.lower(), fp_b.lower()])).encode("utf-8")
    msg = f"file:{ts}:{kind}:{name}:{size}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def open_url_hmac(fp_a: str, fp_b: str, ts: int, url: str) -> str:
    key = "|".join(sorted([fp_a.lower(), fp_b.lower()])).encode("utf-8")
    url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()
    msg = f"url:{ts}:{url_hash}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def format_bytes(n: int) -> str:
    val = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024 or unit == "GB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024
    return f"{n} B"


def unique_dest_path(directory: Path, name: str, is_dir: bool = False) -> Path:
    candidate = directory / name
    if not candidate.exists():
        return candidate
    stem = name if is_dir else Path(name).stem
    suffix = "" if is_dir else Path(name).suffix
    idx = 2
    while True:
        alt = directory / f"{stem} ({idx}){suffix}"
        if not alt.exists():
            return alt
        idx += 1


def lan_mouse_clients() -> list[dict[str, Any]]:
    try:
        out = subprocess.check_output(["lan-mouse", "cli", "list"], text=True, timeout=3, stderr=subprocess.DEVNULL)
    except Exception:
        return []
    clients = []
    # id 0: omarchy:4242 (right) active: true, ips: {192.168.1.191, 100.104.141.118}
    pat = re.compile(
        r"^id\s+(\d+):\s+([^:\s]+):(\d+)\s+\((left|right|top|bottom)\)\s+active:\s+(true|false),\s+ips:\s+\{([^}]*)\}"
    )
    for line in out.splitlines():
        m = pat.match(line.strip())
        if not m:
            continue
        raw_ips = [x.strip() for x in m.group(6).split(",") if x.strip()]
        ips = [ip for ip in raw_ips if valid_ip(ip)]
        clients.append({
            "id": int(m.group(1)),
            "hostname": sanitize_label(m.group(2)),
            "port": int(m.group(3)),
            "edge": m.group(4),
            "active": m.group(5) == "true",
            "ips": ips,
        })
    return clients


def service_active(unit: str) -> bool:
    r = subprocess.run(
        ["systemctl", "--user", "is-active", unit],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=3,
    )
    return r.returncode == 0


def upsert_lan_mouse_client(
    hostname: str,
    edge: str,
    ips: list[str],
    fingerprint: str | None = None,
    port: int = KVM_PORT,
    activate: bool = True,
) -> dict[str, Any]:
    clean_host = sanitize_label(hostname)
    clean_ips = [ip for ip in dict.fromkeys(ips) if valid_ip(ip)]
    if edge not in VALID_EDGES:
        raise ValueError(f"Invalid edge: {edge}")
    if not clean_ips:
        raise ValueError("No valid IP addresses provided")

    if fingerprint and valid_fingerprint(fingerprint):
        subprocess.run(
            ["lan-mouse", "cli", "authorize-key", clean_host, fingerprint.lower()],
            check=True,
            timeout=5,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    existing = lan_mouse_clients()
    match = None
    for c in existing:
        if c["hostname"].lower() == clean_host.lower() or any(ip in c["ips"] for ip in clean_ips):
            match = c
            break

    if match is None:
        unpark = Path.home() / ".local" / "bin" / "omaleap-unpark"
        add_cmd = [
            "lan-mouse", "cli", "add-client",
            "--hostname", clean_host,
            "--port", str(port),
            "--ips", clean_ips[0],
        ]
        if unpark.exists():
            add_cmd.extend(["--enter-hook", str(unpark)])
        subprocess.run(
            add_cmd,
            check=True,
            timeout=5,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        updated = lan_mouse_clients()
        if not updated:
            raise RuntimeError("Failed to add client to lan-mouse")
        cid = updated[-1]["id"]
    else:
        cid = match["id"]
        subprocess.run(
            ["lan-mouse", "cli", "set-host", str(cid), clean_host],
            check=False,
            timeout=5,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            ["lan-mouse", "cli", "set-port", str(cid), str(port)],
            check=False,
            timeout=5,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    subprocess.run(
        ["lan-mouse", "cli", "set-position", str(cid), edge],
        check=True,
        timeout=5,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        ["lan-mouse", "cli", "set-ips", str(cid), *clean_ips],
        check=True,
        timeout=5,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if activate:
        subprocess.run(
            ["lan-mouse", "cli", "activate", str(cid)],
            check=True,
            timeout=5,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        subprocess.run(
            ["lan-mouse", "cli", "deactivate", str(cid)],
            check=False,
            timeout=5,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    subprocess.run(
        ["lan-mouse", "cli", "save-config"],
        check=True,
        timeout=5,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return {
        "id": cid,
        "hostname": clean_host,
        "edge": edge,
        "ips": clean_ips,
        "active": activate,
    }


def local_node_info() -> dict[str, Any]:
    cfg = load_config()
    ts = get_tailscale_info()
    return {
        "hostname": get_hostname(),
        "lan_ip": None if cfg["mode"] == "tailscale-only" else get_lan_ip(),
        "tailscale_ip": ts["ip"],
        "fingerprint": get_fingerprint(),
        "kvm_port": cfg["kvm_port"],
        "pair_port": cfg["pair_port"],
        "mode": cfg["mode"],
        "os": "omarchy",
        "version": VERSION,
    }
