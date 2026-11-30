# SO Claus: a voice driven robot arm that learns from shared data

**Winner of Mosaico "Physical Education Vol. 1"** (27 to 29 November 2026), a 48 hour physical AI hackathon.
Team **Fun-Cats-East**: Kirill Kolotilin, Riccardo Rossini, Ferdinando Conte.

You talk to the robot. It works out which skills to chain, runs them one after another on a
SO-101 arm, grades its own attempts, and answers questions about itself by querying the data
it learned from.

![The judges' screen: SO Claus next to the workshop scene](docs/media/scene_task1.jpg)

---

## The challenge

Every team got a SO-101 leader and follower arm, a wrist camera, a static camera, a cloud GPU
and access to **Mosaico**, a shared robotics data store where every team's recordings are
visible to every other team. The judges came to our station, set each task up at random and
asked for three trials of each.

| Task | What the robot must do | Points |
|---|---|---|
| 1. Santa's toy packing | pick the requested Christmas figurines and put them in a box | 10 |
| 2. Shape rack | put five shapes on a rack of matching pegs | 15 |
| 3. Cube tower | stack three cubes, then push the tower forward 1 cm without it falling | 20 |
| Voice (ElevenLabs) | voice must drive the robot, not decorate it | 20 |
| AI and technical approach | learning beyond hard coded motion, real use of the Mosaico data | 20 |
| Innovation and creativity | | 15 |

55 of the 100 points were not about the arm at all, so we designed one system that scores in
every category at once, instead of chasing one perfect policy.

## How it works

```mermaid
flowchart LR
    J([Judge speaks]) --> A["ElevenLabs agent<br/>SO Claus"]
    A -- "tool calls (HTTPS)" --> S["Tool server<br/>laptop/orchestrator"]
    S --> H["Homing<br/>fixed start pose"]
    H --> R["lerobot-rollout<br/>one ACT policy per sub skill"]
    R --> ARM[[SO-101 arm]]
    S --> JR[("Rollout journal<br/>self graded")]
    S -- "ssh to cloud" --> M[("Mosaico<br/>our episodes + every team's")]
    S --> UI["Judges' screen<br/>/ui"]
    JR --> A
    M --> A
```

**Language lives in the agent, skills live in the policies.** ACT, the policy we trained, never
reads the task sentence: it sees only camera images and joint angles. So a single policy can never
be told *which* figurine to pick. We split every task into short sub skills, trained one ACT
policy per (skill, object) pair, and let the voice agent plan the order. "Pack the snowman and
the tree" becomes two calls to `run_skill`. Unseen phrasings work because the planning is done
by the language model, not by a parser we wrote.

**Short skills, chained.** 13 policies in total, registered in [`laptop/skills.toml`](laptop/skills.toml):

| Task | Sub skills (final policies used in the demo) | Demos each |
|---|---|---|
| Toy packing | `pick_and_box` bear (`bear_horizontal`), snowman (`pick_snowman_final`), tree (`tree_horizontal`) | 50 |
| Shape rack | `place_on_rack` circle, triangle, pentagon, rectangle, square (`shape_*`) | about 60 (297 total) |
| Cube tower | `stack_cube` purple_first, green_on_purple, green_first, purple_on_green, then `push_stack` (`push_tower`) | 49 to 50 |

A tower is three policies in a row, from the left (purple at the bottom) or from the right
(green at the bottom), so the judge chooses the colour order by voice. The whole rack is five
policies, slowest shape first.

**Every skill starts from the same pose.** Chained skills fail when skill N+1 starts somewhere
its demos never covered. Before each skill a scripted joint move drives the arm to a fixed home
pose; if it cannot get there, the skill is refused rather than started from an unknown state.

**Skills stop when the arm is done, not when a timer runs out.** Each skill's timeout comes from
its own demos (90th percentile length plus 2.5 s). On top of that, a settle detector ends the
rollout as soon as the arm is back at rest with the gripper empty, and the person watching can
say "done" to move to the next step.

**The robot grades itself.** The gripper is a normalised joint, so after a put it in the box skill,
jaws still held apart mean the toy never left the gripper: that run is logged as a failure with
no human in the loop. For the tower, the front camera checks the cube colours instead. Every
rollout goes into a journal (`outputs/journal/rollouts.jsonl`), and the robot can publish its
own demo runs back to Mosaico as new sequences with the outcome as metadata.

**The robot explains itself from its own data.** Asked "how reliable are you?", it answers from
the graded journal and refuses to invent a number if nothing is graded. Asked "how much have you
practised?", it queries Mosaico live (through the cloud box, the only machine that can reach it)
and counts its own episodes per skill, and those of every other team.

### The voice agent

SO Claus is an ElevenLabs Conversational AI agent with a festive persona and 16 server tools
(`run_skill`, `run_sequence`, `plan_and_run`, `status`, `next`, `stop`, `retry`, `mark`,
`last_run`, `self_assessment`, `data_report`, `store_report`, `verify_stack`, `grasp_check`,
`go_home`, `list_skills`). The tools are plain HTTP endpoints on the laptop, reached through an
ngrok tunnel and protected by a bearer token.

A skill takes 15 to 30 s, and a voice agent that waits that long on a tool call goes silent. So
every tool returns at once with a `spoken` sentence to read out, and the agent polls `status`.
Speech to text mishearings are handled in the registry ("christmas three" resolves to the tree).
The agent's tool configuration is generated from `skills.toml`, so the dashboard never drifts
from what is actually trained.

Things you could say on demo day:

| You say | What happens |
|---|---|
| "put the polar bear in the box" | runs the bear policy |
| "build the tower from the left" | purple first, green on purple, push |
| "put all the shapes on the rack" | five policies in a row, about 2 minutes |
| "done" / "stop" / "try that again" | next step / abort the plan / retry |
| "how did that go?" / "how reliable are you?" | last run in full / success rate from the journal |
| "how much have you practised?" | its own episode count in Mosaico, per skill |

### The judges' screen

A full screen page served by the same server at `localhost:8787/ui`: an animated workshop scene
for the current task, SO Claus as a talking bauble, the live transcript, and the Mosaico numbers
for each skill as it starts. It is also the voice client, using the ElevenLabs browser SDK. The
talking claw animation uses clean background plates made with Nano Banana.

## Data: record, share, pool, train

```mermaid
flowchart LR
    REC["Record on laptop<br/>parquet frames"] --> VID["Encode AV1 video<br/>5x smaller than JPEG"]
    VID -- "rsync over venue wifi" --> DEC["Decode on cloud<br/>back to parquet"]
    DEC --> PUSH["just push<br/>to Mosaico"]
    PUSH --> MOS[("Mosaico")]
    MOS --> EXT["just extract / harvest<br/>ours + other teams"]
    EXT --> CONF["Conform + merge<br/>rename, rotate, retask"]
    CONF --> TRAIN["Train on GPU<br/>ACT / SmolVLA"]
    TRAIN --> PULL["Pull checkpoint<br/>run on the arm"]
```

* **About 900 demonstrations recorded** over two days, every policy's dataset pushed to Mosaico,
  so each trained skill can be traced back to its demos in the shared store.
* **The venue wifi uploaded at under 1 MB/s.** Five episodes at 640x480 were 1.6 GB. We shrank
  frames (wrist 640x360, front 320x240), then re-encoded each dataset to AV1 video for transfer
  (`cloud/scripts/convert_to_video.py`) and decoded it back to PNG parquet on the cloud
  (`convert_to_images.py`): state, actions and timestamps bit identical, images about 39 dB PSNR.
* **A harvester** (`cloud/scripts/harvest.py`) pulled every team's datasets out of Mosaico as
  they appeared. `conform_dataset.py` made other teams' data identical to ours (their static camera
  was called `top`, their wrist camera mounted upside down), streaming in batches because some
  teams shipped single 4 to 8 GB parquet files. `merge_datasets.py` and `retask_dataset.py` built
  pooled training sets.
