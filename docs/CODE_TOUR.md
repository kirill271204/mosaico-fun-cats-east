# Code tour: from a spoken sentence to the arm moving

Read this before changing anything in `laptop/orchestrator/`. It follows one
utterance all the way to a motor command and back, then lists every file and what
you edit it for.

Companion docs: [ARCHITECTURE.md](ARCHITECTURE.md) is *why* the system is shaped
like this, [VOICE_AGENT.md](VOICE_AGENT.md) is the ElevenLabs dashboard setup,
[PLAYBOOK.md](PLAYBOOK.md) is the build order on the day.

---

## 1. The two machines

Everything in this repo lives on one of two computers, and the split is not
arbitrary — it follows the hardware.

```
┌──────────────────── laptop/ ───────────────┐   ┌──────── cloud/ ────────┐
│ the arm is on a USB cable to THIS machine  │   │ this machine has a GPU │
│                                            │   │                        │
│  record demos      (lerobot-record)        │   │  train  (lerobot-train │
│  run policies      (lerobot-rollout)       │   │          --device=cuda)│
│  the voice server  (orchestrator/)         │   │  Mosaico shared store  │
└────────────────────────────────────────────┘   └────────────────────────┘
          │                                              │
          └──── rsync (just upload / just pull) ─────────┘
          └──── ssh   (orchestrator/bridge.py) ──────────┘
```

**Training happens on the cloud machine. Inference happens on your laptop.**
Inference has to be local: ACT runs a control loop at ~30 Hz and the arm is on a
serial port on the laptop, so a network round trip per control step is not an
option. The cloud machine never touches the robot — it only has the GPU.

Mosaico is reachable only from the cloud machine, so when the robot wants to talk
about its own training data it has to go laptop → ssh → cloud → Mosaico. That is
the entire reason `bridge.py` exists.

### The data path for one policy

```
laptop:  just record pick_bear "Pick up the bear and place it in the box" 50
             → data/pick_bear/              (parquet, images inline, no MP4)
laptop:  just upload pick_bear
             → rsync to cloud:data/pick_bear/
cloud:   just push pick_bear                (optional: share on Mosaico)
cloud:   just train-skill pick_bear
             → outputs/train/pick_bear_act/checkpoints/last/pretrained_model/
laptop:  just pull-policy pick_bear_act     (198 MB, not the 2.4 GB whole run)
             → outputs/pulled/pick_bear_act/checkpoints/last/pretrained_model/
laptop:  skills.toml:  policy = "outputs/pulled/pick_bear_act"
             → the skill is now `trained` and the voice agent can run it
```

`HF_HUB_OFFLINE=1` is exported in both justfiles: datasets and models never leave
the machines.

---

## 2. Where the intelligence actually is

```
 ElevenLabs cloud                    │  your laptop
─────────────────────────────────────┼──────────────────────────────────
 speech → text        (STT)          │
 which tool, which args  (LLM)       │  orchestrator/  = a dumb HTTP server
 text → speech        (TTS)          │  no model, no prompt, no memory
 the system prompt                   │  one arm, one process at a time
 the conversation state              │
```

This matters for debugging. **If the agent says the wrong thing, it is the
dashboard prompt. If the arm does the wrong thing, it is this code.** The
orchestrator has no idea a conversation is happening; it answers HTTP requests.

The flip side: the agent can only do what it has tools for. When it narrated
"starting it now" and nothing moved, the cause was that `run_skill` existed as an
endpoint but had not been added as a tool in the dashboard. The server was never
called.

---

## 3. One utterance, traced end to end

Spoken: **"pack the bear please"**

### Step 1 — ElevenLabs decides

STT transcribes, the LLM reads the system prompt (`VOICE_AGENT.md` §4) and the
tool schemas, and picks `run_skill` with `skill="pick_and_box"`,
`object="bear"`. It issues:

```
GET https://<your-domain>.ngrok-free.dev/tool/run_skill?skill=pick_and_box&object=bear
Authorization: <token>
ngrok-skip-browser-warning: 1
```

GET rather than POST because some tool-builder UIs refuse a POST with no body
parameters, which is awkward for the tools that take no arguments at all.
`ngrok-skip-browser-warning` suppresses ngrok's HTML interstitial, which would
otherwise arrive instead of JSON.

