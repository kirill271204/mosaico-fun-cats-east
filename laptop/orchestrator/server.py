"""HTTP tool endpoints for the ElevenLabs voice agent. Standard library only.

Design point that matters more than anything else here: a skill takes 20-35 seconds,
and a voice agent that blocks that long on a tool call goes silent and the
conversation dies. So `run_skill` and `plan_and_run` START the motion and return
immediately with a sentence to say out loud; the agent then calls `status` to find
out how it went. Every response carries a `spoken` field meant to be read verbatim.

Run it with:  just voice-server          (laptop/)
Expose it to ElevenLabs with a tunnel, e.g.  cloudflared tunnel --url http://localhost:8787
Set VOICE_TOKEN in laptop/.env to require  Authorization: Bearer <token>  on every call.
"""
from __future__ import annotations

import datetime as _dt
import errno
import json
import mimetypes
import queue as _queue
import secrets as _secrets
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import bridge, grasp, homing, journal, publisher, vision
from .config import LAPTOP_DIR, _norm, load_registry, rehearsal, setting
from .executor import SkillRunner
from .planner import plan
from .speech import count as _count, listing as _listing, said as _said

UI_DIR = (Path(__file__).parent / "ui").resolve()
REGISTRY = load_registry()
RUNNER = SkillRunner(REGISTRY)
_queue_lock = threading.Lock()
_work: "_queue.Queue[tuple]" = _queue.Queue()   # (skill, order) waiting to run
_pending: list[str] = []      # keys queued but not started, for `status`
_history: list[dict] = []     # finished runs in this session, newest last
_worker: threading.Thread | None = None
# The last thing `status` described, so a repeated poll can say "nothing new" instead
# of handing the agent another sentence to read out. See t_status.
_last_status: str = ""


def _clear_queue() -> None:
    """Drop everything not yet started. Called on a failure and on `stop`."""
    with _queue_lock:
        _pending.clear()
    while True:
        try:
            _work.get_nowait()
        except _queue.Empty:
            return


def _enqueue(skills, order: str) -> list[str]:
    """Queue skills and make sure the single worker is draining them.

    One arm means one skill at a time, but a person naturally asks for the next one
    while the current is still finishing -- ACT keeps moving for its whole duration
    even after the object is in the box, so "and now the tree" lands mid-run almost
    every time. Refusing that made the operator repeat themselves; queueing lets the
    robot answer "I will do that next" and mean it.
    """
    global _worker
    with _queue_lock:
        for skill in skills:
            _pending.append(skill.key)
            _work.put((skill, order))
        queued = list(_pending)
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_drain, daemon=True)
            _worker.start()
    return queued


def _drain() -> None:
    """Run queued skills one at a time, stopping at the first failure so the operator
    can say 'try again' instead of the arm ploughing on regardless."""
    while True:
        try:
            skill, order = _work.get_nowait()
        except _queue.Empty:
            return
        with _queue_lock:
            if skill.key in _pending:
                _pending.remove(skill.key)
        result = RUNNER.run(skill, source="voice", order=order)
        with _queue_lock:
            _history.append({"run_id": result.run_id, "skill": result.skill,
                             "object": result.object, "stopped_by": result.stopped_by,
                             "duration_s": result.duration_s, "spoken": result.spoken})
        # `confirmed` counts as ok, so a step the operator ended by hand carries the
        # queue on; only a real failure drops the rest.
        if not result.ok:
            _clear_queue()
            return


# ------------------------------------------------------------------ tool handlers
def t_list_skills(_: dict) -> dict:
    """What the robot can do right now -- only skills with a policy on disk.

    Ten skills read aloud is a mouthful nobody follows, so the spoken sentence is
    deliberately shorter than the data:

      * sequences come first, because they are what a person actually asks for --
        "build the tower", not "put the purple cube down, then the green one on it,
        then square it up";
      * a skill that only ever appears inside a sequence is left out of the spoken
        list but stays in `skills`, so the agent can still run one step on request;
      * the rest group their objects under one verb.
    """
    skills = [{"name": s.name, "object": s.object, "trained": s.trained,
               "timeout_s": s.timeout_s} for s in REGISTRY.skills]
    sequences = [{"name": q.name, "steps": list(q.steps),
                  "ready": all(s.trained for s in REGISTRY.steps_for(q))}
                 for q in REGISTRY.sequences]
    ready = [s for s in REGISTRY.skills if s.trained]
    if not ready:
        return {"skills": skills, "sequences": sequences, "trained": [],
                "spoken": "I have no trained skills loaded yet."}

    # A skill covered by a sequence is left out of the spoken list: the sequence
    # names it ("put all three shapes on the rack") and the trailer below says the
    # steps can be asked for individually, so listing all three shapes as well is
    # the same offer three times. `worth_naming` governs the "which one?" messages
    # instead, where the shapes do have to be named.
    in_sequence = {key for q in REGISTRY.sequences for key in q.steps}
    phrases = [q.spoken_name for q in REGISTRY.sequences
               if all(s.trained for s in REGISTRY.steps_for(q))]
    grouped: dict[str, list[str]] = {}
    for s in ready:
        if s.key in in_sequence:
            continue
        if s.spoken_as:
            phrases.append(s.spoken_as)
            continue
        grouped.setdefault(s.name, [])
        if s.object:
            grouped[s.name].append(_said(s.object))
    phrases += [f"{_said(name)} {_listing([f'the {o}' for o in objs])}"
                if objs else _said(name)
                for name, objs in grouped.items()]
    extra = (" I can also run any single step of those on its own, if you ask for it."
             if in_sequence else "")
    return {"skills": skills, "sequences": sequences,
            "trained": [s.key for s in ready],
            "spoken": f"I can {_listing(phrases)}." + extra}


