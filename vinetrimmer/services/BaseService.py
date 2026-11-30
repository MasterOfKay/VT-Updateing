import json
import logging
import os
import re
from abc import ABC
from urllib.parse import quote

import requests
from requests.adapters import HTTPAdapter, Retry
import random

from vinetrimmer.config import config, directories
from vinetrimmer.utils import try_get
from vinetrimmer.utils.collections import as_list
from vinetrimmer.utils.io import get_ip_info
from vinetrimmer.utils.proxy_bridge import local_proxy


class BaseService(ABC):
    """
    The service base class.
    This should not be directly used as a service file, instead make a new class deriving this one:

    ```
    from vinetrimmer.services.BaseService import BaseService

    ...

    class ServiceName(BaseService):

        ALIASES = ["DSNP", "disneyplus", "disney+"]  # first being the service tag (case-sensitive)
        GEOFENCE = ["us"]  # required region/country for this service. empty list == no specific region.

        def __init__(self, title, **kwargs):
            self.title = title

            # make sure the above 3 occur BEFORE the super().__init__() call below.
            super().__init__(**kwargs)  # re-route the Base related init args

            # service specific variables are recommended to be placed after the super().__init__() call

            # instead of flooding up __init__ with logic, initialize the variables as default values
            # here, and then call a new service specific (e.g. "configure()") in which has all the
            # preparation logic. This allows for cleaner looking service code.

        # from here, simply implement all the @abstractmethod functions seen in BaseClass.

        # e.g. def get_titles(...

        # After all the Abstract functions, I recommend putting any service specific functions
        # separated by a comment denoting that.

        # After those, I also recommend putting any service specific classes once again separated
        # by a comment denoting that.
    ```

    This class deals with initializing and preparing of all related code that's common among services.
    """

    # Abstract class variables
    ALIASES = []  # begin with source tag (case-sensitive) and name aliases (case-insensitive)
    GEOFENCE = []  # list of ip regions required to use the service. empty list == no specific region.

    def __init__(self, ctx):
        self.config = ctx.obj.config
        self.cookies = ctx.obj.cookies
        self.credentials = ctx.obj.credentials

        self.log = logging.getLogger(self.ALIASES[0])
        self.session = self.get_session()
        self.force_proxy = ctx.parent.params["force_proxy"]

        if ctx.parent.params["no_proxy"]:
            return

        proxy = ctx.parent.params["proxy"] or next(iter(self.GEOFENCE), None)
        if proxy:
            if len("".join(i for i in proxy if not i.isdigit())) == 2:  # e.g. ie, ie12, us1356
                proxy = self.get_proxy(proxy)
            if proxy:
                if "://" not in proxy:
                    # assume a https proxy port
                    proxy = f"https://{proxy}"
                self.session.proxies.update({"all": proxy})
                if ctx.parent.params.get("proxy_downloads"):
                    self.route_everything_through(proxy)
            else:
                self.log.info(" + Proxy was skipped as current region matches")

    @staticmethod
    def route_everything_through(proxy):
        """
        --proxy-downloads: send what doesn't go through self.session through the proxy
        too - downloaders, yt-dlp, a service script's own requests. They all read these
        variables. The address in them is the local bridge, so it holds no login.
        """
        local = local_proxy(proxy)
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            os.environ[name] = os.environ[name.lower()] = local
        os.environ["NO_PROXY"] = os.environ["no_proxy"] = "localhost,127.0.0.1,::1"

    def get_session(self):
        """
        Creates a Python-requests Session, adds common headers
        from config, cookies, retry handler, and a proxy if available.
        :returns: Prepared Python-requests Session
        """
        impersonate = os.environ.get("VT_TLS_IMPERSONATE")
        if impersonate:
            return self.get_impersonating_session(impersonate)

        session = requests.Session()
        session.mount("https://", HTTPAdapter(
            max_retries=Retry(
                total=5,
                backoff_factor=1,
                status_forcelist=[429, 500, 502, 503, 504],
            )
        ))
        session.hooks = {
            "response": lambda r, *_, **__: r.raise_for_status(),
        }
        session.headers.update(config.headers)
        session.cookies.update(self.cookies or {})
        return session

    def get_impersonating_session(self, profile):
        """A session presenting a real browser's TLS/HTTP2 fingerprint.

        Services can fingerprint the TLS ClientHello, so a plain requests
        session may be served a poorer response than a browser gets even with
        identical headers and cookies. curl_cffi reproduces a browser's
        handshake. Opt in with VT_TLS_IMPERSONATE=chrome124 (or another
        curl_cffi profile); unset, nothing about the normal path changes.
        """
        from curl_cffi import requests as curl_requests

        class ImpersonatingSession(curl_requests.Session):
            # requests gets raise_for_status from a response hook, which
            # curl_cffi has no equivalent for - callers here rely on a non-2xx
            # raising rather than being returned.
            def request(self, *args, **kwargs):
                response = super().request(*args, **kwargs)
                response.raise_for_status()
                return response

        session = ImpersonatingSession(impersonate=profile)
        session.headers.update(config.headers)
        session.cookies.update(self.cookies or {})
        self.log.info(f" + TLS: impersonating {profile}")
        return session

    # Abstract functions

    def get_titles(self):
        """
        Get Titles for the provided title ID.

        Return a Title object for every unique piece of content found by the Title ID.
        Each `Title` object should be thought of as one output file/download. E.g. a movie should be one Title,
        and each episode of a TV show would also be one Title, where as a Season would be multiple Title's, one
        per episode.

        Each Title object must contain `title_name` (the Show or Movie name).
        For TV, it also requires `season` and `episode` numbers, with `episode_name` being optional
            but ideally added as well.
        For Movies, it has no further requirements but `year` would ideally be added.

        You can return one Title object, or a List of Title objects.

        For any further data specific to each title that you may need in the later abstract methods,
        add that data to the `service_data` variable which can be of any type or value you wish.

        :return: One of or a List of Title objects.
        """
        raise NotImplementedError

    def get_tracks(self, title):
        """
        Get Track objects of the Title.

        Return a Tracks object, which itself can contain Video, Audio, Subtitle or even Chapters.
        Tracks.videos, Tracks.audios, Tracks.subtitles, and Track.chapters should be a List of Track objects.

        Each Track in the Tracks should represent a Video/Audio Stream/Representation/Adaptation or
        a Subtitle file.

        While one Track should only hold information for one stream/downloadable, try to get as many
        unique Track objects per stream type so Stream selection by the root code can give you more
        options in terms of Resolution, Bitrate, Codecs, Language, e.t.c.

        No decision making or filtering of which Tracks get returned should happen here. It can be
        considered an error to filter for e.g. resolution, codec, and such. All filtering based on
        arguments will be done by the root code automatically when needed.

        Make sure you correctly mark which Tracks are encrypted or not via its `encrypted` variable.

        If you are able to obtain the Track's KID (Key ID) as a 32 char (16 bit) HEX string, provide
        it to the Track's `kid` variable as it will speed up the decryption process later on. It may
        or may not be needed, that depends on the service. Generally if you can provide it, without
        downloading any of the Track's stream data, then do.

        :param title: The current `Title` from get_titles that is being executed.
        :return: Tracks object containing Video, Audio, Subtitles, and Chapters, if available.
        """
        raise NotImplementedError

    def get_chapters(self, title):
        """
        Get MenuTracks chapter objects of the Title.

        Return a list of MenuTracks objects. This will be run after get_tracks. If there's anything
        from the get_tracks that may be needed, e.g. "device_id" or a-like, store it in the class
        via `self` and re-use the value in get_chapters.

        How it's used is generally the same as get_titles. These are only separated as to reduce
        function complexity and keep them focused on simple tasks.

        You do not need to sort or order the chapters in any way. However, you do need to filter
        and alter them as needed by the service. No modification is made after get_chapters is
        ran. So that means ensure that the MenuTracks returned have consistent Chapter Titles
        and Chapter Numbers.

        :param title: The current `Title` from get_titles that is being executed.
        :return: List of MenuTrack objects, if available, empty list otherwise.
        """
        return []

    def certificate(self, challenge, title, track, session_id):
        """
        Get the Service Privacy Certificate.
        This is supplied to the Widevine CDM for privacy mode operations.

        If the certificate is a common certificate (one shared among various services),
        then return `None` and it will be used instead.

        Once you obtain the certificate, hardcode the certificate here and return it to reduce
        unnecessary HTTP requests.

        :param challenge: The service challenge, providing this to a License endpoint should return the
            privacy certificate that the service uses.
        :param title: The current `Title` from get_titles that is being executed. This is provided in
            case it has data needed to be used, e.g. for a HTTP request.
        :param track: The current `Track` needing decryption. Provided for same reason as `title`.
        :param session_id: This is the session ID bytes blob used for storing Widevine session data.
            It has no real meaning or syntax to its value, but some HTTP requests may ask for one.
        :return: The Service Privacy Certificate as Bytes or a Base64 string. Don't Base64 Encode or
            Decode the data, return as is to reduce unnecessary computations.
        """
        return self.license(challenge, title, track, session_id)

    def license(self, challenge, title, track, session_id):
        """
        Get the License response for the specified challenge and title data.
        This can be decrypted and read by the Widevine CDM to return various keys
        like Content Keys or HDCP test keys.

        This is a very important request to get correct. A bad, unexpected, or missing value
        in the request can cause your key to be detected and promptly banned, revoked,
        disabled, or downgraded.

        :param challenge: The license challenge from the Widevine CDM.
        :param title: The current `Title` from get_titles that is being executed. This is provided in
            case it has data needed to be used, e.g. for a HTTP request.
        :param track: The current `Track` needing decryption. Provided for same reason as `title`.
        :param session_id: This is the session ID bytes blob used for storing Widevine session data.
            It has no real meaning or syntax to its value, but some HTTP requests may ask for one.
        :return: The License response as Bytes or a Base64 string. Don't Base64 Encode or
            Decode the data, return as is to reduce unnecessary computations.
        """
        raise NotImplementedError

    # Convenience functions to be used by the inheritor

    def parse_title(self, ctx, title):
        title = title or ctx.parent.params.get("title")
        if not title:
            self.log.exit(" - No title ID specified")
        if not getattr(self, "TITLE_RE"):
            self.title = title
            return {}
        for regex in as_list(self.TITLE_RE):
            m = re.search(regex, title)
            if m:
                self.title = m.group("id")
                return m.groupdict()
        self.log.warning(f" - Unable to parse title ID {title!r}, using as-is")
        self.title = title

    def get_cache(self, key):
        """
        Get path object for an item from service Cache. The path object can then be
        used to read or write to the cache under the item's key.

        Parameters:
            key: A string similar to a relative path to an item.
        """
        return os.path.join(directories.cache, self.ALIASES[0], key)

    # Functions intended to be used here in BaseClass internally only

    def get_proxy(self, region):
        if not region:
            raise self.log.exit("Region cannot be empty")
        region = region.lower()

        self.log.info(f"Obtaining a proxy to \"{region}\"")

        if not self.force_proxy and get_ip_info()["country_code"].lower() == "".join(char for char in region if not char.isdigit()):
            return None  # no proxy necessary

        if config.proxies.get(region) and not config.default_proxy_service:
            proxy = config.proxies[region]
            self.log.info(f" + {self.hide_proxy_login(proxy)}")
        else:
            default_service = config.default_proxy_service
            proxy = None

            if default_service == "nordvpn" and config.nordvpn.get("username") and config.nordvpn.get("password"):
                proxy = self.get_nordvpn_proxy(region)
                self.log.info(f" + {self.hide_proxy_login(proxy)} (via NordVPN)")
            elif default_service == "surfshark" and config.surfshark.get("username") and config.surfshark.get("password"):
                proxy = self.get_surfshark_proxy(region, config.surfshark)
                self.log.info(f" + {self.hide_proxy_login(proxy)} (via SurfShark)")
            else:
                raise self.log.exit(" - Unable to obtain a proxy")

        if "://" not in proxy:
            # assume a https proxy port
            proxy = f"https://{proxy}"

        return proxy

    @staticmethod
    def hide_proxy_login(proxy):
        """The proxy address as it may appear in a log: without username and password."""
        # everything before the last "@": a username or password may contain one itself
        return re.sub(r"^([a-zA-Z0-9+.-]+://)?.*@", r"\1***@", str(proxy), flags=re.S)

    def get_nordvpn_proxy(self, region):
        if any(char.isdigit() for char in region):
            server = region  # direct server id
        elif try_get(config.nordvpn, lambda x: x["servers"][region]):
            server = f"{region}{config.nordvpn['servers'][region]}"  # configured server id
        else:
            hostname = self.get_nordvpn_server(region)  # get current recommended server id
            if not hostname:
                raise self.log.exit(f" - NordVPN doesn't contain any servers for the country \"{region}\"")
            server = hostname.split(".")[0]
        # NordVPN's proxy certificate only covers *.proxy.nordvpn.com (https: port 89)
        username, password = (quote(str(config.nordvpn[key]), safe="") for key in ("username", "password"))
        return f"https://{username}:{password}@{server}.proxy.nordvpn.com:89"

    def get_nordvpn_server(self, country):

        # Get the Country's NordVPN ID
        countries = self.session.get(
            url="https://api.nordvpn.com/v1/servers/countries" # new api
        ).json()

        country_id = [x["id"] for x in countries if x["code"].lower() == country.lower()]
        if not country_id:
            return None
        country_id = country_id[0]

        # Get the most recommended server for the country and return it
        recommendations = self.session.get(
            url="https://api.nordvpn.com/v1/servers/recommendations", # new api
            params={
                "filters[country_id]": country_id,
                "filters[servers_technologies][identifier]": "proxy_ssl",
                "limit": 30
            }
        ).json()
        hostnames = [host["hostname"] for host in recommendations]
        if not hostnames:
            return None
        # Servers a service blocked on an earlier try.
        avoid = self.proxies_to_avoid()
        fresh = [h for h in hostnames if h.split(".")[0].lower() not in avoid]
        if avoid and fresh:
            self.log.info(f" + Skipping blocked server(s): {', '.join(sorted(avoid))}")
        chosen_host = random.choice(fresh or hostnames)

        return chosen_host

    def get_surfshark_proxy(self, region, data):
        """
        Create a SurfShark proxy URL for the specified region.
        
        Parameters:
            region: Country code (in alpha-2 format, e.g. 'US' for United States)
            data: Dictionary containing 'username' and 'password' keys for SurfShark credentials
            
        Returns:
            Proxy URL string in the format https://username:password@hostname:443
        """
        username, password = (quote(str(data[key]), safe="") for key in ("username", "password"))
        proxy = f"https://{username}:{password}@"
        # Get the recommended server for the country
        if not (hostname := self.get_surfshark_server(region)):
            raise ValueError(
                f"SurfShark doesn't contain any servers for the country {region!r}"
            )
        proxy += hostname
        return proxy + ":443"

    def get_surfshark_server(self, country):
        """
        Get the recommended SurfShark server hostname for a specified country.
        
        Parameters:
            country: Country (in alpha-2 format, e.g. 'US' for United States)
            
        Returns:
            Recommended SurfShark server hostname, e.g. `al-tia.prod.surfshark.com`
        """
        response = self.session.get(
            url='https://api.surfshark.com/v5/server/clusters/all'
        )
        countries = response.json()

        if not (
            items := [
                x
                for x in countries
                if x["countryCode"].lower() == country.lower()
                and x["type"].lower() not in ("obfuscated", "static")
            ]
        ):
            return None

        avoid = self.proxies_to_avoid()
        fresh = [x for x in items if x["connectionName"].lower() not in avoid]
        if avoid and fresh:
            self.log.info(f" + Skipping blocked server(s): {', '.join(sorted(avoid))}")
        hostname = min(fresh or items, key=lambda x: x["load"])["connectionName"]

        return hostname

    @staticmethod
    def proxies_to_avoid():
        """VT_PROXY_AVOID: comma separated proxy servers to not pick ("id69" for NordVPN,
        the host name for SurfShark) - set by the web UI after a server got blocked."""
        return {x.strip().lower() for x in os.environ.get("VT_PROXY_AVOID", "").split(",") if x.strip()}

