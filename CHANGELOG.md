# Changelog

## V1.0.9
- **Retry of a range no longer skips episodes.** When a run got no tracks for an episode and went on to the next one, the automatic retry started at the last episode it reached, so `-w S02E02-S02E03` became `-w S02E03-S02E03` and S02E02 was never downloaded. A retry now starts at the first episode that came back without tracks
- Phone: long track names in the progress panel (the size is at the end) wrap onto two lines instead of ending in "..."
- **Libraries come from the script server.** Code that services import (folders below `vinetrimmer/utils/` and `vinetrimmer/vendor/`) is no longer part of this repository. The script server stores and serves such folders like any other file, with no code of its own per library: upload the folder as a zip, and every install lists its files on the Update tab, *Service scripts*, as **missing** (with a *Download* button) or **update**. Libraries are installed before the scripts that use them, a damaged or invalid file changes nothing, and replaced files are kept in the web UI's `lib_backups` folder. Docker keeps downloaded libraries in `docker-data/libs` and puts them back at every start. Folders that belong to the program itself are never replaced from a server
- The README, the quick start, the API documentation and the config template no longer name services. The template holds no logins, keys or vault addresses
- Download page: an **Abort download** button stops a running job
- Availability check: Hybrid+ is checked with one request instead of two, and falls back to the separate checks if that one lists nothing
- Discover: *Choose what to check* only fills in the link or ID, so you pick what to check before it starts. A "Free with ads" pill shows on free titles
- A download that fails on one track now ends at once with exit code 1 and stops the other downloaders it started, instead of running on until they finish
- Update tab: when installing is blocked (a download is running) the page says why in plain text, not only in a tooltip
- Key vaults over MySQL time out instead of waiting forever on a connection that went away
- The Docker image installs a current `mkvmerge` from the MKVToolNix repository
- Docker: the image now carries a current `ffmpeg` and `ffprobe` (pinned, checksummed) instead of Debian's 5.1. 5.1 wrote a broken raw HEVC stream for some services' files, so Hybrid downloads came out full of artefacts (frames without their references). Needs one `docker compose up -d --build`; episodes downloaded with Hybrid before need downloading again

## V1.0.7.8
- `install.bat` works when Windows can't find the `poetry` command (e.g. Python from the install manager), and stops with a clear message when something fails. `run_webui.bat` and `help.bat` work then too
- HDR video tracks whose manifest marks HDR in an `EssentialProperty` (some services do this) are no longer shown as SDR
- New `install.sh` for Linux: installs the Python packages (Poetry in its own folder, so no "externally-managed-environment" error), downloads the media tools into `linux-binaries` (x86_64), and says which system packages (ffmpeg, mkvtoolnix, aria2, MediaInfo) are still missing
- Update tab: new "Service scripts" tab. Service scripts now update from your own script server (new `script-server/`, a small Docker container) instead of being copied by hand. Only scripts that differ are downloaded; the old one is backed up and a script vinetrimmer can't start with is taken back. With the server's admin token, scripts changed on one computer can be sent to the server from there, and every other machine gets them. The Update tab's dot also shows for script updates. Helper files a service imports (named `_<service>_<what>.py`, e.g. `_servicename_extra.py`) go through the server too and are listed under their service

## V1.0.7.7
- The `scripts` folder is no longer needed to install. subby (subtitles) and pyplayready (PlayReady) now install by themselves with `poetry install` / `install.bat`, so a fresh download from GitHub works. Run `poetry install` after updating
- subby is updated to 0.5.0 (works with Python 3.15). Subtitles come out the same as before
- pyplayready is updated to 0.8.5, and with it cryptography to 45 and requests to 2.34
- Docker: the image no longer needs `scripts`. Needs one `docker compose up -d --build`

## V1.0.7.6
- Python 3.14 and 3.15 work. lxml, cffi and a few other packages are updated, because their old versions had nothing ready-made for the new Python and failed to install. Run `poetry install` after updating

