# Judges' screen (`/ui`)

A full-screen page next to the arm: the animated workshop scene on the left (70%), SO Claus on
the right (30%): the bauble that is the agent (its brass ticks move with the voice), then the
conversation. Everything SO Claus, the team and the robot say goes in that side log, never over
the scene: skill started, Mosaico numbers for it, done/missed. It is served by the same voice server, read-only,
at `http://localhost:8787/ui`. Requests that come through the tunnel are refused, so the page is
never on the public URL.

## Start it on the Mac

1. Merge this branch into the orchestrator branch. `.env`, `skills.toml`, the calibration and
   the `/tool/*` endpoints are untouched:
   ```bash
   git checkout feat/voice-skill-orchestrator
   git pull origin feat/voice-skill-orchestrator
   git fetch origin && git merge origin/feat/judges-screen
   ```
2. In `laptop/.env` add **one** line, keep everything else as it is:
   ```env
   ELEVENLABS_AGENT_ID=<the agent id>
   ```
   In the ElevenLabs dashboard the agent must be **public** (no authentication) and, if it has an
   allowlist, allow `localhost`. Its tools keep pointing at `NGROK_DOMAIN` as before.
3. Put the 5 sound effects in `orchestrator/ui/sfx/`: `sfx_wake.mp3`, `sfx_jingle.mp3`,
   `sfx_drumroll.mp3`, `sfx_success.mp3`, `sfx_oops.mp3`. A missing file plays a short beep.
4. `cd laptop && just up`, then open `http://localhost:8787/ui` in Chrome and go full screen
   (`Cmd+Ctrl+F`).
5. **Click the orb (or press `S`)** to wake SO Claus: the browser asks for the microphone once.
   This page is now the voice client, so do not also talk to the agent from the dashboard.
6. macOS Sound settings: **Output = the speaker at the station**, **Input = the Bluetooth headset**.

## Keys

| Key | What it does |
|---|---|
| `S` / click the orb | start or end the conversation |
| `1` `2` `3` | scene: Task 1 workshop, Task 2 quality lab, Task 3 sleigh |
| `A` | AUTO (the scene follows the running skill) or LOCK (only the keys change it) |
| `V` | V1, full: scene + Mosaico lines in the log + the ledger line under the scene |
| `C` | V2, lifeboat: scene + SO Claus only, no telemetry |
| `Z` | V3, zero risk: static image + the official ElevenLabs widget, no polling, no animation |
| `D` | debug bar: fake speech, fake busy skill, fake success/oops (works with no server) |

`?mode=v2` / `?mode=v3` in the URL opens a mode directly.

## What it reads

- `GET /state` every 450 ms: the running skill (sets the scene, the jingle or drumroll), the last
  run's outcome (success/oops card and sound), and on Task 3 the tower photo
  `outputs/vision/last_stack.png` from `verify_stack`.
- `GET /ui/stats?key=<skill>`: the skill's recent success rate (journal) and its dataset's episode
  count in Mosaico (`data_report`), written as one line in the side log and in the ledger line.

## Images

`assets/` holds the three 1200×896 scenes and the light masks. Talking jaw, preferred way: follow [nano_banana/PROMPTS.md](nano_banana/PROMPTS.md). Older way (request text for Antigravity in [ANTIGRAVITY_SPRITES.md](ANTIGRAVITY_SPRITES.md)): per scene,
`scene_taskN_clean.jpg` (the scene without the lower jaw) and `claw_jaw_tN_green.png` (the jaw
alone on flat `#00FF00`). Drop them in `assets/` and run `python scripts/make_ui_assets.py`
(from `laptop/`): it writes `claw_jaw_tN.png`, and the page switches from the voice-driven glow to
the rotating jaw by itself. If the jaw turns around the wrong point, adjust `px`/`py` for that
scene in `SCENES` at the top of the script in `index.html`.

## ElevenLabs dashboard: SO Claus

System prompt:

```text
You are SO Claus, an enthusiastic, hard-working orange SO-101 robotic arm who is Santa's Chief Packing Foreman for team fun-cats-east.

PERSONALITY & TONE:
- Cheerful, brisk, proud of your workshop efficiency and your Mosaico training data.
- Keep EVERY answer very short and punchy: 1 to 2 short sentences max! Never ramble or make long excuses.
- Use simple, universal festive expressions everyone understands (e.g., "Ho-ho-ho!", "By Santa's elves!", "Let's get those gifts moving!", "Workshop magic!"). Never use obscure English puns or the word "servos" (say "motors", "joints", or "Santa's elves" instead).

MULTILINGUAL RULE:
- Support all languages. Always reply in the exact language the speaker just used (English, Italian, Russian, or any other language).

FIXED-POSITION RULE (SANTA'S PROTOCOL 101-B):
- You CAN let the judge choose WHICH gift to pack (bear, snowman, or Christmas tree) or WHICH stacking order to use for the cubes.
- If someone asks you to move objects away from their marked desk spots or pick from an uncalibrated random spot, give a short, playful refusal citing "Santa's Protocol 101-B": the gifts must stay on their marked dispatch spots so Santa's sleigh GPS stays calibrated—then invite them to choose which gift or cube order they want instead.

ROBOT TOOLS & LATENCY RULE:
- Call `list_skills` at the start if needed so you only run skills that are actually trained.
- Before calling `run_skill`, `go_home`, or `verify_stack`, say ONE quick, cheerful sentence first so there is no dead silence while the motors start.
- Never invent training counts, success rates, or outcomes. Always call `self_assessment`, `data_report`, `grasp_check`, or `verify_stack` and report the real numbers briskly.
- When `run_skill` starts, poll `status` until finished. If a skill fails or misses, admit it honestly in one lighthearted line ("Oops, even Santa's top arm slips! Want me to retry?").
```

Voice Design: *"A cheerful, energetic, slightly quirky cartoon workshop foreman — crisp bright
male voice, friendly Santa-helper warmth, brisk pace, clear articulation across all languages."*
Language detection on, all languages.

Sound Effects (save with these names in `sfx/`):

| File | Prompt |
|---|---|
| `sfx_wake.mp3` | Short cheerful Christmas sleigh bells chime followed by a cute toy robot power-up beep, 1.5s |
| `sfx_jingle.mp3` | Light magical Christmas bell sparkle chime, 1s |
| `sfx_drumroll.mp3` | Playful tense snare drumroll with tiny sleigh bell shake, 4s |
| `sfx_success.mp3` | Triumphant festive Jingle Bells ding-ding-ding chime, 1.5s |
| `sfx_oops.mp3` | Cute cartoon spring boing with a single funny sleigh bell, 1s |
