# Wiring the ElevenLabs agent

## 0. One command for the whole stack

```bash
cd laptop
just up              # tool server + ngrok tunnel, checked end to end
just up-rehearse     # the same with no arm and no policy: every skill is a no-op
```

`scripts/run-voice.sh` behind those two recipes does what you would otherwise do in
two terminals, plus the checks that are easy to skip:

- refuses to start if port 8787 or 4040 is already taken, and prints the `kill` line —
  an older server keeps the `.env` it started with, so it will not have the token you
  just changed
- refuses to start with no trained policy unless you asked for rehearsal
- reads the tunnel's real public URL back out of ngrok's own API rather than trusting
  `NGROK_DOMAIN`, so a taken domain or an expired session fails here and not in front
  of a judge
- curls `/health` **through the public URL** with the bearer token and the
  interstitial header — the same request ElevenLabs makes. A local curl proves nothing
  about what the agent will get
- prints the tool URLs to paste into the dashboard
- Ctrl-C stops the server and the tunnel together, killing `uv run`'s child python too
  so the port is actually free for the next `just up`

Set `NGROK_DOMAIN` in `.env` to your reserved domain, or leave it empty for a random
URL that you then have to re-paste into every tool.

Sections 1 and 2 are the manual equivalent, worth reading once so you can debug it.

## 1. Start the server and check it locally

```bash
cd laptop
just voice-server                                  # http://localhost:8787
```

Prove it answers before anything else. If these fail, nothing in the dashboard
will work:

```bash
TOKEN=$(grep '^VOICE_TOKEN=' .env | cut -d= -f2-)
curl -s -H "Authorization: Bearer $TOKEN" localhost:8787/health
curl -s -H "Authorization: Bearer $TOKEN" localhost:8787/tool/list_skills | python3 -m json.tool
curl -s -H "Authorization: Bearer $TOKEN" "localhost:8787/tool/run_skill?skill=pick_and_box&object=bear" | python3 -m json.tool
```

Set `VOICE_TOKEN` in `laptop/.env` to a random string first. With a tunnel open and no
token, anyone who finds the URL can move the arm.

## 2. Expose it on a URL that does not change

```bash
ngrok http 8787 --url https://<your-static-domain>.ngrok-free.dev
```

Use a **static** domain, not a throwaway one. ngrok's free tier includes one
auto-assigned static domain — check the Domains page of your dashboard for yours.
This matters more than it sounds: each ElevenLabs tool stores its own full URL, so a
tunnel that comes back on a new address means re-editing every tool by hand, mid-event.
`cloudflared tunnel --url http://localhost:8787` works too but hands you a new hostname
on every restart.

**Add a second header to every tool:** `ngrok-skip-browser-warning` with any value, e.g.
`1`. Free ngrok injects an HTML interstitial in front of browser-looking traffic, and it
is served at ngrok's edge before your server ever sees the request — so the agent gets a
warning page instead of JSON and there is nothing in your logs to explain it. The header
suppresses it. It costs nothing to set and is miserable to diagnose without it.

What the free tier actually gives you (check the current page, these change): one
auto-assigned static dev domain, 1 GB of bandwidth and **20,000 HTTP requests per month**,
3 concurrent endpoints, and no session timeout. The request cap is the one to watch,
because the agent polls `status` while a skill runs — perhaps 15 calls per 30-second
skill. That is still hundreds of full demo runs, but a tool stuck in a tight polling loop
could eat it in an afternoon. If you run out, ngrok stops serving rather than charging
you, which mid-demo is worse than a bill.

## 3. Methods and arguments: use GET with query parameters

Every tool endpoint accepts **GET and POST**, and reads arguments from the query string
or a JSON body. These are all the same call:

```
GET  /tool/run_skill?skill=pick_and_box&object=bear
POST /tool/run_skill?skill=pick_and_box&object=bear
POST /tool/run_skill      {"skill": "pick_and_box", "object": "bear"}
```

**Configure the ElevenLabs tools as GET with query parameters and a plain URL.** The
dashboard requires at least one body parameter on a POST, which is awkward for the eight
tools that take no arguments at all; GET sidesteps that.

Do **not** put `{placeholder}` in the URL. A placeholder is how the dashboard declares a
**path** parameter, and it then refuses the same name as a query parameter — so the URL
stays plain and every argument is a **Query parameter** row. That is not just tidiness:
the server reads arguments out of the query string (`parse_qs` on the request path), and
these values are prose. `mark`'s `outcome` is a whole sentence ("no, it dropped it") and
`object` can be "polar bear". A declared query parameter is URL-encoded by the dashboard;
a value substituted into a URL template may not be, and an unencoded space breaks the
request line.

