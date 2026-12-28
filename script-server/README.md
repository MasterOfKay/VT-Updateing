# VT script server

Gives your service scripts, and the libraries they import, to all your VT installs, without
GitHub. Each VT checks it on the Update tab ("Service scripts") and downloads only the files
that changed. If the server is down, VT keeps the files it has.

## Start it

```sh
docker compose up -d --build
```

It listens on port 8790 (change the left number in `docker-compose.yml`). Point a domain at it
in Nginx Proxy Manager with SSL. Don't add an NPM Access List: it would take the
`Authorization` header the admin token is sent in.

All data is in `./data`: `config.json` (the admin token), `state.json` (which version of each file is
current, plus the last 20 versions of each), `blobs/` (file contents).

## Who can do what

- **Downloading needs no token.** Anyone who knows the address can get the scripts, so share
  it only with people you trust.
- **The admin token** is the only key for uploading, deleting and restoring (upload page,
  and sending from VT). Show it with
  `docker exec vt-scripts python /app/server.py admin-token`
  To replace it (e.g. if it got out), stop the container, delete `data/config.json` and
  start it again: a new one is made. The scripts are kept.

## Put scripts on it

Any of these:

- **The upload page**: open the domain in a browser, enter the admin token, drop `.py` and
  `.yml` files or a `.zip` of them. `.py` goes to `vinetrimmer/services`, `.yml` to
  `vinetrimmer/config/services`. Unchanged files are skipped.
- **From VT**: enter the admin token on the Update tab ("Send scripts from here"), tick the
  changed scripts and send them.
- **Command line**:
  `docker exec -i vt-scripts python /app/server.py put disneyplus.py "what changed" < disneyplus.py`

## Libraries (folders a service imports)

The server also stores whole library folders, at the path they have in a VT install:

```
vinetrimmer/utils/<Library>/...     e.g. vinetrimmer/utils/SomeSDK/__init__.py
vinetrimmer/vendor/<Library>/...
```

No code is needed per library. Any folder below those two places is accepted, at any depth, with
`.py`, `.json` and `.txt` files. Put the folder in a zip that keeps those paths and upload it on
the upload page, or from the command line:

```sh
zip -r libs.zip vinetrimmer/utils/SomeSDK vinetrimmer/vendor/SomeLib -x '*/__pycache__/*'
docker exec -i vt-scripts python /app/server.py put-zip "libraries" < libs.zip
```

A single file works with its full path:
`docker exec -i vt-scripts python /app/server.py put vinetrimmer/utils/SomeSDK/api.py < api.py`

Loose files directly in `vinetrimmer/utils/` are refused, so a library can't take the place of a
module of the program itself. On a VT install the folders of the program (`downloaders`,
`widevine`, `h2`, `hpack`, `hyper`, `hyperframe`, `pymp4`) are never replaced from a server.

On the Update tab a library file that isn't there yet shows as **missing** with a *Download*
button, a changed one as **update**. Libraries are installed before the scripts, so a script that
imports one finds it. In Docker they're kept in `docker-data/libs` and restored at every start.

A wrong upload is undone on the upload page: "Earlier versions", then "Make this the current
version".

## On each VT

Update tab, "Service scripts": enter the server's address (`https://...`), then Save. On
computers you edit scripts on, also enter the admin token under "Send scripts from here". "Check for script updates" lists what's new; "Install update" backs up the
old script, installs the new one and takes it back if vinetrimmer can't start with it.
Changing service files has to be allowed on that web UI (see the Services tab).