def t_run_skill(body: dict) -> dict:
    name, obj = body.get("skill", ""), body.get("object")
    skill = REGISTRY.find(name, obj)
    if skill is None:
        # The usual mistake is a real skill with an object we never trained -- asking
        # for Santa when the figurines are a bear, a snowman and a tree. Saying "I do
        # not have a skill called pick_and_box" there is both wrong and useless, so
        # name the objects that DO exist and let the agent offer them.
        if REGISTRY.has_name(name) and (choices := REGISTRY.objects_for(name)):
            asked = _said(obj) if obj else "that"
            # For a skill the sequences chain, the useful answer is the goal ("from
            # the left or from the right") rather than the four individual moves.
            offers = [q.spoken_name for q in REGISTRY.sequences_using(name)]
            if REGISTRY.worth_naming(name):
                offers += [f"the {_said(c)}" for c in choices
                           if (s := REGISTRY.find(name, c)) and s.trained]
            if offers:
                return {"ok": False, "options": choices,
                        "spoken": f"I do not have {asked}. I can "
                                  f"{_listing(offers, final='or')}."}
            have = _listing([f"the {_said(c)}" for c in choices])
            return {"ok": False, "options": choices,
                    "spoken": f"I do not have {asked}. For {_said(name)} "
                              f"I have {have}."}
        known = _listing([_said(n) for n in REGISTRY.names()]
                         + [q.spoken_name for q in REGISTRY.sequences])
        return {"ok": False, "spoken": f"I do not have a skill called "
                                       f"{_said(name) or 'that'}. I can {known}."}
    if not skill.trained:
        return {"ok": False, "spoken": f"I have not been trained to {skill.spoken_name} yet."}
    was_busy = RUNNER.busy
    queued = _enqueue([skill], body.get("order", ""))
    if was_busy:
        current = REGISTRY.by_key(RUNNER.state()["current_skill"] or "")
        doing = f" I am still finishing {current.doing}." if current else ""
        # "next" is a promise about position, and breaking it is how an operator ends
        # up repeating themselves: with a tower already queued this is the fourth
        # thing, not the next one, so name what it follows instead.
        ahead = [k for k in queued[:-1] if (a := REGISTRY.by_key(k)) and a is not skill]
        after = REGISTRY.by_key(ahead[-1]) if ahead else None
        where = f"after {after.doing}" if after else "next"
        return {"ok": True, "queued": skill.key, "position": len(queued),
                "spoken": f"{doing} I will {skill.spoken_name} {where}.".strip()}
    return {"ok": True, "started": skill.key, "spoken": skill.narration()}


def t_run_sequence(body: dict) -> dict:
    """Run a named chain of skills: the whole cube tower in one call.

    The tower is three moves that must happen in one order -- a cube cannot be
    placed on a cube that is not down yet -- so the order lives in skills.toml and
    not in the agent's prompt, where it could be argued with. The agent picks WHICH
    tower ("from the left"), never the order within it.

    Like run_skill this returns immediately: three moves is over a minute of motion,
    and a tool call that blocks that long kills the conversation. The steps go on the
    same single queue, so `status` reports progress and `stop` drops the rest.
    """
    name = body.get("sequence") or body.get("name") or ""
    seq = REGISTRY.find_sequence(name)
    if seq is None:
        known = _listing([q.spoken_name for q in REGISTRY.sequences], final="or")
        return {"ok": False, "spoken": f"I do not know a sequence called "
                                       f"{_said(name) or 'that'}. I can {known}."}
    steps = REGISTRY.steps_for(seq)
    if missing := [s for s in steps if not s.trained]:
        return {"ok": False, "missing": [s.key for s in missing],
                "spoken": f"I cannot {seq.spoken_name} yet: I have no trained policy "
                          f"for {_listing([s.spoken_name for s in missing])}."}
    was_busy = RUNNER.busy
    _enqueue(steps, body.get("order", ""))
    if was_busy:
        current = REGISTRY.by_key(RUNNER.state()["current_skill"] or "")
        doing = f" I am still finishing {current.spoken_name}." if current else ""
        return {"ok": True, "queued": [s.key for s in steps], "sequence": seq.name,
                "spoken": f"{doing} Then I will {seq.spoken_name}.".strip()}
    return {"ok": True, "started": [s.key for s in steps], "sequence": seq.name,
            "spoken": seq.narration()}


