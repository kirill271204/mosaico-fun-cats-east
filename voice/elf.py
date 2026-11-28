"""Elf-101 voice app, with a FAKE robot for now: tools print and sleep instead of moving the arm.

Runs on any laptop (Windows included), so the voice work can start before the policies exist.
Later the fake skill in run_skill() gets replaced with `lerobot-rollout --duration=N` on the Mac.

Setup:
  1. In the ElevenLabs dashboard create the agent and add two *client* tools:
     - pick: one string parameter "object" (enum: tree, bear, snowman); "wait for response" on
     - stop: no parameters; "wait for response" on
  2. Set the environment variables ELEVENLABS_API_KEY and ELEVENLABS_AGENT_ID.
  3. uv run --with "elevenlabs[pyaudio]" python voice/elf.py            (or: --background)

STOP TEST (does voice reach `stop` while `pick` is still running?):
  say "pick up the bear"; while "[robot] start" is printed and the 20 s countdown runs, say "stop!".
  PASS = "[robot] STOPPED" is printed. If it fails, re-run with --background: pick then returns
  immediately and reports the result to the agent when the skill ends.
"""

import os
import sys
import threading

from elevenlabs.client import ElevenLabs
from elevenlabs.conversational_ai.conversation import ClientTools, Conversation
from elevenlabs.conversational_ai.default_audio_interface import DefaultAudioInterface

OBJECTS = {"tree", "bear", "snowman"}
BACKGROUND = "--background" in sys.argv
stop_flag = threading.Event()
conversation: Conversation | None = None


def run_skill(name: str, seconds: int = 20) -> str:
    # shortcut: fake robot that sleeps; replace with lerobot-rollout --duration on the Mac
    stop_flag.clear()
    print(f"[robot] start {name} ({seconds}s)")
    if stop_flag.wait(seconds):
        print(f"[robot] STOPPED {name}")
        return "stopped by the user"
    print(f"[robot] done {name}")
    return "done"


def pick(params: dict) -> str:
    obj = params.get("object")
    if obj not in OBJECTS:
        return f"I don't know '{obj}'. Known objects: {', '.join(sorted(OBJECTS))}"
    if not BACKGROUND:
        return f"pick {obj}: {run_skill('pick_' + obj)}"

    def work():
        result = run_skill("pick_" + obj)
        if conversation:
            conversation.send_user_message(f"[robot] pick {obj} finished: {result}")

    threading.Thread(target=work, daemon=True).start()
    return f"Started picking the {obj}. You will be told when it is finished."


def stop(params: dict) -> str:
    stop_flag.set()
    print("[robot] stop requested")
    return "stopping now"


def main() -> None:
    global conversation
    api_key = os.environ["ELEVENLABS_API_KEY"]
    tools = ClientTools()
    tools.register("pick", pick)
    tools.register("stop", stop)
    conversation = Conversation(
        ElevenLabs(api_key=api_key),
        os.environ["ELEVENLABS_AGENT_ID"],
        requires_auth=True,
        audio_interface=DefaultAudioInterface(),
        client_tools=tools,
        callback_user_transcript=lambda t: print(f"you: {t}"),
        callback_agent_response=lambda t: print(f"elf: {t}"),
    )
    print(f"mode: {'background' if BACKGROUND else 'blocking'}. Ctrl+C to quit.")
    conversation.start_session()
    try:
        conversation.wait_for_session_end()
    except KeyboardInterrupt:
        conversation.end_session()


if __name__ == "__main__":
    main()
