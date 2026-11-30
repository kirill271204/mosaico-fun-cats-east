# SO-101 digital twin (MuJoCo)

Kinematic twin of our follower arm: joint angles are set directly from data, so what you see is exactly what
the real arm did (or is doing). Solid arm = measured joints (`observation.state`), translucent blue arm =
commanded joints (`action`: leader arm or policy), orange line = gripper path, green line = the policy's
current action chunk (where it plans to move next, rollouts only).

| command | what |
|---|---|
| `just sim-replay push_tower 3 [--speed 2 --loop]` | replay a local recording |
| `just sim-mosaico Fun-Cats-East_push_tower_episode_000036` | replay an episode pulled from Mosaico (any team; globs pick the last match) |
| `just sim-video push_tower 3 outputs/sim/push3.mp4 [--camera side]` | render to MP4, no window |
| `just sim-live` then `just teleop-sim` / `just rollout-sim <run> "<task>"` | mirror the real arm live |
| `just sim-scene <dataset>` | learn where the box or rack is from a recording's releases (`sim/scene.json`) |
| `TWIN_TASK="Put the shapes on the rack" just teleop-sim` | teleop has no task sentence: this picks the objects/fixture |
| `TWIN=1 just record <name> "<task>" <n>` | record with the twin mirroring live |

**Objects** (`objects.py`): the task's objects and the box are placed from the robot's own data, not a camera.
While the gripper holds something, its measured opening stays above the commanded one (the object blocks the
jaws), so a grasp near the table says where the object stood, and the release says where it went. Replays
analyse the whole episode first, so the object stands where it will be picked and the box sits under the drops
(height from the drop height). Live, an object appears when it is grasped. Shapes and colours come from the task
sentence (tree, bear, polar bear, snowman, reindeer, gift, coloured cubes).
**Shape rack (Task 2):** a task naming a rack, pegs, shapes or a shape (circle, rectangle, triangle, square,
pentagon/house) gets the rack: 5 stations with 1 to 5 pegs, circle end first. Its pose is fitted to where pieces
are released (principal axis + station spacing; shape names in the task pin which station each release is). A
piece released on a station takes that station's shape, so an unnamed task still shows the right pieces. Until
a rack recording exists the rack sits at a default guess; run `just sim-scene <rack dataset>` after recording.
A camera-based placement was tried (`camera_cal.py`: pixel to table mapping from the green jaw tip) and is not
used: our recordings only touch a 10 x 6 cm patch of table, too little to pin the mapping down.

- Model: `so101/` is TheRobotStudio SO-ARM100 `Simulation/SO101/so101_new_calib_camera.xml` (Apache 2.0,
  commit 141aea7). Its zero is the pose the arm is held in during `just calibrate` (raw 2047); LeRobot's degrees
  count from the middle of the calibration sweep instead, so the twin adds the difference, read from
  `calibration/robots/so_follower/follower.json` (up to 8.7 deg). Gripper 0..100 maps to the model's -10..100 deg.
- The table is at z = -1.8 cm, where the real gripper touches it in our recordings; the base stands on a plate.
- `tap.py` wraps any `lerobot-*` command and streams follower state/action and policy chunks over UDP
  (127.0.0.1:9876, `TWIN_PORT`). It never blocks or raises into the robot loop; with no twin open it does nothing.
- Mosaico: `cloud/scripts/sim_export.py` reads only the `/timeseries` topic (no images), ~1 s per episode.
- macOS: the window needs `mjpython` (the recipes use it); `--video` works with plain python.

## Placing objects by hand (compare a rollout with the real table)
- In the live twin (`just sim-live`), with `just teleop-sim` running: hold the gripper over an object and type its
  name + Enter in the twin's terminal (`tree`, `snowman`, `bear`, ...). It is saved in sim/scene.json.
  `reset` puts the objects back where they were placed, `clear` removes them.
- Without the arm: `just sim-objects --clear tree 22 -10 snowman 30 -10 bear 30 2` (cm from the robot base,
  x forward, y to the robot's left).
- `just rollout-sim <run> "<task>"` then shows the objects, the box, the arm and the policy's plan (green) together.