def t_plan_and_run(body: dict) -> dict:
    """For the single big instruction: 'pack the reindeer, the snowman and Santa.'
    Prefer letting the agent chain run_skill itself -- it handles novel phrasing far
    better than this parser. This endpoint exists so the system also works typed."""
    order = body.get("order", "")
    p = plan(order, REGISTRY)
    if not p.steps or p.unmatched:
        return {"ok": False, "unmatched": p.unmatched, "spoken": p.spoken}
    if RUNNER.busy:
        return {"ok": False, "spoken": "I am still moving. Tell me to stop first."}
    _enqueue(p.steps, order)
    return {"ok": True, "steps": [s.key for s in p.steps], "spoken": p.spoken}


def t_status(_: dict) -> dict:
    """Is the arm still moving, what is queued, how the last one went.

    `announce` is the important field. The agent is told to say the `spoken` line of
    every tool result, and it polls -- so without this, each poll became another
    "Still working on putting the circle on the rack" and the robot talked over
    itself for the length of a run. When nothing has changed since the last poll,
    `announce` is false and there is nothing new to say.

    `spoken` is still filled in, because someone asking "what are you doing?" wants
    an answer whether or not it has changed since the robot last mentioned it.
    """
    global _last_status
    with _queue_lock:
        pending, last = list(_pending), (_history[-1] if _history else None)
    state = RUNNER.state()
    queued = [k.spoken_name for key in pending if (k := REGISTRY.by_key(key))]
    if state["busy"]:
        running = REGISTRY.by_key(state["current_skill"] or "")
        spoken = (f"Still working on {running.doing}." if running
                  else "Still working on the current skill.")
        if queued:
            spoken += f" Then {_listing(queued)}."
    elif last:
        spoken = last["spoken"] + (f" Next: {_listing(queued)}." if queued else "")
    else:
        spoken = "I am idle and waiting for an instruction."
    with _queue_lock:
        fresh = spoken != _last_status
        _last_status = spoken
    return {"busy": state["busy"], "current": state["current_skill"],
            "pending": pending, "last": last, "announce": fresh, "spoken": spoken}


def _ago(stamp: str | None) -> str:
    """"forty seconds ago", for a timestamp a voice has to read out."""
    if not stamp:
        return "a moment ago"
    try:
        when = _dt.datetime.fromisoformat(stamp)
    except ValueError:
        return "a moment ago"
    if when.tzinfo is None:
        when = when.replace(tzinfo=_dt.timezone.utc)
    secs = (_dt.datetime.now(_dt.timezone.utc) - when).total_seconds()
    if secs < 90:
        return f"{max(1, round(secs))} seconds ago"
    if secs < 5400:
        return f"{round(secs / 60)} minutes ago"
    return f"{round(secs / 3600)} hours ago"


def _highlight(rec: dict) -> str:
    """Everything worth saying about one run, in the order a person would say it.

    This is the answer to "how did that go?", and it is built out of what was
    actually recorded rather than a summary: what was asked, what ran, how the time
    split between loading and moving, whether it stopped because it had finished or
    because the clock ran out, who graded it, and where the record now lives.
    """
    skill = REGISTRY.find(rec.get("skill", ""), rec.get("object"))
    what = skill.spoken_name if skill else _said(rec.get("skill", "something"))
    parts = [f"{_ago(rec.get('started_at'))} I was asked to {what}."]

    if order := (rec.get("order") or "").strip():
        parts.append(f'The words were "{order}".')

    secs = rec.get("duration_s")
    startup = rec.get("startup_s")
    if secs and startup:
        parts.append(f"It took {secs:.0f} seconds, {startup:.0f} of them loading the "
                     f"policy before the arm moved.")
    elif secs:
        parts.append(f"It took {secs:.0f} seconds.")

    if rec.get("settled"):
        parts.append("I stopped because I could tell I was finished and back at my "
                     "rest position, not because the time ran out.")
    elif secs:
        parts.append("I ran for the whole time I allow myself, which means I could "
                     "not tell on my own that I had finished.")

    outcome, by = rec.get("outcome"), rec.get("graded_by")
    if outcome in ("success", "failure"):
        who = {"human": "you told me", "gripper": "my gripper told me",
               "camera": "my camera told me"}.get(by or "", "it was recorded")
        parts.append(f"It went down as a {outcome}, because {who}.")
        if note := (rec.get("notes") or "").strip():
            parts.append(f"The note on it is: {note}.")
    elif outcome == "error":
        parts.append("It ended in an error rather than a result.")
    else:
        parts.append("Nobody has graded it yet, so it is on my record as unknown.")

    if seq := publisher.sequence_for(rec.get("run_id", "")):
        parts.append(f"The record is in Mosaico as {seq}.")
    return " ".join(parts)


