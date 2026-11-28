"""Load the sub-skill registry (skills.toml) and the laptop settings (.env)."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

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
        words = self.name.replace("_", " ")
        return f"{words} the {self.object}" if self.object else words

    def narration(self) -> str:
        return self.speaks or f"Running {self.spoken_name}."


@dataclass
class Registry:
    skills: list[Skill] = field(default_factory=list)
    home: HomeConfig = field(default_factory=HomeConfig)
    grasp: GraspConfig = field(default_factory=GraspConfig)
    stack: StackConfig = field(default_factory=StackConfig)

    def homes_before(self, skill: Skill) -> bool:
        """Whether to run the scripted home move before this skill."""
        if not self.home.pose:
            return False
        return self.home.enabled if skill.home_first is None else skill.home_first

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
            for match in (
                lambda s: s.object == want,
                lambda s: want in s.aliases,
                lambda s: bool(s.object) and _has_word(want, s.object),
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
                name=str(entry["name"]).strip().lower(),
                policy=str(entry["policy"]),
                task=str(entry["task"]),
                object=(str(entry["object"]).strip().lower() if entry.get("object") else None),
                dataset=entry.get("dataset"),
                timeout_s=float(entry.get("timeout_s", 30.0)),
                speaks=str(entry.get("speaks", "")),
                home_first=entry.get("home_first"),
                ends_holding=bool(entry.get("ends_holding", False)),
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
    return Registry(skills, home, grasp, stack)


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
