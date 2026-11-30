"""Drive the arm to a fixed home pose with a scripted joint move.

Why this exists: chained skills only work if each one starts from a state its
training demos covered. Relying on every policy to return to the same rest pose
makes skill N+1 depend on how well skill N finished. A scripted move makes the
start state identical by construction, so that dependency disappears.

How it works (all verified against lerobot 0.7's SOFollower):
  * `max_relative_target` caps EVERY send_action, so one command does not reach a
    distant target -- homing is a loop that steps toward the pose until the
    measured position is inside the tolerance.
  * No cameras are configured. The home move does not need them, connecting is far
    faster without them, and it avoids fighting the rollout process for the camera.
  * `connect(calibrate=False)` is not optional: with calibrate=True an uncalibrated
    arm calls input() and would hang a server thread forever with no output.
  * `disable_torque_on_disconnect=False` leaves the motors holding the pose, so the
    arm does not sag in the gap between homing and the policy taking over.

The pose lives in skills.toml under [home.pose], captured from the real arm with
`just capture-home` -- nobody knows these joint angles in advance.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from .config import HomeConfig, setting

# gripper is normalised 0-100, the five body joints are degrees, so they do not
# share a tolerance
GRIPPER = "gripper"


@dataclass
class HomeResult:
    reached: bool
    steps: int
    duration_s: float
    worst_joint: str | None
    worst_error: float
    detail: str = ""

    @property
    def spoken(self) -> str:
        if self.reached:
            return "I am back at my home position."
        return ("I could not get back to my home position, so I am not going to "
                "start the next move.")


def _make_robot(port: str, robot_id: str, max_step: float):
    """Imported here, not at module scope: lerobot pulls in torch, which costs
    seconds. The voice server must start without paying that, and must start at
    all on a machine where lerobot is not installed yet."""
    from lerobot.robots.so_follower import SO101Follower, SO101FollowerConfig

    return SO101Follower(
        SO101FollowerConfig(
            port=port,
            id=robot_id,
            max_relative_target=max_step,
            cameras={},                        # not needed, and avoids camera contention
            disable_torque_on_disconnect=False,  # hold the pose for whatever runs next
        )
    )


def read_pose(port: str | None = None, robot_id: str | None = None) -> dict[str, float]:
    """Current joint positions, for capturing a home pose from the real arm."""
    robot = _make_robot(
        port or setting("FOLLOWER_PORT", "/dev/ttyACM0"),
        robot_id or setting("FOLLOWER_ID", "follower"),
        float(setting("MAX_RELATIVE_TARGET", "10")),
    )
    robot.connect(calibrate=False)
    try:
        obs = robot.get_observation()
    finally:
        robot.disconnect()
    return {k.removesuffix(".pos"): round(float(v), 2)
            for k, v in obs.items() if k.endswith(".pos")}


def as_toml(pose: dict[str, float]) -> str:
    body = "\n".join(f"{joint} = {value}" for joint, value in pose.items())
    return f"[home.pose]\n{body}"


def go_home(home: HomeConfig, robot_factory=None) -> HomeResult:
    """Step the arm to `home.pose`, one capped move per control tick.

    Only joints named in the pose are commanded. Leave `gripper` out to home the
    arm without disturbing whatever it is holding -- homing with a grasped object
    otherwise drags it across the scene.
    """
    if not home.pose:
        return HomeResult(False, 0, 0.0, None, 0.0,
                          "no [home.pose] in skills.toml: capture one with `just capture-home`")

    factory = robot_factory or (lambda: _make_robot(
        setting("FOLLOWER_PORT", "/dev/ttyACM0"),
        setting("FOLLOWER_ID", "follower"),
        float(setting("MAX_RELATIVE_TARGET", "10")),
    ))
    target = {f"{j}.pos": float(v) for j, v in home.pose.items()}
    period = 1.0 / home.fps

    try:
        robot = factory()
    except Exception as exc:
        return HomeResult(False, 0, 0.0, None, 0.0, f"could not build the robot: {exc!r}")

    start = time.monotonic()
    steps = 0
    worst_joint, worst_error = None, 0.0
    limits = {j: (home.gripper_tolerance if j == GRIPPER else home.tolerance_deg)
              for j in home.pose}
    try:
        robot.connect(calibrate=False)

        # A joint named in the pose but absent from the observation would otherwise
        # look converged forever, so fail loudly instead of homing a subset.
        obs = robot.get_observation()
        if unknown := [k for k in target if k not in obs]:
            return HomeResult(False, 0, 0.0, None, 0.0,
                              f"skills.toml names joints this arm does not report: "
                              f"{sorted(k.removesuffix('.pos') for k in unknown)}")

        while True:
            errors = {k.removesuffix(".pos"): abs(float(want) - float(obs[k]))
                      for k, want in target.items()}
            worst_joint = max(errors, key=lambda j: errors[j] / limits[j])
            worst_error = errors[worst_joint]
            if all(err <= limits[j] for j, err in errors.items()):
                return HomeResult(True, steps, round(time.monotonic() - start, 2),
                                  worst_joint, round(worst_error, 2))
            if time.monotonic() - start >= home.timeout_s:
                return HomeResult(False, steps, round(time.monotonic() - start, 2),
                                  worst_joint, round(worst_error, 2),
                                  f"timed out after {home.timeout_s}s with {worst_joint} "
                                  f"still {round(worst_error, 2)} away")
            robot.send_action(target)
            steps += 1
            time.sleep(period)
            obs = robot.get_observation()
    except Exception as exc:
        return HomeResult(False, steps, round(time.monotonic() - start, 2),
                          worst_joint, round(worst_error, 2), repr(exc))
    finally:
        try:
            robot.disconnect()
        except Exception:  # nosec B110 -- already reporting a failure, don't mask it
            pass
