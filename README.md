# VT.PR.WV

A command line downloader with a web interface for streaming media you have legitimate access
to. Pick a title, check what is available, queue it, and follow the download in your browser.
It runs on Windows, Linux and in Docker.

> **No services, keys or devices are included.** This repository holds the program and its
> web UI only. Decryption devices, cookies, logins and
> key vaults are yours to provide and stay on your computer.

## What it does

**Web UI** (default address `http://127.0.0.1:8787`)

| Tab                          |                                                                                                                                                                      |
| ---------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Download**           | Enter a link or ID, choose codec, range, quality, languages and episodes, and see the exact command before it runs.                                                  |
| **Availability check** | Asks the service what a title offers (codecs, HDR ranges, audio and subtitle languages) before you download anything. One request covers the combined Hybrid+ check. |
| **Queue / Console**    | Downloads run one after another with live progress per track, a log you can save, pause, stop and retry buttons, and an *Abort download* button for a running job. |
| **Discover**           | Browse what is new or popular on your services (JustWatch), search, filter free / subscription / rent, and send a title to the Download page.                        |
| **Credentials**        | Logins, cookie files and an optional VPN (a country switch per download).                                                                                            |
| **Settings**           | Everything in `vinetrimmer.yml`: downloaders, devices, vaults, file names, subtitles, fonts, profiles.                                                             |
| **Services**           | What each service needs, and adding or replacing a service script.                                                                                                   |
| **Update**             | Program updates from GitHub and service script / library updates from your script server.                                                                            |

**Downloader**

- Video, audio and subtitle tracks are downloaded in parallel, decrypted and muxed with the
  tools you already know (`aria2c`, `N_m3u8DL-RE`, `ffmpeg`, `mkvmerge`, Shaka Packager).
- Hybrid and Hybrid+ output (HDR10 / HDR10+ combined with a Dolby Vision layer).
- Subtitles: conversion, ASS styling, font attachments.
- Several key vault types (local SQLite, HTTP, MySQL) that you configure yourself.
- An external HTTP API for your own scripts or bots, see [API.md](API.md).
- Runs as a Docker container, see [DOCKER.md](DOCKER.md).

## Install

You need Python 3.11 or newer.

**Windows**

1. Install [Python](https://www.python.org/downloads/) (tick *Add python to PATH*) and the
   [Visual C++ Redistributable](https://aka.ms/vs/17/release/vc_redist.x64.exe).
2. Run `install.bat`.
3. Start the web UI with `run_webui.bat`.

**Linux / macOS**

```bash
./install.sh        # Python packages, media tools, and a list of system packages still missing
./run_webui.sh
```

**Docker**

```bash
docker compose up -d --build
```

Then open [http://127.0.0.1:8787](http://127.0.0.1:8787). Details in [DOCKER.md](DOCKER.md).

## Command line

```bash
poetry run vt dl -h                         # all options
poetry run vt dl ServiceName -h             # options of one service
poetry run vt dl -al en -sl en -w S01E01 ServiceName "<link or id>"
```

Common options: `-v` codec, `-r` range, `-q` quality, `-al` / `-sl` audio and subtitle
languages, `-w` wanted episodes (`S01`, `S01E05`, `S01-S03`), `--proxy` country.

## Service scripts

Service scripts are not on GitHub. They, and the libraries they import, are served by a small
**script server** that you host (see [script-server/README.md](script-server/README.md)). The
web UI's **Update** tab, *Service scripts*, compares your files with the server:

- a file that is not on your computer shows as **missing** with a *Download* button,
- a file that changed on the server shows as **update**,
- *Install update* backs up what is there, installs the new files and takes them back if
  vinetrimmer can no longer start.

Libraries are installed before the scripts that use them. If the server cannot be reached,
nothing changes and the files you have keep working.

## Configuration

Copy `vinetrimmer/vinetrimmer-template.yml` to `vinetrimmer/vinetrimmer.yml`, or let the web
UI create it. Logins, API keys and vault passwords belong in that file only. It is ignored by
git, so check that nothing personal ends up in a commit.

Devices go in `vinetrimmer/devices`, cookie files (Netscape format, `<profile>.txt`) in
`vinetrimmer/cookies/<ServiceName>/` (create the folder if it is not there).

## Updating

The **Update** tab installs new releases from GitHub, keeps a backup of what it replaced and
refuses a release that needs new Python packages (run `poetry install`, or rebuild the Docker
image, for those). See [CHANGELOG.md](CHANGELOG.md) for what changed.

## Responsibility

This is a tool. What you download, from where, and with which accounts is your responsibility:
use it only for content you are entitled to access and keep for personal use, and respect the
terms of the services and the law where you live. The authors do not provide accounts, keys,
devices or content, and are not responsible for how the software is used.
