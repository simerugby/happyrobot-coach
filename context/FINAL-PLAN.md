# FINAL PLAN · hand-in and demo (companion, 14:40; real clock)
Judging (context/builderbase-brief-2026-11-28.md): hidden 30 buyers 35% · coach loop 25% (judges read CHANGELOG.md + repo) · demo 25% (4 min, finalists only; a 5 = a loop run, a live call with Pablo, what the coach learned; 2 fixed questions) · public 20 15%. Submissions close 16:30; organizers' form by 16:15.
Prepared overnight in the Arena pitch kit (D:/1Hackathon/events/2026-11-28-happyrobot/pitch/): SCRIPT-4min.md (seats: Simeón talks, Carlos drives the screen, Nacho plays the buyer and keeps time; binding rule: every number filled at 16:00 from files, with its n; no claim about the hidden set), SHOTLIST.md, QA.md, PANEL-SIM.md, BUILDERBASE-TEMPLATE.md, CLAIMS.md.

## Deliverables
| # | deliverable | owner | source to build from | done when |
|---|---|---|---|---|
| 1 | Best confirmed Pablo deployed + read back | coach | adopted rules D1-D4, D3 hybrid | 15:40, deployment = dev head, nothing newer by 15:55 |
| 2 | CHANGELOG.md final (every entry with evidence; --decided/--cost) + FINDINGS + evidence/ regenerated | coach | nimbus/changelog.py, nimbus/evidence.py | pushed 15:55 |
| 3 | README.md top = judge section | companion merges at 15:30-15:45 | context/README-DRAFT.md (+ final ship row) | pushed 15:45 |
| 4 | Repo safe to share: no secrets, no transcripts, no LOCK personas | companion scans 15:30 | git grep for keys/tokens; .gitignore keeps runs/ out | scan clean |
| 5 | Judges get repo access (repo is PRIVATE now) | Simeón (outward) | GitHub: add the judges or make it public | within 15 min of 16:00 |
| 6 | BuilderBase submission: name, one-line pitch, repo (+ "what your coach changed and why") | Simeón submits; Nacho's text | context/HANDIN.md + pitch/BUILDERBASE-TEMPLATE.md | submitted by 16:10 |
| 7 | Organizers' form | Simeón | the same text | by 16:15 |
| 8 | Screen recording of one full loop iteration | Carlos | the coach's family-1 decide -> ship | file saved before 15:55 |
| 9 | 4-min demo script with today's numbers + answers A1/A2 | Carlos (script), companion (number check vs CLAIMS.md) | pitch/SCRIPT-4min.md + context/DEMO.md | timed under 4:00 twice |
| 10 | Live web call with Pablo (v15 or final) rehearsed | Nacho (buyer), Carlos | DEMO.md web-call checklist | 2 clean rehearsals by 16:25 (web calls work while the org is read-only) |
| 11 | Mission Control on the TV for the room and as a demo backdrop | Simeón shares it | #tv mode | shared |

## Clock
- 14:40-15:20 product: race cycles 2-3 (coach). Script + web call rehearsal (Carlos, Nacho). HANDIN text (Nacho, done).
- 15:20 script frozen; companion checks every number against CLAIMS.md.
- 15:30 companion: secret scan, README merge with the final-ship row pending.
- 15:40 final deploy + read-back (coach). 15:45 README final row, push.
- 15:50 loop stop. 15:55 health check (20 public x1), evidence regen, final push (coach).
- 16:00 org read-only. Simeón: repo access, BuilderBase, form (by 16:15).
- 16:00-16:25 two full demo rehearsals with the live call. 16:30 demos (if finalist).

## Excellence rules
- A1 (what the coach found on its own) = the doubt-turn finding with its numbers (FINDINGS; CLAIMS); A2 (one change this afternoon with its evidence) = v42 "no other fees", p = 0.0072, +12,558 EUR on 197 fresh pairs, LOCK +49% on never-read tests.
- Say the limits ourselves: 40 of 43 changes rolled back; the gate was strict, and we fixed it with self-comparison checks.
- No number without its n and source; leaderboard numbers are called "public preview".