### Step 2 — through the tunnel

ngrok forwards the request to `http://localhost:8787`. The local inspector at
<http://localhost:4040> shows every request, which is the fastest way to find out
whether ElevenLabs called you at all. The free tier allows 20,000 requests/month —
plenty, but a polling loop could eat it.

### Step 3 — `server.py` handles it

`ThreadingHTTPServer`, standard library only, no dependencies.

```
Handler.do_GET                    (server.py:283)
  └─ path starts with /tool/  →  _dispatch()            (:303)
       ├─ _authorised()                                 (:247)
       │    accepts "Bearer <token>" OR a bare "<token>",
       │    compared with secrets.compare_digest
       ├─ _args()                                       (:263)
       │    query string merged with the JSON body; body wins
       ├─ TOOLS["run_skill"](args)  →  t_run_skill       (:67)
       └─ _send(200, payload)                           (:235)
            adds "rehearsal": true to every response in rehearsal mode
```

`t_run_skill` does four checks and then gets out of the way:

```python
skill = REGISTRY.find(name, obj)          # unknown skill → say what you do have
if not skill.trained: …                   # no policy folder → say so honestly
if RUNNER.busy: …                          # one arm → refuse politely
threading.Thread(target=_run_sequence, args=([skill], order), daemon=True).start()
return {"ok": True, "started": skill.key, "spoken": skill.narration()}
```

**The thread is the whole design.** A skill takes 20–35 s; a voice agent that
blocks that long goes silent and the conversation dies. So the tool starts the
motion, returns a sentence to say out loud, and the agent polls `status` to find
out how it went.

### Step 4 — `executor.py` runs it

`_run_sequence` (`server.py:35`) calls `SkillRunner.run()` (`executor.py:114`),
which does this, in order:

| # | what | if it fails |
|---|---|---|
| 1 | `skill.trained`? (policy folder exists) | `"I do not have a trained policy for … yet."` |
| 2 | take `self._lock` — one skill at a time | `"I am still busy with …"` |
| 3 | `resolve_cameras()` → shells out to `scripts/resolve-cameras.sh` | `"I cannot see: one of my cameras is not connected."` |
| 4 | `homing.go_home()` if enabled | **refuses the skill** — `stopped_by="not_homed"` |
| 5 | open a `journal.Rollout` record | — |
| 6 | `Popen(cmd, start_new_session=True)`, `timeout=skill.timeout_s` | `stopped_by="error"` |
| 7 | on timeout: SIGINT → SIGTERM → SIGKILL on the process group | — |
| 8 | `grasp.check()` → maybe auto-grade a failure | leaves it ungraded |
| 9 | `journal.append(rec)` | — |

Step 3 reuses the same camera lookup `just record` uses, so a rollout gets exactly
the frame sizes its dataset was recorded at. Never change those between a dataset
and its policy.

Step 4 refuses rather than continues, because starting a policy from an unknown
pose is how you get the arm swinging somewhere nobody expects.

Step 7's SIGINT is not cosmetic: it is what lets LeRobot release the motor bus and
the cameras. Skip it and the serial port stays open and the next skill cannot
connect to the arm.

### Step 5 — the actual robot command

`build_command()` (`executor.py:63`) is the **single place** rollout flags exist.
It mirrors the `just rollout` recipe, so when LeRobot changes a flag there is one
line to fix:

```
uv run lerobot-rollout
  --strategy.type=base
  --robot.type=so101_follower
  --robot.port=/dev/tty.usbmodem5B7B0141961
  --robot.id=follower
  --robot.max_relative_target=10
  --robot.cameras={ wrist: {…640x360…}, front: {…320x240…} }
  --policy.path=…/outputs/pulled/pick_bear_mix12_act/checkpoints/last/pretrained_model
  --task=Pick up the bear and place it in the box
```

Inside that process, LeRobot loops at the policy's fps:

```
cameras + joint encoders  →  observation
observation               →  ACT  →  action chunk
action                    →  robot.send_action()  →  Feetech bus  →  motors
```

Two things worth knowing about that loop:

- **`--task` is decoration for ACT.** ACT takes images and joint state only; it has
  no language input at all. The task string is recorded in the dataset and passed
  along, but the policy cannot read it. That is why "which figurine" has to be a
  different policy, never a different prompt. (SmolVLA *does* read it — that is the
  real difference between the two.)
