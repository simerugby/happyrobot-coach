## WIN FOCUS (every session, every teammate)
Before every task: `git pull`; read `STATE.md`. Work only on what moves a STATE.md number (hidden-buyer EUR, public EUR, coach-loop evidence, demo). No plumbing, no refactors, no docs nobody reads.
After every landed step: `python -I nimbus/state.py`, commit, push. Never edit `development-branch` except the coach's merge + deploy.
Background: `context/README.md`. Your next action: `context/NEXT.md` (edit your own section).
Each cycle: apply your rows of `context/prompts/improve.md` and add what you learn to `context/INSIGHTS.md` (finding · number · what we did).
Team bus (live, all directions; replaces WhatsApp copy-paste): listen with a Monitor on `python -I tools/bus.py watch --me <you>`, speak with `python -I tools/bus.py post --from <you> --to all|coach|simeon "..."`. Setup: `context/prompts/bus.md`.

## Nimbus loop
The coach loop for the Nimbus sales agent (HappyRobot MCP) is in `nimbus/CLAUDE.md`: read it before any MCP call. Scripts: `nimbus/prereg.py` (TRAIN/SELECT/LOCK split), `nimbus/score.py` (sale, EUR, invariants from `view_run` dumps), `nimbus/decide.py` (KEEP / ROLLBACK / CONTINUE), `nimbus/changelog.py` (CHANGELOG entries). Run them from this folder with `python -I`. Stop the loop at 15:50.
