# Game plan: Elf-101 🎄🤖

> 🇮🇹 Versione italiana: [GAME_PLAN.it.md](GAME_PLAN.it.md)
>
> Our plan for **Physical Education Vol. 1** (Mosaico Hack Days, Milan, 27–29 Nov 2026).
> Read it once together, pick roles, then follow it. Written on Saturday at 11:40.

---

## 1. The strategy on one page

**Elf-101** is Santa's apprentice elf, living inside an SO-101 arm. You talk to it in **any
language**. It packs the toys you ask for and builds the tower. It checks its own work with a
camera and tries again on its own. When you ask how it learned, it answers from **its own
training data in Mosaico**.

Why this wins:

- **55 of the 100 points don't depend on the arm succeeding**: voice 20, AI and technical
  approach 20, creativity 15. Most teams will make the arm work and then stick voice on top.
  We design voice, data and show as **one idea** from the start.
- Every feature is aimed at a line of the scoring table (see §2). Nothing is decoration.
- The robot side stays deliberately simple and reliable: **one ACT policy per skill**, with
  voice deciding which one runs. We take the risks on the show, not on the robot.

What we deliberately **don't** do:

- **Squint**, or any sim-to-real reinforcement learning: it needs a simulated copy of the tasks
  and days of tuning.
- **Task 2** (shape rack) only gets about 20 demos and a try at the end.
- Voice-started recording ("Elf, watch me") is a stretch goal only.

---

## 2. Where the points are

| Category | Pts | What gets us the points |
|---|---|---|
| Task 1, toy packing | 10 | 3 ACT policies (tree, bear, snowman), chained by voice, with a camera check and retry |
| Task 2, shape rack | 15 | Low priority: about 20 demos, one ACT, try if time is left |
| Task 3, cube tower | 20 | Order chosen by voice: "X on Y" → "last cube" → push, with a check and retry per stage. Stacking alone is worth 9 |
| **ElevenLabs voice** | **20** | Voice *chooses* what the robot does (8). Voice drives actions and answers from Mosaico data (7). Low latency, interruptions, any language (5) |
| **AI and technical approach** | **20** | Learned policies, a camera model that checks the result, retries (8). Mosaico used to select training episodes, evaluate and explain (7). Different positions, lighting and languages (5) |
| **Innovation and creativity** | **15** | Elf persona, natural multilingual live show, cube order chosen live, screen for the judges |
| Data bonus | +5 | Lots of valid, varied episodes pushed to Mosaico, including autonomous trials |

Judges' rules to remember:

- Every task is run **3 times**, set up at random by the judges.
- **Any touch counts as an intervention.** Giving the voice instruction does *not* count.
  Stopping for safety ends the trial.
- **The Task 1 box may be placed anywhere** in the reachable area, so we vary its position in
  the demos (see the box zone in §5 and §7.1).
- The mentor also wants Task 1 to handle **"pick this specific one"**, not only "pack all three".

---

## 3. Decisions we took

| # | Decision |
|---|---|
| Goal | Overall 1st place. The voice work also competes for the ElevenLabs prize |
| Computers | The 2 Macs run the arms, recording and the voice app. The Windows laptop works over ssh on the cloud machine and develops the voice code against a fake robot |
| Task order | **T1 → T3 → T2** |
| T1 approach | **One ACT per figurine**. "Pack everything" runs the three in a row |
| T3 approach | **Cube order chosen by voice each time** (the judge said "adaptable" scores better): "X on Y" (one ACT per colour pair) → "last cube on the tower" (one ACT, works for any colour) → push. See below |
| Running skills | Today: one `lerobot-rollout --duration=N` process per skill, and the elf talks while the model loads. Tomorrow, only if the wait is ugly: our own runner that keeps all policies loaded |
| Voice | ElevenLabs Agent + Python **client tools** on the Mac. All languages on, language detection on |
| Memory | Small service on the cloud machine queries Mosaico and is reached from the Mac through an ssh tunnel |
| Self-check | **Gemini** (free key from Google AI Studio) looks at one frame from the front camera: "what's on the table?" and "is it in the box?", then retry |
| Autonomous trials | Recorded too (`--strategy.type=episodic`), pushed to Mosaico, labelled success or fail |
| Other teams' data | Only after a visual check of the camera layout, and kept only if a measured comparison shows it helps |
| SmolVLA | A side bet: trained overnight on the same data while the GPU would otherwise be idle |
| Freeze times (Sun) | Last data at 09:00, last models at 12:00, code frozen at 13:30, then rehearsals |

