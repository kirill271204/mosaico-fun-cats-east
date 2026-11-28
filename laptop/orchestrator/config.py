"""Load the sub-skill registry (skills.toml) and the laptop settings (.env)."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

LAPTOP_DIR = Path(__file__).resolve().parent.parent
SKILLS_FILE = LAPTOP_DIR / "skills.toml"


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
        name, obj = name.strip().lower(), (obj or "").strip().lower() or None
        # exact (name, object) first, then a name-only skill that takes no object
        for want_obj in (obj, None):
            for s in self.skills:
                if s.name == name and (s.object or None) == want_obj:
                    return s
        return None

    def objects_for(self, name: str) -> list[str]:
        return [s.object for s in self.skills if s.name == name and s.object]

    def by_key(self, key: str) -> Skill | None:
        return next((s for s in self.skills if s.key == key), None)

    def has_name(self, name: str) -> bool:
        return any(s.name == name.strip().lower() for s in self.skills)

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