def t_last_run(body: dict) -> dict:
    """'How did that go?' / 'Give me a highlight of the last run.'

    One run in full, or a recap of the last few with `count`. Everything comes from
    the journal, so it is the robot's own record rather than a story about it.
    """
    runs = [r for r in journal.read_all() if r.get("duration_s") is not None]
    if not runs:
        return {"ok": False, "spoken": "I have not run anything yet."}
    try:
        count = max(1, min(10, int(body.get("count") or 1)))
    except (TypeError, ValueError):
        count = 1
    if skill_name := (body.get("skill") or "").strip():
        wanted = REGISTRY.find(skill_name, body.get("object"))
        if wanted is not None:
            runs = [r for r in runs if r.get("skill") == wanted.name
                    and (r.get("object") or None) == wanted.object] or runs
    chosen = runs[-count:]
    rows = [{"run_id": r.get("run_id"), "skill": r.get("skill"),
             "object": r.get("object"), "outcome": r.get("outcome"),
             "graded_by": r.get("graded_by"), "duration_s": r.get("duration_s"),
             "startup_s": r.get("startup_s"), "settled": bool(r.get("settled")),
             "order": r.get("order"), "started_at": r.get("started_at"),
             "sequence": publisher.sequence_for(r.get("run_id", ""))}
            for r in chosen]
    if count == 1:
        return {"ok": True, "runs": rows, "spoken": _highlight(chosen[-1])}

    # A recap rather than four full highlights, which nobody follows read aloud.
    def line(r: dict) -> str:
        s = REGISTRY.find(r.get("skill", ""), r.get("object"))
        name = s.spoken_name if s else _said(r.get("skill", "something"))
        verdict = {"success": "a success", "failure": "a failure",
                   "error": "an error"}.get(r.get("outcome") or "", "not graded")
        return f"{name}, {verdict}"
    graded = [r for r in chosen if r.get("outcome") in ("success", "failure")]
    wins = sum(1 for r in graded if r["outcome"] == "success")
    spoken = (f"My last {len(chosen)} runs were "
              f"{_listing([line(r) for r in chosen], dedupe=False)}.")
    if graded:
        spoken += (f" That is {wins} success{'' if wins == 1 else 'es'} out of "
                   f"{len(graded)} graded.")
    return {"ok": True, "runs": rows, "spoken": spoken}


# What a person actually says when they grade a robot. The agent passes along
# roughly what it heard rather than a clean enum, so "nope, it dropped it" has to
# land as a failure instead of a request to rephrase -- a judge should never have to
# say it twice.
#
# Negative words are checked FIRST and win outright, because the ways of saying no
# are mostly built out of yes: "not good", "wasn't a success", "didn't work".
_NEGATIVE = frozenset("""
no nope nah not wasnt werent didnt doesnt isnt wont cant never none
bad wrong fail failed failure failing miss missed missing drop dropped
knocked crooked askew sideways poor terrible awful rubbish nothing
""".split())
_POSITIVE = frozenset("""
yes yeah yep yup ok okay fine good great success successful succeeded
correct right perfect nice lovely excellent brilliant clean cleanly
worked works working nailed spot bang well
""".split())


def _read_outcome(text: str) -> str | None:
    """"it dropped it" -> failure. Returns None when it is genuinely unclear."""
    words = set(_norm(text).split())
    if not words:
        return None
    if words & _NEGATIVE:
        return "failure"
    if words & _POSITIVE:
        return "success"
    return None


