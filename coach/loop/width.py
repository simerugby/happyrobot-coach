"""Twin width (N11): how many claude CLI processes this host holds, and the host-wide cap that holds it.

    width.procs_for(free_bytes, total_bytes) -> even process count that keeps host memory load <= TARGET_LOAD
    width.twin_procs(ram=width.ram)          -> (n, source): COACH_TWIN_PROCS=<n> wins, else (unset or "auto")
                                                the free-RAM count, else DEFAULT
    width.install()                          -> (cap, source): bench.procs' host-wide budget at that count, the
                                                one cap on seller + buyer processes and single-shot CLI calls

coach.py run builds the twin with 16 conversation slots (CliBackend.capacity), i.e. up to 32 claude processes
before the race's speculation; without this cap only bench/rehearsal.py capped them. The planner's tier C n_max
reads COACH_TWIN_PROCS on its own (planner.twin_procs, default 6): an auto width therefore buys decisions per hour
at the pre-registered n_max, and an explicit COACH_TWIN_PROCS also widens n_max.
"""
import ctypes
import os

PER_PROC_MB = 225     # NIGHT-PLAN width rule / SPIKE §3: ~225 MB per claude process
TARGET_LOAD = 0.80    # NIGHT-PLAN width rule: host memory load 70-85%; aim inside the band, not at its edge
FLOOR = 2             # one conversation (seller + buyer) always fits
CEILING = 16          # SPIKE §3: 16 processes measured safe at 6.6 GB
DEFAULT = 6           # bench/procs.py DEFAULT_LIMIT, when RAM cannot be read


def ram():
    """(free_bytes, total_bytes) of this host, or None."""
    try:
        if os.name == "nt":
            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return None
            return int(m.ullAvailPhys), int(m.ullTotalPhys)
        info = {}
        with open("/proc/meminfo", encoding="ascii") as f:
            for ln in f:
                k, v = ln.split(":", 1)
                info[k] = int(v.split()[0]) * 1024
        return info["MemAvailable"], info["MemTotal"]
    except Exception:  # noqa: BLE001 - unknown RAM falls back to DEFAULT
        return None


def procs_for(free, total, *, target=TARGET_LOAD, per_mb=PER_PROC_MB, floor=FLOOR, ceiling=CEILING):
    spare = free - (1.0 - target) * total
    n = int(spare // (per_mb * 2 ** 20)) if spare > 0 else 0
    n -= n % 2
    return max(floor, min(ceiling, n))


def twin_procs(ram=ram):
    raw = (os.environ.get("COACH_TWIN_PROCS") or "").strip().lower()
    if raw and raw != "auto":
        try:
            return max(1, int(raw)), "COACH_TWIN_PROCS"
        except ValueError:
            return DEFAULT, f"default (COACH_TWIN_PROCS={raw!r} is not a number)"
    got = ram()
    if not got:
        return DEFAULT, "default (RAM unknown)"
    free, total = got
    return procs_for(free, total), f"RAM: {free / 2 ** 30:.1f} of {total / 2 ** 30:.1f} GB free"


def install():
    """The host-wide cap for this process (idempotent: a cap installed first, e.g. by bench/rehearsal.py, stays).
    -> (cap, source)."""
    n, src = twin_procs()
    try:
        from bench import procs
    except ImportError:  # a product-only tree without bench/: uncapped, said out loud
        return None, "uncapped (bench/procs.py absent)"
    b = procs.install(n)
    return b.limit, (src if b.limit == n else "an earlier cap")
