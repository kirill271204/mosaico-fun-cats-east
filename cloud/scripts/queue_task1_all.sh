#!/usr/bin/env bash
# After the old pick_all SmolVLA run exits: merge outputs/task1_all (needs the ~14 GB of RAM that run holds;
# merging next to it got OOM-killed), then fine-tune SmolVLA on it. Inputs come from prep_task1_all.sh.
# pack_toys2 is left out (Kirill, 29 Nov): its Mosaico copy is one 6.8 GB parquet file, which the merge
# can't load (arrow "offset overflow" past 2 GB per column).
set -euo pipefail
cd ~/hackathon-physical-education-vol1/cloud
O=outputs
while pgrep -f "lerobot-train --config_path=outputs/train/pick_all_smolvla" >/dev/null; do sleep 30; done
echo "$(date) old run finished"
grep -q PREP_DONE $O/prep_task1_all.log || { echo "prep_task1_all.sh did not finish: not training"; exit 1; }
rm -rf $O/task1_all  # partial output of the killed merge
env -u LD_LIBRARY_PATH .venv/bin/python scripts/merge_datasets.py $O/task1_all \
    $O/pool_Fun-Cats-East_pick_tree $O/pool_Fun-Cats-East_pick_tree_moving \
    $O/pool_Fun-Cats-East_pick_bear $O/rt_pick_polar_bear $O/rt_pick_bear_moving \
    $O/pool_Fun-Cats-East_pick_snowman $O/pool_Fun-Cats-East_pick_snowman_final \
    $O/rt_claudeo_reindeer $O/rt_lia_gift 2>&1 | grep -v "Generating train split"
echo "$(date) starting task1_all"
just finetune task1_all 20000 --save_freq=2500 2>&1 | tee $O/train_task1_all_smolvla.log
