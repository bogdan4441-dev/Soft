import json

import pytest

from blumaforge.services import discovery as dc
from blumaforge.services import gdtf_share as gs
from blumaforge.services.registry import FixtureRegistry


class FakeShare:
    """Fake gdtf-share.com: login with a session, list, download, 401 after expiry, JSON errors."""

    def __init__(self, files: dict[int, bytes], listing: list[dict], password="pw"):
        self.files, self.listing, self.password = files, listing, password
        self.session = False
        self.calls: list[str] = []
        self.fail_net = False

    def request(self, method, url, json_body=None):
        self.calls.append(f"{method} {url.replace(gs.BASE, '')}")
        if self.fail_net:
            raise gs.ShareError("SHARE-NET", "offline")
        if url.endswith("login.php"):
            ok = json_body == {"user": "bob", "password": self.password}
            self.session = ok
            return (200, b'{"result": true}') if ok else (401, b'{"result": false, "error": "bad"}')
        if not self.session:
            return 401, b'{"result": false}'
        if url.endswith("getList.php"):
            return 200, json.dumps({"result": True, "list": self.listing}).encode()
        if "downloadFile.php" in url:
            rid = int(url.rsplit("=", 1)[1])
            return (200, self.files[rid]) if rid in self.files else (404, b'{"result": false, "error": "File does not exist."}')
        return 404, b"{}"


@pytest.fixture
def share(tmp_path, corpus):
    files = {101: corpus["mover_rdm"].read_bytes(), 104: corpus["mover_rdm"].read_bytes(), 102: corpus["dimmer"].read_bytes(), 103: corpus["rgb"].read_bytes()}
    listing = [
        {"rid": 101, "fixture": "SynthMover", "manufacturer": "Synthetic", "revision": "r1", "uploader": "Manuf.", "rating": 4.5, "version": "1.2",
         "uuid": "u1", "modes": [{"name": "Mover", "dmxfootprint": 4}]},
        {"rid": 102, "fixture": "SynthDimmer", "manufacturer": "Synthetic", "revision": "r1", "uploader": "User", "modes": [{"name": "Basic", "dmxfootprint": 1}]},
        {"rid": 103, "fixture": "Totally Else", "manufacturer": "Nobody", "revision": "x", "uploader": "User", "modes": [{"name": "A", "dmxfootprint": 9}]},
        {"rid": 104, "fixture": "SynthMover", "manufacturer": "Synthetic", "revision": "gone", "uploader": "User", "modes": [{"name": "Mover", "dmxfootprint": 4}]},
    ]
    fake = FakeShare(files, listing)
    client = gs.GdtfShareClient("bob", "pw", transport=fake, cache_dir=tmp_path / "cache")
    return fake, client


def test_login_failure_and_empty_credentials(tmp_path):
    fake = FakeShare({}, [], password="other")
    with pytest.raises(gs.ShareError) as e:
        gs.GdtfShareClient("bob", "pw", transport=fake).login()
    assert e.value.code == "SHARE-AUTH"
    with pytest.raises(gs.ShareError):
        gs.GdtfShareClient("", "", transport=fake).login()


def test_network_failure_is_reported(share):
    fake, client = share
    fake.fail_net = True
    with pytest.raises(gs.ShareError) as e:
        client.listing()
    assert e.value.code == "SHARE-NET"


def test_list_is_cached_120_minutes(share):
    fake, client = share
    t = [1000.0]
    client.clock = lambda: t[0]
    client.listing(); client.listing()
    assert sum(c.endswith("getList.php") for c in fake.calls) == 1
    t[0] += gs.LIST_TTL + 1
    client.listing()
    assert sum(c.endswith("getList.php") for c in fake.calls) == 2


def test_expired_session_relogins_once(share):
    fake, client = share
    client.login(); fake.session = False  # server forgot us
    assert client.listing(force=True)
    assert sum(c.startswith("POST") for c in fake.calls) == 2


def test_download_caches_validates_and_purges(share, tmp_path):
    fake, client = share
    p = client.download(101)
    assert p.read_bytes()[:2] == b"PK" and client.download(101) == p
    assert sum("downloadFile" in c for c in fake.calls) == 1
    with pytest.raises(gs.ShareError) as e:
        client.download(999)
    assert e.value.code == "SHARE-NOFILE"
    old = p.stat().st_mtime
    client.clock = lambda: old + gs.FILE_TTL + 5
    client.purge()
    assert not p.exists()