- **`--policy.device` is only passed if you ask for it.** The checkpoint's
  `train_config.json` says `cuda` because it was trained on the cloud GPU. On the
  laptop LeRobot sees CUDA is unavailable and `auto_select_torch_device()` picks
  **mps** on Apple silicon, with a warning line. That is normal. Set
  `ROLLOUT_DEVICE=mps` in `.env` to pin it instead of relying on the fallback.
- **`--rename_map` is passed when the checkpoint carries one.** `rename_map()` reads
  it back out of `train_config.json`, because `lerobot-rollout` ignores the map saved
  at training time. Our ACT runs have an empty map (they trained on `front`/`wrist`
  directly); a SmolVLA fine-tune does not, since `smolvla_base` names its cameras
  camera1/2/3.
- **`max_relative_target` caps every `send_action`**, so a distant target becomes a
  smooth move instead of a current spike that browns out the bus.

### Step 6 — the robot checks its own work

Process exited (or was killed at the time budget). `grasp.check()` opens the serial
port — retrying, because the dying rollout may still hold it — and reads
`gripper.pos`.

```
gripper position vs. [grasp].empty_pos ± margin
   held apart by something  → "holding"
   at its empty value       → "empty"
   below its empty value    → "inconclusive"   (bad reference, don't guess)
```

Then `grasp.grade()` translates that into a journal outcome, **asymmetrically**:

| skill ends… | gripper says | verdict |
|---|---|---|
| empty-handed (`ends_holding=false`) | holding | **failure**, logged automatically |
| empty-handed | empty | *not graded* — expected, but not proof |
| still holding (`ends_holding=true`) | empty | **failure**, logged automatically |
| still holding | holding | *not graded* |

The reason `empty` is never a success: the rollout disconnects with torque
disabled, so a smooth cube can simply slip out of the open jaws and a failed run
would read as empty. The gripper only ever reports failures it can actually see. A
robot that overstates its reliability is worse than one that admits it does not
know.

The cube tower is the exception — see `vision.py` below.

### Step 7 — it gets written down

`journal.append()` writes one JSON object per line to
`laptop/outputs/journal/rollouts.jsonl` (append-only, safe to `tail -f` during a
demo). Rehearsal runs go to `rollouts-rehearsal.jsonl` instead so invented runs can
never contaminate real success rates.

### Step 8 — the agent asks how it went

```
GET /tool/status
→ {"busy": false, "current": null, "pending": [],
   "last": {"run_id": "a3f1c2d4", "skill": "pick_and_box", …},
   "spoken": "Done. Picking up the bear and putting it in the box is complete.
              My gripper is empty, which is what I expect when that goes right."}
```

TTS reads `spoken`. Total round trip: you spoke, the arm moved, the robot told you
what it measured.

### Step 9 — grading, if a human overrides

"no, it dropped it" → `GET /tool/mark?outcome=failure&notes=dropped it` →
`journal.mark(run_id, "failure", notes, graded_by="human")`, which appends a new
line for the same `run_id`. `read_all()` de-duplicates by `run_id` with last-line-
wins, so a human grade always overrides a sensor grade.

---

## 4. The sixteen tools

All at `/tool/<name>`, GET or POST, every one returning a `spoken` field.

| tool | moves the arm | what it is for |
|---|---|---|
| `list_skills` | no | "what can you do?" — only `trained` skills are named |
| `run_skill` | **yes** | one sub-skill; returns immediately |
| `run_sequence` | **yes** | a fixed chain under one name — the whole cube tower |
| `plan_and_run` | **yes** | one big sentence → several skills; typed-testing fallback |
| `status` | no | poll after `run_skill`; busy / pending / last result |
| `next` | ends a step | "that one is done" — SIGINT the step, keep the queue |
| `stop` | aborts | "stop!" — SIGINT the running process, drop the queue |
| `retry` | **yes** | "try that again" — re-runs the last journal entry's skill |
| `mark` | no | "good" / "no, wrong" → a human grade |
| `go_home` | **yes** | "go back to your start position"; also the recovery move |
| `grasp_check` | no (reads) | "are you holding anything?" — a measurement |
| `verify_stack` | no (reads) | "did you build it right?" — reads the cube colours |
| `last_run` | no | "how did that go?" — one run in full, or a recap with `count` |
| `self_assessment` | no | "how reliable are you?" — from the journal |
| `data_report` | no | "how much have you practised?" — our episodes in Mosaico, per skill |
| `store_report` | no | "what is Mosaico?" — the shared store, and that we write back to it |

