#!/usr/bin/env bash
# Sets up VT.PR.WV on Linux: the Python packages (in .venv) and the media tools.
#
#   ./install.sh             everything
#   ./install.sh --no-tools  only the Python packages
#
# Needs Python 3.11 or newer. Nothing is installed system-wide and sudo is never run:
# Poetry goes into its own folder (.poetry), the packages into .venv, and the downloaded
# tools into linux-binaries. Tools that come from your distribution's packages are only
# checked, with the command to install the missing ones.
set -euo pipefail
cd "$(dirname "$0")"

TOOLS=1
for arg in "$@"; do
    case "$arg" in
        --no-tools) TOOLS=0 ;;
        -h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unknown option: $arg (see ./install.sh --help)"; exit 1 ;;
    esac
done

say()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
fail() { printf '\n\033[31m%s\033[0m\n' "$*" >&2; exit 1; }

# The command to install packages on this distribution, for the hints below.
pkg_hint() {
    if command -v apt-get >/dev/null 2>&1; then echo "sudo apt install $*"
    elif command -v dnf >/dev/null 2>&1; then echo "sudo dnf install $*"
    elif command -v pacman >/dev/null 2>&1; then echo "sudo pacman -S $*"
    elif command -v zypper >/dev/null 2>&1; then echo "sudo zypper install $*"
    else echo "install with your package manager: $*"
    fi
}

# ---- Python 3.11 or newer ----
say "Looking for Python 3.11 or newer"
PY=""
for cand in python3.15 python3.14 python3.13 python3.12 python3.11 python3 python; do
    if command -v "$cand" >/dev/null 2>&1 \
        && "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
        PY="$(command -v "$cand")"
        break
    fi
done
if [ -z "$PY" ]; then
    found="$(python3 --version 2>/dev/null || echo none)"
    if command -v apt-get >/dev/null 2>&1; then
        hint="$(pkg_hint python3.12 python3.12-venv)
