"""coach.llm.complete: argument caps, schema retry-once, and the cli / api / stub backends without live calls."""
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from coach import contracts as C
from coach import llm
from coach.stubs import StubLLM

H = "claude-haiku-5-5"
TAG_SCHEMA = {"type": "object", "required": ["code"], "additionalProperties": False,
              "properties": {"code": {"type": "string", "enum": ["CLOSE_NO_ASK", "OBJ_MONOLOGUE"]}}}


class Env:
    """Set env vars for one test and restore them."""
    def __init__(self, **kv):
        self.kv, self.old = kv, {}

    def __enter__(self):
        for k, v in self.kv.items():
            self.old[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return self

    def __exit__(self, *a):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class Args(unittest.TestCase):
    def test_caps_and_closed_sets(self):
        s = StubLLM(default="ok")
        for kw in ({"max_tokens": 0}, {"max_tokens": None}, {"effort": "extreme"}):
            with self.assertRaises(ValueError):
                s.complete(H, "s", "q", **kw)
        with self.assertRaises(ValueError):
            s.complete("claude-3-opus", "s", "q")
        with self.assertRaises(ValueError):
            s.complete(H, "s", [{"role": "user", "content": "q"}, {"role": "assistant", "content": "prefill"}])
        with self.assertRaises(ValueError):
            llm._complete("gpt", s, H, "s", "q")

    def test_default_backend_is_stub_and_needs_a_stub(self):
        with Env(COACH_LLM=None, COACH_LLM_STUB=None):
            llm.set_stub(None)
            with self.assertRaises(llm.LLMError):
                llm.complete(H, "s", "q")
            llm.set_stub(StubLLM(default="from stub"))
            try:
                r = llm.complete(H, "s", "q")
            finally:
                llm.set_stub(None)
        self.assertEqual((r["text"], r["backend"], r["json"]), ("from stub", "stub", None))


class Schema(unittest.TestCase):
    def test_valid_first_time(self):
        r = StubLLM(queue=['```json\n{"code": "CLOSE_NO_ASK"}\n```']).complete(H, "s", "q", schema=TAG_SCHEMA)
        self.assertEqual(r["json"], {"code": "CLOSE_NO_ASK"})

    def test_retry_once_with_errors_appended(self):
        s = StubLLM(queue=['{"code": "MADE_UP"}', 'Sure: {"code": "OBJ_MONOLOGUE"}'])
        r = s.complete(H, "s", "q", schema=TAG_SCHEMA)
        self.assertEqual(r["json"], {"code": "OBJ_MONOLOGUE"})
        self.assertEqual(len(s.calls), 2)
        retry_msgs = s.calls[1]["req"]["messages"]
        self.assertEqual([m["role"] for m in retry_msgs], ["user", "assistant", "user"])
        self.assertIn("failed validation", retry_msgs[-1]["content"])
        self.assertIn("$.code", retry_msgs[-1]["content"])
        self.assertGreater(r["usage"]["in"], 0)

    def test_second_miss_raises_schema_error(self):
        s = StubLLM(queue=["not json", '{"code": 3}', "never used"])
        with self.assertRaises(C.SchemaError) as cm:
            s.complete(H, "s", "q", schema=TAG_SCHEMA)
        self.assertEqual(len(s.calls), 2)
        self.assertTrue(cm.exception.errors)

    def test_kind_name_and_callable_schemas(self):
        tag = C.example("Tag")
        r = StubLLM(queue=[json.dumps(tag)]).complete(H, "s", "q", schema="Tag")
        self.assertEqual(r["json"], tag)
        with self.assertRaises(C.SchemaError):
            StubLLM(default='{"req_id": 1}').complete(H, "s", "q", schema="Tag")
        r = StubLLM(queue=["[1, 2]"]).complete(H, "s", "q", schema=lambda v: [] if isinstance(v, list) else ["list"])
        self.assertEqual(r["json"], [1, 2])


class Cli(unittest.TestCase):
    def setUp(self):
        self.seen = {}
        self.orig = llm._run_process

        def fake(argv, stdin_text, env, cwd, timeout):
            self.seen.update(argv=argv, stdin=stdin_text, env=env, cwd=cwd, cwd_files=os.listdir(cwd))
            events = [{"type": "system", "subtype": "init"},
                      {"type": "assistant", "message": {"content": [{"type": "text", "text": "hi"}]}},
                      {"type": "result", "subtype": "success", "is_error": False, "result": '{"code": "CLOSE_NO_ASK"}',
                       "usage": {"input_tokens": 10, "cache_creation_input_tokens": 5,
                                 "cache_read_input_tokens": 600, "output_tokens": 7}}]
            return 0, "\n".join(json.dumps(e) for e in events) + "\n", ""
        llm._run_process = fake

    def tearDown(self):
        llm._run_process = self.orig

    def test_spike_flags_and_stripped_key(self):
        with Env(COACH_LLM="cli", ANTHROPIC_API_KEY="sk-test", ANTHROPIC_AUTH_TOKEN="tok"):
            r = llm.complete(H, "be a buyer", "hello", schema=TAG_SCHEMA, effort="low", max_tokens=300)
        a = self.seen["argv"]
        self.assertEqual(a[1], "-p")
        for flag, val in (("--model", H), ("--effort", "low"), ("--tools", ""), ("--setting-sources", ""),
                          ("--input-format", "stream-json"), ("--output-format", "stream-json")):
            self.assertEqual(a[a.index(flag) + 1], val, flag)
        for flag in ("--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence", "--verbose",
                     "--system-prompt"):
            self.assertIn(flag, a)
        self.assertTrue(a[a.index("--system-prompt") + 1].startswith("be a buyer"))
        self.assertNotIn("ANTHROPIC_API_KEY", self.seen["env"])
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN", self.seen["env"])
        self.assertEqual(self.seen["env"]["CLAUDE_CODE_MAX_OUTPUT_TOKENS"], "300")
        self.assertEqual(self.seen["cwd_files"], [])                 # runs from an empty dir
        self.assertFalse(os.path.exists(self.seen["cwd"]))            # and cleans it up
        line = json.loads(self.seen["stdin"])
        self.assertEqual((line["type"], line["message"]["content"]), ("user", "hello"))
        self.assertEqual(r["backend"], "cli")
        self.assertEqual(r["json"], {"code": "CLOSE_NO_ASK"})
        self.assertEqual(r["usage"], {"in": 15, "out": 7, "cache_read": 600})
        for p in llm.SAMPLING_PARAMS:
            self.assertFalse(any(p in x for x in a))

    def test_long_system_goes_to_a_file_and_history_is_rendered(self):
        with Env(COACH_LLM="cli"):
            llm.complete(H, "x" * 25000, [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"},
                                          {"role": "user", "content": "c"}])
        a = self.seen["argv"]
        self.assertIn("--system-prompt-file", a)
        self.assertNotIn("--system-prompt", a)
        self.assertEqual(self.seen["cwd_files"], ["system.md"])
        content = json.loads(self.seen["stdin"])["message"]["content"]
        self.assertIn("<assistant>\nb\n</assistant>", content)
        self.assertTrue(content.endswith("c"))

    def test_error_result_raises(self):
        llm._run_process = lambda *a, **k: (1, json.dumps({"type": "result", "is_error": True,
                                                            "result": "API Error: rate limit"}), "")
        with Env(COACH_LLM="cli"), self.assertRaises(llm.LLMTransient):
            llm.complete(H, "s", "q")
        llm._run_process = lambda *a, **k: (1, "", "boom")
        with Env(COACH_LLM="cli"), self.assertRaises(llm.LLMTransient):
            llm.complete(H, "s", "q")


class _Handler(BaseHTTPRequestHandler):
    log = []
    status = 200

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        _Handler.log.append({"path": self.path, "headers": dict(self.headers), "body": body})
        if _Handler.status != 200:
            self.send_response(_Handler.status)
            self.send_header("retry-after", "7")
            self.end_headers()
            self.wfile.write(b'{"type":"error"}')
            return
        out = {"type": "message", "stop_reason": "end_turn",
               "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": '{"code": "OBJ_MONOLOGUE"}'}],
               "usage": {"input_tokens": 20, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": 0,
                         "output_tokens": 9}}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        _Handler.log.clear()
        _Handler.status = 200

    def test_body_headers_and_usage(self):
        with Env(COACH_LLM="api", ANTHROPIC_API_KEY="sk-test", ANTHROPIC_BASE_URL=self.base):
            r = llm.complete("claude-sonnet-5-5", "judge", "q", schema=TAG_SCHEMA, effort="high", max_tokens=500)
        [call] = _Handler.log
        b, h = call["body"], {k.lower(): v for k, v in call["headers"].items()}
        self.assertEqual(call["path"], "/v1/messages")
        self.assertEqual((h["x-api-key"], h["anthropic-version"]), ("sk-test", llm.API_VERSION))
        self.assertEqual((b["model"], b["max_tokens"]), ("claude-sonnet-5-5", 500))
        self.assertEqual(b["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertTrue(b["system"][0]["text"].startswith("judge"))
        self.assertEqual(b["output_config"], {"effort": "high"})
        for p in llm.SAMPLING_PARAMS + ("thinking",):
            self.assertNotIn(p, b)
        self.assertEqual(r["json"], {"code": "OBJ_MONOLOGUE"})
        self.assertEqual(r["usage"], {"in": 1020, "out": 9, "cache_read": 0})
        self.assertEqual(r["backend"], "api")

    def test_429_is_transient_with_retry_after(self):
        _Handler.status = 429
        with Env(COACH_LLM="api", ANTHROPIC_API_KEY="sk-test", ANTHROPIC_BASE_URL=self.base):
            with self.assertRaises(llm.LLMTransient) as cm:
                llm.complete(H, "s", "q")
        self.assertEqual((cm.exception.status, cm.exception.retry_after), (429, 7.0))
        _Handler.status = 400
        with Env(COACH_LLM="api", ANTHROPIC_API_KEY="sk-test", ANTHROPIC_BASE_URL=self.base):
            with self.assertRaises(llm.LLMError) as cm:
                llm.complete(H, "s", "q")
        self.assertNotIsInstance(cm.exception, llm.LLMTransient)

    def test_missing_key(self):
        with Env(COACH_LLM="api", ANTHROPIC_API_KEY=None), self.assertRaises(llm.LLMError):
            llm.complete(H, "s", "q")


if __name__ == "__main__":
    unittest.main()
