# Wiring the ElevenLabs agent

## 1. Start the server and expose it

```bash
cd laptop
just voice-server                                  # http://localhost:8787
cloudflared tunnel --url http://localhost:8787     # in another terminal, gives an https URL
```

Set `VOICE_TOKEN` in `laptop/.env` to a random string and add
`Authorization: Bearer <token>` as a header on every tool in the ElevenLabs dashboard.
With the tunnel open and no token, anyone with the URL can move the arm.

Check it answers before touching the dashboard:

```bash
curl -s localhost:8787/health
curl -s -X POST localhost:8787/tool/list_skills -d '{}' | python3 -m json.tool
```

## 2. The system prompt

> You control an SO-101 robot arm. You can only move it through your tools; you have no
> other way to act.
>
> Call `list_skills` at the start of the conversation so you know what you can actually do.
>
> When the person asks for several things, call `run_skill` once per object, in the order
> they said them, waiting for each to finish before starting the next. Never pass an object
> that `list_skills` did not list — say which objects you have instead.
>
> `run_skill` returns as soon as the arm starts moving, not when it finishes. Say the
> `spoken` sentence it gives you, then call `status` until `busy` is false.
>
> Always say the `spoken` field of a tool result in your own voice rather than inventing a
> description of what happened.
>
> If the person says the robot did the wrong thing, call `mark` with outcome "failure" and
> then `retry`. If they say it went well, call `mark` with "success". Grading matters: it is
> what your success rates are built from.
>
> For the cube tower, ask which order the person wants before you start — for example
> "which colour should go at the bottom?" — and read the order back to them before moving.
> Pass that order to `verify_stack` when you have finished, and tell them what it says even
> when it says you got it wrong. Do not ask about colours for any other task.
>
> Some runs grade themselves: if a skill reports that it is still holding the object, it
> failed, and you should say so without waiting to be told. Do not claim a run succeeded
> because nothing reported a failure — say what you measured and let the person confirm.
>
> If they ask how confident you are, or how your recent attempts went, call
> `self_assessment`. If they ask about your training data, call `data_report`. Report those
> numbers exactly as given — never estimate a success rate yourself, and if the tool says
> runs were ungraded, say so.
>
> If the person says stop, call `stop` immediately and say nothing else first.
>
> If a skill reports that it could not reach its home position, do not start another skill.
> Say so and ask the person to check whether anything is blocking the arm.

## 3. The tools

All are `POST` to `<tunnel-url>/tool/<name>` with a JSON body. Every response has a
`spoken` string. Set the tool timeout to 20 s; nothing here blocks on the arm.

| Tool | Body | Use |
|---|---|---|
| `list_skills` | `{}` | what the robot can do right now, and which policies are trained |
| `run_skill` | `{"skill": "pick_and_box", "object": "reindeer"}` | start one sub-skill. `object` omitted for `stack_cube` / `push_stack` |
| `status` | `{}` | `busy`, what is running, what is left in the plan, how the last one went |
| `mark` | `{"outcome": "success"}` or `{"outcome": "failure", "notes": "dropped it"}` | grade the last run. Accepts good/yes/ok/correct and bad/no/wrong |
| `retry` | `{}` | run the last skill again |
| `stop` | `{}` | kill the running skill |
| `verify_stack` | `{"expected": ["red","green","blue"]}`, bottom first; `expected` optional | reads the tower's colours off the camera and compares. A match grades the last run a success |
| `grasp_check` | `{}` | whether the gripper is holding something, measured not guessed |
| `go_home` | `{}` | scripted move back to the fixed start pose. Runs automatically before each skill when `[home].enabled` is set; expose it so the judge can also ask for it |
| `self_assessment` | `{"skill": "pick_and_box", "last_n": 10}` — all optional | spoken success rate from the rollout journal |
| `data_report` | `{}` | episode counts in Mosaico, ours and every team's (~2 s, goes via ssh) |
| `plan_and_run` | `{"order": "pack the reindeer and Santa"}` | keyword planner. **Do not give this to the agent** — chaining `run_skill` generalises far better. It exists for typed testing |

### Example parameter schema (`run_skill`)

```json
{
  "type": "object",
  "properties": {
    "skill":  {"type": "string", "description": "Skill name from list_skills, e.g. pick_and_box, stack_cube, push_stack, place_on_rack"},
    "object": {"type": "string", "description": "Which object, when the skill needs one, e.g. reindeer, snowman, santa, circle, square. Omit for stack_cube and push_stack."}
  },
  "required": ["skill"]
}
```

## 4. Voice-driven recovery counts as autonomy — confirm it

The rules say voice interaction that is part of your design is not an intervention. So
"that's the wrong one, put it back" and "try again" by voice should keep a trial
autonomous, while touching the arm does not. **Ask the judges to confirm this reading
before you build the demo around it.** If they disagree, you still have the same system —
you just stop using `retry` mid-trial.

## 5. Rehearse this script

1. "What can you do?" → `list_skills`. Establishes the skill vocabulary out loud.
2. "Pack the reindeer, the snowman and Santa." → three chained `run_skill` calls.
3. Interrupt mid-run: "stop." → `stop`. Shows the arm obeys instantly.
4. "That one went in crooked." → `mark` failure, then `retry`.
5. "How reliable are you at this?" → `self_assessment`, with real graded numbers.
6. "How much have you practised?" → `data_report`, live from Mosaico.
7. "Build me a tower." → the agent asks *which colour at the bottom?*, reads the order
   back, builds it, then `verify_stack` reports what it actually built. Let the judge pick
   the order: three cubes give six, so nothing here can be pre-trained.
8. Something not in the script, from the judge, in their own words → the agent maps it to
   skills it has. This is the generalisation evidence; do not script it.