def _run_to_grade(body: dict) -> dict | None:
    """Which run a grade is about.

    An explicit run_id wins. Then a named skill, for "no, the tree one was wrong"
    arriving after something else has already started. Otherwise the most recent
    run that actually finished -- read from the JOURNAL rather than this session's
    history, so a run started from the command line, or before this server was
    restarted, can still be graded.
    """
    if run_id := body.get("run_id"):
        return next((r for r in reversed(journal.read_all())
                     if r.get("run_id") == run_id), None)
    if name := (body.get("skill") or "").strip():
        skill = REGISTRY.find(name, body.get("object"))
        if skill is not None:
            return next((r for r in reversed(journal.read_all())
                         if r.get("skill") == skill.name
                         and (r.get("object") or None) == skill.object), None)
    return journal.last()


def t_mark(body: dict) -> dict:
    """'Good' / 'no, that was wrong' -- the grading that makes success rates real.

    This is the only grader. The gripper and the camera can also grade themselves
    (see grasp.py and vision.py) but both ship disabled: a person saying what they
    saw is the signal this demo runs on, and a sensor that is wrong in front of a
    judge is worse than no sensor.
    """
    raw = str(body.get("outcome") or body.get("verdict") or "")
    outcome = _read_outcome(raw)
    if outcome is None:
        return {"ok": False, "heard": raw,
                "spoken": "I did not catch whether that went well. Tell me it was "
                          "good or that it failed, and I will write it down."}

    rec = _run_to_grade(body)
    if rec is None:
        return {"ok": False, "spoken": "I have nothing on my record to grade yet."}

    notes = str(body.get("notes") or "").strip()
    # The words themselves are worth keeping when they carry more than the verdict:
    # "it knocked the green one over" is the most useful line in the whole journal.
    if not notes and len(raw.split()) > 2:
        notes = raw
    graded = journal.mark(rec["run_id"], outcome, notes, graded_by="human")
    if graded is None:
        return {"ok": False, "spoken": "I could not find that run in my log."}

    # A grade is the moment a run becomes final, so publish it now rather than
    # waiting for the next poll: a judge who asks about the store straight after
    # grading should find the run they just graded in it.
    threading.Thread(target=publisher.once, args=(lambda: RUNNER.busy,),
                     daemon=True).start()

    skill = REGISTRY.find(rec.get("skill", ""), rec.get("object"))
    what = skill.doing if skill else _said(rec.get("skill", "that run"))
    spoken = f"Noted. I have logged {what} as a {outcome}."
    # Grading lands mid-run constantly, because the next skill is already going by
    # the time anyone has an opinion on the last one. Saying which run was tagged
    # is the difference between a judge trusting the record and wondering.
    if RUNNER.busy:
        current = REGISTRY.by_key(RUNNER.state()["current_skill"] or "")
        if current is not None:
            spoken += f" I am still {current.doing}."
    return {"ok": True, "run_id": rec["run_id"], "outcome": outcome,
            "skill": rec.get("skill"), "object": rec.get("object"),
            "notes": notes, "spoken": spoken}


def t_retry(body: dict) -> dict:
    last = journal.last()
    if last is None:
        return {"ok": False, "spoken": "I have not done anything to retry."}
    skill = REGISTRY.find(last["skill"], last.get("object"))
    if skill is None:
        return {"ok": False, "spoken": "That skill is no longer in my list."}
    if RUNNER.busy:
        return {"ok": False, "spoken": "I am still moving."}
    _enqueue([skill], body.get("order", ""))
    return {"ok": True, "spoken": f"Trying {skill.spoken_name} again."}


def t_next(body: dict) -> dict:
    """'That one is done, carry on.' -- the manual end to a step.

    ACT has no idea when it has finished and keeps emitting actions for its whole
    duration, so the person watching knows before the robot does. This ends the step
    cleanly and lets the queue run straight on, which is the difference between it
    and `stop`: stop means the whole plan is off.

    Optionally grades the step it ends, so "yes, done" is one call rather than two.
    """
    ended = RUNNER.advance()
    if ended is None:
        with _queue_lock:
            waiting = list(_pending)
        if waiting:
            return {"ok": False, "spoken": "I am not moving at the moment. The next "
                                           "step should start by itself."}
        return {"ok": False, "spoken": "I am not running anything to finish."}

    graded = None
    if raw := str(body.get("outcome") or "").strip():
        # The spoken "yes that is done" carries a verdict as often as not; taking it
        # here saves the operator a second turn while the next step is starting.
        if outcome := _read_outcome(raw):
            last = journal.last()
            if last is not None:
                journal.mark(last["run_id"], outcome, raw, graded_by="human")
                graded = outcome

    with _queue_lock:
        upcoming = [k.spoken_name for key in _pending if (k := REGISTRY.by_key(key))]
    spoken = f"Right, {ended.doing} is done."
    if graded:
        spoken += f" Logged as a {graded}."
    spoken += f" Moving on to {_listing(upcoming[:1])}." if upcoming else " Nothing queued after it."
    return {"ok": True, "ended": ended.key, "graded": graded,
            "pending": upcoming, "spoken": spoken}


