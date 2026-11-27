"""Transports: request(method, path, params=None, body=None) -> (status, headers, json).

RestTransport  raw HTTPS to the HappyRobot v2 API (stdlib urllib), Bearer key read from an env var.
FakeTransport  the in-process fake (coach.hr.shim.FakeHR over assets.fake_hr); records every request.
Retries and error mapping live in the adapter, so both transports behave the same.
"""
import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request

from ..contracts import Transient

US = "https://platform.happyrobot.ai/api/v2"
EU = "https://platform.eu.happyrobot.ai/api/v2"


class Transport:
    cluster = "unknown"

    def request(self, method, path, params=None, body=None):
        raise NotImplementedError


SLOW = ("/publish", "/deployments", "/traffic-split")  # publish-class writes (#33): the platform may take minutes


class RestTransport(Transport):
    def __init__(self, base_url=US, key_env="HAPPYROBOT_API_KEY", timeout=30.0, slow_timeout=180.0):
        self.base_url = base_url.rstrip("/")
        self.key_env, self.timeout, self.slow_timeout = key_env, timeout, slow_timeout
        self.cluster = "eu" if ".eu." in self.base_url else ("us" if "happyrobot.ai" in self.base_url else "local")
        if not os.environ.get(key_env):
            raise RuntimeError(f"{key_env} is not set")

    def request(self, method, path, params=None, body=None):
        q = {k: (str(v).lower() if isinstance(v, bool) else v) for k, v in (params or {}).items() if v is not None}
        url = self.base_url + path + ("?" + urllib.parse.urlencode(q) if q else "")
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method.upper(), headers={
            "Authorization": "Bearer " + os.environ[self.key_env], "Accept": "application/json",
            **({"Content-Type": "application/json"} if data is not None else {})})
        slow = method.upper() != "GET" and path.rstrip("/").endswith(SLOW)
        try:
            with urllib.request.urlopen(req, timeout=self.slow_timeout if slow else self.timeout) as r:
                return r.status, dict(r.headers.items()), _json(r.read())
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers.items()) if e.headers else {}, _json(e.read())
        except (urllib.error.URLError, socket.timeout, ConnectionError, TimeoutError) as e:
            raise Transient(f"{method} {path}: {e}") from None


def _json(raw):
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return {"error": "non-JSON response", "message": raw[:200].decode("utf-8", "replace")}


class FakeTransport(Transport):
    """FakeTransport(fake=None, **FakeHR kwargs). `.fake` is the server, `.sent` every request made."""
    cluster = "fake"

    def __init__(self, fake=None, **kw):
        if fake is None:
            from .shim import FakeHR
            kw.setdefault("sleep", lambda s: None)
            fake = FakeHR(**kw)
        self.fake, self.sent = fake, []

    def request(self, method, path, params=None, body=None):
        self.sent.append((method.upper(), path, dict(params or {}), body))
        q = {k: (str(v).lower() if isinstance(v, bool) else str(v)) for k, v in (params or {}).items() if v is not None}
        r = self.fake.request(method, path, body=body, query=q)
        return r.status, dict(r.headers), r.json