def test_password_is_never_written_to_disk(share, tmp_path):
    fake, client = share
    client.listing(); client.download(101)
    for f in (tmp_path / "cache").rglob("*"):
        if f.is_file():
            assert b"pw" not in f.read_bytes() or f.suffix == ".gdtf"   # zip bytes may contain anything
            if f.suffix == ".json":
                assert "pw" not in f.read_text()


@pytest.fixture
def env(db, corpus, share):
    reg = FixtureRegistry(db)
    return reg, dc.Discovery(reg, None), corpus, share


def test_online_search_ranks_trust_labels_and_deep_scores(env):
    reg, d, corpus, (fake, client) = env
    fid = reg.import_gdtf(corpus["mover_rdm"])
    pre = dc.prefetch_share(client, reg.document(fid), "SMART", 0.5, deep=2)
    assert len(pre.files) == 2 and 103 not in pre.files
    res = d.search(fid, "SMART", 0.5, registry=False, library=False, share=pre)
    top = res[0]
    assert top.source == "gdtf_share" and top.ref in ("101", "104") and top.overall > 0.95
    assert top.trust == "VERIFIED_OFFICIAL_LIBRARY" and top.meta["uploader"] == "Manuf." and top.meta["deep"]
    by = {c.ref: c for c in res}
    assert by["104"].trust == "COMMUNITY"                 # same fixture, user upload: never "verified"
    assert all(c.trust in dc.TRUST for c in res)
    assert "103" not in by                                 # unrelated entry filtered by the threshold


def test_listing_only_candidates_are_marked_not_deep(env):
    reg, d, corpus, (fake, client) = env
    fid = reg.import_gdtf(corpus["mover_rdm"])
    pre = dc.prefetch_share(client, reg.document(fid), "IDENTITY", 0.0)
    assert pre.files == {}
    res = d.search(fid, "IDENTITY", 0.0, False, False, share=pre)
    assert res and all(not c.meta["deep"] and c.scores["dmx"] is None for c in res)


def test_bad_download_does_not_fail_search(env):
    reg, d, corpus, (fake, client) = env
    fid = reg.import_gdtf(corpus["mover_rdm"])
    fake.files.pop(101)
    pre = dc.prefetch_share(client, reg.document(fid), "SMART", 0.0, deep=3)
    assert pre.errors
    res = d.search(fid, "SMART", 0.0, False, False, share=pre)
    assert any(c.ref == "101" for c in res)


def test_import_to_sandbox_downloads_and_never_overwrites(env):
    reg, d, corpus, (fake, client) = env
    fid = reg.import_gdtf(corpus["mover_rdm"])
    before = reg.document(fid)
    d.share_client = client
    pre = dc.prefetch_share(client, before, "SMART", 0.5, deep=1)
    cand = d.search(fid, "SMART", 0.5, False, False, share=pre)[0]
    new = d.import_to_sandbox(cand.id)
    assert new != fid and reg.document(fid) == before
    ev = [json.loads(r[0]) for r in reg.db.conn.execute("SELECT detail FROM audit_events WHERE action='discovery.import'")]
    assert ev[0]["origin"].startswith("GDTF Share rid") and ev[0]["uploader"] in ("Manuf.", "User")
    assert reg.db.conn.execute("SELECT state FROM fixtures WHERE id=?", (new,)).fetchone()[0] == "DRAFT"


def test_listing_only_candidate_needs_login_to_import(env):
    reg, d, corpus, (fake, client) = env
    fid = reg.import_gdtf(corpus["mover_rdm"])
    pre = dc.prefetch_share(client, reg.document(fid), "IDENTITY", 0.0)
    cand = d.search(fid, "IDENTITY", 0.0, False, False, share=pre)[0]
    with pytest.raises(ValueError):
        d.import_to_sandbox(cand.id)             # no client set -> honest error, no fake data
    d.share_client = client
    assert d.import_to_sandbox(cand.id)


def test_settings_user_is_free_text_but_bounded(tmp_path):
    from blumaforge.services.settings import Settings
    s = Settings(tmp_path / "s.json")
    s.set(gdtf_share_user="bob")
    assert Settings(tmp_path / "s.json")["gdtf_share_user"] == "bob"
    s.set(gdtf_share_user="x" * 500)
    assert s["gdtf_share_user"] == "bob"
