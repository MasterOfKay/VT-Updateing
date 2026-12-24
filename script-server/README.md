# VT script server

Gives your service scripts to all your VT installs, without GitHub. Each VT checks it on the
Update tab ("Service scripts") and downloads only the scripts that changed. If the server is
down, VT keeps the scripts it has.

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

A wrong upload is undone on the upload page: "Earlier versions", then "Make this the current
version".

## On each VT

Update tab, "Service scripts": enter the server's address (`https://...`), then Save. On
computers you edit scripts on, also enter the admin token under "Send scripts from here". "Check for script updates" lists what's new; "Install update" backs up the
old script, installs the new one and takes it back if vinetrimmer can't start with it.
Changing service files has to be allowed on that web UI (see the Services tab).
