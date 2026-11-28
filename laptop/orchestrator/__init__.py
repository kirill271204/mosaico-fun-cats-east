"""Voice-driven skill orchestrator for the SO-101 hackathon robot.

Layers:
    config   -- skills.toml registry + .env settings
    journal  -- local JSONL log of every rollout, with success/failure tags
    executor -- runs exactly one sub-skill on the arm, bounded in time
    planner  -- turns a plain sentence into a sequence of skill calls (no-voice fallback)
    bridge   -- queries Mosaico through the cloud machine over ssh
    server   -- HTTP tool endpoints the ElevenLabs voice agent calls
"""
