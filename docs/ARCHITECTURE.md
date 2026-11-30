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
them is what makes "pack the snowman" mean something different from "pack the bear". Short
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

**Every skill starts from the same pose, by construction.** Chained skills fail when
skill N+1 starts somewhere skill N's demos never covered. Rather than trust each policy
to park tidily, `homing.py` drives the arm to a fixed pose with a scripted joint move
before each skill. If it cannot get there, the skill is **refused** rather than started
from an unknown pose — a policy launched from out-of-distribution state is how the arm
ends up swinging somewhere nobody expected.

**The robot grades itself, and says so.** Every rollout is appended to
`laptop/outputs/journal/rollouts.jsonl` with its outcome. `self_assessment` turns the last
N graded runs of a skill into one spoken sentence, and `data_report` queries Mosaico live.
That is the "robot explains itself by querying its own Mosaico data" item and most of the
"use of collected data" points, from a file that costs nothing to maintain because the
executor writes it automatically.

**The gripper grades the robot's own failures.** Grading by hand means your success
rates are only as good as whoever remembered to say "good". The gripper is a normalised
0–100 joint, so `get_observation()` reports where the jaws actually are: shut on nothing
it reaches its closed value, shut on an object it reads higher. After a put-it-in-the-box
skill, jaws that are still held apart mean the toy never got there, and the run grades
itself as a failure with no human in the loop. When a judge asks how you know a run
worked, that is a physical answer rather than "we marked it".

It is trusted in **one direction only**. `lerobot-rollout` disconnects with torque
disabled, so by the time the serial port is free the gripper is unpowered: an irregular
figurine usually stays wedged and still reads as held, but a smooth cube can slip out and
a failed run would read as empty. So "empty" never auto-grades a success — it is only the
expected end state — and only a failure the gripper can actually see is recorded. Measure
the reference values with `just capture-grasp`; a human `just mark` always overrides. For
the cube tower the gripper is the weaker signal and the cubes' colours are the stronger
one: verify that task by camera, not by jaws.

**The camera grades the cube tower, and that one counts both ways.** The cubes are
different colours, so the goal state is machine-readable in a way "did the toy land in
the box" is not. `vision.py` reads one frame from the front camera, thresholds each
colour in HSV, and sorts the blobs by height to get the stack bottom-to-top. It also
checks they line up vertically, so three cubes in a row are not reported as a tower.

Because that really is the goal state, a match **does** grade a success here — the one
place in the system where a measurement can confirm a success rather than only catch a
failure. It needs an expected order to compare against, which is what makes asking the
operator worth doing: *"Which colour do you want at the bottom?"* turns a fixed task into
one of six orderings you cannot have pre-trained for, and gives the robot something to
check its own work against. With no expected order it just reports what it built.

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

## The home pose

```bash
just teleop         # move the follower by hand to the pose you want, Ctrl-C
just capture-home   # prints a [home.pose] block
# paste it into laptop/skills.toml and set enabled = true under [home]
just home           # check the arm goes there from wherever it is
```

Mechanics that matter, all verified against lerobot 0.7's `SOFollower`:

- `max_relative_target` (10° by default in `.env`) clamps **every** `send_action`, so one
  command does not reach a distant target. Homing is a loop that steps toward the pose
  until the measured position is inside tolerance — not a single command.
- It connects with **no cameras**: faster, and it does not fight the rollout process for
  the camera device.
- It connects with `calibrate=False` deliberately. With `calibrate=True`, an arm whose
  calibration does not match calls `input()`, which would hang a voice-server thread
  forever with nothing printed.
- It disconnects with `disable_torque_on_disconnect=False`, so the motors keep holding the
  pose instead of letting the arm sag in the gap before the policy takes over.

**Tolerance is per joint, and loose on purpose**: 2° on the five body joints, 4 units on
the gripper (which is normalised 0–100, not degrees). Tightening these does not make
chaining more reliable — it just makes homing time out. What makes chaining reliable is
recording demos from a *spread* of start poses wide enough to contain this tolerance.

**Leave `gripper` out of `[home.pose]`** to home the arm without disturbing whatever it is
holding. Homing with a grasped object otherwise drags it across the scene.

## Files

| File | What it owns |
|---|---|
| `laptop/skills.toml` | the sub-skill registry: policy path, task string, timeout, what to say. Edit this, not the code, when a policy lands |
| `orchestrator/config.py` | loads the registry and `.env`; `Skill.trained` is the single check for "do we have this policy" |
| `orchestrator/executor.py` | runs one skill as a bounded `lerobot-rollout` subprocess, in its own process group so it can be killed cleanly |
| `orchestrator/homing.py` | scripted move to the fixed home pose, so every skill starts from the same state |
| `orchestrator/grasp.py` | reads the gripper as a grasp sensor, so a rollout can grade its own failures |
| `orchestrator/vision.py` | reads the cube tower's colours off the front camera, bottom to top |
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
   Homing recovers from this before the next skill, so it is no longer a chaining problem,
   but check `uv run lerobot-rollout --help` for a native episode or step limit anyway — a
   policy that ends on its own is better than one cut off.
3. **Colour thresholds are lighting-dependent.** The HSV ranges in `[stack.colours]` are
   starting points, not calibrated values. Run `just colours` under the judging station's
   lights before trusting them; it writes an annotated frame to `outputs/vision/` so
   tuning is looking rather than guessing. A blown-out highlight on a glossy cube reads as
   white, not as its colour, so watch the reported blob areas.
4. **Grading is only half automatic.** The gripper catches "it never let go", which is the
   common failure. It cannot see a toy dropped next to the box rather than in it, so
   someone still confirms successes by voice or `just mark success`. The journal records
   `graded_by` as `auto` or `human` so the two are never confused.
5. **`VOICE_TOKEN` empty means anyone on the network can move the arm.** Fine on a private
   network, not on conference wifi with a tunnel open.
6. **Homing adds a serial connect/disconnect per skill.** It uses no cameras, so it is much
   cheaper than the rollout's own startup, but it does briefly own the motor bus. It cannot
   overlap a rollout — the runner's lock guarantees that — so if the bus ever looks busy,
   suspect a `lerobot-rollout` that was killed without releasing it.
