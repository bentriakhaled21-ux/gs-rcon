# gs-rcon: one RCON client for Source, Minecraft and Rust servers

A single Python file, standard library only, that talks to the three RCON dialects game
servers actually use. No pip install, no dependencies, no plugin.

```
python3 gs-rcon.py --host 127.0.0.1 --port 28016 --pass secret --proto rustws "playerlist"
python3 gs-rcon.py --host 127.0.0.1 --port 25575 --pass secret --proto minecraft "list"
python3 gs-rcon.py --host 127.0.0.1 --port 27020 --pass secret --proto source "SaveWorld"
```

| `--proto` | Speaks | Used by |
| --- | --- | --- |
| `source` | Source RCON over TCP | ARK: Survival Ascended and Evolved, CS2, Rust with `+rcon.web 0` |
| `minecraft` | Minecraft Java RCON over TCP | Paper, Spigot and forks with `enable-rcon=true` |
| `rustws` | Rust's WebSocket RCON | Rust with `+rcon.web 1`, the default |

Exit codes are 0 ok, 1 authentication failed, 2 could not connect, 3 connected but no
answer, 4 bad arguments, so you can use it in a script without parsing text.

Python 3.8 or newer. MIT licensed, in `LICENSE`.

## Why this exists

Every admin task on a rented or self-hosted game server eventually needs one command
sent over RCON: save the world before a restart, list the players, broadcast a warning
before a wipe. Most RCON tools are a Windows application, a plugin, or a package with
dependencies. This is one file you can copy to any box that has Python.

The three dialects differ in ways that break naive clients: Source and Minecraft share
a packet layout but disagree on the auth reply, and Rust's WebSocket mode needs a
different handshake entirely. This handles all three behind one flag.

## Part of a larger kit

This client is the RCON half of the **Game Server Ops Kit**, which adds backups with
retention, a wipe that warns players in game chat first, a health check with exit codes,
safe updates, log rotation and a daily report, with an offline test suite:

- Ops Kit: https://gameservershub.com/resources/not-game-specific/scripts-configs/game-server-ops-kit-backups-wipes-health-checks-rcon
- Minecraft Server Kit: https://gameservershub.com/resources/minecraft/scripts-configs/minecraft-server-kit-check-tune-start-player-admin
- ARK Server Kit: https://gameservershub.com/resources/ark-survival-ascended/scripts-configs/ark-server-kit-ini-checker-rate-presets-rcon-admin
- Panel Server Kit: https://gameservershub.com/resources/not-game-specific/tools-utilities/panel-server-kit-health-check-power-backups
- All four in one download: https://gameservershub.com/resources/not-game-specific/tools-utilities/game-server-admin-bundle-4-kits-91-offline-tests

Docs for the kits, including install steps and the honest limits of what was tested, are
on the same site.

## Tested

The client is exercised against mock servers for all three dialects in the kit's offline
suite. It has not been tested against every game build; if a server answers with
something unexpected, open an issue with the packet it sent.
