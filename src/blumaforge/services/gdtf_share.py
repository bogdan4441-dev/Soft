"""GDTF Share REST client (https://gdtf-share.com/apis/public/, documented by the GDTF/MVR development group).

Rules taken from that documentation: a user account is required (login -> session cookie, valid ~2 h of
inactivity); cache lists/files for at most 24 h and refresh the list about every 120 min; label results with
the ``uploader`` field; show "Powered by GDTF". The password is only ever held in memory (never written to disk).
Network access happens only when the user starts a search. Pure stdlib (urllib)."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

BASE = "https://gdtf-share.com/apis/public/"
LIST_TTL = 120 * 60      # refresh the list about every 120 minutes
FILE_TTL = 24 * 3600     # cached files live at most 24 hours
TIMEOUT = 25


class ShareError(Exception):
    def __init__(self, code: str, msg: str = ""):
        super().__init__(f"{code}: {msg}" if msg else code)
        self.code, self.msg = code, msg


class UrllibTransport:
    """Real HTTP transport with a session cookie jar. Tests replace it with a fake object."""

    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def request(self, method: str, url: str, json_body: dict | None = None) -> tuple[int, bytes]:
        data = json.dumps(json_body).encode("utf-8") if json_body is not None else None
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"User-Agent": "B-LumaForge/0.1 (Fixture Engineering; Powered by GDTF)",
                                              **({"Content-Type": "application/json"} if data else {})})
        try:
            with self.opener.open(req, timeout=TIMEOUT) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ShareError("SHARE-NET", str(getattr(e, "reason", e))) from None


class GdtfShareClient:
    def __init__(self, user: str, password: str, transport=None, cache_dir: Path | None = None, clock=time.time):
        self.user, self._password = user, password
        self.transport = transport or UrllibTransport()
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.clock = clock
        self._logged_in = False

    # ---- session
    def login(self) -> None:
        if not self.user or not self._password:
            raise ShareError("SHARE-AUTH", "empty user or password")
        status, body = self.transport.request("POST", BASE + "login.php", {"user": self.user, "password": self._password})
        if status in (400, 401) or not self._ok(body):
            self._logged_in = False
            raise ShareError("SHARE-AUTH", "login refused")
        if status != 200:
            raise ShareError("SHARE-API", f"login HTTP {status}")
        self._logged_in = True

    @staticmethod
    def _ok(body: bytes) -> bool:
        try:
            return bool(json.loads(body).get("result"))
        except (ValueError, AttributeError):
            return False

    def _call(self, method: str, url: str):
        """One request; a 401 (expired session) triggers exactly one re-login and retry."""
        if not self._logged_in:
            self.login()
        status, body = self.transport.request(method, url)
        if status == 401:
            self.login()
            status, body = self.transport.request(method, url)
        return status, body

    # ---- list (cached)
    def listing(self, force: bool = False) -> list[dict]:
        cache = self.cache_dir / "gdtf-share-list.json" if self.cache_dir else None
        if cache and cache.exists() and not force:
            try:
                data = json.loads(cache.read_text(encoding="utf-8"))
                if self.clock() - data["fetched"] < LIST_TTL:
                    return data["list"]
            except (OSError, ValueError, KeyError):
                pass
        status, body = self._call("GET", BASE + "getList.php")
        try:
            data = json.loads(body)
        except ValueError:
            raise ShareError("SHARE-API", f"list HTTP {status}: not JSON") from None
        if status != 200 or not data.get("result"):
            raise ShareError("SHARE-AUTH" if status == 401 else "SHARE-API", f"list HTTP {status}")
        items = data.get("list", [])
        if cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps({"fetched": self.clock(), "list": items}), encoding="utf-8")
        return items

    # ---- files (cached <= 24 h)
    def download(self, rid: int) -> Path:
        if not self.cache_dir:
            raise ShareError("SHARE-API", "no cache directory configured")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.purge()
        dest = self.cache_dir / f"share-{int(rid)}.gdtf"
        if dest.exists():
            return dest
        status, body = self._call("GET", f"{BASE}downloadFile.php?rid={int(rid)}")
        if status != 200 or body[:2] != b"PK":   # a .gdtf is a ZIP; errors come back as JSON
            raise ShareError("SHARE-NOFILE" if status == 404 else "SHARE-API", f"download HTTP {status}")
        tmp = dest.with_suffix(".part")
        tmp.write_bytes(body)
        tmp.replace(dest)
        return dest

    def purge(self) -> None:
        if not self.cache_dir:
            return
        now = self.clock()
        for p in self.cache_dir.glob("share-*.gdtf"):
            if now - p.stat().st_mtime > FILE_TTL:
                p.unlink(missing_ok=True)