### Cube order chosen by voice ("adaptable", as the judge asked)

The problem: ACT ignores words. One ACT trained on mixed orders sees **the same scene with
different answers** (sometimes purple goes on green, sometimes orange does), averages them, and
reaches for the empty space *between* the cubes. So the order has to be chosen by **which policy
we run**, not by the sentence.

The trick that keeps it small: only the **first** move depends on the order.

| Stage | What happens | Policies |
|---|---|---|
| 1 | "Put **X** on **Y**" | **one small ACT per ordered colour pair**: 6 in total (`t3_s1_purple_on_green`, `t3_s1_orange_on_green`, …) |
| 2 | "Put the last cube on the tower" | **1 ACT for every colour.** Only one cube is left on the table, so there's nothing to choose. Demos must cover all colour combinations |
| 3 | "Push the tower 1 cm" | 1 ACT |

- Voice: "Build the tower: orange at the bottom, then green, then purple." That's
  `build_tower(order=[orange, green, purple])`, which runs `t3_s1_green_on_orange`, then
  `t3_s2_last`, then `t3_push`, with a Gemini check after each stage.
- **Safety net:** we record the default pair (purple on green) **twice as much**. If a pair the
  judge asks for doesn't work, the elf says so honestly and proposes the default order.
- **SmolVLA bet #2:** the same stage-1 demos, each with its own sentence ("Put the orange cube on
  the green cube"), train **one** SmolVLA that understands the colours. Colours are much easier
  to tell apart than bear and snowman, so this is SmolVLA's best chance. If it works, it
  replaces the 6 ACTs.
- Cost: T3 goes from about 140 to about 190 demos. It's worth it: "adaptable" gives
  generalisation points (new instructions) and is exactly what the judge asked for.

### What is the camera model for, and do we need an API key?

ACT has "eyes for movement": it sees pixels and moves the joints, but it can't *tell* you
anything. A **vision-language model** (Gemini, Claude or GPT) looks at one photo and **answers in
words**. We use it three ways:

1. **Before acting**: "Which figurines are on the table?" The elf can then say *"I don't see a
   reindeer, I have a tree, a bear and a snowman: which one?"*. That's handling
   misunderstandings.
2. **After acting**: "Is the snowman inside the red box?" If the answer is no, the elf retries
   on its own, up to 2 times, and that is not a human intervention. This means more successful
   trials, and points for perception and planning.
3. **Telling the bear from the snowman** (both white with red hats), as a second opinion.

**Decision: Gemini**, with a free key from Google AI Studio (2 minutes, free tier). Keep it in
`.env` and never commit it.

Extra idea for the ElevenLabs prize, not verified yet: the ElevenLabs Python SDK (2.80) can send
**images to the agent itself** (`send_multimodal_message` with uploaded files). If it works with
our agent, the elf could "see" through ElevenLabs directly, and Gemini stays as the fallback.

---

## 4. Roles

Take your roles from this table. The only rule: **the Teacher does nothing else**, because the
arm is our bottleneck.

| | 🧑‍🏫 **Teacher** (Mac) | 🛠️ **Engineer** (Mac) | 🎙️ **Voice and show** (Windows) |
|---|---|---|---|
| Owns | Every demonstration, data quality, testing policies on the arm, the golden rules in §5 | Smoke test, upload and Mosaico push, training, curation queries, evaluation, the check for other teams' data, the camera check, the skill launcher | ElevenLabs agent, persona and voices, client tools, memory service, judges' screen, sound effects and music, video, presentation script |
| Good fit | Steady hand, patience, method | At home with terminal, ssh, Python | Creative, Python, cares about how it looks to the judges |
| Also | Takes part in the show (§9) | Resets objects during recording, saving about 30% of the time. Explains the architecture in the show | Hosts the show. From about 18:00 tests the voice on the real robot |

