# Build order

The principle: **have a complete thin system working before any part of it is good.**
Voice + one reliable skill + live Mosaico narration scores in six rubric categories. Three
excellent policies with no voice score in one.

## Phase 1 — a complete system on one skill

Target: the judge can say "pack the reindeer", the arm does it, and the robot can say how
often that works.

1. **Agree a camera setup with two or three other teams, now.** Pulling their episodes only
   works if placement and resolution roughly match. This is the cheapest decision of the
   event and it expires — once they have recorded 50 episodes from a different angle, their
   data is useless to you. Wrist camera plus front camera; that pair matters more for
   grasping and peg alignment than anything in the training config.
2. Arms calibrated, `just teleop` working, both cameras resolving by name.
3. Record **one** sub-skill: `just record box_reindeer "Pick up the reindeer and put it in the box" 50`.
4. `just upload box_reindeer`, then on the cloud machine `just push box_reindeer` and
   `just train-skill box_reindeer`.
5. `just pull outputs/train/box_reindeer_act`, then `just home` and
   `just skill pick_and_box reindeer`.
   **Time this call** — see limit 1 in [ARCHITECTURE.md](ARCHITECTURE.md).
6. `just voice-server`, tunnel, wire the agent per [VOICE_AGENT.md](VOICE_AGENT.md).
7. Confirm `just data-report` actually answers. It is the part most likely to be broken at
   demo time and the least likely to be tested before then.

Now the remaining work is adding registry entries, not building anything.

## Phase 2 — then the tasks, in this order

| Order | Task | Points | Why here |
|---|---|---|---|
| 1 | Toy packing | 10 | Easiest to manipulate, and where voice and planning are most visible. This is the demo for the whole system, so make it reliable before anything else. |
| 2 | Cube tower | 20 | Stacking is two "place cube on top" moves, so one well-trained skill covers both. The push is 6 points for a very short, easy skill. Best return per hour on the list. Also the only task the robot can verify by camera, so ask the judge for a colour order and check your own work. |
| 3 | Shape rack | 15 | Five precise peg insertions in a row is the hardest thing here for an SO-101 with ACT and a day of demos. **Ask the judges whether 3 of 5 shapes earns partial credit.** If not, give this the least time. |

## Recording per-object policies (the figurines)

Selecting the policy by voice picks **which weights run**. It does not pick which object
the arm reaches for — the policy still faces a table with all three figurines on it. That
part is decided entirely by how the demos were recorded.

- **Record every per-object dataset with all three figurines on the table**, always going
  for the target one. Recorded with only the reindeer present, `box_reindeer` learns "grab
  the object", not "grab the reindeer", and at demo time it takes whatever is nearest.
- **Randomise all three positions independently, every episode.** ACT has no bias toward
  object identity; it latches onto whatever predicts the action best. If the reindeer sits
  left-of-centre in most of its demos, the policy learns "reach left" and will never tell
  you so. Identity has to be the *only* cue that survives.
- **Test this cheaply before committing to it.** Record ~15 reindeer demos with distractors,
  train 5k steps, and watch where the arm goes when the reindeer is somewhere unusual. About
  90 minutes, and it tells you whether to spend 150 episodes on this plan. If it reaches for
  the nearest object instead of the right one, you need either far more data or the
  perception + scripted pre-reach route in [ARCHITECTURE.md](ARCHITECTURE.md).

## Recording demos

- **Tune the cube colours under the judging lights**: `just colours`, then adjust
  `[stack.colours]` in `skills.toml` until all three cubes show up with sensible areas.
  Check the annotated frame in `outputs/vision/`.
- **Measure the gripper references too**: `just capture-grasp`, with the actual toys. If
  the held reading is not clearly above the empty one, the gripper cannot tell them apart
  on that object and the command says so — verify that task by camera instead.
- **Capture the home pose before you record anything**, and start every demo from it:
  `just teleop` to the pose, `just capture-home`, paste into `skills.toml`, `enabled = true`.
  Recording 50 demos from a pose you later change means recording them again.
- **Return to roughly that pose**, not exactly. ±5–10° per joint is fine and is in fact
  better: the spread is what makes the policy tolerant of homing landing 2° off. Gripper
  state (open vs closed) is the exception — be strict there, it is the most common
  chaining failure.
- **40–60 clean demos per sub-skill**, all performed the same way. Don't pause or hesitate
  while recording: the policy learns the hesitation faithfully.
- **Spread object positions over the whole workspace.** The judges arrange the scene
  randomly. A policy trained on the object always in the same spot fails the moment they
  move it, and this is also where the 5 generalisation points come from.
- **Record some episodes under the lighting at your judging station.**
- Vary positions between episodes for the data bonus too — it rejects near-duplicates.
- Naming: the dataset name is the key to everything. `data/<dataset>` on the laptop,
  `outputs/<dataset>` on the cloud, `<TEAM>_<dataset>_episode_*` in Mosaico, and the
  `dataset` field in `laptop/skills.toml`. Keep them identical.

## Training

- `just train-skill <name>` carries the tuned settings (batch 32, augmentation on, temporal
  ensembling); the justfile comment explains each one and when to drop it.
- Train inside `tmux` (`tmux new -s train`) so a dropped connection doesn't kill the run.
- Watch it with `just dashboard` from the laptop.
- **Skip SmolVLA** unless its weights are already on the cloud machine. The repo runs
  offline, and training it from scratch on hackathon-sized data will not beat ACT. The
  planner is already providing the language understanding that SmolVLA would be for.

## Mosaico: the cheapest points on the board

Every team is recording the same three tasks.

```bash
mosaico sequence ls                                 # everything, every team
mosaico sequence ls -m dataset=box_reindeer         # the skill you are about to record
just extract box_reindeer_all --locator "*_box_reindeer_*"
just train-skill box_reindeer_all
```

Train on the union of your episodes and theirs. Push everything you record, often, and
push your rollouts too — that is what builds up qualified data for the bonus.

## Splitting the work

- **Voice + planner** — one person: agent, tool wiring, prompt, the demo script.
- **Demos + training** — one or two: recording, uploading, training, pulling policies back.
- **Mosaico + evaluation** — one: push/pull, the shared camera agreement with other teams,
  grading rollouts, and keeping `just stats` and `just data-report` truthful.

The registry in `laptop/skills.toml` is the seam between the first two: the training person
drops a policy into `outputs/pulled/` and adds four lines; nothing else has to change.

## Things to ask the judges early

1. Does a partial shape-rack result (3 of 5) earn credit?
2. Is voice-driven recovery ("try again", "wrong one") an intervention, or part of the
   design? The whole recovery story depends on the answer.
3. Is the scene re-randomised between trials, or fixed per team?
