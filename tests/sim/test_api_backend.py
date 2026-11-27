"""L3 API backend on a local fake /v1/messages endpoint: no sampling parameters, cached system prompt,
step-up at most once a minute, back-off on 429. Plus the CLI side on a fake process."""
import io
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from coach import llm
from coach.sim import TwinSim
from coach.sim.backends import CliBackend, Pacer

from .helpers import H, feasible_world, request, snapshot

SNAP = snapshot("You sell freight capacity.")


class FakeAPI:
    """Seller replies with a rate, buyer accepts it; the first `fail_first` requests get 429 + Retry-After."""

    def __init__(self, rate, fail_first=0, retry_after="2"):
        self.rate, self.fail_left, self.retry_after = rate, fail_first, retry_after
        self.bodies, self.lock = [], threading.Lock()
        api = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])).decode("utf-8"))
                with api.lock:
                    api.bodies.append({"path": self.path, "body": body, "key": self.headers.get("x-api-key")})
                    fail = api.fail_left > 0
                    api.fail_left -= 1 if fail else 0
                if fail:
                    self.send_response(429)
                    self.send_header("retry-after", api.retry_after)
                    self.send_header("content-type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"type":"error","error":{"type":"rate_limit_error"}}')
                    return
                buyer = "<simulator>" in body["system"][0]["text"]
                text = f"ACCEPT {api.rate}" if buyer else f"Rate is {api.rate} all-in."
                out = json.dumps({"content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                                  "usage": {"input_tokens": 10, "output_tokens": 5,
                                            "cache_read_input_tokens": 100}}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        self.old = {k: os.environ.get(k) for k in ("ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "NO_PROXY", "no_proxy")}
        os.environ.update({"ANTHROPIC_BASE_URL": f"http://127.0.0.1:{self.server.server_port}",
                           "ANTHROPIC_API_KEY": "test-local-only", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"})
        return self

    def __exit__(self, *a):
        self.server.shutdown()
        self.server.server_close()
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class FakeClock:
    def __init__(self):
        self.t, self.slept = 1000.0, []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


class TestApiBackend(unittest.TestCase):
    def test_bodies_carry_no_sampling_parameters_and_a_cached_system(self):
        w = feasible_world("buyer_is_paid")
        rate = int(w["hidden"]["reservation"])
        clock = FakeClock()
        with FakeAPI(rate) as api:
            sim = TwinSim("api", seller_model=H, pacer=Pacer(clock=clock, sleep=clock.sleep))
            sim.register(SNAP)
            out = []
            sim.run([request(w, SNAP)], out.append)
        self.assertEqual(out[0]["ended_by"], "buyer_accept", out[0])
        self.assertGreaterEqual(len(api.bodies), 2)
        systems = {}
        for b in api.bodies:
            body = b["body"]
            self.assertEqual(b["path"], "/v1/messages")
            for p in llm.SAMPLING_PARAMS:
                self.assertNotIn(p, body)
            self.assertEqual(body["system"][0]["cache_control"], {"type": "ephemeral"})
            self.assertIsInstance(body["max_tokens"], int)
            role = "buyer" if "<simulator>" in body["system"][0]["text"] else "seller"
            systems.setdefault(role, set()).add(body["system"][0]["text"])
        self.assertEqual({k: len(v) for k, v in systems.items()}, {"buyer": 1, "seller": 1})
        self.assertEqual(out[0]["usage"]["cache_read"], 100 * len(api.bodies))

    def test_backs_off_on_429(self):
        w = feasible_world("buyer_is_paid")
        clock = FakeClock()
        pacer = Pacer(start=4, clock=clock, sleep=clock.sleep)
        with FakeAPI(int(w["hidden"]["reservation"]), fail_first=1, retry_after="2") as api:
            sim = TwinSim("api", seller_model=H, pacer=pacer)
            sim.register(SNAP)
            out = []
            sim.run([request(w, SNAP)], out.append)
        self.assertEqual(out[0]["status"], "ok")
        self.assertEqual(out[0]["ended_by"], "buyer_accept")
        self.assertIn(2.0, clock.slept)
        self.assertEqual(pacer.limit, 2)
        self.assertEqual([e[0] for e in pacer.events], ["down"])
        self.assertEqual(api.bodies[0]["body"], api.bodies[1]["body"])  # the same request was retried

    def test_steps_up_at_most_once_a_minute(self):
        clock = FakeClock()
        p = Pacer(start=2, ceiling=16, step_s=60, clock=clock, sleep=clock.sleep)
        for _ in range(50):
            p.call(lambda: "ok")
        self.assertEqual(p.limit, 2)
        clock.t += 59
        p.call(lambda: "ok")
        self.assertEqual(p.limit, 2)
        clock.t += 1
        for _ in range(50):
            p.call(lambda: "ok")
        self.assertEqual(p.limit, 3)
        clock.t += 60
        p.call(lambda: "ok")
        self.assertEqual(p.limit, 4)
        ups = [e for e in p.events if e[0] == "up"]
        self.assertTrue(all(b[1] - a[1] >= 60 for a, b in zip(ups, ups[1:])))

    def test_gives_up_after_the_retry_cap(self):
        clock = FakeClock()
        p = Pacer(max_retries=2, clock=clock, sleep=clock.sleep)

        def boom():
            raise llm.LLMTransient("429", status=429, retry_after=1)
        with self.assertRaises(llm.LLMTransient):
            p.call(boom)
        self.assertEqual(len(clock.slept), 2)
        self.assertEqual(p.limit, 1)


class FakeProc:
    """A stream-json claude process: answers each user line with a result event."""

    def __init__(self, argv, **kw):
        self.argv, self.kw = argv, kw
        self.stdout_lines = []
        self.stdin = self
        self.stdout = self
        self.sent = []

    def write(self, s):
        msg = json.loads(s)
        self.sent.append(msg)
        text = "reply %d" % len(self.sent)
        self.stdout_lines += [json.dumps({"type": "system"}) + "\n",
                              json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": text,
                                          "usage": {"input_tokens": 3, "output_tokens": 2,
                                                    "cache_read_input_tokens": 7}}) + "\n"]

    def flush(self):
        pass

    def readline(self):
        return self.stdout_lines.pop(0) if self.stdout_lines else ""

    def close(self):
        pass

    def wait(self, timeout=None):
        return 0

    def poll(self):
        return None

    def kill(self):
        pass


class TestCliSide(unittest.TestCase):
    def test_persistent_stream_side_uses_spike_flags_and_strips_the_key(self):
        procs = []

        def popen(argv, **kw):
            procs.append(FakeProc(argv, **kw))
            return procs[-1]
        old = os.environ.get("ANTHROPIC_API_KEY")
        os.environ["ANTHROPIC_API_KEY"] = "must-not-leak"
        try:
            side = CliBackend(popen=popen).open(H, "You are a buyer.")
            t1, u1 = side.reply([{"role": "user", "content": "Hello"}], 300)
            t2, _ = side.reply([{"role": "user", "content": "Hello"}, {"role": "assistant", "content": t1},
                                {"role": "user", "content": "Rate is 1900."}], 300)
            side.close()
        finally:
            if old is None:
                os.environ.pop("ANTHROPIC_API_KEY", None)
            else:
                os.environ["ANTHROPIC_API_KEY"] = old
        self.assertEqual(len(procs), 1, "one persistent process per side")
        argv, env = procs[0].argv, procs[0].kw["env"]
        for flag in ("--tools", "--strict-mcp-config", "--setting-sources", "--disable-slash-commands",
                     "--no-session-persistence", "--input-format", "--output-format", "--verbose"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[argv.index("--model") + 1], H)
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertEqual((t1, t2), ("reply 1", "reply 2"))
        self.assertEqual(procs[0].sent[1]["message"]["content"], "Rate is 1900.")  # only the new turn is sent
        self.assertEqual(u1, {"in": 3, "out": 2, "cache_read": 7})
        for p in ("temperature", "top_p", "top_k"):
            self.assertFalse(any(p in a for a in argv))

    def test_a_hung_process_times_out(self):
        class HungProc(FakeProc):
            killed = threading.Event()

            def write(self, s):
                pass

            def readline(self):  # a real pipe blocks until output or kill
                HungProc.killed.wait(10)
                return ""

            def kill(self):
                HungProc.killed.set()
        side = CliBackend(popen=lambda argv, **kw: HungProc(argv, **kw), timeout=0.3).open(H, "You are a buyer.")
        with self.assertRaises(llm.LLMTransient) as cm:
            side.reply([{"role": "user", "content": "Hello"}], 300)
        self.assertIn("timed out", str(cm.exception))
        self.assertTrue(HungProc.killed.is_set())
        side.close()


if __name__ == "__main__":
    unittest.main()
