"""Turn a plain sentence into a sequence of skill calls.

In the demo the ElevenLabs agent does this job: it has the skills as tools and
decides the order. This module is the fallback and the test harness -- it lets you
drive the whole system by typing, with no microphone, no tunnel and no API key, so
you can debug the robot half while someone else builds the voice half.

Deliberately dumb: match object names in the order they appear in the sentence.
Anything it cannot place is reported back rather than guessed at, which is also
what the voice agent should do when it does not understand.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .config import Registry, Skill

# words that mean "do the whole thing" for a task
TASK_ALIASES = {
    "pack": ("pick_and_box", None),
    "box": ("pick_and_box", None),
    "stack": ("stack_cube", None),
    "tower": ("stack_cube", None),
    "push": ("push_stack", None),
    "rack": ("place_on_rack", None),
}
COUNT_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
               "both": 2, "all": 0}  # 0 = every variant the registry knows


@dataclass
class Plan:
    steps: list[Skill]
    unmatched: list[str]
    spoken: str


def plan(order: str, registry: Registry) -> Plan:
    text = order.lower()
    steps: list[Skill] = []
    unmatched: list[str] = []

    # 1. objects named explicitly, in the order the sentence mentions them.
    # Aliases count too, so "pack the polar bear and the Christmas three" plans the
    # same two steps as "pack the bear and the tree" -- the registry already has to
    # understand spoken phrasing for the voice path, and this is the typed one.
    # Longest phrase first, so "polar bear" is consumed before the bare "bear" in it
    # can match separately and queue the skill twice.
    hits: list[tuple[int, Skill]] = []
    claimed: list[tuple[int, int]] = []
    named = sorted(
        ((phrase, skill) for skill in registry.skills if skill.object
         for phrase in (skill.object, *skill.aliases)),
        key=lambda ps: -len(ps[0]),
    )
    for phrase, skill in named:
        for m in re.finditer(rf"\b{re.escape(phrase)}s?\b", text):
            if any(start < m.end() and m.start() < end for start, end in claimed):
                continue      # these words already named an object
            claimed.append((m.start(), m.end()))
            hits.append((m.start(), skill))
    steps.extend(s for _, s in sorted(hits, key=lambda h: h[0]))

    # 2. no object named: fall back to the verb, e.g. "stack the cubes twice"
    if not steps:
        for word, (name, obj) in TASK_ALIASES.items():
            if not re.search(rf"\b{word}\w*\b", text):
                continue
            if objs := registry.objects_for(name):
                # "pack everything" -> every variant we have a policy for
                if re.search(r"\b(all|everything|every|the lot)\b", text):
                    steps.extend(s for o in objs if (s := registry.find(name, o)))
                elif len(objs) == 1 and (only := registry.find(name, objs[0])):
                    # Only one variant exists, so "build the tower" is unambiguous.
                    # Asking "which one? I know purple" would be a question with one
                    # possible answer, which is just a worse way of saying yes.
                    steps.append(only)
                else:
                    unmatched.append(f"{word} (which one? I know {', '.join(objs)})")
            elif skill := registry.find(name):
                steps.append(skill)
            break

    # 3. repeats: "stack two cubes", "three times"
    if len(steps) == 1 and not steps[0].object:
        n = next((v for w, v in COUNT_WORDS.items()
                  if re.search(rf"\b{w}\b", text) and v > 1), None)
        n = n or next((int(m) for m in re.findall(r"\b([2-9])\b", text)), None)
        if n:
            steps = steps * n

    untrained = [s.key for s in steps if not s.trained]
    if not steps:
        spoken = ("I did not catch which skill you want. I can "
                  f"{', '.join(registry.names()).replace('_', ' ')}.")
    elif untrained:
        missing = ", ".join(dict.fromkeys(
            s.spoken_name for s in steps if not s.trained))
        spoken = f"I have no trained policy for {missing} yet."
    else:
        spoken = "Plan: " + ", then ".join(s.spoken_name for s in steps) + "."
    return Plan(steps, unmatched + untrained, spoken)