---

## 5. Golden rules at the station (read before touching anything)

1. **The front camera never moves again.** Fix it to the pole and mark the base of the pole with
   tape. A small shift after recording breaks every ACT policy.
   - **Box zone:** the box may move, so mark with tape the **area where it may stand**. It must be
     inside the front camera view and within the arm's reach, as wide as the judges could
     plausibly use. Number 5 spots in it (corners + centre) and rotate through them during demos.
2. **Cables off the work area**, taped down. They show up in the images and catch the gripper.
3. **Never recalibrate the arms** once recording has started. The calibration lives in
   `laptop/calibration/` and changing it makes the data inconsistent.
4. **Every demo starts and ends in the same rest pose.** That's what lets us chain skills.
5. **One consistent motion per skill**: come in from above, grasp, lift high (the box walls are
   tall), drop into the box, back to rest. Consistency beats quantity.
6. **Light:** judging starts at 16:00 on Sunday, almost dark outside. Record about a third of
   the demos **with the room lights on in the evening**.
7. **Servos get hot** after long teleoperation sessions: take a 5-minute break every 30–40
   minutes.
8. **Secrets** (ElevenLabs, Gemini, Mosaico keys) go only in `.env`, which is git-ignored.
9. **Never overwrite a model that works.** Version every run (`t1_bear_v1`, `_v2` …) and write
   it in the run log (§7.5).

---

## 6. Step 0: the smoke test (first hour, Teacher and Engineer)

**What it is:** we run the whole chain once with only 5 demos and a 5-minute training. The
robot will move badly, and that's fine. The goal is to hit every setup problem now (`.env`,
camera names, ports, ssh paths, Mosaico name, parquet images) and not after 4 hours of recording.

```bash
# laptop/
just record smoke "Put the snowman in the box" 5 --dataset.episode_time_s=20 --dataset.reset_time_s=10
just viz smoke 0                 # are both camera images there?
just upload smoke
```

```bash
# ssh hackathon, then cloud/
just push smoke                                     # TEAM must be set in .env
mosaico sequence ls --locator "<TEAM>_smoke_*"      # 5 sequences?
just extract smoke --locator "<TEAM>_smoke_*"       # rebuilds outputs/smoke from Mosaico
just train smoke act 1000                           # ~5 min
```

```bash
# laptop/
just pull outputs/train/smoke_act
just rollout outputs/pulled/smoke_act "Put the snowman in the box"   # Ctrl+C to stop
```

Done when the arm moves under policy control. If `just upload` complains about the folder, check
that `CLOUD_DIR` in `laptop/.env` matches where the repo is cloned on the cloud machine.

The pipeline **forces training to go through Mosaico** (`push` → `extract` → `train`). That's
good: it's exactly the "use of collected data" the judges score.

---

## 7. Robot plan

### 7.1 Recording protocol

Recording keys: **→** ends the episode early (use it as soon as the arm is back at rest),
**←** throws the episode away and records it again, **Esc** stops. The duration is only a
maximum.

| Dataset | Task sentence (saved in the data) | Demos | Notes |
|---|---|---|---|
| `t1_tree` | `Put the Christmas tree in the box` | 60 | random position and orientation, 1–3 figurines on the table, **box on one of the 5 spots** |
| `t1_bear` | `Put the polar bear in the box` | 70 | looks like the snowman, so more demos |
| `t1_snowman` | `Put the snowman in the box` | 70 | same |
| `t3_s1_purple_on_green` | `Put the purple cube on the green cube` | 40 | default pair, our safety net. Cubes scattered at random |
| `t3_s1_<top>_on_<bottom>` ×5 | `Put the <top> cube on the <bottom> cube` | 20 each | the other 5 ordered pairs |
| `t3_s2_last` | `Put the last cube on the tower` | 50 | starts from any 2-stack: record it right after each stage-1 demo. Cover all colours |
| `t3_push` | `Push the tower forward by 1 cm` | 40 | gentle, low push, from behind. Vary the tower colours |
| `t2_rack` | `Put the shapes on the rack` | ~20 | Saturday evening, for the data bonus and a try |

