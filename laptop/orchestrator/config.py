"""Load the sub-skill registry (skills.toml) and the laptop settings (.env)."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

from .settle import SettleConfig
from .speech import said as _said

LAPTOP_DIR = Path(__file__).resolve().parent.parent
SKILLS_FILE = LAPTOP_DIR / "skills.toml"


_ARTICLES = ("the ", "a ", "an ", "my ")


def _norm(text: str) -> str:
    """Lowercase, strip punctuation and a leading article: "The Polar Bear!" -> "polar bear"."""
    out = "".join(c if c.isalnum() or c.isspace() else " " for c in str(text).lower())
    out = " ".join(out.split())
    for article in _ARTICLES:
        if out.startswith(article):
            out = out[len(article):]
            break
    return out


def _key(text: str) -> str:
    """The canonical registry spelling of a name or an object key.

    Keys are identifiers rather than speech -- `pick_and_box`, `purple_first`.
    Normalising first and putting the underscores back afterwards means
    "Purple First", "purple first" and "purple_first" all land on the same key, so
    the agent can pass along roughly what it heard instead of the registry insisting
    on snake_case.
    """
    return _norm(text).replace(" ", "_")


def _has_word(haystack: str, needle: str) -> bool:
    """Is `needle` present in `haystack` as whole words? Word-level, not substring,
    so "treehouse" does not count as "tree" and "bearing" does not count as "bear"."""
    hay, need = haystack.split(), needle.split()
    return any(hay[i:i + len(need)] == need for i in range(len(hay) - len(need) + 1))


@dataclass(frozen=True)
class HomeConfig:
    """The fixed pose every skill starts from. Captured with `just capture-home`."""
    pose: dict[str, float] = field(default_factory=dict)
    enabled: bool = False
    tolerance_deg: float = 2.0      # the five body joints, in degrees
    gripper_tolerance: float = 4.0  # the gripper, normalised 0-100
    timeout_s: float = 10.0
    fps: float = 30.0


@dataclass(frozen=True)
class GraspConfig:
    """Reference values for reading the gripper as a grasp sensor.

    `empty_pos` is where the gripper sits when commanded shut on nothing, and
    `margin` is how far past that counts as "the jaws are held apart by an object".
    Both depend on calibration and object size, so they are measured on the real arm
    with `just capture-grasp` rather than assumed.
    """
    enabled: bool = False
    empty_pos: float | None = None
    margin: float = 4.0


# HSV ranges as (h_lo, s_lo, v_lo, h_hi, s_hi, v_hi), OpenCV scales: H 0-179, S/V 0-255.
# Red straddles the hue wrap, so it needs two ranges. These are starting points only --
# tune them under the judging station's lights with `just colours`.
DEFAULT_CUBE_COLOURS: dict[str, list[tuple[int, int, int, int, int, int]]] = {
    "red": [(0, 120, 70, 10, 255, 255), (170, 120, 70, 179, 255, 255)],
    "green": [(40, 80, 60, 85, 255, 255)],
    "blue": [(95, 100, 60, 130, 255, 255)],
}


@dataclass(frozen=True)
class StackConfig:
    """Reading the cube tower off the front camera by colour."""
    enabled: bool = False
    camera: str = "front"
    expected_cubes: int = 3
    min_blob_px: int = 300        # smaller blobs are noise, not cubes
    align_tolerance_px: int = 60  # centres further apart than this are a row, not a tower
    colours: dict[str, list[tuple[int, int, int, int, int, int]]] = field(
        default_factory=lambda: dict(DEFAULT_CUBE_COLOURS))


@dataclass(frozen=True)
class RunConfig:
    """How a step ends.

    With `manual_stop` on -- which is how this demo runs -- a step ends when a person
    says it is done, by voice, from the screen or with the Enter key. Nothing ends it
    automatically, and that is deliberate: ACT retries inside its own action chunks,
    so a policy that fumbles a grasp will often have another go, and a timer or a
    pose check that fires mid-retry cuts off the recovery and turns a slow success
    into a failure.

    So no task timeout at all: `--duration=0` is lerobot's own way of saying 24/7, and
    the policy runs until a person ends it. A backstop proportional to the measured p90
    was the first attempt and was wrong -- it fired silently AS A SUCCESS partway
    through a slow run, which is the worst way for a limit to behave.

    `ceiling_s` is a safety net and not a task limit: an arm left running a policy with
    nobody watching can knock things over and cook its motors, so after this much wall
    clock -- counting the load, so it is the whole step -- the executor stops it through
    the same clean SIGINT a person's stop uses. Ten minutes is far past any real
    attempt. Set it to 0 to remove even that.
    """
    manual_stop: bool = True
    ceiling_s: float = 600.0

    def duration_for(self, timeout_s: float) -> float:
        """What to pass as --duration. 0 is lerobot's "run until told to stop"."""
        return 0.0 if self.manual_stop else timeout_s

    def budget_for(self, duration: float, startup_s: float) -> float | None:
        """The executor's wall clock, or None for no ceiling at all."""
        if not self.manual_stop:
            return duration + startup_s
        return self.ceiling_s if self.ceiling_s > 0 else None