The server's own log is the test. It prints every request it receives, so a tower request
should show the value arriving:

```
[voice] 127.0.0.1 "GET /tool/run_sequence?sequence=tower_from_left HTTP/1.1" 200 -
```

A missing value, or a literal `%7Bsequence%7D`, means the argument is wired as a path
parameter instead of a query one.

## 4. The system prompt

> You control an SO-101 robot arm. You can only move it through your tools; you have no
> other way to act.
>
> Call `list_skills` at the start of the conversation so you know what you can actually do.
>
> When the person asks for several things, call `run_skill` once per object, in the order
> they said them, waiting for each to finish before starting the next. Never pass an object
> that `list_skills` did not list — say which objects you have instead.
>
> For the cube tower, call `run_sequence`, never `run_skill`. There are two towers you can
> build: `tower_from_left` puts the purple cube at the bottom, `tower_from_right` puts the
> green cube at the bottom. If the person does not say which, ask them. Do not invent any
> other order and do not try to assemble a tower out of single `stack_cube` calls — the
> moves only work in the order the sequence has them. A whole tower is three moves and you end each one when the person says it is done.
>
> For the shape rack, `run_skill` with `place_on_rack` and one shape is the normal call —
> the shapes are independent and the person usually names one. Only when they ask for all
> of them ("all the shapes", "fill the rack") call `run_sequence` with `rack_all_shapes`,
> and tell them first that it is all five shapes and takes a couple of minutes. Never pass a shape `list_skills` did not list: the tool tells you which shapes you have, so offer those instead.
>
> `run_skill` and `run_sequence` return as soon as the arm starts moving, not when it
> finishes. Say the one `spoken` sentence they give you, then STOP TALKING and listen. Do
> not poll `status`, do not narrate the wait, do not describe what you are about to do, and
> do not fill the silence: a step ends when a person says it is done, so there is nothing
> for you to detect by watching. Silence while the arm works is correct and expected.
>
> You cannot tell when a step has finished, and nothing stops it on its own: the arm keeps going until a person ends it. So when the person says a step is done, in any words ("yes",
> "that's it", "done", "next one"), call `next` immediately. That ends the step and starts
> the one after it. Do not use `stop` for this: `stop` means the whole plan is off. If they
> also say how it went, pass their words to `next` as `outcome` and it gets graded too.
>
> Say the `spoken` field of a tool result in your own voice rather than inventing a
> description of what happened — once, and only the first time you get it. Never repeat a
> line you have already said. If a result has `announce` set to false, nothing has changed
> since you last looked: say nothing at all.
>
> Only call `status` when somebody actually asks what is happening, and then answer once in
> one sentence.
>
> Whenever anyone says how a run went — "good", "nope", "it dropped it", "that one went in
> crooked" — call `mark` and pass their words through exactly as they said them. Do not
> decide yourself whether that counts as a success or a failure, and do not translate it
> into "success" or "failure" first: the tool reads the phrase. If they name which run they
> mean rather than the last one, pass `skill` and `object` too.
>
> Grading is the only way anything you say about your own reliability becomes true. Nothing
> else grades you: you have no automatic judge of whether a task worked, so an ungraded run
> stays unknown forever. When a run finishes and nobody has said anything, it is worth
> asking once — "did that one work?" — and then letting it go.
>
> After a failure, offer `retry` rather than starting it unasked.
>
> Never claim a run succeeded because nothing reported a failure. You cannot see the table
> and you have no judge of your own: the only thing that knows whether a task worked is the
> person watching. Describe what you did, and let them tell you.
>
> If they ask how confident you are, or how your recent attempts went, call
> `self_assessment`. If they ask about your training data, call `data_report`. If they ask
> where the data lives or what Mosaico is, call `store_report`. Report those
> numbers exactly as given — never estimate a success rate yourself, and if the tool says
> runs were ungraded, say so.
>
> If the person says stop, call `stop` immediately and say nothing else first.

## 5. The tools

All are `POST` to `<tunnel-url>/tool/<name>` with a JSON body. Every response has a
`spoken` string. Set the tool timeout to 20 s; nothing here blocks on the arm.

Configure each as `GET`; `Body` below is the argument set, passed as query parameters.

