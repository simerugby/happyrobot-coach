"""Optional localhost HTTP wrapper around FakeHappyRobot.

    cd build/prebuilt && python -I fake_hr/server.py --port 8787 --mode branches
    (or, without -I: python -m fake_hr.server ...; -I drops the cwd from sys.path)

Base URL: http://127.0.0.1:<port>/api/v2 (the /api/v2 prefix is optional).
Admin routes (not part of the HappyRobot API, no auth):
  POST   /__fake__/faults   {"kind", "op", "times", "status", "retry_after", "latency"}
  DELETE /__fake__/faults
  POST   /__fake__/traffic  {"n": 10, "environment": "production"}
  GET    /__fake__/log      request log and schema violations
"""
import argparse
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

if __package__ in (None, ""):
    import pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
    from fake_hr.fake import FakeHappyRobot  # noqa: E402
else:
    from .fake import FakeHappyRobot


def make_server(fake, host="127.0.0.1", port=0):
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, status, body, headers=None):
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _handle(self):
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b""
            try:
                body = json.loads(raw) if raw else None
            except json.JSONDecodeError:
                return self._send(400, {"error": "Bad Request", "message": "body is not JSON", "statusCode": 400})
            with lock:
                if self.path.startswith("/__fake__/"):
                    return self._admin(body or {})
                r = fake.request(self.command, self.path, body=body, headers=dict(self.headers.items()))
            self._send(r.status, r.json, r.headers)

        def _admin(self, body):
            route = (self.command, self.path.split("?")[0])
            if route == ("POST", "/__fake__/faults"):
                fake.inject(**body)
                return self._send(200, {"faults": fake.faults})
            if route == ("DELETE", "/__fake__/faults"):
                fake.clear_faults()
                return self._send(200, {"faults": []})
            if route == ("POST", "/__fake__/traffic"):
                ids = [fake.simulate_call(body.get("environment", "production"))["id"] for _ in range(body.get("n", 1))]
                return self._send(200, {"run_ids": ids})
            if route == ("GET", "/__fake__/log"):
                return self._send(200, {"log": fake.log[-500:], "schema_violations": fake.schema_violations})
            return self._send(404, {"error": "Not Found", "message": "unknown admin route", "statusCode": 404})

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _handle

    return ThreadingHTTPServer((host, port), Handler)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--mode", choices=["branches", "versions"], default="branches")
    ap.add_argument("--engine", choices=["v2", "v3"], default="v3")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    srv = make_server(FakeHappyRobot(mode=a.mode, engine=a.engine, seed=a.seed), port=a.port)
    print(f"fake HappyRobot ({a.mode}) on http://127.0.0.1:{srv.server_address[1]}/api/v2  key: sk_test_anything",
          flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