@dataclass(frozen=True)
class Skill:
    name: str
    policy: str
    task: str
    object: str | None = None
    dataset: str | None = None
    timeout_s: float = 30.0
    speaks: str = ""
    # None means "follow [home].enabled"; set per skill to force or skip homing.
    home_first: bool | None = None
    # True for a skill that should finish with the object still in the gripper.
    # Default False: put-it-somewhere skills end empty-handed.
    ends_holding: bool = False
    # Other things a person might call this object out loud. The registry key stays
    # short ("bear") because it names a policy; speech does not have to match it.
    aliases: tuple[str, ...] = ()
    # True for a variant that only exists as a step of a sequence, so it is never
    # offered as a choice. The four stacking moves are steps of a tower; the shapes
    # on the rack are four separate things a person asks for by name.
    steps_only: bool = False
    # Per-skill overrides for the finished-yet check (see settle.py). `settles` of
    # None follows [settle].enabled; a joint named in `settle_pose` replaces that
    # joint's target, for a skill that parks somewhere of its own.
    settles: bool | None = None
    settle_pose: dict[str, float] = field(default_factory=dict)
    # How to say this skill out loud, when "<name> the <object>" does not read.
    # "stack_cube" + "purple" would be spoken as "stack cube the purple"; this says
    # "stack the purple cube on the green one" instead.
    spoken_as: str = ""

    @property
    def key(self) -> str:
        return f"{self.name}:{self.object}" if self.object else self.name

    @property
    def policy_path(self) -> Path:
        """The folder lerobot-rollout wants for --policy.path."""
        return LAPTOP_DIR / self.policy / "checkpoints" / "last" / "pretrained_model"

    @property
    def trained(self) -> bool:
        return rehearsal() or self.policy_path.is_dir()

    @property
    def spoken_name(self) -> str:
        """The skill as a person would say it: "pick and box the bear".

        `key` is machine-readable ("pick_and_box:bear") and reading it aloud gives
        "pick and box colon bear", so anything spoken uses this instead.
        """
        if self.spoken_as:
            return self.spoken_as
        words = _said(self.name)
        return f"{words} the {_said(self.object)}" if self.object else words

    @property
    def doing(self) -> str:
        """What the robot is in the middle of, as a gerund: "putting the purple cube
        down first".

        `spoken_name` is an infinitive, because it has to read after "I can" and "I
        will"; this one has to read after "still working on", where an infinitive
        does not. `speaks` is already written in exactly this form, so it is the
        source rather than a second phrase to keep in step.
        """
        if self.speaks:
            said_ = self.speaks.strip().rstrip(".")
            return said_[0].lower() + said_[1:] if said_ else self.spoken_name
        return self.spoken_name

    def narration(self) -> str:
        return self.speaks or f"Running {self.spoken_name}."


