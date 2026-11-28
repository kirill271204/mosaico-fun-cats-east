# One architecture, every scoring category

Robot task success is 45 of 100 points and depends on demo luck. The other 55, plus the
5-point data bonus, depend on design choices that can be made before the arm works at
all. This architecture is built so that one system earns in every category at once.

```
  judge speaks
       │
       ▼
  ElevenLabs voice agent  ──────────────── tool calls over HTTPS (tunnel)
       │                                             │
       │  decides the ORDER of skills                ▼
       │  handles novel phrasing              laptop/orchestrator/server.py
       │  reads `spoken` back out loud                │
       │                                   ┌──────────┼───────────────┐
       │                                   ▼          ▼               ▼
       │                              executor     journal         bridge
       │                            one skill,   every rollout,   ssh → cloud
       │                            bounded in   graded           → mosaico CLI
       │                            time         success/failure
       │                                   │          │               │
       └───────────────────────────────────┘          │               │
                    ▼                                 ▼               ▼
            lerobot-rollout                 outputs/journal/    Mosaico: our
            one short ACT policy            rollouts.jsonl      episodes + every
            per sub-skill                                       team's
```

## Why it is shaped like this

**Short sub-skills, not one policy per task.** ACT never sees the task string — only
images and joint positions. So a single policy *cannot* be told which figurine to pick;
asking it in a different sentence changes nothing. The language understanding has to live
above the policy. One policy per (skill, object) pair plus a planner that chooses between
them is what makes "pack the snowman" mean something different from "pack Santa". Short
skills also train faster, succeed more often, and can be retried individually — a failed
grasp costs one retry instead of the whole task.

**The voice agent plans; the server only executes.** `run_skill` does one thing and the
agent chains calls. That is why unseen phrasings work: the generalisation lives in the
LLM, not in a parser we wrote. `laptop/orchestrator/planner.py` is a keyword fallback so
the robot half can be developed and demoed with no microphone, no tunnel and no API key —
do not make it the demo path.

**Tool calls return immediately.** A skill takes 20–35 seconds. A voice agent that blocks
that long on a tool call goes silent and the conversation dies. `run_skill` starts the
motion, returns a sentence to say, and the agent polls `status`. Every response carries a
`spoken` field written to be read out verbatim.

**The robot grades itself, and says so.** Every rollout is appended to
`laptop/outputs/journal/rollouts.jsonl` with its outcome. `self_assessment` turns the last
N graded runs of a skill into one spoken sentence, and `data_report` queries Mosaico live.
That is the "robot explains itself by querying its own Mosaico data" item and most of the
"use of collected data" points, from a file that costs nothing to maintain because the
executor writes it automatically.

**Ungraded runs are never counted as successes.** `journal.stats` reports `graded` and
`ungraded` separately and returns `success_rate: None` when nothing is graded, so the
robot says "none of those runs were graded" instead of inventing a number. A judge who
catches the robot overstating its own reliability will not believe the rest of the demo.

## The one constraint that shapes the data path

**Only the cloud machine can reach Mosaico, and only the laptop can reach the arm.** So
the robot's spoken self-assessment has to cross that gap. It crosses it over the same ssh
host as `just upload` / `just pull`:

```
laptop (arm, voice)  ──ssh CLOUD_HOST──▶  cloud machine  ──▶  Mosaico
```

`bridge.py` does this, with a 12-second timeout and an honest "I cannot reach my data
store right now" on failure rather than a hung voice turn. It needs `just connect` to have
been run once on the cloud machine — that saves the default `mosaico` profile, which is how
the CLI knows the server address when invoked over ssh instead of through the cloud
justfile. **Test this before the demo**, because an ssh prompt or an unsaved profile turns
the flagship self-explanation feature into silence.

Because the round trip is a second or two, the split is: **journal for anything live**
(success rates, last run, retry) and **Mosaico for the shared picture** (how many episodes
exist, ours versus everyone's).

## Files

| File | What it owns |
|---|---|
| `laptop/skills.toml` | the sub-skill registry: policy path, task string, timeout, what to say. Edit this, not the code, when a policy lands |
| `orchestrator/config.py` | loads the registry and `.env`; `Skill.trained` is the single check for "do we have this policy" |
| `orchestrator/executor.py` | runs one skill as a bounded `lerobot-rollout` subprocess, in its own process group so it can be killed cleanly |
| `orchestrator/journal.py` | append-only rollout log, grading, success rates, the spoken sentence |
| `orchestrator/bridge.py` | Mosaico queries via ssh to the cloud machine |
| `orchestrator/planner.py` | sentence → skill sequence, fallback only |
| `orchestrator/server.py` | the nine tool endpoints |
| `orchestrator/cli.py` | the same thing, typed, for development without voice |

## Known limits, in the order they will bite

1. **Each skill call starts a fresh process**, so it pays model load and camera open — a
   few seconds. Time it with `just skill stack_cube` early. If startup is over ~8 s the
   demo drags between skills and you want a warm process that loads every policy and opens
   the cameras once. The subprocess path stays as the fallback.
2. **A skill stopped on its timeout stops mid-motion** and leaves the arm wherever it was.
   Check `uv run lerobot-rollout --help` for a native episode or step limit and prefer it
   over the wall-clock stop in `executor._stop()`.
3. **Grading is manual.** Someone has to say "good" or "that was wrong", by voice or
   `just mark success`. Ungraded runs are honestly reported as ungraded, but a demo where
   nothing is graded has no success rate to show. Make grading part of the script.
4. **`VOICE_TOKEN` empty means anyone on the network can move the arm.** Fine on a private
   network, not on conference wifi with a tunnel open.
