"""L1 hr: the HappyRobot adapter (CONTRACT.md "HappyRobot adapter", R20).

    t = FakeTransport(mode="branches")          # or RestTransport(base_url, key_env="HAPPYROBOT_API_KEY")
    a = detect(t)                               # BranchesAdapter | VersionsAdapter
"""
from ..contracts import Conflict, Mismatch, RateLimited, Refused, Transient  # noqa: F401 (the interface errors)
from . import probe, subset  # noqa: F401
from .adapter import HANDLERS, BranchesAdapter, VersionsAdapter, detect  # noqa: F401
from .transport import EU, US, FakeTransport, RestTransport, Transport  # noqa: F401
