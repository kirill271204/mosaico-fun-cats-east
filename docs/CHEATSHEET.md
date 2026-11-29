# Demo day cheat sheet

Everything you need while the demo is running. For how any of it works, read
[CODE_TOUR.md](CODE_TOUR.md); for the ElevenLabs side, [VOICE_AGENT.md](VOICE_AGENT.md).

The skill and sequence tables below are a snapshot. **`just skills` is the live truth** —
run it if a policy has changed since this was written.

---

## 1. Launch

```bash
cd laptop

just up-rehearse     # dry run: the arm never moves, everything else is real
just up              # the real thing: ngrok + server + preflight + health check
```

Leave it running. **That terminal is the instrument panel**: every tool call the agent
makes logs there with its parameters, which is the only proof a parameter arrived.

```
[voice] 127.0.0.1 "GET /tool/run_skill?skill=place_on_rack&object=circle HTTP/1.1" 200 -
```

`Ctrl-C` stops it and frees the port.

### The judges' screen

**http://localhost:8787/ui** in Chrome, then `Cmd+Ctrl+F` for fullscreen. It only opens
from this Mac — from another machine or the ngrok URL it returns 403, deliberately, because
it serves the agent id.

| key | |
|---|---|
| **S** or click the portrait | start / stop the conversation |
| **D** | test bar: fake a busy skill and fake speech, no arm needed |
| **1 2 3** | force the Task 1 / 2 / 3 scene (normally follows the running skill) |
| **A** | lock / unlock automatic scene switching |
| **V** | full version — the one to use |
| **C** | fallback: scene + SO Claus only, no Mosaico row |
| **Z** | last resort: static image + official ElevenLabs widget |

While the page is live, **do not also talk to the agent from the ElevenLabs dashboard** —
that is two conversations into one robot.

---

## 2. Terminal

### Safe at any time, even mid-conversation

```bash
just skills                  # every skill and sequence, and which have a policy
just last                    # how the last run went, in the robot's own words
just last 5                  # a recap of the last five
just stats place_on_rack     # success rate from the journal
just store                   # Mosaico: how big the shared store is
just data                    # our own episodes, per skill
just check-tools             # does every tool endpoint answer?
just prompt | pbcopy         # SO Claus's system prompt
just prompt first | pbcopy   # the opening line
just mark success            # or: just mark failure "knocked it over"
```

### These drive the arm — not while the voice side is active

One arm, one serial port. Two processes reaching for it will fail, so use voice **or**
terminal, not both at once.

```bash
just skill pick_and_box bear
just skill place_on_rack circle        # aliases work: "the round one"
just skill stack_cube purple_first
just sequence tower_from_left          # 3 policies, ~58 s
just sequence tower_from_right         # 3 policies, ~66 s
just sequence rack_all_shapes          # 4 shapes,   ~96 s
just order "pack the bear and the tree"
just home                              # scripted move to the rest pose
```

**Press Enter during any run** to call that step done and move on. ACT cannot tell it has
finished and keeps moving for its whole duration, so this is how you reclaim the tail —
the terminal equivalent of saying "done" out loud.

---

## 3. Voice

### Make it move

| say | what runs |
|---|---|
| "put the polar bear in the box" | the bear — also *teddy*, *white bear*, *bear figurine* |
| "pack the snowman" | the snowman — also *frosty*, *snow man* |
| "put the christmas tree in the box" | the tree — also *xmas tree*, *fir tree*, *pine tree* |
| "put the circle on the rack" | the circle — also *round*, *the round one*, *disc* |
| "put the triangle on the rack" | the triangle — also *triangular*, *the pointy one* |
| "put the rectangle on the rack" | the rectangle — also *oblong*, *the long one* |
| "put the square on the rack" | the square |
| "build the tower from the left" | 3 policies, 58 s — also *purple at the bottom* |
| "build the tower from the right" | 3 policies, 66 s — also *green at the bottom* |
| "put all the shapes on the rack" | 4 shapes, 96 s — also *fill the rack*, *every shape* |
| "push the tower" | the squaring-up move on its own |

Single stacking moves, if a judge asks for one: *"stack the purple cube on the green one"*,
*"put the green cube down first"*, *"stack the green cube on the purple one"*.

Speech-to-text mishearings are already in the registry — "christmas three" resolves to the
tree, because it comes back that way constantly.

### Control it

| say | |
|---|---|
| **"done" / "yes" / "that's it" / "next"** | ends the step and starts the next. **Use this** — policies overrun |
| "stop" | stops everything and drops the queue |
| "try that again" | retry the last skill |
| "good" / "no, it dropped it" / "that went in crooked" | grades it; the words go in the journal verbatim |

"done" and "stop" are not the same: **stop** means the whole plan is off, **done** means that
step finished and the rest should carry on.

### Ask it about itself

| say | |
|---|---|
| "what can you do?" | the two towers, the rack, the three figurines |
| "how did that go?" | the last run in full: what was asked, the timings, the grade |
| "how reliable are you?" | success rate — refuses to invent one if nothing is graded |
| "how much have you practised?" | its own episodes in Mosaico, per skill |
| "what is Mosaico?" | the shared store: 1660 episodes from 10 teams |
| "the judge asked ..." | scolds the judge about the naughty list, then answers properly |

---

## 4. Two habits

**Say "done" the moment a step looks finished.** Otherwise the arm keeps moving for the rest
of its duration and the next step of a tower cannot start — up to ~7 s a step, ~20 s a tower.

**Grade every run.** Nothing else grades this robot: there is no automatic judge of whether a
task worked, so an ungraded run stays `unknown` for ever and `self_assessment` will correctly
refuse to give a number. One word is enough.

---

## 5. Switches, all off by default

Measured but never exercised on the real arm. **Do not turn these on until a clean run with
the current setup** — otherwise two things are being debugged at once.

| in | what it does |
|---|---|
| `skills.toml` → `[settle] enabled = true` | a step stops itself when the arm settles back at rest with the gripper empty. The automatic version of pressing Enter |
| `.env` → `MOSAICO_AUTOPUBLISH=1` | every finished run is published to Mosaico by itself, as `<TEAM>_demorun_<id>` |
| `.env` → `ROLLOUT_WARM=1` | one rollout process stays connected to the arm and only swaps the policy: ~10 s of startup per skill down to ~1 s |

`ROLLOUT_WARM` is the biggest win and the easiest to revert — set it back to `0` and the next
skill goes the old way.

---

## 6. When something breaks

**The `just up` terminal tells you which half.** A tool call arriving with its parameters
means the dashboard is fine and the problem is this side; no call arriving means the dashboard
or the prompt.

| symptom | first thing to check |
|---|---|
| the agent offers something that does not exist | a tool description is stale: `just agent-tools` and re-paste |
| it refuses a shape or a figurine it should have | `run_skill`'s `object` description, same fix |
| it assembles a tower out of single moves | the tower paragraph is missing from the system prompt |
| it asks you to rephrase "no, it dropped it" | `mark`'s `outcome` description did not land |
| the prompt or greeting seems old | the config is read when the conversation OPENS — press `S`, then `S` again |
| the voice will not start in the page | press `Z` for the official widget; failing that, talk from the ElevenLabs dashboard. The robot works either way |
| a tool endpoint fails | `just check-tools` — server, token or tunnel |
| the arm will not connect | something else is holding the port: a stray rollout, or a warm worker that did not release it |