(Ubuntu 22.04 and older don't have it: add the deadsnakes PPA first.)"
    elif command -v dnf >/dev/null 2>&1; then hint="$(pkg_hint python3.12)"
    elif command -v zypper >/dev/null 2>&1; then hint="$(pkg_hint python312)"
    else hint="$(pkg_hint python)"
    fi
    fail "No Python 3.11 or newer found (python3: $found).
Install it, for example: $hint
Then run ./install.sh again."
fi
echo "Using $PY ($("$PY" --version))"

# ---- Poetry, in its own folder ----
# Installing it with pip into the system Python is blocked on most distributions now
# ("externally-managed-environment"), so it gets a small environment of its own.
say "Setting up Poetry"
if [ ! -x .poetry/bin/poetry ]; then
    rm -rf .poetry
    if ! "$PY" -m venv .poetry; then
        rm -rf .poetry
        ver="$("$PY" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')"
        fail "Python's venv module is missing. Install it: $(pkg_hint "python$ver-venv")
Then run ./install.sh again."
    fi
fi
.poetry/bin/python -m pip install --quiet --upgrade pip poetry
POETRY=.poetry/bin/poetry
"$POETRY" --version

# ---- the Python packages, in .venv ----
say "Installing the Python packages (this takes a few minutes the first time)"
export POETRY_VIRTUALENVS_IN_PROJECT=true
"$POETRY" env use "$PY" >/dev/null
"$POETRY" install --only main

# ---- media tools ----
if [ "$TOOLS" = 1 ]; then
    say "Media tools"
    mkdir -p linux-binaries
    if [ "$(uname -m)" != "x86_64" ]; then
        echo "This is $(uname -m): the downloaded tools exist for x86_64 only. Put builds of"
        echo "N_m3u8DL-RE, packager, dovi_tool, hdr10plus_tool, mp4decrypt and deno for your"
        echo "system into linux-binaries yourself (see linux-binaries/README.md)."
    else
        # Same pinned versions and checksums as the Docker image (Dockerfile).
        gh=https://github.com
        tmp="$(mktemp -d)"
        trap 'rm -rf "$tmp"' EXIT
        get() {  # url file sha256
            if command -v curl >/dev/null 2>&1; then
                curl -fsSL --retry 3 -o "$tmp/$2" "$1"
            else
                wget -q -O "$tmp/$2" "$1"
            fi
            echo "$3  $tmp/$2" | sha256sum -c --quiet - || fail "Checksum of $2 is wrong - download it again."
        }
        need() { [ ! -x "linux-binaries/$1" ]; }
        pick() {  # archive-dir tool-name
            install -m 755 "$(find "$1" -type f -name "$2" | head -n 1)" "linux-binaries/$2"
            echo "  + $2"
        }
        if ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then
            fail "Neither curl nor wget is installed. $(pkg_hint curl)"
        fi
        if need N_m3u8DL-RE; then
            get $gh/nilaoda/N_m3u8DL-RE/releases/download/v0.6.0-beta/N_m3u8DL-RE_v0.6.0-beta_linux-x64_20260629.tar.gz re.tar.gz \
                2ebcd450594a08c0de0bcd502a80c5d3f89a702a0fa6604199527bb8d6eee4db
            mkdir -p "$tmp/re" && tar -xzf "$tmp/re.tar.gz" -C "$tmp/re" && pick "$tmp/re" N_m3u8DL-RE
        fi
        if need packager; then
            get $gh/shaka-project/shaka-packager/releases/download/v3.9.3/packager-linux-x64 packager \
                7a3cf35ad146fd7810b4ededab363c8a3e6121d1b2c8391f53863126186f9ee6
            install -m 755 "$tmp/packager" linux-binaries/packager && echo "  + packager"
        fi
        if need dovi_tool; then
            get $gh/quietvoid/dovi_tool/releases/download/2.3.4/dovi_tool-2.3.4-x86_64-unknown-linux-musl.tar.gz dovi.tar.gz \
                1844258e13c26607b32224bf1fa82b595d3b35949f5467405fda560daad32b3f
            mkdir -p "$tmp/dovi" && tar -xzf "$tmp/dovi.tar.gz" -C "$tmp/dovi" && pick "$tmp/dovi" dovi_tool
        fi
        if need hdr10plus_tool; then
            get $gh/quietvoid/hdr10plus_tool/releases/download/1.7.2/hdr10plus_tool-1.7.2-x86_64-unknown-linux-musl.tar.gz hdr.tar.gz \
                06385f37a639d61ba21d4be3150c863846933bc3b58110e094d8fc8f1c2249f2
            mkdir -p "$tmp/hdr" && tar -xzf "$tmp/hdr.tar.gz" -C "$tmp/hdr" && pick "$tmp/hdr" hdr10plus_tool
        fi
        if need deno; then
            get $gh/denoland/deno/releases/download/v2.9.8/deno-x86_64-unknown-linux-gnu.zip deno.zip \
                e890975bc2549807bbcc0b584ffafda72cc7c93349dd99c80483dd784f6c4609
            "$PY" -m zipfile -e "$tmp/deno.zip" "$tmp/deno" && pick "$tmp/deno" deno
        fi
        if need yt-dlp; then
            get $gh/yt-dlp/yt-dlp/releases/download/2026.11.23/yt-dlp_linux yt-dlp \
                249ddb058234276bc449b9cd9492aad9f133bda5923c61a9e39983ae114ef17d
            install -m 755 "$tmp/yt-dlp" linux-binaries/yt-dlp && echo "  + yt-dlp"
        fi
        if need mp4decrypt || need mp4dump; then
            get https://www.bok.net/Bento4/binaries/Bento4-SDK-1-6-0-641.x86_64-unknown-linux.zip bento4.zip \
                d48dc6b164941212e5614237b4d9aeff81d4d111ee8b1508892764078a0870e8
            "$PY" -m zipfile -e "$tmp/bento4.zip" "$tmp/bento4"
            pick "$tmp/bento4" mp4decrypt
            pick "$tmp/bento4" mp4dump
        fi
        echo "Downloaded tools are in linux-binaries."
        echo "Hybrid+ (AV1) also needs dovi_tool-unstable and hdr10plus_tool-unstable, which have"
        echo "no ready builds: put them into linux-binaries yourself, or use Docker (DOCKER.md)."
    fi

    # From the distribution's packages: only checked.
    missing=()
    command -v ffmpeg   >/dev/null 2>&1 || missing+=(ffmpeg)
    command -v mkvmerge >/dev/null 2>&1 || missing+=(mkvtoolnix)
    command -v aria2c   >/dev/null 2>&1 || missing+=(aria2)
    if ! ldconfig -p 2>/dev/null | grep -q libmediainfo; then
        if command -v apt-get >/dev/null 2>&1; then missing+=(libmediainfo0v5)
        else missing+=(libmediainfo); fi
    fi
    if [ ${#missing[@]} -gt 0 ]; then
        printf '\n\033[33mStill missing from your system: %s\033[0m\n' "${missing[*]}"
        echo "Install them with: $(pkg_hint "${missing[@]}")"
    else
        echo "ffmpeg, mkvtoolnix, aria2 and MediaInfo are installed."
    fi
fi

say "Done. Start the web UI with ./run_webui.sh"
