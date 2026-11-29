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
| **M** or the **mic** button | mute / unmute the microphone — use it between questions so room noise does not reach the agent |
| **Enter** | this step is done — move on. Same key, same meaning as the terminal |
| **Esc** | stop everything and drop the queue |
| **V** | full version — the one to use |
| **C** | fallback: scene + SO Claus only, no Mosaico row |
| **Z** | last resort: static image + official ElevenLabs widget |

When the mic is muted the screen says so in three places at once — the status line reads
**MIC MUTED**, the portrait goes grey, and the button turns red. A dead mic that looks live
wastes a judge's question, so it is deliberately hard to miss.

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
just sequence tower_from_left          # 3 policies
just sequence tower_from_right         # 3 policies
just sequence rack_all_shapes          # 5 shapes
just order "pack the bear and the tree"
just home                              # scripted move to the rest pose
```

**Nothing ends a step on its own.** A step runs until a person says it is done:

| | |
|---|---|
| **Enter** | this step is done, carry on to the next |
| **s** then Enter | stop everything and drop the rest |

That is deliberate. ACT retries inside its own action chunks, so a policy that fumbles a
grasp will often have another go — and anything that fires on a timer risks cutting off a
recovery that was about to work. A person watching knows the difference.

**There is no task timeout.** `--duration=0` is lerobot's own way of saying 24/7, so a
policy runs until you end it — however long that takes, and however many times it retries
a grasp on the way.

The only limit left is a **safety ceiling of 10 minutes** of wall clock per step, for an arm
left running with nobody watching. It stops through the same clean path your own stop uses.
`[run] ceiling_s = 0` removes even that.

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
| "put the pentagon on the rack" | the pentagon — also *pentagonal*, *the five sided one* |
| "put the rectangle on the rack" | the rectangle — also *oblong*, *the long one* |
| "put the square on the rack" | the square |
| "build the tower from the left" | 3 policies — also *purple at the bottom* |
| "build the tower from the right" | 3 policies — also *green at the bottom* |
| "put all the shapes on the rack" | all 5 shapes, ~2 min — also *fill the rack*, *every shape* |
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

**Say "done" the moment a step looks finished** — by voice, with Enter, or from the screen.
Nothing else ends a step, so until you do, the arm keeps going. The times `just skills`
prints are the measured p90 of each policy's demos: a rough guide to how long to expect,
not a limit that will fire.

**Grade every run.** Nothing else grades this robot: there is no automatic judge of whether a
task worked, so an ungraded run stays `unknown` for ever and `self_assessment` will correctly
refuse to give a number. One word is enough.

---

## 5. Switches, all off by default

Measured but never exercised on the real arm. **Do not turn these on until a clean run with
the current setup** — otherwise two things are being debugged at once.

| in | what it does |
|---|---|
| `skills.toml` → `[run] manual_stop = false` | go back to each step ending at its own measured `timeout_s` instead of when a person says so |
| `skills.toml` → `[run] ceiling_s = 0` | remove the 10-minute safety ceiling as well, so nothing but a person ever ends a step |
| `skills.toml` → `[settle] enabled = true` | a step stops itself when it settles back at rest. **Ignored while `manual_stop` is on**, and it logs that it is being ignored — the two are competing answers and the settle check is the one that can fire mid-retry |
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
| it chatters while the arm works | the prompt is older than the "STOP TALKING and listen" rule — re-paste it. `status` now also returns `announce: false` when nothing has changed |
| it says the same thing twice at the start | same fix: the tool's own line is the announcement, nothing goes before it |
| the prompt or greeting seems old | the config is read when the conversation OPENS — press `S`, then `S` again |
| the voice will not start in the page | press `Z` for the official widget; failing that, talk from the ElevenLabs dashboard. The robot works either way |
| a tool endpoint fails | `just check-tools` — server, token or tunnel |
| the arm will not connect | something else is holding the port: a stray rollout, or a warm worker that did not release it |
