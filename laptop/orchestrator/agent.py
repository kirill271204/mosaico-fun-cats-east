"""The ElevenLabs tool configuration, generated from the live registry.

The dashboard is filled in by hand, which means its idea of what the robot can do
drifts away from skills.toml the moment a policy changes -- and the failure is
quiet. A tool whose `object` description still lists last week's figurines does not
error; the agent just keeps offering things that are not there, in front of a judge.

So the descriptions are generated here instead. `just agent-tools` prints exactly
what to paste into each field, with the object vocabulary filled in from the
registry as it is right now. Change a skill, run it again, paste the two lines that
changed.

The `purpose` text is the single most important thing in the whole voice setup: it
is all the LLM has to decide WHEN to call a tool, and most tool-calling mistakes are
really description mistakes. Each one says what the tool does and when to reach for
it, in that order.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field

from .config import Registry, setting
from .speech import listing, said

CORE = "core"           # the demo does not work without these
STRONG = "strong"       # what makes it answer a judge well
# Deliberately NOT attached for this demo -- the three sensor tools. They work and
# they stay reachable from the terminal (`just home`, `just grasp`, `just verify`),
# but the demo is graded by people, and a sensor that is confidently wrong in front
# of a judge is worse than no sensor. `--all` prints them if that changes.
OPTIONAL = "optional"
NEVER = "never"         # exists for the typed path; do not attach


@dataclass(frozen=True)
class Param:
    name: str
    required: bool
    describe: Callable[[Registry], str]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    tier: str
    purpose: Callable[[Registry], str]
    params: tuple[Param, ...] = ()
    note: str = ""


def _objects(reg: Registry, skill: str) -> str:
    return listing([said(o) for o in reg.objects_for(skill)
                    if (s := reg.find(skill, o)) and s.trained], final="or")


def _skill_param(reg: Registry) -> str:
    ready = [n for n in reg.names() if any(s.name == n and s.trained for s in reg.skills)]
    chains = listing([q.spoken_as or said(q.name) for q in reg.sequences], final="or")
    return ("Which skill to run. One of: " + ", ".join(ready) + ". "
            f"Use run_sequence instead when the person wants to {chains}.")


def _object_param(reg: Registry) -> str:
    lines = []
    for name in reg.names():
        objs = _objects(reg, name)
        if objs != "nothing":
            lines.append(f"for {name}, {objs}")
    takes_none = [n for n in reg.names() if not reg.objects_for(n)]
    text = "Which variant the skill acts on: " + "; ".join(lines) + "."
    if takes_none:
        text += f" Omit it for {listing(takes_none)}."
    text += (" Natural phrasing is understood, so 'the polar bear' or 'purple on the "
             "green' both work.")
    return text


def _sequence_param(reg: Registry) -> str:
    """Described from the registry, because "two stacking moves and then a push" was
    true of the towers and became a lie the moment the shape rack was added."""
    parts = []
    for q in reg.sequences:
        steps = reg.steps_for(q)
        secs = sum(s.timeout_s for s in steps)
        parts.append(f"{q.name} ({q.spoken_as or said(q.name)}; {len(steps)} steps, "
                     f"about {secs / 60:.0f} minute{'' if secs < 90 else 's'})")
    return ("Which chain to run: " + "; ".join(parts) + ". "
            "These take a long time, so say what you are doing before you start. "
            "If the person has not said which, ask them.")


SPECS: tuple[ToolSpec, ...] = (
    ToolSpec("list_skills", CORE,
             lambda r: ("What the robot can do right now. Call this once at the start "
                        "of the conversation, before offering anything.")),
    ToolSpec("run_skill", CORE,
             lambda r: ("Start one skill on the arm. Returns as soon as the arm starts "
                        "moving, NOT when it finishes: say the spoken line, then poll "
                        "status. For a cube tower use run_sequence instead."),
             (Param("skill", True, _skill_param),
              Param("object", False, _object_param))),
    ToolSpec("run_sequence", CORE,
             lambda r: ("Build a whole cube tower: two stacking moves and then a push, "
                        "in the only order that physically works. Always use this for a "
                        "tower rather than chaining run_skill yourself."),
             (Param("sequence", True, _sequence_param),)),
    ToolSpec("status", CORE,
             lambda r: ("Is the arm still moving, what is queued, and how the last run "
                        "went. Poll this after starting something. Do not call it "
                        "before starting anything.")),
    ToolSpec("mark", CORE,
             lambda r: ("Record how a run went, whenever anyone says. This is the only "
                        "thing that grades the robot, so never skip it."),
             (Param("outcome", True, lambda r: (
                 "What the person said about how the run went, in their own words. "
                 "Pass it through unchanged; do not decide yourself whether it counts "
                 "as a success, and do not translate it first. Examples: 'good', "
                 "'perfect', 'no it dropped it', 'that went in crooked', 'nope'.")),
              Param("skill", False, lambda r: (
                  "Only when the person names which run they mean rather than the most "
                  "recent one.")),
              Param("object", False, lambda r: (
                  "With skill: which variant that run was about.")),
              Param("notes", False, lambda r: (
                  "Anything else they said about why, if not already in outcome.")))),
    ToolSpec("next", CORE,
             lambda r: ("End the step that is running because it has finished, and let "
                        "the next one start. Use this the moment the person says a step "
                        "is done -- 'yes', 'that's it', 'done', 'next' -- because the "
                        "arm cannot tell on its own and will otherwise keep moving for "
                        "another several seconds. This is NOT stop: the rest of the plan "
                        "carries on."),
             (Param("outcome", False, lambda r: (
                 "Optional. If the person also said how it went, pass their words here "
                 "and it gets graded at the same time, e.g. 'yes that was clean'. Leave "
                 "it out if they only said it was done.")),)),
    ToolSpec("stop", CORE,
             lambda r: ("Stop the arm immediately and drop anything queued. Call this "
                        "the moment anyone says stop, before saying anything back.")),
    ToolSpec("last_run", STRONG,
             lambda r: ("How the last run went, in detail: what was asked, how long it "
                        "took, whether it finished or ran out of time, and the grade. "
                        "Use it for 'how did that go?' and 'what just happened?'."),
             (Param("count", False, lambda r: (
                 "How many recent runs to describe. 1 (the default) gives the full "
                 "story of the last one; 2 to 10 give a short recap.")),
              Param("skill", False, lambda r: (
                  "Only runs of this skill. Omit for whatever ran most recently.")))),
    ToolSpec("self_assessment", STRONG,
             lambda r: ("The robot's success rate from its own graded record. Use it "
                        "for 'how reliable are you?'. It refuses to invent a rate when "
                        "nothing has been graded, which is correct; say so.")),
    ToolSpec("retry", STRONG,
             lambda r: ("Run the last skill again. Offer it after a failure rather than "
                        "starting it unasked.")),
    ToolSpec("store_report", STRONG,
             lambda r: ("What Mosaico is and how big the shared store is. Use it for "
                        "questions about where the data lives or what the platform "
                        "does.")),
    ToolSpec("data_report", STRONG,
             lambda r: ("How much this robot has practised: its own episodes in "
                        "Mosaico, per skill. Use it for 'how much training data do you "
                        "have?'.")),
    ToolSpec("go_home", OPTIONAL,
             lambda r: ("Move the arm back to its fixed start position. Useful when a "
                        "run has left it somewhere awkward.")),
    ToolSpec("verify_stack", OPTIONAL,
             lambda r: ("Read the cube colours off the camera and say what was actually "
                        "built. Use it when someone asks whether the tower is right."),
             (Param("expected", False, lambda r: (
                 "The order asked for, bottom first, e.g. 'green purple'. Omit to just "
                 "report what is there.")),)),
    ToolSpec("grasp_check", OPTIONAL,
             lambda r: ("Whether the gripper is holding something right now, measured "
                        "rather than guessed.")),
    ToolSpec("plan_and_run", NEVER,
             lambda r: ("Keyword parser for the typed path. DO NOT ATTACH: chaining "
                        "run_skill handles real phrasing far better."),
             note="exists for `just order`, not for the agent"),
)


def base_url() -> str:
    domain = setting("NGROK_DOMAIN", "")
    return f"https://{domain}" if domain else "https://<your-ngrok-domain>"


def render(reg: Registry, tiers: tuple[str, ...] = (CORE, STRONG)) -> str:
    """The paste-ready dashboard configuration, tier by tier."""
    out: list[str] = []
    url = base_url()
    # The URL carries NO {placeholder}. A placeholder in the URL is how the dashboard
    # declares a PATH parameter, and it then refuses to accept the same name as a
    # query parameter -- which is the contradiction to avoid. It matters beyond
    # tidiness: the server reads arguments out of the query string only
    # (parse_qs on the request path), and values here are prose -- mark's `outcome`
    # is a whole sentence, run_skill's `object` can be "polar bear". A declared query
    # parameter gets URL-encoded by the dashboard; a value pasted into a URL template
    # may not, and an unencoded space breaks the request line.
    headings = {CORE: "CORE -- the demo does not work without these",
                STRONG: "STRONG -- what makes it answer a judge well",
                OPTIONAL: "NOT FOR THIS DEMO -- the sensor tools, terminal only",
                NEVER: "DO NOT ATTACH"}
    for tier in tiers:
        specs = [s for s in SPECS if s.tier == tier]
        if not specs:
            continue
        out.append("")
        out.append("=" * 76)
        out.append(f"  {headings[tier]}")
        out.append("=" * 76)
        for spec in specs:
            out.append("")
            out.append(f"--- {spec.name} " + "-" * (70 - len(spec.name)))
            out.append(f"  Name        {spec.name}")
            out.append(f"  Method      GET")
            out.append(f"  URL         {url}/tool/{spec.name}")
            out.append(f"  Headers     Authorization -> Secret -> Bearer <VOICE_TOKEN>")
            out.append(f"  Description {spec.purpose(reg)}")
            if not spec.params:
                out.append("  Parameters  none")
                continue
            out.append("  Parameters  QUERY parameters -- not path, and not body.")
            out.append("              Each: value type LLM Prompt, data type string.")
            out.append("              Leave the URL above without any {placeholder}:")
            out.append("              the dashboard appends and encodes these itself.")
            for p in spec.params:
                tag = "required" if p.required else "optional"
                out.append(f"    {p.name} [{tag}]")
                out.append(f"      {p.describe(reg)}")
    return "\n".join(out)


def schemas(reg: Registry) -> str:
    """The same parameter descriptions as JSON, for the ElevenLabs CLI."""
    out = {}
    for spec in SPECS:
        if spec.tier == NEVER or not spec.params:
            continue
        out[spec.name] = {
            "type": "object",
            "properties": {p.name: {"type": "string", "description": p.describe(reg)}
                           for p in spec.params},
            "required": [p.name for p in spec.params if p.required],
        }
    return json.dumps(out, indent=2)
