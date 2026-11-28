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

    @property
    def key(self) -> str:
        return f"{self.name}:{self.object}" if self.object else self.name

    @property
    def policy_path(self) -> Path:
        """The folder lerobot-rollout wants for --policy.path."""
        return LAPTOP_DIR / self.policy / "checkpoints" / "last" / "pretrained_model"

    @property
    def trained(self) -> bool:
        return self.policy_path.is_dir()

    def narration(self) -> str:
        return self.speaks or f"Running {self.name.replace('_', ' ')}."


@dataclass
class Registry:
    skills: list[Skill] = field(default_factory=list)
    home: HomeConfig = field(default_factory=HomeConfig)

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
    return Registry(skills, home)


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
