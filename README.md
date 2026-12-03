# OmaLeap

Native Wayland/Hyprland software KVM ("Universal Control") for **Omarchy** — glide your cursor off any monitor edge to control another Omarchy desktop or laptop with full keyboard, mouse, and two-way clipboard sharing.

- **Zero portal popups, zero root:** Uses `lan-mouse` with Hyprland's native `layer-shell` capture and `wlroots` virtual pointer/keyboard emulation over DTLS-encrypted UDP.
- **LAN-first, Tailscale security option:** Zero-config LAN discovery + 1-click pairing out of the box (6-digit verification code + native Allow/Decline dialog). Flip **Tailscale only** to drop LAN discovery and restrict all traffic strictly to `tailscale0` — or let `omaleap setup-tailscale` install and walk you through Tailscale setup.
- **Two-way clipboard sync:** HMAC-SHA256 authenticated with the mutually authorized DTLS fingerprints, echo-loop safe, and automatically skips password-manager entries (`x-kde-passwordManagerHint`).
- **One-click file & folder sending (Nautilus + CLI):** Right-click any file or folder in Nautilus → **Send to `<host>` (OmaLeap)** (or `omaleap send <path>`) to stream straight to `~/Downloads/` on any paired Omarchy machine — HMAC-SHA256 authenticated, zero receiver app to open, clickable toast on arrival.
- **Screensaver-friendly:** `omaleap-unpark` nudges the parked cursor 10 px off the 1 px capture strip on leave so `omarchy-screensaver` never gets interrupted.
- **AI-first & CLI-first:** Every action lives in `omaleap` with `--json` output and plain TOML config. The Quickshell bar widget (`kewk.omaleap`) is a thin themed UI over the exact same CLI.

## Installation

On each Omarchy machine:

```bash
omarchy plugin add https://github.com/KewkLW/omaleap.git --enable
```

Then click the **OmaLeap** (`󰍺`) icon in your top bar and click **Set up OmaLeap...** (or run in a terminal):

```bash
~/.config/omarchy/plugins/kewk.omaleap/bin/omaleap setup
```

`omaleap setup` installs `lan-mouse` from Arch `extra`, opens UFW ports `4242/udp` + `4243/tcp,udp` on LAN & Tailscale (if UFW is active), installs `~/.local/bin/omaleap*` launchers that run the plugin folder's code, and enables `lan-mouse.service` + `omaleapd.service`.

Because the launchers and the `omaleapd` service run the code in the plugin folder, a plugin update applies without the widget: `omaleapd` notices its code changed on disk, refuses pairing requests, and exits so systemd restarts it on the new code (within about 5 s). The `omaleap` CLI also checks the launchers and units on every command and restarts `omaleapd` if it is still on older code; `omaleap pair` refuses to run until that has succeeded. Installs from earlier builds, which copied the code into `~/.local/bin`, are switched to launchers the first time the plugin's CLI or widget runs. Pairing uses protocol v4, so a machine on an older build fails the handshake before anyone is prompted and before anything is saved.

## Bar Widget

- **Left-click (`󰍺`):** Open popup card (Active/Paused toggle, Linked machines & edge cycler, Scan/Link nearby machines, Clipboard sync toggle, Tailscale-only security toggle).
- **Right-click:** Instant pause/resume (great when gaming).
- **Emergency release combo:** `LeftCtrl + LeftShift + LeftSuper + LeftAlt`.

## CLI Usage (Human & AI)

```bash
omaleap status --json                    # Services, mode, Tailscale, linked clients
omaleap discover --json                  # Scan LAN & Tailscale for nearby Omarchy machines
omaleap pair <host-or-ip> --edge right   # Send link request; compare the code, confirm here (type yes) and Allow on the target
omaleap edge <host-or-id> left           # Move linked machine to another edge
omaleap send <path>... [--to <host>]     # Send file(s) or folder(s) straight to ~/Downloads
omaleap pause | resume | toggle          # Instant pause/resume
omaleap clipboard on | off               # Toggle two-way clipboard sync
omaleap mode lan | tailscale-only        # Switch between LAN and Tailscale-only security
omaleap setup-tailscale --tailscale-only # Install Tailscale & walk through account login
omaleap unpair <host-or-id>              # Remove a linked machine
omaleap restart                          # Restart lan-mouse and omaleapd
```

## Removal

```bash
systemctl --user disable --now omaleapd.service lan-mouse.service
rm -f ~/.config/systemd/user/omaleapd.service ~/.config/systemd/user/lan-mouse.service
rm -f ~/.local/bin/omaleap ~/.local/bin/omaleapd ~/.local/bin/omaleap-unpark ~/.local/bin/omaleap_lib.py
omarchy plugin remove kewk.omaleap
```

## License

MIT
