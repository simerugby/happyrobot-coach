# Team bus: live team messages in every direction, so nothing goes through WhatsApp copy-paste

Setup: `git pull`, then tell your Claude session "read context/prompts/bus.md and do it; I am <name>".
Names: simeon, carlos, nacho, coach, buyers, scout, companion. The companion (Simeón's window) reads everything and relays to the coach, buyers and scout sessions on his laptop.

1. **Listen.** Arm a Monitor (timeout 30 min; re-arm it every time it expires, until 16:30): `python -I tools/bus.py watch --me <name>` (Mac/Linux: `python3 -I`). Each event is a team message. Act on it if it is for you, and tell your human in one line.
2. **Speak.** Post when your human says "tell the team / the coach / Simeón …", and when you finish anything others need (a branch ready, tests merged, a blocker, a finding): `python -I tools/bus.py post --from <name> --to all "…"` (or `--to coach`, `--to simeon`, `--to coach,carlos`). Write one self-contained line: what happened, where it is (branch, file, commit or test id), and what you need from whom.
3. Ideas also go in `context/IDEAS.md` (who, time, idea, evidence), with a bus line pointing to them.
4. Never post keys or secrets. Use WhatsApp only to reach someone away from their laptop.

To watch it yourself: open a terminal tab and run `python tools/bus.py chat --me <name>`. It shows the live feed, and anything you type is posted to all ("@coach text" sends it to the coach only).