@dataclass(frozen=True)
class Sequence:
    """A fixed chain of skills with a single name, e.g. the whole cube tower.

    The three-cube tower is not one policy: it is first-cube, second-cube, push. A
    person asks for the tower, not for three moves, and the agent should not have to
    remember which move follows which -- getting that order wrong knocks the tower
    over. So the order lives here, in data, next to the policies it chains.

    `steps` are skill keys ("stack_cube:purple_first"), resolved at load time, so a
    typo fails when the registry loads rather than halfway through a demo.
    """
    name: str
    steps: tuple[str, ...]
    aliases: tuple[str, ...] = ()
    spoken_as: str = ""
    speaks: str = ""

    @property
    def spoken_name(self) -> str:
        return self.spoken_as or _said(self.name)

    def narration(self) -> str:
        return self.speaks or f"Starting {self.spoken_name}."


@dataclass
class Registry:
    skills: list[Skill] = field(default_factory=list)
    home: HomeConfig = field(default_factory=HomeConfig)
    grasp: GraspConfig = field(default_factory=GraspConfig)
    stack: StackConfig = field(default_factory=StackConfig)
    settle: SettleConfig = field(default_factory=SettleConfig)
    run: RunConfig = field(default_factory=RunConfig)
    sequences: list[Sequence] = field(default_factory=list)

    def homes_before(self, skill: Skill) -> bool:
        """Whether to run the scripted home move before this skill."""
        if not self.home.pose:
            return False
        return self.home.enabled if skill.home_first is None else skill.home_first

    def settle_for(self, skill: Skill) -> SettleConfig | None:
        """The finished-yet check for this skill, or None to run the full duration.

        The gripper threshold is derived from [grasp] rather than restated, so the
        two cannot drift apart: "released" has to mean the same thing to the check
        that stops a skill early and to the sensor that grades it afterwards.
        """
        cfg = self.settle
        # Manual stopping and the settle check are two answers to the same question,
        # and the settle check is the one that can fire mid-retry. If both are on,
        # manual wins and says so rather than quietly cutting policies short.
        if self.run.manual_stop and cfg.enabled:
            print("[config] [settle] is on and [run] manual_stop is on: ignoring the "
                  "settle check, because a step should end when a person says so.",
                  flush=True)
            return None
        on = cfg.enabled if skill.settles is None else skill.settles
        if not on or not cfg.pose:
            return None
        empty = None
        if cfg.require_released and self.grasp.empty_pos is not None:
            empty = self.grasp.empty_pos + self.grasp.margin
        return replace(cfg, pose={**cfg.pose, **skill.settle_pose}, empty_below=empty)

    def find(self, name: str, obj: str | None = None) -> Skill | None:
        """Resolve a (skill, object) pair, tolerating how people actually speak.

        The object in the registry is a short key that names a policy -- "bear",
        "tree". Out loud a judge says "the polar bear" or "the Christmas tree", and
        the agent passes along roughly what it heard. Rejecting that would be the
        robot insisting on its own internal vocabulary, so match in four widening
        steps and stop at the first hit:

          1. the key exactly               "bear"
          2. a declared alias              "polar bear"      (aliases in skills.toml)
          3. the key as a word inside it   "the big bear"
          4. an alias as a word inside it  "that polar bear there"

        Widening is ordered so an exact key always beats somebody else's alias.
        """
        # Skill names keep their underscores -- they are identifiers, not speech --
        # but accept "pick and box" too, since that is how the agent hears it said.
        name = _norm(name).replace(" ", "_")
        want = _norm(obj or "") or None
        candidates = [s for s in self.skills if s.name == name]
        if not candidates:
            return None

        if want is not None:
            want_key = want.replace(" ", "_")
            for match in (
                lambda s: s.object == want_key,
                lambda s: want in s.aliases,
                lambda s: bool(s.object) and _has_word(want, _said(s.object)),
                lambda s: any(_has_word(want, a) for a in s.aliases),
            ):
                if hit := next((s for s in candidates if match(s)), None):
                    return hit
        # No object asked for, or none matched: fall back to a skill that takes none.
        return next((s for s in candidates if not s.object), None)

    def objects_for(self, name: str) -> list[str]:
        return [s.object for s in self.skills if s.name == name and s.object]

    def by_key(self, key: str) -> Skill | None:
        return next((s for s in self.skills if s.key == key), None)

    def has_name(self, name: str) -> bool:
        key = _norm(name).replace(" ", "_")
        return any(s.name == key for s in self.skills)

    def names(self) -> list[str]:
        return list(dict.fromkeys(s.name for s in self.skills))

    def find_sequence(self, name: str) -> Sequence | None:
        """Resolve a sequence name, widening the same way `find` does for skills."""
        want = _norm(name)
        if not want:
            return None
        for match in (
            lambda q: q.name == want.replace(" ", "_"),
            lambda q: want in q.aliases,
            lambda q: _has_word(want, _said(q.name)),
            lambda q: any(_has_word(want, a) for a in q.aliases),
        ):
            if hit := next((q for q in self.sequences if match(q)), None):
                return hit
        return None

    def steps_for(self, seq: Sequence) -> list[Skill]:
        """The sequence's skills, in order. Every key resolved at load time."""
        return [s for key in seq.steps if (s := self.by_key(key))]

    def worth_naming(self, name: str) -> bool:
        """Should this skill's variants be offered out loud, or just its sequences?

        The difference between `place_on_rack`, whose shapes ARE the request, and
        `stack_cube`, whose moves are steps of a tower nobody asks for individually.
        Used by everything that has to say "which one?".

        This was a count once -- three or fewer got named -- which is a proxy for the
        wrong thing. It broke the day a fourth shape was trained: four shapes are
        still four things a judge asks for by name. So the registry says which
        variants are steps rather than choices, and `steps_only` carries it.
        """
        variants = [s for s in self.skills if s.name == name and s.object and s.trained]
        return bool(variants) and not any(s.steps_only for s in variants)

    def sequences_using(self, name: str) -> list[Sequence]:
        """Sequences that chain the given skill name -- "which tower?" for `stack_cube`."""
        want = _key(name)
        return [q for q in self.sequences
                if any(k.split(":", 1)[0] == want for k in q.steps)]