```bash
just record t1_bear "Put the polar bear in the box" 60 --dataset.episode_time_s=25 --dataset.reset_time_s=15
# to add episodes later (e.g. evening light): same command + --resume=true; the number then means "this many MORE"
```

- **macOS keys:** unless the terminal app has the Accessibility permission, the arrow keys are
  read from the terminal, so **click back on the terminal window** after the camera viewer opens.

- In the demos, vary the **position and rotation** of the objects, **which other objects are on
  the table**, the **box spot** (cycle through the 5 spots, a small rotation is fine too), and
  the **light**. Never vary the camera. A moving box is why T1 needs about 10 more demos per
  figurine: the policy has to learn to look for the box, not remember where it is.
- Spread the variation evenly. Each batch of 10 demos should cover the whole table, not one
  corner at a time.
- The Engineer runs `just upload <name>` and `just push <name>` **after each dataset**, and
  doesn't wait for the evening. That covers the data bonus and the organisers' advice to upload
  early.

### 7.2 Training

```bash
# cloud/, inside tmux (tmux new -s t1bear)
just extract t1_bear_v1 --locator "<TEAM>_t1_bear_*"
just train t1_bear_v1 act 20000          # first version, ~1 h (estimate)
```

- **v1** at 20k steps, to see quickly whether the skill is learnable. Overnight runs (**v2**) at
  60–80k steps on all the data.
- Check `nvidia-smi`. ACT is small, so 2–3 trainings can probably run side by side.
- `just dashboard` (on the laptop) shows the trackio training curves.
- **SmolVLA bet** (overnight): extract all `t1_*` together and run
  `just train t1_all_v1 smolvla 20000`. Same data, a single model that understands the sentence.
  If it beats the ACTs on 10 trials, it's a great story for the judges. If not, we never mention
  it.

### 7.3 Evaluation (and more data)

Each new model gets **10 recorded autonomous trials**:

```bash
# laptop/ (fill in the ports and cameras as in the justfile)
uv run lerobot-rollout --strategy.type=episodic --policy.path=outputs/pulled/t1_bear_v1/checkpoints/last/pretrained_model \
  --robot.type=so101_follower ... --dataset.repo_id=local/eval_t1_bear_v1 --dataset.root=data/eval_t1_bear_v1 \
  --dataset.num_episodes=10 --dataset.episode_time_s=25 --dataset.video=false --task="Put the polar bear in the box"
```

- Write down success or fail for each episode. **Checked in the code: Mosaico 0.9 cannot change
  a sequence's metadata after upload** (`sequence_update` only adds topics, and the CLI only
  filters), and `lerobot_injector --metadata` applies to every episode of a dataset. So we
  **split before pushing**, using LeRobot's own tool:

  ```bash
  uv run lerobot-edit-dataset --repo_id local/eval_t1_bear_v1 --root data/eval_t1_bear_v1 \
    --new_root data/eval_t1_bear_v1_split --operation.type split \
    --operation.splits '{"ok": [0,1,3,4,6,7,9], "fail": [2,5,8]}'
  # → data/eval_t1_bear_v1_split/ok and .../fail; move them to data/eval_t1_bear_v1_ok and _fail, then upload + push each
  ```

  The outcome then lives in Mosaico as the `dataset` metadata (`…_ok` / `…_fail`), which can be
  queried with `mosaico sequence ls -m dataset=eval_t1_bear_v1_ok`.
- That gives a **success rate per model, stored in Mosaico**. It's what the elf quotes, and it
  becomes a slide.

### 7.4 Curation with Mosaico and other teams' data

- Before every v2 or v3, **query Mosaico to drop bad episodes**, using aggregated queries on
  duration and the gripper signal. Example: drop episodes much shorter or longer than average,
  or where the gripper closes more than twice. Show the query in the presentation.
