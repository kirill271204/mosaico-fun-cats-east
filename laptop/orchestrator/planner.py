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

from .config import Registry, Sequence, Skill
from .speech import listing, said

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

# A one-word sequence alias ("left") is only taken as a sequence when the sentence is
# also about stacking. Otherwise "put the one on the left in the box" would build a
# tower, which is the worst kind of misunderstanding: confident and three moves long.
STACK_CONTEXT = re.compile(r"\b(stack\w*|tower|cubes?|blocks?|pile)\b")


@dataclass
class Plan:
    steps: list[Skill]
    unmatched: list[str]
    spoken: str
    sequence: Sequence | None = None   # set when the whole plan came from one


def _match_sequence(text: str, registry: Registry) -> tuple[int, Sequence] | None:
    """The first sequence named in the sentence, and where, longest phrase first."""
    phrases = sorted(
        ((phrase, seq) for seq in registry.sequences
         for phrase in (said(seq.name), *seq.aliases)),
        key=lambda ps: -len(ps[0]),
    )
    best: tuple[int, Sequence] | None = None
    for phrase, seq in phrases:
        m = re.search(rf"\b{re.escape(phrase)}\b", text)
        if m is None:
            continue
        if " " not in phrase and not STACK_CONTEXT.search(text):
            continue      # a bare "left" needs the sentence to be about cubes
        if best is None or m.start() < best[0]:
            best = (m.start(), seq)
    return best


def _steps_spoken(steps: list[Skill], registry: Registry,
                  seq: Sequence | None = None) -> tuple[list[str], str]:
    """The sentence to say for a resolved plan, plus whatever is untrained."""
    untrained = [s.key for s in steps if not s.trained]
    if untrained:
        missing = listing([s.spoken_name for s in steps if not s.trained])
        return untrained, f"I have no trained policy for {missing} yet."
    if seq is not None:
        return [], seq.narration()
    return [], "Plan: " + ", then ".join(s.spoken_name for s in steps) + "."


def plan(order: str, registry: Registry) -> Plan:
    text = order.lower()
    steps: list[Skill] = []
    unmatched: list[str] = []
    sequence: Sequence | None = None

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
         for phrase in (said(skill.object), *skill.aliases)),
        key=lambda ps: -len(ps[0]),
    )
    for phrase, skill in named:
        for m in re.finditer(rf"\b{re.escape(phrase)}s?\b", text):
            if any(start < m.end() and m.start() < end for start, end in claimed):
                continue      # these words already named an object
            claimed.append((m.start(), m.end()))
            hits.append((m.start(), skill))
    # 2. a whole sequence by name: "build the tower from the left", merged into the
    # objects at the point the sentence mentions it, so "pack the bear, then stack
    # from the left" runs all four moves in the order they were asked for rather
    # than quietly doing the bear and dropping the tower.
    #
    # Objects are matched first, not the sequence, because naming one move ("stack
    # the purple cube on the green one") has to mean that one move even though the
    # tower is a sequence too. Ask for the goal and you get the chain; ask for a
    # move and you get the move.
    if found := _match_sequence(text, registry):
        at, seq = found
        chain = registry.steps_for(seq)
        # the whole plan came from the sequence only if nothing else matched, which
        # is what decides whether the robot narrates "building the tower" or lists
        # the individual steps
        sequence = seq if not hits else None
        hits += [(at, s) for s in chain]
    steps.extend(s for _, s in sorted(hits, key=lambda h: h[0]))

    # 3. no object and no sequence: fall back to the verb, e.g. "stack the cubes".
    # Earliest verb in the sentence wins, rather than the first one this dict happens
    # to list: "push the tower" is a push, even though "tower" is a stacking word too.
    if not steps:
        verbs = sorted(
            ((m.start(), word) for word in TASK_ALIASES
             if (m := re.search(rf"\b{word}\w*\b", text))),
        )
        for _, word in verbs:
            name, obj = TASK_ALIASES[word]
            # A verb that several sequences share ("stack") is a question about which
            # one, and the sequences are the useful answer -- "from the left or from
            # the right?" -- not a list of the four individual moves.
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
                    # Ask. A single sequence is NOT permission to run it: "put it on
                    # the rack" is a genuine question between one shape and all three,
                    # and guessing the sequence spends 73 seconds on it.
                    #
                    # Sequences lead, because they are what a person asks for. The
                    # individual variants come too, but only while there are few
                    # enough to be worth hearing: `stack_cube` has four internal
                    # moves nobody requests by name, where `place_on_rack` has three
                    # shapes that are the natural request.
                    choices = [q.spoken_name for q in registry.sequences_using(name)]
                    if registry.worth_naming(name):
                        choices += [said(o) for o in objs]
                    unmatched.append(
                        f"{word} (which one? I know {listing(choices, final='or')})")
            elif skill := registry.find(name):
                steps.append(skill)
            break

    # 4. repeats: "push twice", "three times"
    if len(steps) == 1 and not steps[0].object:
        n = next((v for w, v in COUNT_WORDS.items()
                  if re.search(rf"\b{w}\b", text) and v > 1), None)
        n = n or next((int(m) for m in re.findall(r"\b([2-9])\b", text)), None)
        if n:
            steps = steps * n

    if not steps:
        known = listing([said(n) for n in registry.names()]
                        + [said(q.name) for q in registry.sequences])
        return Plan([], unmatched, f"I did not catch which skill you want. I can {known}.")
    untrained, spoken = _steps_spoken(steps, registry, sequence)
    return Plan(steps, unmatched + untrained, spoken, sequence)
