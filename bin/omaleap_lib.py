#!/usr/bin/env python3
"""omaleap shared helpers."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
from pathlib import Path
from typing import Any

CONFIG_DIR = Path.home() / ".config" / "omaleap"
CONFIG_PATH = CONFIG_DIR / "config.toml"
SECRETS_PATH = CONFIG_DIR / "secrets.json"
LAN_MOUSE_DIR = Path.home() / ".config" / "lan-mouse"
LAN_MOUSE_CERT = LAN_MOUSE_DIR / "lan-mouse.pem"
RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "omaleap"
PENDING_PATH = RUNTIME_DIR / "pending.json"
# Where `omaleap setup` installs the code, and which code it installed. A plugin
# update only replaces the plugin folder, so the CLI re-syncs these copies and
# restarts omaleapd (see sync_install in bin/omaleap), and omaleapd refuses to
# pair while the plugin folder holds different code than it is running.
INSTALL_BIN = Path.home() / ".local" / "bin"
INSTALL_STATE_PATH = CONFIG_DIR / "install.json"
DAEMON_CODE_ID_PATH = RUNTIME_DIR / "daemon-code-id"
CODE_FILES = ("omaleap", "omaleapd", "omaleap-unpark", "omaleap_lib.py")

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
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
NONCE_RE = re.compile(r"^[0-9a-f]{16,64}$")
HOST_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

_X25519_P = (1 << 255) - 19
_X25519_A24 = 121665
_X25519_BASE = (9).to_bytes(32, "little")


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


def code_id(bin_dir: Path) -> str | None:
    """SHA-256 over the OmaLeap code files in bin_dir, or None if any is missing."""
    h = hashlib.sha256()
    for name in CODE_FILES:
        try:
            data = (bin_dir / name).read_bytes()
        except OSError:
            return None
        h.update(name.encode() + b"\0" + str(len(data)).encode() + b"\0" + data)
    return h.hexdigest()


def read_install_state() -> dict[str, Any]:
    try:
        data = json.loads(INSTALL_STATE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_install_state(plugin_root: Path, cid: str) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = INSTALL_STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps({"plugin_root": str(plugin_root), "code_id": cid}, indent=2), encoding="utf-8")
    tmp.replace(INSTALL_STATE_PATH)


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


def valid_hex64(value: str) -> bool:
    return bool(HEX64_RE.match((value or "").strip().lower()))


def valid_nonce(value: str) -> bool:
    return bool(NONCE_RE.match((value or "").strip().lower()))


def generate_nonce() -> str:
    return secrets.token_hex(16)


def _x25519_cswap(swap: int, x2: int, x3: int) -> tuple[int, int]:
    dummy = swap * (x2 ^ x3)
    return x2 ^ dummy, x3 ^ dummy


def x25519(k_bytes: bytes, u_bytes: bytes) -> bytes:
    """RFC 7748 X25519 scalar multiplication (pure Python stdlib)."""
    if len(k_bytes) != 32 or len(u_bytes) != 32:
        raise ValueError("X25519 inputs must be 32 bytes")
    k = bytearray(k_bytes)
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    k_int = int.from_bytes(k, "little")
    u = int.from_bytes(u_bytes, "little") & ((1 << 255) - 1)
    x1, x2, z2, x3, z3 = u, 1, 0, u, 1
    swap = 0
    for t in range(254, -1, -1):
        kt = (k_int >> t) & 1
        swap ^= kt
        x2, x3 = _x25519_cswap(swap, x2, x3)
        z2, z3 = _x25519_cswap(swap, z2, z3)
        swap = kt
        a = (x2 + z2) % _X25519_P
        aa = (a * a) % _X25519_P
        b = (x2 - z2) % _X25519_P
        bb = (b * b) % _X25519_P
        e = (aa - bb) % _X25519_P
        c = (x3 + z3) % _X25519_P
        d = (x3 - z3) % _X25519_P
        da = (d * a) % _X25519_P
        cb = (c * b) % _X25519_P
        x3 = pow(da + cb, 2, _X25519_P)
        z3 = (x1 * pow(da - cb, 2, _X25519_P)) % _X25519_P
        x2 = (aa * bb) % _X25519_P
        z2 = (e * (aa + _X25519_A24 * e)) % _X25519_P
    x2, x3 = _x25519_cswap(swap, x2, x3)
    z2, z3 = _x25519_cswap(swap, z2, z3)
    return ((x2 * pow(z2, _X25519_P - 2, _X25519_P)) % _X25519_P).to_bytes(32, "little")


def x25519_keypair() -> tuple[bytes, bytes]:
    priv = secrets.token_bytes(32)
    pub = x25519(priv, _X25519_BASE)
    return priv, pub


def pair_commit(dh_pub_hex: str, nonce_hex: str) -> str:
    if not valid_hex64(dh_pub_hex) or not valid_nonce(nonce_hex):
        raise ValueError("Invalid key or nonce for pairing commitment")
    msg = f"omaleap-pair-commit-v3|{dh_pub_hex.lower()}|{nonce_hex.lower()}".encode("utf-8")
    return hashlib.sha256(msg).hexdigest()


def derive_peer_secret(
    priv_bytes: bytes,
    peer_pub_hex: str,
    fp_a: str,
    fp_b: str,
    req_pub_hex: str,
    resp_pub_hex: str,
    req_nonce: str,
    resp_nonce: str,
) -> str:
    for val in (peer_pub_hex, req_pub_hex, resp_pub_hex):
        if not valid_hex64(val):
            raise ValueError("Invalid ephemeral public key")
    for val in (req_nonce, resp_nonce):
        if not valid_nonce(val):
            raise ValueError("Invalid pairing nonce")
    shared = x25519(priv_bytes, bytes.fromhex(peer_pub_hex))
    if shared == b"\x00" * 32:
        raise ValueError("Low-order X25519 public key")
    pair = "|".join(sorted([fp_a.lower(), fp_b.lower()]))
    transcript = f"{pair}|{req_pub_hex.lower()}|{resp_pub_hex.lower()}|{req_nonce.lower()}|{resp_nonce.lower()}".encode("utf-8")
    return hashlib.sha256(b"omaleap-peer-secret-v3|" + shared + b"|" + transcript).hexdigest()


def load_peer_secrets() -> dict[str, str]:
    if not SECRETS_PATH.exists():
        return {}
    try:
        data = json.loads(SECRETS_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        return {
            str(k).lower(): str(v).lower()
            for k, v in data.items()
            if valid_fingerprint(str(k)) and valid_hex64(str(v))
        }
    except Exception:
        return {}


def save_peer_secrets(secret_map: dict[str, str]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(CONFIG_DIR, 0o700)
    tmp = SECRETS_PATH.with_suffix(".json.tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(secret_map, f, indent=2, sort_keys=True)
            f.write("\n")
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    os.chmod(tmp, 0o600)
    tmp.replace(SECRETS_PATH)


def get_peer_secret(peer_fp: str) -> str | None:
    return load_peer_secrets().get((peer_fp or "").strip().lower())


def set_peer_secret(peer_fp: str, secret_hex: str) -> None:
    fp = (peer_fp or "").strip().lower()
    sec = (secret_hex or "").strip().lower()
    if not valid_fingerprint(fp) or not valid_hex64(sec):
        raise ValueError("Invalid peer fingerprint or secret")
    data = load_peer_secrets()
    data[fp] = sec
    save_peer_secrets(data)


def delete_peer_secret(peer_fp: str) -> None:
    fp = (peer_fp or "").strip().lower()
    if not fp:
        return
    data = load_peer_secrets()
    if fp in data:
        del data[fp]
        save_peer_secrets(data)


def pairing_code(
    peer_secret_hex: str,
    fp_a: str,
    fp_b: str,
    req_pub_hex: str,
    resp_pub_hex: str,
) -> str:
    pair = "|".join(sorted([fp_a.lower(), fp_b.lower()]))
    msg = f"omaleap-pair-sas-v3|{pair}|{req_pub_hex.lower()}|{resp_pub_hex.lower()}".encode("utf-8")
    digest = hmac.new(bytes.fromhex(peer_secret_hex), msg, hashlib.sha256).digest()
    num = int.from_bytes(digest[:4], "big") % 1_000_000
    return f"{num // 1000:03d}-{num % 1000:03d}"


# The -v4 labels mark the pairing protocol where both machines confirm the code and
# the responder saves trust only on /pair-commit. A peer on an older protocol fails
# the request MAC before anyone is prompted and before anything is saved.
def pair_request_mac(
    peer_secret_hex: str,
    pair_id: str,
    req_fp: str,
    resp_fp: str,
    req_pub_hex: str,
    resp_pub_hex: str,
    edge: str,
) -> str:
    msg = (
        f"pair-req-v4|{pair_id.lower()}|{req_fp.lower()}|{resp_fp.lower()}|"
        f"{req_pub_hex.lower()}|{resp_pub_hex.lower()}|{edge}"
    )
    return _hmac_v2(peer_secret_hex, msg)


def pair_commit_mac(
    peer_secret_hex: str,
    pair_id: str,
    req_fp: str,
    resp_fp: str,
    req_pub_hex: str,
    resp_pub_hex: str,
) -> str:
    """Sent by the initiator after its person confirmed the code; the responder saves trust only on this."""
    msg = (
        f"pair-commit-v1|{pair_id.lower()}|{req_fp.lower()}|{resp_fp.lower()}|"
        f"{req_pub_hex.lower()}|{resp_pub_hex.lower()}"
    )
    return _hmac_v2(peer_secret_hex, msg)


def pair_response_mac(
    peer_secret_hex: str,
    pair_id: str,
    resp_fp: str,
    req_fp: str,
    req_pub_hex: str,
    resp_pub_hex: str,
    hostname: str,
    lan_ip: str,
    tailscale_ip: str,
    edge: str,
) -> str:
    msg = (
        f"pair-resp-v4|{pair_id.lower()}|{resp_fp.lower()}|{req_fp.lower()}|"
        f"{req_pub_hex.lower()}|{resp_pub_hex.lower()}|"
        f"{hostname}|{lan_ip}|{tailscale_ip}|{edge}"
    )
    return _hmac_v2(peer_secret_hex, msg)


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


def _hmac_v2(secret_hex: str, msg: str) -> str:
    key = bytes.fromhex(secret_hex)
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).hexdigest()


def clipboard_hmac(
    secret_hex: str,
    sender_fp: str,
    receiver_fp: str,
    ts: int,
    nonce: str,
    text_sha256: str,
) -> str:
    msg = f"v2:clip:{sender_fp.lower()}:{receiver_fp.lower()}:{ts}:{nonce.lower()}:{text_sha256.lower()}"
    return _hmac_v2(secret_hex, msg)


def transfer_hmac(
    secret_hex: str,
    sender_fp: str,
    receiver_fp: str,
    ts: int,
    nonce: str,
    kind: str,
    name: str,
    size: int,
    payload_sha256: str,
) -> str:
    msg = (
        f"v2:file:{sender_fp.lower()}:{receiver_fp.lower()}:{ts}:{nonce.lower()}:"
        f"{kind}:{name}:{size}:{payload_sha256.lower()}"
    )
    return _hmac_v2(secret_hex, msg)


def open_url_hmac(
    secret_hex: str,
    sender_fp: str,
    receiver_fp: str,
    ts: int,
    nonce: str,
    url: str,
) -> str:
    url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()
    msg = f"v2:url:{sender_fp.lower()}:{receiver_fp.lower()}:{ts}:{nonce.lower()}:{url_hash}"
    return _hmac_v2(secret_hex, msg)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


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