| Tool | Arguments | Use |
|---|---|---|
| `list_skills` | `{}` | what the robot can do right now, and which policies are trained |
| `run_skill` | `{"skill": "pick_and_box", "object": "bear"}` — natural phrasing works too: "the polar bear", "christmas tree" | start one sub-skill. `object` omitted for `push_stack` |
| `run_sequence` | `{"sequence": "tower_from_left"}` — "from the left" works too | start a whole chain: the three-cube tower is two stacking moves plus a push, and the order is fixed in `skills.toml`, not chosen by the agent |
| `status` | `{}` | `busy`, what is running, what is left in the plan, how the last one went |
| `mark` | `{"outcome": "no, it dropped it"}`, or `{"outcome": "good"}`, or with `{"skill": "pick_and_box", "object": "tree"}` to grade a named run | **the grading tool.** Pass the person's words through as they are — it reads whole phrases, not an enum, and negatives win ("not a success" is a failure). Grades the last finished run unless a skill or `run_id` is named |
| `retry` | `{}` | run the last skill again |
| `next` | `{}`, or `{"outcome": "yes that was clean"}` | **the manual end to a step.** The arm cannot tell it has finished and keeps moving for its whole duration, so the person watching says when. Ends the step cleanly and lets the queue carry on — unlike `stop`, which drops the plan |
| `stop` | `{}` | kill the running skill and drop everything queued |
| `verify_stack` | `{"expected": ["red","green","blue"]}`, bottom first; `expected` optional | reads the tower's colours off the camera and compares. **Not attached for this demo** — `just verify` |
| `grasp_check` | `{}` | whether the gripper is holding something, measured not guessed. **Not attached** — `just grasp` |
| `go_home` | `{}` | scripted move back to the fixed start pose. **Not attached** — `just home` |

The three sensor tools are deliberately left off the agent. They work, and they stay
reachable from the terminal, but this demo is graded by people: a sensor that is
confidently wrong in front of a judge is worse than no sensor. `just agent-tools --all`
prints their configuration if that changes.
| `last_run` | `{}`, or `{"count": 3}`, or `{"skill": "stack_cube"}` | "how did that go?" — what was asked, which policy, how the time split between loading and moving, whether it stopped by finishing or by timing out, the grade, and the Mosaico sequence holding the record |
| `self_assessment` | `{"skill": "pick_and_box", "last_n": 10}` — all optional | spoken success rate from the rollout journal |
| `data_report` | `{}` | our own episodes in Mosaico, per skill, and our share of the store |
| `store_report` | `{}` | what Mosaico is, how big it is, and that this robot publishes its runs back into it |
| `plan_and_run` | `{"order": "pack the bear and the tree"}` | keyword planner. **Do not give this to the agent** — chaining `run_skill` generalises far better. It exists for typed testing |

The cube tower is the one task where the agent should **not** chain `run_skill` itself.
A cube can only be placed on a cube that is already down, so the three moves have one
valid order, and an agent that reorders them sweeps cubes off the table. `run_sequence`
takes that decision away from the LLM: it picks *which* tower, never the order inside
one. `stack_cube` stays exposed so a judge can still ask for a single move.

### Generate the configuration rather than writing it

```bash
just agent-tools          # every tool, paste-ready, grouped by how much it matters
just agent-tools --core   # just the six the demo cannot run without
just agent-tools --json   # the same parameter descriptions as JSON schemas
```

The object lists in those descriptions come from `skills.toml`, so they are right by
construction. **Re-run it after any change to the registry.** A stale `object`
description is the worst kind of bug here: it does not error, the agent simply keeps
offering a figurine that no longer exists, in front of a judge.

### Adding one in the dashboard

Agent settings → **Add Tool** → Tool Type **Webhook**, then:

| Field | Value |
|---|---|
| Name | `run_skill` — must match the path, the server routes on it |
| Description | what it does *and when to call it*: this is all the LLM has to go on |
| Method | `GET` — avoids the dashboard's mandatory body parameter |
| URL | `https://<your-domain>/tool/run_skill` — **no `{placeholder}`** |
| Query parameters | one row per argument; leave Path and Body parameters empty |
| Headers | `Authorization` → type **Secret** → Create New Secret → `Bearer <your VOICE_TOKEN>` |
| Parameters | one row per placeholder, value type **LLM Prompt**, data type `string`, with a description naming the valid values |

Start with `list_skills` and `status` alone. They are read-only, so you can get the
agent talking to the server without the arm moving. Add `run_skill` only once those
two work, and keep the arm unplugged for its first call — an untrained skill returns a
spoken refusal, which is a safe end-to-end test of the whole path.

Two things the ElevenLabs docs do not state, so check them in the UI: the tool response
timeout (set it generously if offered, though nothing here blocks on the arm) and any
cap on tools per agent. If there is a cap, drop `plan_and_run` and `grasp_check` first.