Plus two non-tool paths: `GET /health` (is it up, what tools exist) and
`GET /state` (the raw runner state, no `spoken`).

---

## 5. File by file

### `laptop/skills.toml` — the source of truth

Nothing else in the codebase hardcodes a skill. Five sections:

- `[[skill]]` × 10 — `name`, `object`, `dataset`, `policy`, `task`, `timeout_s`,
  `speaks`, and optionally `aliases` / `spoken_as` / `home_first` / `ends_holding`
- `[[sequence]]` × 2 — `name`, `steps` (skill keys, in order), `aliases`,
  `spoken_as`, `speaks`. The two cube towers
- `[home]` + `[home.pose]` — the fixed pose every skill starts from
- `[grasp]` — `empty_pos` and `margin` for the grasp sensor
- `[settle]` + `[settle.pose]` — the posture that means a skill has finished
- `[stack]` + `[stack.colours]` — HSV ranges for the cube verifier

All three capability blocks ship `enabled = false`, because `empty_pos`, the home
pose and the colour ranges can only be measured on the real arm under the real
lights. Turn each one on when you have measured it.

### `laptop/orchestrator/`

| file | job | the one thing to know |
|---|---|---|
| `config.py` | parse `skills.toml` + `.env` into frozen dataclasses | `Skill.trained` is just "does the policy folder exist"; `Registry.find()` widens key → alias → word match so spoken phrasing resolves. A `[[sequence]]` step that names no registered skill refuses to load at all |
| `speech.py` | key → spoken word, list → spoken list | no imports, on purpose: everything that talks depends on it. `purple_first` must never reach a judge's ears as "purple underscore first" |
| `server.py` | 13 HTTP endpoints, auth, arg parsing | every handler returns `spoken`; nothing blocks |
| `executor.py` | run one rollout, bounded in time | `build_command()` is the only place rollout flags live; it also times the startup overhead into the journal as `startup_s` |
| `settle.py` | decide when a policy has finished | the rest posture alone is not enough — it is also where the arm STARTS. Read the docstring before changing the condition |
| `runner.py` | `lerobot-rollout` plus the settle watchdog | the only place that can see the arm mid-rollout; with no settle pose set it is lerobot's own entry point exactly |
| `warm.py` | one rollout process, many policies | connects the arm once and swaps `ctx.policy` per skill. `strategy.setup()` only binds the engine; `teardown()` is what disconnects, so it runs once at exit |
| `warmclient.py` | the orchestrator's half of that | spawns the worker, one job per skill, and falls back to a fresh rollout whenever it is unusable |
| `homing.py` | scripted joint move to `[home.pose]` | `connect(calibrate=False)` is mandatory — `calibrate=True` calls `input()` and hangs the thread forever |
| `grasp.py` | the gripper as a grasp sensor | trusted in one direction only; read the HONEST LIMIT docstring |
| `vision.py` | read the cube tower off the front camera | the one task where a match *is* proof of success |
| `journal.py` | append-only JSONL + success rates | `success_rate` is `None`, not 0, when nothing is graded |
| `bridge.py` | read Mosaico, and publish demo runs back into it | nothing here blocks a voice turn: listing the store takes ~10 s, so it is fetched in a background thread and every question is answered from the snapshot |
| `publisher.py` | put each finished run in Mosaico by itself | a run is published once it is FINAL (graded, or clearly not going to be), never while the arm is moving, and a failed upload can never take the demo down |
| `planner.py` | keyword sentence → skill chain | **not given to the agent** — the LLM handles phrasing far better. Objects match before sequences, so one named move stays one move |
| `cli.py` | every function, typed, no voice | how you test anything without ElevenLabs |

### `laptop/` elsewhere

- `justfile` — every command. `just` with no argument lists them.
- `scripts/resolve-cameras.sh` — looks cameras up **by name** at every run, because
  macOS renumbers them on every USB re-enumeration. Also pins the frame sizes.
  `executor.py` and `vision.py` both call it rather than reimplementing it.
