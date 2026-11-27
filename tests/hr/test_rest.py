"""RestTransport over real HTTP to the fake on 127.0.0.1 (no outside network): auth header, query,
JSON bodies, the Retry-After header, and the same adapter result as FakeTransport."""
import os
import threading
import unittest
from unittest import mock

from assets.fake_hr.server import make_server
from coach.contracts import Transient
from coach.hr import BranchesAdapter, RestTransport, detect
from coach.hr.shim import FakeHR


class TestRest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeHR(sleep=lambda s: None)
        self.srv = make_server(self.fake, port=0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}/api/v2"
        env = mock.patch.dict(os.environ, {"HAPPYROBOT_API_KEY": "sk_test_local0000"})
        env.start()
        self.addCleanup(env.stop)

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def test_loop_slice_over_http(self):
        slept = []
        a = detect(RestTransport(self.base), sleep=slept.append, poll_interval=0.0)
        self.assertIsInstance(a, BranchesAdapter)
        self.assertEqual(a.describe()["cluster"], "local")
        self.fake.inject("rate_limit", times=1, retry_after=2)
        main = a.read_agent("main")
        self.assertEqual(slept, [2.0])
        slot = a.make_slot("coach/http", "main")
        snap = a.write_prompt(slot, main["paragraphs"] + [{"type": "paragraph", "children": [{"text": "Book it."}]}])
        self.assertTrue(snap["prompt_md"].endswith("Book it."))
        self.assertEqual(self.fake.schema_violations, [])

    def test_missing_key_and_dead_host(self):
        with mock.patch.dict(os.environ, {"HAPPYROBOT_API_KEY": ""}):
            with self.assertRaises(RuntimeError):
                RestTransport(self.base)
        t = RestTransport("http://127.0.0.1:9/api/v2", timeout=2)
        with self.assertRaises(Transient):
            t.request("GET", "/workflows/")


if __name__ == "__main__":
    unittest.main()
