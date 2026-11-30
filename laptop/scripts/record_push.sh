#!/usr/bin/env bash
# Records the cube tower push demos: 50 episodes, 20 s each, 15 s reset.
# Run again after a crash or Esc: it resumes and records only the episodes still missing.
set -euo pipefail
cd "$(dirname "$0")/.."

NAME=push_tower
TASK="Push the cube tower forward by 1 cm"
TARGET=50
DATA_DIR=$(grep -E '^DATA_DIR=' .env | cut -d= -f2-)
DS="${DATA_DIR:-data}/$NAME"

if [ -f "$DS/meta/info.json" ]; then
    DONE=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["total_episodes"])' "$DS/meta/info.json")
    LEFT=$((TARGET - DONE))
    if [ "$LEFT" -le 0 ]; then echo "$NAME already has $DONE episodes."; exit 0; fi
    echo "$NAME has $DONE episodes, recording $LEFT more."
    just record "$NAME" "$TASK" "$LEFT" --resume=true --dataset.episode_time_s=20 --dataset.reset_time_s=15
else
    echo "Recording $TARGET episodes of $NAME."
    just record "$NAME" "$TASK" "$TARGET" --dataset.episode_time_s=20 --dataset.reset_time_s=15
fi