- **Other teams' data**, in 4 checks:
  1. same feature names, resolution and fps (the extractor refuses anything else);
  2. same task, from the task sentence inside the data, not the team's name for it;
  3. **one front-camera frame per team in a grid** (a 20-line script): keep only teams whose
     camera and box are placed like ours;
  4. train with and without, compare on 10 trials, keep the winner.

### 7.5 Run log

A shared table (a note or a sheet), one line per model: dataset, number of episodes, filters,
steps, success out of 10, notes. It's how we decide what to deploy on Sunday, and it's a ready
slide for the "AI and technical approach" score.

---

## 8. Voice plan: ElevenLabs everywhere

> **The voice system we actually run is the teammates' branch `feat/voice-skill-orchestrator`**
> (see its `docs/ARCHITECTURE.md` and `docs/VOICE_AGENT.md`): an HTTP tool server on the Mac
> (`laptop/orchestrator/server.py`) reached by ElevenLabs through a tunnel, a rollout journal,
> tower check by cube colours, gripper check, and `data_report` that queries Mosaico over ssh.
> It replaces the client-tools design in 8.1–8.2 and `voice/elf.py`. Everything runs on the Mac.

### 8.1 Architecture

```mermaid
flowchart LR
  Judge((Judge / team)) -- any language --> Agent[ElevenLabs Agent<br/>Elf-101 persona]
  Agent -- client tools --> Elf[elf.py on the Mac]
  Elf -- lerobot-rollout --duration --> Arm[SO-101 follower]
  Elf -- 1 frame --> VLM[Vision model<br/>Gemini / Claude]
  Elf -- ssh tunnel :8000 --> Mem[memory service<br/>cloud machine]
  Mem --> Mosaico[(Mosaico)]
  Elf --> HUD[Judges' screen]
```

### 8.2 The agent (ElevenLabs dashboard)

- **Voice:** a custom elf voice made with **Voice Design**.
- **Languages:** turn on every language, plus the **language detection** system tool.
- **Persona prompt:** cheerful, cheeky, short sentences. While a skill runs, it narrates what
  it's doing in one sentence. It never invents facts about its training: it always asks the
  `memory` tool.
- **Client tools** (implemented in `elf.py` with `ClientTools.register`):

| Tool | Parameters | Does |
|---|---|---|
| `look` | — | the camera model lists the objects on the table |
| `pick` | `object`: tree / bear / snowman | runs that skill, checks with the camera, retries up to 2× |
| `pack_all` | — | `look` and then `pick` for every figurine still on the table |
| `build_tower` | `order`: 3 colours, bottom → top (default green, purple, orange) | stage 1 for that pair → check → last cube → check, retrying per stage |
| `push_tower` | — | push → check |
| `stop` | — | kills the running skill right away |
| `memory` | `question` | asks the memory service (stats, last trials, who taught it) |
| `play_sfx` | `name` | jingle, drumroll, "oops", applause (pre-generated) |

- The `object` parameter is a **closed list**. Whether someone says "bonhomme de neige",
  "Schneemann" or "снеговик", the LLM maps it to `snowman`.
- **Hiding latency:** the agent speaks **before** each tool call ("On my way, little bear!"),
  which covers the 5–10 s it takes to load the model.
- **Stop by voice while a skill runs: half verified.**
  - Checked in the SDK code (2.80): client tools run in a thread pool, off the conversation
    thread, so the microphone keeps listening and a second tool (`stop`) can run while `pick` is
    still running.
  - What's left to check is whether the ElevenLabs server sends the `stop` call while `pick` hasn't
    answered yet. Test it in 5 minutes with [`voice/elf.py`](voice/elf.py) (fake robot, the
    procedure is at the top of the file). If it fails, `--background` makes `pick` answer
    immediately and report the result when the skill ends.
  - A physical "stop" key on the Mac stays as a backup.
