"""Load the sub-skill registry (skills.toml) and the laptop settings (.env)."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

LAPTOP_DIR = Path(__file__).resolve().parent.parent
SKILLS_FILE = LAPTOP_DIR / "skills.toml"


@dataclass(frozen=True)
class Skill:
    name: str
    policy: str
    task: str
    object: str | None = None
    dataset: str | None = None
    timeout_s: float = 30.0
    speaks: str = ""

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
            )
        )
    return Registry(skills)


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