* **Two policy families.** We fine tuned SmolVLA (a language conditioned VLA) on pooled Task 1
  data: ours plus up to three other teams, up to 312 episodes and 136k frames. For the demo we used per skill ACT
  (20k steps, about 30 to 40 min each on the GPU) because short policies trained faster, were more
  reliable, and could be retried one step at a time.

## Digital twin

A mentor asked for a simulation, so we built a MuJoCo twin of the arm ([`laptop/sim/`](laptop/sim/README.md)).
It replays any episode, straight from Mosaico or from disk, mirrors the arm live during teleop or
rollout, and draws the policy's planned action chunk. The solid arm is the measured joints, the blue
ghost is the commanded action, the orange line is the gripper path.

| Push tower (from Mosaico) | Shape rack: circle | Bear into the box |
|---|---|---|
| [![push](docs/media/push_tower_ep3.jpg)](docs/media/push_tower_ep3.mp4) | [![circle](docs/media/circle3.jpg)](docs/media/circle3.mp4) | [![bear](docs/media/bear15_mosaico.jpg)](docs/media/bear15_mosaico.mp4) |

LeRobot measures joints from the middle of each calibration sweep, the model from the calibration
pose, so the twin applies a per joint offset from our calibration files; without it the gripper
went 4 cm through the table. Box and rack positions are fitted from where the gripper opens in the
recordings.