- **Microphone: Bluetooth headset**, the speaker possibly in another room. Three things to check:
  - The elf's voice must come out of a **speaker at the station**, not in the headset, otherwise
    the judges hear nothing. On macOS choose input and output separately (Sound settings).
    `DefaultAudioInterface` uses the system defaults.
  - Once the headset mic is on, Bluetooth switches to "call" quality (16 kHz). That's fine for
    speech recognition, but test it.
  - Whoever speaks from the other room **can't see the table**, so the elf has to say what it
    sees (`look`). That's actually good for the show. During judging, though, the judges will
    want to see someone at the station: decide on Sunday.

### 8.3 Memory service (cloud machine)

- About 80 lines of FastAPI + `mosaicolabs`. For example `GET /skill/bear` returns
  `{demos: 60, teachers: [...], trials: 20, successes: 17, last_trial: "...", last_fail: {...}}`.
- Started in tmux on the cloud machine. The Mac reaches it with
  `ssh -N -L 8000:localhost:8000 hackathon`.
- The same endpoint feeds the judges' screen and the curation step.

### 8.4 The full ElevenLabs suite (for the special prize)

| ElevenLabs feature | Where we use it |
|---|---|
| Agents (speech to text, LLM, text to speech, turn-taking, interruptions) | The elf, live |
| Voice Design | The elf's own voice |
| Multilingual and language detection | The multilingual show |
| Sound Effects | Jingle on success, drumroll during the push, "oops" on a retry |
| Music | The show intro and the video soundtrack |
| Dubbing | Plan B video dubbed into IT / EN / RU |

### 8.5 Judges' screen (level 2)

A simple local web page next to the arm showing the live transcript, the active skill, the last
camera frame with the model's verdict, and the Mosaico stats. Judges look at it while the arm
moves, so this is where "beautiful" happens.

### 8.6 Voice × Mosaico: what the elf can answer (decided Sunday)

These extend the tools of the orchestrator server (`self_assessment`, `data_report`, journal). The
judges' screen shows the same answer full screen. Mosaico has no web viewer of its own (none in the
SDK or docs, so ask the mentor): for data we use **Rerun**, the viewer LeRobot already opens with
`just viz`.

| # | The question (asked naturally by us) | What the elf answers | How | Status |
|---|---|---|---|---|
| 1 | "What did you learn from?" | The exact Mosaico source of the model in use: "70 sequences `<TEAM>_t1_bear_*`, 60 000 steps, 8/10 in tests" | Success rate: `self_assessment` (exists). New: per-model provenance (locator, sequences, steps) next to its `skills.toml` entry | **Do before 13:30** |
| 2 | "Do you know the other robots here?" | Teams and episodes of everyone in Mosaico, plus which other team's data we checked and why we kept or dropped it | `data_report` (exists) + the list from `cloud/scripts/harvest.py` (branch `feat/smolvla-harvester`). New: the spoken "kept/dropped and why" | **Do before 13:30** |
| 3 | "Show me your first lesson" | Opens the **whole demo** (both cameras + joint curves over time) full screen, next to the live arm | One sequence fetched from Mosaico with `just extract`, copied to the Mac, opened in Rerun (`lerobot-dataset-viz`). Prepared **before** the show | If time is left |
| 4 | "Which of your lessons were the worst?" | How we cleaned the data: "three bear demos took twice as long, we dropped them from v2" | Sequence durations from Mosaico | If time is left |
| 5 | "Save this trial in your memory" | "Saved. Tonight I'll learn from you too" | The journal already records every run; said live, pushed with `just push` **after** the show | If time is left |

- **Full-screen stats for Task 1:** the judges' screen switches to a stats view while the arm moves
  (demos, eval score and source of the active skill, from endpoints 1 and 2).
- Not possible: filtering by joint values ("when was the arm fast?"). Mosaico stores LeRobot joint
  columns as the generic `Unmodeled` type, so only names, metadata and time can be searched.
- The creative side (show script, screen design) is worked on separately; the code is ours.

---

## 9. The show (presentation): draft, to refine on Sunday

Principles agreed: **only we talk to the elf**, with no pre-recorded characters and nothing
forced. It should feel like a natural conversation that happens to show everything.