def t_stop(_: dict) -> dict:
    """"Stop" has to mean stop everything, not just the step in flight -- otherwise
    the next queued skill starts a second later and the person says it again."""
    with _queue_lock:
        dropped = list(_pending)
    _clear_queue()
    stopped = RUNNER.abort()
    # "the 3 I had queued" is read out as a digit and sounds like a part number; and
    # the operator needs to know what is gone, so the keys go in the payload.
    step = "step" if len(dropped) == 1 else "steps"
    also = (f" I have also dropped the {_count(len(dropped))} {step} I had queued."
            if dropped else "")
    return {"ok": True, "stopped": stopped, "dropped": len(dropped),
            "dropped_steps": dropped,
            "spoken": ("Stopped." + also) if stopped
                      else ("I was not moving." + also)}


def t_self_assessment(body: dict) -> dict:
    """'How sure are you?' / 'How did your last runs go?' -- answered from the
    rollout journal, which is the robot's own record of its own behaviour."""
    s = journal.stats(skill=body.get("skill") or None, obj=body.get("object") or None,
                      last_n=int(body.get("last_n", 10)))
    return {"stats": s, "spoken": journal.spoken_stats(s)}


def t_data_report(_: dict) -> dict:
    """'How much have you practised?' -- our own episodes in Mosaico, per skill.

    Answered from the background snapshot, never from a fresh query: listing the
    ~1700 sequences in the store takes about ten seconds, and a tool call that
    blocks that long ends the conversation. See bridge.py.
    """
    datasets = sorted({s.dataset for s in REGISTRY.skills if s.dataset and s.trained})
    return bridge.our_report(datasets, setting("TEAM", ""))


def t_store_report(_: dict) -> dict:
    """'What is Mosaico?' / 'Where does your data live?' -- context on the shared
    store this hackathon runs on, including that this robot writes back to it."""
    return bridge.store_report(setting("TEAM", ""))


def t_verify_stack(body: dict) -> dict:
    """'Did you build it right?' -- reads the cube colours off the camera.

    Pass the order the person asked for as `expected`, bottom first, and the robot
    checks its own work. With no expectation it just reports what it built. A match
    grades the last run a success: for this task the colours really are proof.
    """
    expected = body.get("expected") or []
    if isinstance(expected, str):
        expected = [c.strip() for c in expected.replace(",", " ").split()]
    if RUNNER.busy:
        return {"ok": False, "spoken": "I am still building. Ask me when I have stopped."}
    reading = vision.read_stack(REGISTRY.stack, save_debug=True)
    outcome, spoken = vision.compare(reading, expected or None)
    graded = None
    if outcome and (last := journal.last()):
        journal.mark(last["run_id"], outcome, f"camera: {spoken}", graded_by="camera")
        graded = {"run_id": last["run_id"], "skill": last["skill"], "outcome": outcome}
    return {"ok": reading.verdict == vision.STACKED, "verdict": reading.verdict,
            "built": reading.order, "expected": expected, "graded": graded,
            "detail": reading.detail,
            "spoken": spoken or "I cannot check my work on this task."}


def t_grasp_check(_: dict) -> dict:
    """'Are you holding anything?' -- a measurement, not a guess."""
    if RUNNER.busy:
        return {"ok": False, "spoken": "I am still moving; ask me again in a moment."}
    r = grasp.check(REGISTRY.grasp)
    spoken = {
        grasp.HOLDING: "Yes, there is something in my gripper.",
        grasp.EMPTY: "No, my gripper is empty.",
        grasp.INCONCLUSIVE: "I cannot tell from my gripper right now.",
    }[r.verdict]
    return {"ok": r.verdict != grasp.INCONCLUSIVE, "verdict": r.verdict,
            "gripper_pos": r.value, "detail": r.detail, "spoken": spoken}


def t_go_home(_: dict) -> dict:
    """'Go back to your start position.' Also the recovery move when a skill has
    left the arm somewhere awkward and the next one would start out of
    distribution."""
    if not REGISTRY.home.pose:
        return {"ok": False, "spoken": "I do not have a home position configured."}
    if RUNNER.busy:
        return {"ok": False, "spoken": "I am still moving. Tell me to stop first."}
    r = homing.go_home(REGISTRY.home)
    return {"ok": r.reached, "steps": r.steps, "duration_s": r.duration_s,
            "worst_joint": r.worst_joint, "worst_error": r.worst_error,
            "detail": r.detail, "spoken": r.spoken}