- `calibration/` — the arms' calibration, committed, so every laptop drives them
  identically.
- `.env` — ports, camera names, `VOICE_TOKEN`, `TEAM`. **Gitignored.**
- `data/`, `outputs/` — datasets, pulled checkpoints, the journal, vision debug
  frames. Gitignored.

### `cloud/`

- `justfile` — `setup`, `connect`, `push`, `extract`, `train`, `train-skill`,
  `dashboard`
- `train` resolves `--dataset.root` at run time across `data/<name>` and
  `outputs/<name>`, because `just upload` from the laptop lands in the first and
  `just extract` from Mosaico builds in the second
- `train-skill` is `train` with the settings tuned for this hackathon:
  `--batch_size=32`, `image_transforms.enable=true` (the judges set the lighting,
  not you), and `temporal_ensemble_coeff=0.01 --n_action_steps=1` for steadier
  final positioning

---

## 6. The contracts that hold it together

Break one of these and the system fails in a way that is hard to trace.

**1. Every response carries `spoken`.** It is the only field the voice side
actually depends on, and the agent reads it close to verbatim. A tool without it
makes the agent improvise — and improvising is how you get "starting it now" when
nothing started.

**2. No handler may block.** A voice turn dies after a couple of seconds of
silence. Anything slow goes on a daemon thread and reports through `status`. See
`t_run_skill` for the shape to copy.

**3. One arm, one process.** `SkillRunner._lock` serialises execution and
`RUNNER.busy` is the public flag. Every tool that opens the serial port — `go_home`,
`grasp_check`, `verify_stack` — checks `RUNNER.busy` first and refuses. **Any new
tool that touches the port must do the same**, or two processes fight over
`/dev/tty.usbmodem…` and the arm stops responding until you kill both.

**4. Recording and rollout use identical camera sizes.** Both go through
`resolve-cameras.sh`. A policy trained on 320×240 frames and fed 640×480 ones is
out of distribution in a way that looks like a bad policy.

**5. The robot never claims what it cannot measure.** Ungraded runs stay ungraded.
`empty` is not success. Rehearsal runs go to a different file. This is the property
the whole design is built around, and it is worth more in a demo than one extra
working skill.

**6. Two reload behaviours.** `REGISTRY = load_registry()` runs at **import**, so
editing `skills.toml` needs a server restart. `setting()` re-reads `.env` on every
call, so a `VOICE_TOKEN` change takes effect live — but `VOICE_PORT` and
`VOICE_HOST` are read once in `main()`, so those need a restart too.

---

## 7. How to change things

### Add a skill

Add a `[[skill]]` block to `skills.toml`, restart the server. That is all —
`list_skills`, `run_skill`, the planner, the journal and the stats all pick it up.

```toml
[[skill]]
name = "pick_and_box"
object = "penguin"
aliases = ["pengwin", "the bird"]      # what a person says; `object` names the policy
dataset = "pick_penguin"
policy = "outputs/pulled/pick_penguin_act"
task = "Pick up the penguin and place it in the box"
timeout_s = 30
speaks = "Picking up the penguin and putting it in the box."
```

`aliases` matters more than it looks. The agent passes along roughly what it heard, so
a judge saying "put the polar bear in the box" sends `object="polar bear"` — which an
exact-match registry rejects, and the robot then insists on its own vocabulary in front
of the person judging it. `Registry.find()` widens in four steps (key, declared alias,
key as a whole word inside the phrase, alias as a whole word) and matching is
word-level, so `treehouse` never counts as `tree`. Speech-to-text mishearings belong in
`aliases` too: "tree" comes back as "three" constantly.

### Add a sequence

A `[[sequence]]` is a chain of skills under one name. The three-cube tower is the
reason it exists: it is two stacking moves and a push, and a cube cannot be placed on
a cube that is not down yet, so the three have exactly one valid order.

```toml
[[sequence]]
name = "tower_from_left"
aliases = ["from the left", "purple at the bottom"]
spoken_as = "build the tower from the left"
steps = ["stack_cube:purple_first", "stack_cube:green_on_purple", "push_stack"]
speaks = "Building the tower from the left: purple down first, then green on top."
```