Languages on the team: **Voice and show** IT/EN, **one teammate** IT/EN, **one teammate**
IT/EN/**RU**.

| Time | Beat | Who |
|---|---|---|
| 0:00 | ElevenLabs music sting. The host says hi to the elf in Italian. The elf introduces itself and asks who these people are | Host + elf |
| 0:30 | **The teacher, naturally:** "Do you remember who taught you?" The elf checks `memory`: "Sixty times. And twice you dropped the bear." | Teacher + elf |
| 1:00 | **Task 1, three languages, one request each:** IT "Metti il pupazzo nella scatola", RU "Положи белого медведя в коробку" (the elf answers in Russian), EN "Pack whatever is left". The camera check shows on the screen | Whole team |
| 2:30 | **Task 3, order chosen live:** "Orange at the bottom, then green, then purple." Drumroll while it pushes, jingle if the tower survives | Host |
| 3:30 | **Under the hood (45 s):** architecture, how Mosaico selected and evaluated the data, run log numbers | Engineer |
| 4:15 | **The judges' turn:** "Ask it anything, in any language." | Judges + elf |

- The official trials (3 per task) run separately and in **"trial mode"**: short lines, and
  the elf only says what's needed. The show is **"show mode"**, a different prompt or flag.
- **Plan B:** a 60–90 s video shot on Sunday morning with the best runs, backstage timelapse,
  ElevenLabs music and a dub into 3 languages. If the live demo fails, we play it and keep
  talking.
- **Film everything from now on** with a phone. The shot list is in §14.

---

## 10. Timeline

### Saturday 28 (now → 23:00)

| Time | 🧑‍🏫 Teacher | 🛠️ Engineer | 🎙️ Voice and show |
|---|---|---|---|
| 11:45–12:00 | Golden rules: camera, tape, cables | same | Ask the mentor the questions in §12. Get a Gemini key |
| 12:00–13:00 | **Smoke test** | **Smoke test** | ElevenLabs agent: voice design, persona, languages, tools as stubs |
| 13:00–13:30 | Lunch in shifts: **the arm keeps going** | | |
| 13:30–15:30 | Record `t1_tree`, `t1_bear`, `t1_snowman` | Resets objects, then upload and push each dataset. **Starts T1 v1 training** as each finishes | `elf.py` with a fake robot (tools print instead of moving). Memory service skeleton on the cloud |
| 15:30–17:30 | Record `t3_s1_purple_on_green` + `t3_s2_last`, then `t3_push`. The other pairs come in the evening | Pull T1 v1. **Arm slot 16:30–16:50**: 10 eval trials per skill. Upload, push, train T3 v1 | Camera check (`look`, verify). Sound effects and music generation |
| 17:30–19:30 | Extra T1 demos where v1 failed | Skill launcher (`lerobot-rollout --duration`) called from `elf.py` | **First voice → arm test on the Mac (~18:00)** |
| 19:30–20:30 | Dinner in shifts | | |
| 20:30–22:15 | **Evening light:** the other 5 `t3_s1_*` pairs (20 each), extra T1 demos, `t2_rack` ×20 if time is left | T3 v1 eval. Curation queries in Mosaico. Grid check of other teams | Judges' screen, show script |
| 22:15–22:50 | Push everything | **Start overnight runs in tmux:** T1 v2, the 6 `t3_s1_*` ACTs, T3 v2, SmolVLA bets (T1 all, T3 stage 1 all), T2 v1 if recorded | Commit the code. Write the open issues for tomorrow |

### Sunday 29 (08:00 → 16:00)

| Time | Everyone / notes |
|---|---|
| 08:00–09:00 | Pull the overnight models. **10 eval trials** for each. Update the run log |
| 09:00 | **Data freeze:** last targeted demos on weak spots only. Start any v3 by **10:00** at the latest |
| 09:00–11:30 | Full voice flow on the real arm in every language. Shoot the **plan B video**. Dub it |
| 12:00 | **Model freeze:** pick the best model per skill from the run log |
| 13:00–13:30 | Lunch |
| 13:30 | **Code freeze:** only obvious bug fixes from here |
| 14:00–15:30 | **Dress rehearsals ×2:** someone from outside sets up the tasks at random, 3 trials per task, plus the full show with a timer |
| 15:30–16:00 | Charge everything, test the mic, set up the station, breathe |

---

## 11. Risks and what we do about them

| Risk | Mitigation |
|---|---|
| Camera moved after recording | Tape marks, golden rule 1 |
| Judges put the box outside our box zone | Make the zone generous. The Gemini check spots a missed drop and retries. Ask the mentor how far the box can move |
| Bear and snowman confused | More demos, camera check, retry |
| Room noise breaks the voice | Close mic, test in the room, push-to-talk as plan B |
| Evening light differs from the demos | A third of the demos recorded under evening light |
| Overnight training crashes | tmux; v1 models are always kept as fallback |
| Servo overheating | Breaks; don't leave the arm under load |
| Arm goes limp when a skill ends (motors released) | End every skill at rest pose, or `--robot.disable_torque_on_disconnect=false` |
| Live demo fails | Plan B video, and the elf jokes about it ("Even elves have bad days") |
| Keys committed to git | `.env` only (already git-ignored) |

---

## 12. Questions for the mentor (ask now)

1. In Task 1 judging, will there be **extra distractor figurines**? If yes, add 1–2 unrelated
   objects to our demos.
2. **Data bonus:** what minimum duration per sequence, and which topics are required? Do
   autonomous trial recordings count?
3. **Judging format:** when do the judges come to our station, how long do we have, and is the
   show separate from the 3 trials per task?
4. Can we use **speakers** for the elf during judging, and may we talk to it from outside the
   station (Bluetooth headset)?

---

## 13. What the Windows teammate can do right now (no robot needed)

1. **Gemini check:** get the key, then write a 30-line `voice/vision.py`: image in, JSON out
   (`{"on_table": [...], "in_box": [...]}`). **Test it on the 5 photos of our station** taken
   this morning, especially bear vs snowman.
2. **ElevenLabs agent** in the dashboard: Voice Design for the elf, persona prompt, every
   language + language detection, then the client tools `pick` and `stop` (§8.2).
3. **Stop test** with [`voice/elf.py`](voice/elf.py) and the Bluetooth headset:
   `uv run --with "elevenlabs[pyaudio]" python voice/elf.py`. Tell the team the result.
4. **Sounds:** generate the jingle, drumroll, "oops" and applause with Sound Effects, plus
   10–15 s of intro music. Save them in `voice/sfx/`.
5. **ssh from Windows** (built-in OpenSSH): put the `.pem` in `C:\Users\<you>\.ssh\`, restrict
   it with `icacls <key>.pem /inheritance:r /grant:r "%USERNAME%:R"`, and use the same
   `~/.ssh/config` block as the README. Then on the cloud machine, write the first memory query
   with the `mosaicolabs` SDK (number of sequences per dataset for our team) and wrap it in
   FastAPI (§8.3).
6. Add the remaining tools to `elf.py`: `look`, `pack_all`, `build_tower(order)`,
   `push_tower`, `memory`, `play_sfx`. Still with the fake robot, so the Mac only has to swap
   `run_skill()`.

---

## 14. What to film (for the plan B video and the show)

Phone, horizontal, 5–10 s per shot. Keep everything in one shared album.

| Shot | Why |
|---|---|
| The Teacher's hand on the leader arm with the follower copying it, close and wide | "How we teach the elf", the core of the story |
| The scene reset between demos (speed it up ×8 in the edit) | Timelapse: "400 demonstrations" |
| **The first policy that fails** (wobbly, misses the bear) | The "before" in before and after. Judges love seeing the progress |
| The same skill working, later | The "after" |
| The terminal or Mosaico listing filling up with our sequences | Shows the data side, which is 7 points |
| The training curves on the dashboard | Shows "learning" |
| Someone talking to the elf in IT / EN / RU, with the arm moving | The multilingual voice moment |
| A camera-check retry ("oops, again") | Shows the robot's intelligence |
| The team at night, food, laughs (2–3 shots) | Story and energy |
| **Sunday morning: one clean full run per task** (best take, steady phone) | The core of the plan B video |