## Things that broke, and the fixes

* **Recording slowed to 0.3 Hz.** iCloud was re-uploading the 400 to 800 MB episode files on the
  Desktop. Data, models and the Python env now live outside iCloud (iCloud also hid `.pth` files,
  which Python 3.13 then skips).
* **Cameras swapped between runs.** macOS renumbers them on every USB re-enumeration, so
  `laptop/scripts/resolve-cameras.sh` finds them by name at every run.
* **The wrist camera stalled whenever the motors moved fast.** It shared a USB hub with the
  servo bus; moving it to its own port fixed it.
* **A key pressed during the episode save** crashed the next episode with 0 frames. Lesson: hands
  off the keyboard until the arm moves.
* **Training killed by the OOM killer** when dataset merges ran next to three trainings on a 30 GB
  box, and one 6.8 GB parquet hit Arrow's 2 GB offset limit. Heavy jobs now run at a high OOM score
  so the kernel kills them, not the training.
* **lerobot-rollout dropped the SmolVLA camera rename map** saved at training time; `just rollout`
  reads it back from the checkpoint.

## Repository layout

```
laptop/                  runs next to the arms (macOS)
  orchestrator/          voice tool server, executor, homing, settle, grasp and colour checks,
                         journal, Mosaico bridge and publisher, judges' screen (ui/)
  skills.toml            registry: one entry per trained policy, aliases, timeouts, sequences
  sim/                   MuJoCo digital twin of the SO-101
  scripts/               camera resolver, voice launcher, prompt and tool config generators
  calibration/           shared arm calibration
  justfile               every command: record, upload, rollout, up, skill, order, sim-*
cloud/                   GPU box, the only machine that reaches Mosaico
  scripts/               harvest, video encode and decode, conform, merge, retask, publish runs
  justfile               push, extract, train, train-skill, finetune
docs/
  ARCHITECTURE.md        design decisions and known limits
  CODE_TOUR.md           one spoken sentence traced down to a motor command
  VOICE_AGENT.md         wiring the ElevenLabs agent, tool by tool
  CHEATSHEET.md          demo day: launch, commands, everything you can say
  PLAYBOOK.md            build order and recording protocol
  STARTER_GUIDE.md       the organisers' original setup guide
  planning/              our game plan (EN and IT) and the show brief
```

## Running it

Hardware: an SO-101 leader and follower pair, a wrist camera and a static camera. Software:
`uv`, `just`, Python 3.13 (see [PREREQUISITES.md](PREREQUISITES.md)). Setup, calibration,
recording and training follow the [starter guide](docs/STARTER_GUIDE.md). Then:

```bash
cd laptop
just skills                                # what is registered and what is trained
just skill pick_and_box bear               # one sub skill on the arm
just order "pack the bear and the tree"    # plan and run a typed instruction
just up-rehearse                           # voice stack with no arm: every skill is a no op
just up                                    # tool server + tunnel, then open localhost:8787/ui
just sim-replay push_tower 3               # replay an episode in the twin
```

Trained checkpoints and datasets are not in the repo (hundreds of MB each); the datasets are in
the event's Mosaico store as `Fun-Cats-East_<dataset>_episode_NNNNNN`.

## Credits

Built on the [Mosaico starter repo](https://github.com/mosaico-labs/hackathon-physical-education-vol1),
[LeRobot](https://github.com/huggingface/lerobot), [Mosaico](https://mosaico.dev),
[ElevenLabs Agents](https://elevenlabs.io/docs/agents-platform/overview) and the SO-101 MuJoCo model
from [TheRobotStudio](https://github.com/TheRobotStudio/SO-ARM100) (Apache 2.0, see
`laptop/sim/so101/LICENSE`). Under the event rules, results created during the hackathon are
assigned to Mosaico S.r.l.