## V1.0.7.4
- Queue and Console: a "Movie" or "Show" badge on every download (known once it reaches its first title, or right away when episodes were picked)
- Console: "Start Queue" and "Pause after current" at the top, always there (like on the Queue tab), with how many downloads wait
- Console: a running movie has "Pause queue after this movie" (shows keep "Stop after this episode"), and "Keep going" takes it back
- Queue and Console: every download that isn't running has a "Remove" button. It also removes the failed tries before it, so a download that was retried many times disappears in one go. Downloaded files are not touched
- Queue: "Clear Finished" now only removes downloads that are done. The new "Clear Failed & Cancelled" removes the failed and cancelled ones
- Queue: movies no longer get a "Pin" button
- Queue: "Edit" on a waiting, failed or cancelled download. Change the VPN (or own connection), codec, range, quality, episodes and audio/subtitle languages, with the new command shown before saving. A failed one's Retry then uses the new settings
- Settings → Key vaults: "Add keys" saves keys you got elsewhere (KID:KEY, one per line) into a saved vault for a service, with the title ID. Downloads then find them there. A KID that already has a different key is left alone

## V1.0.7.3
- Downloads that got no tracks at all (e.g. a "Blacklisted IP Address" answer through the VPN) now end as "failed" instead of "done". A show where only some episodes are skipped still ends as "done"
- VPN: when the service blocks the VPN/proxy server, the download is tried again right away with another server of the same country (up to 3 servers, with or without auto retry). Needs the updated `vinetrimmer/services/BaseService.py` (NordVPN and SurfShark)

## V1.0.7.2

- 4K: the availability check, its PlayReady choice and the External API always add `-drm playready` where 4K needs it. A service script that now uses Widevine by default would otherwise have kept a 4K download on Widevine
- Download page: the check's choices change the command right away. "H.265" sets `-v h265`, "H.264 only" sets `-v h264`, and a service's max quality can set `-drm`. A check result without the codec or range in the command (an AV1 left over from an earlier check, say) switches to what the title has
- `-v h264` and `-r sdr` can be chosen as such. Before, picking them left the field empty, so a different default in `vinetrimmer.yml` (such as `vcodec: av1`) still won
- Availability check (experimental): all options, the service's own too, are on one "Download settings" panel with tabs. Each tab shows how many of its options are set, and on/off options are switches
- Availability check: when it fails, "Show error log" shows the whole output and "Download log" saves it as a text file to send to someone who helps you
- Console: a failed download has "Show error log" (the end of the log, right under the title) and every download has "Download log". Saved logs leave out emails, passwords in proxy addresses, your user folder and anything you typed into a prompt
- Console: the one-line CLI under the title is gone by default (can be turned back on in Settings → Web UI)
- Console: a "Start Queue" button at the top while the queue is paused with downloads waiting
- Console: when a download asks for something (OTP, PIN, token, y/n), the answer box shows the question and lights up. New setting in Settings → Web UI: answer box "Always shown" (as before) or "Only when a download asks for something", which saves room on phones

## V1.0.7.1

- Settings → Folders: "Clean temp folder" refuses a temp folder that is or contains your downloads, the program, your personal data, your home folder or a whole drive, and its question names the folder, how many items it holds and their size
- Console: when the download is done, progress bars for decrypting, Hybrid / Hybrid+ and muxing take over
- Docker: Hybrid+ works. The image now builds `dovi_tool-unstable`, the AV1 version of `dovi_tool`; before, the normal one was used and failed. Needs one `docker compose up -d --build`
- Hybrid+ only uses `dovi_tool-unstable` for AV1, and says right away if it's missing
- Hybrid never reuses working files an earlier run left in `temp`. Before, the next run could take the video of another title from there
- A failed Hybrid removes its working files and the Dolby Vision download, which could make the next download of that title fail

## V1.0.7

