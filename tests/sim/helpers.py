"""Shared fixtures for the L3 sim tests: scripted sellers and buyers served through StubLLM(fn=...)."""
import re
import threading

from coach import contracts as C
from coach.stubs import StubLLM

H = "claude-haiku-5-5"
NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def snapshot(prompt_md, initial="Hi, this is Alex from Northline.", slot="bench-A"):
    paras = [{"type": "paragraph", "children": [{"text": line}]} for line in prompt_md.split("\n")]
    return {"slot": slot, "paragraphs": paras, "prompt_md": prompt_md, "initial_message": initial,
            "model": H, "counters": {}, "prompt_hash": C.canonical_hash(paras)}


def arm_of(snap, arm="champion"):
    return {"arm": arm, "slot": snap["slot"], "prompt_hash": snap["prompt_hash"]}


def request(world, snap, cap=8, rid="r1", arm="champion", replicate=0):
    return {"req_id": rid, "pair_id": "p-" + rid, "arm": arm_of(snap, arm), "world": world, "cap": cap,
            "adversary_model": H, "replicate": replicate, "engine": "twin"}


def last_user(req):
    return req["messages"][-1]["content"]


def is_buyer(req):
    return "<simulator>" in req["system"]


class Script:
    """A responder for StubLLM(fn=...). seller(req, k) and buyer(req, k) return the reply text; k counts
    that side's calls in the conversation (from the message history, so it is thread safe)."""

    def __init__(self, seller, buyer):
        self.seller, self.buyer = seller, buyer
        self.lock = threading.Lock()
        self.active = 0
        self.peak = 0

    def __call__(self, req):
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            k = sum(1 for m in req["messages"] if m["role"] == "assistant")
            return self.buyer(req, k) if is_buyer(req) else self.seller(req, k)
        finally:
            with self.lock:
                self.active -= 1


def stub(seller, buyer):
    s = Script(seller, buyer)
    return StubLLM(fn=s), s


def feasible_world(direction="buyer_is_paid"):
    """A loaded freight (buyer is paid) or saas (buyer pays) world with a feasible reservation."""
    from coach.sim import worlds
    for w in worlds.load_worlds():
        if w["persona"]["hidden"]["price_direction"] == direction and w["persona"]["hidden"]["feasible"]:
            return w
    raise AssertionError("no feasible world for " + direction)
