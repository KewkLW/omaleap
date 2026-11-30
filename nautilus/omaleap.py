"""Nautilus right-click extension for OmaLeap: send files & folders straight to linked Omarchy machines."""

from __future__ import annotations

import shutil
import tomllib
from pathlib import Path

from gi import require_version

require_version("Nautilus", "4.1")

from gi.repository import Gio, GObject, Nautilus  # noqa: E402

LAN_MOUSE_CONFIG = Path.home() / ".config" / "lan-mouse" / "config.toml"


class SendViaOmaLeapAction(GObject.GObject, Nautilus.MenuProvider):
    def _omaleap_bin(self) -> str | None:
        found = shutil.which("omaleap")
        if found:
            return found
        fallback = Path.home() / ".config" / "omarchy" / "plugins" / "kewk.omaleap" / "bin" / "omaleap"
        if fallback.exists():
            return str(fallback)
        return None

    def _linked_hosts(self) -> list[str]:
        if not LAN_MOUSE_CONFIG.exists():
            return []
        try:
            data = tomllib.loads(LAN_MOUSE_CONFIG.read_text(encoding="utf-8"))
        except Exception:
            return []
        hosts: list[str] = []
        for client in data.get("clients") or []:
            h = str(client.get("hostname") or "").strip()
            if h and h not in hosts:
                hosts.append(h)
        return hosts

    def _selected_paths(self, files) -> list[str]:
        paths: list[str] = []
        for f in files:
            loc = f.get_location()
            if not loc:
                continue
            p = loc.get_path()
            if p and p not in paths:
                paths.append(p)
        return paths

    def _on_activate(self, _menu, host: str, paths: list[str]) -> None:
        cli = self._omaleap_bin()
        if not cli:
            return
        cmd = [cli, "send", "--notify", "--to", host, *paths]
        Gio.Subprocess.new(cmd, Gio.SubprocessFlags.NONE)

    def get_file_items(self, *args):
        files = args[0] if len(args) == 1 else args[1]
        paths = self._selected_paths(files)
        if not paths or not self._omaleap_bin():
            return []

        hosts = self._linked_hosts()
        if not hosts:
            return []

        if len(hosts) == 1:
            host = hosts[0]
            item = Nautilus.MenuItem(
                name="OmaLeapNautilus::send_single",
                label=f"Send to {host} (OmaLeap)",
                icon="network-transmit-symbolic",
            )
            item.connect("activate", self._on_activate, host, paths)
            return [item]

        top = Nautilus.MenuItem(
            name="OmaLeapNautilus::send_menu",
            label="Send via OmaLeap",
            icon="network-transmit-symbolic",
        )
        submenu = Nautilus.Menu()
        top.set_submenu(submenu)
        for idx, host in enumerate(hosts):
            sub_item = Nautilus.MenuItem(
                name=f"OmaLeapNautilus::send_{idx}",
                label=host,
                icon="computer-symbolic",
            )
            sub_item.connect("activate", self._on_activate, host, paths)
            submenu.append_item(sub_item)
        return [top]
