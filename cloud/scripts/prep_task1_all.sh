#!/usr/bin/env bash
# Prepare the inputs of outputs/task1_all (merged by queue_task1_all.sh once the GPU box has free RAM): all our Task 1 data (from Mosaico) + claudeo_bisio reindeer + lost-in-actuation gift,
# one task sentence per figurine ("Put the <figurine> in the box"). Runs as a low-priority, first-to-be-OOM-killed
# job so it can never take down a training run on the same box.
set -euo pipefail
cd ~/hackathon-physical-education-vol1/cloud
echo 1000 > /proc/self/oom_score_adj
O=outputs
PY="nice -n 10 env -u LD_LIBRARY_PATH .venv/bin/python"

[ -d $O/cf2_claudeo_reindeer ] || $PY scripts/conform_dataset.py $O/pool_claudeo_bisio_pick_reindeer_t2 $O/cf2_claudeo_reindeer \
    --template $O/tpl_ours --rename top=front --rotate wrist=180
[ -d $O/cf2_lia_gift ] || $PY scripts/conform_dataset.py $O/pool_lost-in-actuation_pick_box $O/cf2_lia_gift \
    --template $O/tpl_ours --rename top=front --rotate wrist=180

$PY scripts/retask_dataset.py $O/cf2_claudeo_reindeer $O/rt_claudeo_reindeer "Put the reindeer in the box"
$PY scripts/retask_dataset.py $O/cf2_lia_gift $O/rt_lia_gift "Put the gift in the box"
$PY scripts/retask_dataset.py $O/pool_Fun-Cats-East_pick_polar_bear $O/rt_pick_polar_bear "Put the bear in the box"
$PY scripts/retask_dataset.py $O/pool_Fun-Cats-East_pick_bear_moving $O/rt_pick_bear_moving "Put the bear in the box"

echo PREP_DONE