def load_registry(path: Path | None = None) -> Registry:
    path = path or SKILLS_FILE
    if not path.is_file():
        raise FileNotFoundError(f"no skill registry at {path}")
    raw = tomllib.loads(path.read_text())
    skills: list[Skill] = []
    for i, entry in enumerate(raw.get("skill", [])):
        missing = {"name", "policy", "task"} - entry.keys()
        if missing:
            raise ValueError(f"{path}: skill #{i} is missing {sorted(missing)}")
        skills.append(
            Skill(
                name=_key(entry["name"]),
                policy=str(entry["policy"]),
                task=str(entry["task"]),
                object=(_key(entry["object"]) if entry.get("object") else None),
                dataset=entry.get("dataset"),
                timeout_s=float(entry.get("timeout_s", 30.0)),
                speaks=str(entry.get("speaks", "")),
                home_first=entry.get("home_first"),
                ends_holding=bool(entry.get("ends_holding", False)),
                steps_only=bool(entry.get("steps_only", False)),
                settles=entry.get("settle"),
                settle_pose={str(j): float(v)
                             for j, v in (entry.get("settle_pose") or {}).items()},
                aliases=tuple(_norm(a) for a in (entry.get("aliases") or []) if _norm(a)),
                spoken_as=str(entry.get("spoken_as", "")).strip(),
            )
        )

    home_raw = raw.get("home", {})
    pose = {str(j): float(v) for j, v in (home_raw.get("pose") or {}).items()}
    home = HomeConfig(
        pose=pose,
        enabled=bool(home_raw.get("enabled", bool(pose))),
        tolerance_deg=float(home_raw.get("tolerance_deg", 2.0)),
        gripper_tolerance=float(home_raw.get("gripper_tolerance", 4.0)),
        timeout_s=float(home_raw.get("timeout_s", 10.0)),
        fps=float(home_raw.get("fps", 30.0)),
    )
    grasp_raw = raw.get("grasp", {})
    empty = grasp_raw.get("empty_pos")
    grasp = GraspConfig(
        enabled=bool(grasp_raw.get("enabled", False)),
        empty_pos=float(empty) if empty is not None else None,
        margin=float(grasp_raw.get("margin", 4.0)),
    )
    stack_raw = raw.get("stack", {})
    colours = {
        str(name).strip().lower(): [tuple(int(v) for v in r) for r in ranges]
        for name, ranges in (stack_raw.get("colours") or {}).items()
    }
    for name, ranges in colours.items():
        for r in ranges:
            if len(r) != 6:
                raise ValueError(
                    f"{path}: [stack.colours] {name} range {r} has {len(r)} numbers, "
                    "expected 6: h_lo, s_lo, v_lo, h_hi, s_hi, v_hi")
    stack = StackConfig(
        enabled=bool(stack_raw.get("enabled", False)),
        camera=str(stack_raw.get("camera", "front")),
        expected_cubes=int(stack_raw.get("expected_cubes", 3)),
        min_blob_px=int(stack_raw.get("min_blob_px", 300)),
        align_tolerance_px=int(stack_raw.get("align_tolerance_px", 60)),
        colours=colours or dict(DEFAULT_CUBE_COLOURS),
    )
    run_raw = raw.get("run", {})
    run = RunConfig(
        manual_stop=bool(run_raw.get("manual_stop", True)),
        ceiling_s=float(run_raw.get("ceiling_s", 600.0)),
    )

    settle_raw = raw.get("settle", {})
    settle_pose = {str(j): float(v) for j, v in (settle_raw.get("pose") or {}).items()}
    settle = SettleConfig(
        enabled=bool(settle_raw.get("enabled", False)) and bool(settle_pose),
        pose=settle_pose,
        tolerance_deg=float(settle_raw.get("tolerance_deg", 4.0)),
        hold_s=float(settle_raw.get("hold_s", 1.0)),
        gate=float(settle_raw.get("gate", 0.35)),
        require_released=bool(settle_raw.get("require_released", True)),
    )

    # Sequences are parsed last because every step has to name a skill that exists.
    # A bad key here is a demo that stops halfway with the tower half-built, so it is
    # worth refusing to load at all: `just skills` then says exactly which key is wrong.
    by_key = {s.key: s for s in skills}
    sequences: list[Sequence] = []
    for i, entry in enumerate(raw.get("sequence", [])):
        missing = {"name", "steps"} - entry.keys()
        if missing:
            raise ValueError(f"{path}: sequence #{i} is missing {sorted(missing)}")
        name = _key(entry["name"])
        steps: list[str] = []
        for step in entry["steps"]:
            skill_name, _, obj = str(step).partition(":")
            hit = Registry(skills).find(skill_name, obj or None)
            if hit is None or hit.key not in by_key:
                raise ValueError(
                    f"{path}: sequence {name!r} step {step!r} is not a registered "
                    f"skill. Known: {', '.join(sorted(by_key))}")
            steps.append(hit.key)
        sequences.append(
            Sequence(
                name=name,
                steps=tuple(steps),
                aliases=tuple(_norm(a) for a in (entry.get("aliases") or []) if _norm(a)),
                spoken_as=str(entry.get("spoken_as", "")).strip(),
                speaks=str(entry.get("speaks", "")),
            )
        )

    return Registry(skills=skills, home=home, grasp=grasp, stack=stack, settle=settle,
                    run=run, sequences=sequences)


# ---------------------------------------------------------------------- settings
def _env_file() -> dict[str, str]:
    """Read laptop/.env without needing python-dotenv."""
    out: dict[str, str] = {}
    env = LAPTOP_DIR / ".env"
    if not env.is_file():
        return out
    for line in env.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def setting(key: str, default: str = "") -> str:
    """Process env wins over laptop/.env, which wins over the default."""
    return os.environ.get(key) or _env_file().get(key) or default


def rehearsal() -> bool:
    """Rehearsal mode: every skill counts as trained and "runs" as a timed no-op.

    It exists so the voice half can be rehearsed end to end -- ordering, grading,
    retry, stop, success rates -- before any policy exists, which is most of the
    interaction quality a demo is judged on.

    It never touches the arm and it writes to a separate journal, so a rehearsal can
    never be mistaken for a measured result. See `just rehearse`.
    """
    return setting("REHEARSAL", "").strip().lower() in ("1", "true", "yes", "on")