TOOLS = {
    "list_skills": t_list_skills,
    "go_home": t_go_home,
    "grasp_check": t_grasp_check,
    "verify_stack": t_verify_stack,
    "run_skill": t_run_skill,
    "run_sequence": t_run_sequence,
    "next": t_next,
    "plan_and_run": t_plan_and_run,
    "status": t_status,
    "mark": t_mark,
    "retry": t_retry,
    "stop": t_stop,
    "last_run": t_last_run,
    "self_assessment": t_self_assessment,
    "data_report": t_data_report,
    "store_report": t_store_report,
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "so101-voice/1.0"

    def _send(self, code: int, payload: dict) -> None:
        # Mark every rehearsal response, so a transcript or a log can never be read
        # as evidence the arm did something.
        if rehearsal() and isinstance(payload, dict):
            payload = {**payload, "rehearsal": True}
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorised(self) -> bool:
        """Accept `Authorization: Bearer <token>` or the bare `<token>`.

        Tool-builder UIs differ on whether their "secret" field is the whole header
        value or just the credential, and the resulting 401 looks identical to a
        wrong token. Both forms carry the same shared secret, so accepting either
        costs nothing and removes a config mistake that is invisible from the
        dashboard side. Compared in constant time.
        """
        token = setting("VOICE_TOKEN")
        if not token:
            return True
        sent = self.headers.get("Authorization", "").strip()
        offered = sent.removeprefix("Bearer").removeprefix("bearer").strip() or sent
        return _secrets.compare_digest(offered, token)

    def _args(self) -> dict:
        """Tool arguments, from the query string and the JSON body alike.

        ElevenLabs can put a tool's parameters in either place, and its docs pin down
        the URL/query form more precisely than the body-schema form, so accept both:
        `?skill=stack_cube` and `{"skill": "stack_cube"}` are the same call. Every
        handler coerces its own types, so query strings arriving as text is fine.
        The body wins on a conflict, being the more explicit of the two.
        """
        args: dict = {}
        for key, values in parse_qs(urlsplit(self.path).query).items():
            args[key] = values[0] if len(values) == 1 else values
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if raw:
            body = json.loads(raw)
            if not isinstance(body, dict):
                raise ValueError("body must be a JSON object")
            args.update(body)
        return args

    def do_GET(self) -> None:  # noqa: N802
        """GET is accepted on every tool as well as POST.

        Not for REST tidiness -- some tool-builder UIs require at least one body
        parameter on a POST, which is awkward for the tools that take no arguments
        at all (list_skills, status, stop). Those can be configured as GET instead,
        with arguments, if any, in the query string.
        """
        path = urlsplit(self.path).path.rstrip("/")
        if path in ("/health", ""):
            return self._send(200, {"ok": True, "tools": sorted(TOOLS)})
        if path == "/state":
            return self._send(200, RUNNER.state())
        if path.startswith("/tool/"):
            return self._dispatch()
        if path == "/ui" or path.startswith("/ui/"):
            return self._ui(path)
        self._send(404, {"error": "unknown path", "tools": sorted(TOOLS)})

    def _ui(self, path: str) -> None:
        """The judges' screen: read-only, and only for the browser on this laptop.

        The server listens on every interface, so the client must be this machine. The
        tunnel's agent also connects from this machine, but marks what it forwards with
        X-Forwarded-For; refusing those keeps the page (and the agent id it hands out)
        off the public URL and off the venue's network.
        """
        if self.client_address[0] not in ("127.0.0.1", "::1") or self.headers.get("X-Forwarded-For"):
            return self._send(403, {"error": "the judges' screen is local only"})
        if path == "/ui/config":
            return self._send(200, {"agent_id": setting("ELEVENLABS_AGENT_ID", ""),
                                    "team": setting("TEAM", "fun-cats-east")})
        if path == "/ui/stats":
            # ?key=pick_and_box:bear -> that skill's success rate and its Mosaico dataset
            key = (parse_qs(urlsplit(self.path).query).get("key") or [""])[0]
            skill = next((s for s in REGISTRY.skills if s.key == key), None)
            try:
                mine = t_self_assessment({"skill": skill.name, "object": skill.object}
                                         if skill else {})
                return self._send(200, {"key": key, "dataset": skill.dataset if skill else None,
                                        "self": mine, "data": t_data_report({})})
            except Exception as exc:  # the screen must keep running without stats
                return self._send(200, {"error": repr(exc)})
        if path in ("/ui/next", "/ui/stop"):
            # The screen's two controls. No bearer token: they are already behind the
            # loopback-and-no-forwarded-for guard above, and handing the page the
            # token so it could call /tool/* would put the token in a browser.
            #
            # GET rather than POST because everything under /ui is, and because
            # neither of these STARTS anything -- they end a step that is already
            # running, which is the direction that cannot cause motion.
            return self._send(200, (t_next if path.endswith("next") else t_stop)({}))
        if path == "/ui/vision/last_stack.png":
            photo = LAPTOP_DIR.resolve() / "outputs" / "vision" / "last_stack.png"
            if photo.resolve() != photo:   # a symlink anywhere on the way could point elsewhere
                return self._send(404, {"error": "not found"})
            return self._file(photo)
        rel = path.removeprefix("/ui").lstrip("/") or "index.html"
        target = (UI_DIR / rel).resolve()
        if not target.is_relative_to(UI_DIR):
            return self._send(404, {"error": "unknown path"})
        self._file(target)

    def _file(self, target: Path) -> None:
        if not target.is_file():
            return self._send(404, {"error": "not found"})
        body = target.read_bytes()
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch()

    def _dispatch(self) -> None:
        if not self._authorised():
            return self._send(401, {"error": "bad or missing bearer token"})
        tool = urlsplit(self.path).path.rstrip("/").removeprefix("/tool/")
        handler = TOOLS.get(tool)
        if handler is None:
            return self._send(404, {"error": f"no tool {tool!r}", "tools": sorted(TOOLS)})
        try:
            body = self._args()
        except (ValueError, json.JSONDecodeError) as exc:
            return self._send(400, {"error": f"bad arguments: {exc}"})
        try:
            self._send(200, handler(body))
        except Exception as exc:  # a crash here must not kill the conversation
            traceback.print_exc()
            self._send(200, {"ok": False, "error": repr(exc),
                             "spoken": "Something in my control software failed. "
                                       "I am not moving."})

    def log_message(self, fmt: str, *args) -> None:
        print(f"[voice] {self.address_string()} {fmt % args}", flush=True)


def main() -> None:
    host = setting("VOICE_HOST", "0.0.0.0")
    port = int(setting("VOICE_PORT", "8787"))
    ready = [s.key for s in REGISTRY.skills if s.trained]

    # Bind before announcing anything, so a failure is not buried under a banner that
    # claims the server is listening. An already-running instance is the common cause,
    # and it is usually one the operator forgot in another terminal.
    try:
        httpd = ThreadingHTTPServer((host, port), Handler)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        print(f"[voice] port {port} is already in use: another voice-server is probably "
              f"still running.\n"
              f"        find it:  lsof -nP -iTCP:{port} -sTCP:LISTEN\n"
              f"        stop it:  kill $(lsof -t -iTCP:{port} -sTCP:LISTEN)\n"
              f"        or use a different port:  VOICE_PORT={port + 1} just voice-server\n"
              f"        Note an older instance still uses the .env it started with, so "
              f"it will not have picked up a VOICE_TOKEN you set since.")
        raise SystemExit(1) from None

    if rehearsal():
        print("[voice] " + "=" * 64)
        print("[voice] REHEARSAL MODE: the arm will NOT move. Every skill pretends to")
        print("[voice] succeed after a pause. Runs are logged to")
        print("[voice] outputs/journal/rollouts-rehearsal.jsonl and are NOT real results.")
        print("[voice] Restart without REHEARSAL=1 before demonstrating anything.")
        print("[voice] " + "=" * 64)
    print(f"[voice] {len(REGISTRY.skills)} skills registered, {len(ready)} trained: "
          f"{', '.join(ready) or 'none'}")
    for q in REGISTRY.sequences:
        total = sum(s.timeout_s for s in REGISTRY.steps_for(q))
        gap = "" if all(s.trained for s in REGISTRY.steps_for(q)) else "  (INCOMPLETE)"
        print(f"[voice] sequence {q.name}: {' -> '.join(q.steps)}  ~{total:.0f}s{gap}")
    print(f"[voice] listening on http://{host}:{port}  tools: {', '.join(sorted(TOOLS))}")
    if not setting("VOICE_TOKEN"):
        print("[voice] no VOICE_TOKEN set: anyone who can reach this port can move the arm")
    # Start reading Mosaico now, in the background: the first data question would
    # otherwise either block the conversation for ten seconds or come back empty.
    bridge.prefetch()
    if publisher.start(lambda: RUNNER.busy):
        print(f"[voice] publishing each finished run to Mosaico as "
              f"<TEAM>_demorun_<id> (MOSAICO_AUTOPUBLISH=1)")
    else:
        print("[voice] not publishing runs to Mosaico: set MOSAICO_AUTOPUBLISH=1 "
              "in .env to turn it on")
    try:
        httpd.serve_forever()
    finally:
        # A warm session holds the motor bus and the cameras, so it has to be told
        # to let go; without this the next start cannot connect to the arm.
        RUNNER.shutdown()


if __name__ == "__main__":
    main()