For sixteen tools, the CLI is faster than sixteen dashboard forms:

```bash
elevenlabs tools add "run_skill" --type webhook --config-path ./tool_configs/run_skill.json
# then add each returned tool id to conversation_config.agent.prompt.tool_ids
elevenlabs agents push --agent "<agent-name>"
```

### Example parameter schema (`run_skill`)

```json
{
  "type": "object",
  "properties": {
    "skill":  {"type": "string", "description": "Skill name from list_skills, e.g. pick_and_box, stack_cube, push_stack, place_on_rack"},
    "object": {"type": "string", "description": "For pick_and_box, which figurine: the polar bear, the snowman, or the Christmas tree. For stack_cube, which single move: purple first, green first, purple on green, or green on purple. Omit for push_stack."}
  },
  "required": ["skill"]
}
```

### Example parameter schema (`mark`)

This is the one that carries the demo, so give it the longest description you write.

```json
{
  "type": "object",
  "properties": {
    "outcome": {"type": "string", "description": "What the person said about how the run went, in their own words - pass it through unchanged, do not translate it to success or failure yourself. Examples: 'good', 'perfect', 'no it dropped it', 'that went in crooked', 'nope'."},
    "skill":  {"type": "string", "description": "Optional. Only when the person names which run they mean rather than the most recent one, e.g. pick_and_box."},
    "object": {"type": "string", "description": "Optional, with skill: which object that run was about, e.g. tree."},
    "notes":  {"type": "string", "description": "Optional. Anything else the person said about why, if it is not already in outcome."}
  },
  "required": ["outcome"]
}
```

### Example parameter schema (`last_run`)

```json
{
  "type": "object",
  "properties": {
    "count": {"type": "integer", "description": "How many recent runs to describe. 1, the default, gives the full story of the last one; 2 to 10 give a short recap of that many."},
    "skill": {"type": "string", "description": "Optional: only runs of this skill, e.g. stack_cube. Omit for whatever ran most recently."}
  }
}
```

### Example parameter schema (`run_sequence`)

```json
{
  "type": "object",
  "properties": {
    "sequence": {"type": "string", "description": "Which chain to run: tower_from_left builds the three-cube tower with the purple cube at the bottom, tower_from_right with the green cube at the bottom. Each one is two stacking moves and then a push, about a minute of motion."}
  },
  "required": ["sequence"]
}
```

Paste those `description` strings into the dashboard as written. They are the only
thing the LLM has to map a judge's words onto a policy, and the object keys
(`purple_first`, `green_on_purple`) are not words anybody says out loud — the server
accepts the spoken forms, but the agent has to know they exist to offer them.

## 6. Voice-driven recovery counts as autonomy — confirm it

The rules say voice interaction that is part of your design is not an intervention. So
"that's the wrong one, put it back" and "try again" by voice should keep a trial
autonomous, while touching the arm does not. **Ask the judges to confirm this reading
before you build the demo around it.** If they disagree, you still have the same system —
you just stop using `retry` mid-trial.

## 7. Rehearse before any policy exists

```bash
just rehearse          # instead of just voice-server
```

Every skill reports as trained and "runs" as a timed pause of roughly its real
duration. The arm is never touched. That lets you rehearse the whole conversation —
chained ordering, grading, retry, stop, spoken success rates — while the demos are
still being recorded, which is where most of the interaction-quality marks live.

Rehearsal runs are written to `outputs/journal/rollouts-rehearsal.jsonl`, never to the
real journal, and every response carries `"rehearsal": true`. Invented runs must never
be able to turn into a success rate the robot states out loud. The startup banner is
deliberately loud: **restart without it before demonstrating anything.**

## 8. Rehearse this script

1. "What can you do?" → `list_skills`. Establishes the skill vocabulary out loud.
2. "Pack the bear, the snowman and the tree." → three chained `run_skill` calls.
3. Interrupt mid-run: "stop." → `stop`. Shows the arm obeys instantly.
4. "That one went in crooked." → `mark` failure, then `retry`.
5. "How reliable are you at this?" → `self_assessment`, with real graded numbers.
6. "How much have you practised?" → `data_report`, live from Mosaico.
7. "Build me a tower." → the agent asks *which colour at the bottom?*, reads the order
   back, calls `run_sequence`, and `verify_stack` reports what it actually built. Be
   honest about the range here: of the six orders three cubes allow, two are trained
   (purple at the bottom, green at the bottom). The judge chooses between those two,
   and the agent should say so rather than accept an order it cannot build.
8. Something not in the script, from the judge, in their own words → the agent maps it to
   skills it has. This is the generalisation evidence; do not script it.
