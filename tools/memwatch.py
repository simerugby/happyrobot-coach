#!/usr/bin/env python3
"""memwatch.py - host memory watchdog for event day. Stdlib only; never kills anything.

    python -I tools/memwatch.py                 poll every 15 s; log to runs/memwatch.log; beep + WARN line at >= 85%
    python -I tools/memwatch.py --once          print one reading and exit (0 under the warn line, 1 at/over it)
    python -I tools/memwatch.py --warn 80 --every 10

Why: night 2 crashed at 04:24 from out-of-memory (Windows LowMemory events 04:07, 04:13, 04:24) while several
lanes ran claude-CLI twins at once. Run it in its own background terminal on the runner machine; when it warns,
lower COACH_TWIN_PROCS or stop a lane. Exit 2 = the memory probe failed.
"""
import argparse, os, platform, subprocess, sys, time


def load_pct():
    if platform.system() == "Windows":
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "$o=Get-CimInstance Win32_OperatingSystem; \"$($o.FreePhysicalMemory) $($o.TotalVisibleMemorySize)\""],
                             capture_output=True, text=True, timeout=20,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.split()
        free, total = float(out[0]), float(out[1])
    elif os.path.exists("/proc/meminfo"):
        m = {l.split(":")[0]: float(l.split()[1]) for l in open("/proc/meminfo")}
        free, total = m.get("MemAvailable", m["MemFree"]), m["MemTotal"]
    else:
        raise OSError("no memory probe for this OS")
    return round(100 - free * 100 / total, 1)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--warn", type=float, default=85.0)
    p.add_argument("--every", type=float, default=15.0)
    p.add_argument("--once", action="store_true")
    p.add_argument("--log", default=os.path.join("runs", "memwatch.log"))
    a = p.parse_args(argv)
    while True:
        try:
            pct = load_pct()
        except Exception as e:  # noqa: BLE001
            print(f"memwatch: probe failed: {e}", file=sys.stderr)
            return 2
        line = f"{time.strftime('%H:%M:%S')} RAM {pct}%" + (f"  WARN >= {a.warn}%: lower COACH_TWIN_PROCS or stop a lane" if pct >= a.warn else "")
        print(line + ("\a" if pct >= a.warn else ""), flush=True)
        if a.once:
            return 1 if pct >= a.warn else 0
        os.makedirs(os.path.dirname(a.log) or ".", exist_ok=True)
        with open(a.log, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        time.sleep(a.every)


if __name__ == "__main__":
    sys.exit(main())