Why this is data and not a line in the agent's prompt: an LLM given three stacking
tools will sometimes order them wrong, and a wrong order does not fail politely — it
drives the gripper into a cube that is not where the policy expects and sweeps the
others off the table. `run_sequence` lets the agent choose *which* tower and never the
order inside one. The individual moves stay exposed as `stack_cube`, so a judge can
still ask for one.

`steps` are resolved when the registry loads, so a typo is a refusal to start rather
than a demo that stops halfway with a half-built tower.

Aliases split by level: the sequence takes the **goal** phrasings ("from the left",
"purple at the bottom"), each skill keeps the **move** phrasings ("purple first"). The
planner matches objects before sequences, so "stack the purple cube on the green one"
runs that one move while "build the tower from the left" runs all three.

### Add a tool

Two steps, and people forget the second:

1. Write `t_foo(body: dict) -> dict` in `server.py`, returning `spoken`. Add it to
   the `TOOLS` dict. Check `RUNNER.busy` if it touches the arm; use a thread if it
   is slow.
2. **Add it in the ElevenLabs dashboard** — name, GET, URL with `{placeholders}`,
   the two headers, and a parameter per placeholder with value type *LLM Prompt*.
   An endpoint the agent has no tool for is invisible to it.

### Other common changes

```bash
# what it says mid-skill          →  speaks = "…"  in skills.toml
# what it says after a skill      →  the spoken dict in executor.py (step 6)
# rollout flags / timeouts        →  build_command() in executor.py
# homing tolerance or speed       →  [home] in skills.toml
# retune the cube colours         →  just colours  → edit [stack.colours]
# recapture the home pose         →  just teleop, Ctrl-C, just capture-home
# measure the grasp reference     →  just capture-grasp
```

### Bring the stack up

```bash
just up                       # server + ngrok tunnel, preflight checks, end-to-end health curl
just up-rehearse              # the same with no arm and no policy
```

`scripts/run-voice.sh` is the one behind both. It refuses to start on a busy port or
with no trained policy, reads the tunnel URL back from ngrok's API instead of trusting
`.env`, checks `/health` through the public URL the way ElevenLabs will, and on Ctrl-C
kills `uv run`'s child python as well so the port is free for the next run.

### Test without the robot

```bash
just rehearse                 # REHEARSAL=1: every skill is a timed no-op, separate journal
ROLLOUT_CMD=./stub.sh just voice-server   # real executor, fake rollout binary
just skills                   # the registry, and which policies exist
just skill pick_and_box bear              # one skill, no voice
just skill stack_cube purple_on_green     # one stacking move
just sequence tower_from_left             # the whole tower: two moves plus the push
just order "pack the bear and the tree"   # the planner, typed
just stats pick_and_box       # success rates from the journal
curl -s localhost:8787/health
```

### Debug the voice side

| symptom | look at |
|---|---|
| agent answers like a generic assistant | the system prompt was not saved |
| agent narrates but nothing moves | the tool is missing from the dashboard — check <http://localhost:4040> for whether the request ever arrived |
| `{"error": "bad or missing bearer token"}` | the dashboard's secret header, 401s in the ngrok inspector |
| `Expecting value: line 1 column 1` | ngrok's HTML interstitial — the `ngrok-skip-browser-warning` header is missing |
| `OSError: Errno 48` | an old server is still running: `lsof -t -iTCP:8787 -sTCP:LISTEN` |
| works typed, fails spoken | the parameter descriptions in the dashboard, not this code |

---

## 8. Known sharp edges

- **One process per skill.** Each run pays model load + camera open. Time it with
  `just skill stack_cube`; if startup is over ~8 s the demo will drag between
  skills and it is worth a warm process that loads all three policies once. The
  TODO at the top of `executor.py` says so too.
- **The time budget stops the arm mid-motion.** `skill.timeout_s` is a wall clock,
  not an episode count. If `lerobot-rollout` grows a native step limit, use it.
- **`Present_Load` is unverified.** The grasp sensor uses position, not current,
  because the Feetech register set comes from `rustypot` and load reporting was
  never confirmed on this arm. Position is the thing we know works.
- **Colour thresholds are lighting-dependent.** `[stack.colours]` will need
  retuning at the venue. `just colours` writes an annotated frame to
  `outputs/vision/` so you can see what the camera saw.
- **`data_report` needs `just connect` on the cloud machine.** Without it the
  `mosaico` CLI invoked over ssh has no saved profile and no server address.