- Credentials tab: saved logins and cookie files can be removed
- Console: the log stream asks proxies (Nginx, Cloudflare) not to hold it back, and a quiet job no longer loses its connection
- Progress bars work for services whose files N_m3u8DL-RE hands to aria2c
- Linux and Docker: progress of single-file downloads moves while they run, not only at the end
- Hybrid+ downloads the Dolby Vision track again: with codec AV1 (the only choice in the web UI) it was filtered out and only HDR10+ was downloaded
- `BaseService.py`, the part all services share, is now on GitHub and comes with updates; your own service scripts still aren't touched
- The NordVPN proxy address is correct again for the command line and the VPN switch (it's in `BaseService.py`)
- Update tab: files dated before 1980 no longer make an update fail

## V1.0.6.1

- Docker: updates install from the Update tab and stay when the container is recreated; a rebuild is only needed for releases with new Python packages or tools. Needs one `docker compose up -d --build` first

## V1.0.6

- Phone layout: on a phone, the pages get a bottom navigation bar, larger controls, the Download buttons always within reach, the queue as cards and full-screen dialogs. On a computer nothing changes
- VPN switch with a country list on the Download page: the check and the whole download go through your VPN provider (NordVPN, Surfshark or your own HTTP / HTTPS proxies). It's remembered per service, pinned shows keep their route, and the Queue tab can change it
- Command line: `--proxy-downloads` sends the tracks through the proxy too; `.prd` PlayReady devices are loaded
- Credentials tab: service logins and cookies in one place, plus a VPN section with a connection test
- Settings tab rebuilt: everything in vinetrimmer.yml (downloader per service, devices found in your devices folder, remote CDMs, key vaults, file names, subtitles, default options, profiles, headers) and a folder picker for the download, temp and fonts folders
- New Services tab: what each service needs, replacing its files, or adding a new service by uploading its .py and .yml
- Download, Console, Credentials, Settings and Update pages use the whole window
- External API: `vpn` and `location` in a request, and `GET /api/v1/vpn`
- The web UI refuses changes sent by other websites
- Fixed: a track downloaded with N_m3u8DL-RE was downloaded again with aria2c, which overwrote it with the playlist text
- Fixed: a proxy login containing characters such as `@` didn't work, and the login no longer appears in logs

## 1.0.5
- Discover "All": browse everything on the chosen services, in JustWatch's order or sorted by title A to Z / Z to A (up to 40,000 titles)
- Discover: colored badges show whether an offer is included in the subscription, free, an extra channel or rent / buy, and a filter shows only subscription & free or only rent & buy; DVD / Blu-ray offers are marked as physical discs, with only a link to the shop

## 1.0.4

- yt-dlp update (needed for AV1 and dubbed audio tracks); run `poetry install` after updating. Python 3.11 or newer is now required
- Tracks of services that use yt-dlp are downloaded by yt-dlp itself, which is much faster
- Fixed the auto-crop from 1.0.3, which never detected the black bars
- A failed download no longer ends in a "file not found" error 
- New Discover tab (JustWatch): see what's new or popular on your services, search, and send a movie, season or episode to the Download page or straight to the queue
- External API with its own port and key: a script or Discord bot asks for a service, title and quality, gets what's available (SDR as fallback for missing HDR), confirms it, and follows the download progress (see API.md; example client and Discord bot in examples/)
- Docker setup, runs on any system with Docker (see DOCKER.md)
- New browser icon
- The "a download is running" warning on checks now only appears for the same service, and can be turned off in Settings

## 1.0.3

- Cropping added
- Que pictures are now bigger
- Que doesn't jitter anymore
- Que pinned option expended
- Downloader experimental updated bugs with wrong showing codecs and flas positives
- Better logging options
- Cli/Consol shows now total downloaded and how much is still will download.
- Posters get now set after a download starts (If not checked with the experimental Availability checker already)
- Posters now in Consol/Cli

## 1.0.2

- Fixed a Problem where LInks could not be read as the internal code read it diffrently.
- Fixed a bug where prefered language was not set as the brwser defaulted back to nothing.
- Fixed that the first 1.0.0 release was not in the list of the updates to revert back to.

## 1.0.1

Updated how a Error gets handled so that a retry is possible even if part of it was downloaded (wich lead to a succses)

## 1.0.0

First Release of the UI

- Expermintal settings for Checking and pictures
- Que
- Download view Bars/CLI/Bars and CLI
- Experimental credential managment

Many more features are planed.
