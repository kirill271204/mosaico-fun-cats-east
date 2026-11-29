"""Turning keys and lists into something that reads well when spoken aloud.

Everything the robot says goes through here rather than through str.join, because
the registry's own vocabulary is machine-readable and reading it out verbatim is how
you get "pick and box colon purple underscore first" in front of a judge.

No imports: config, planner and server all use it, and it must not depend on any
of them.
"""
from __future__ import annotations


def said(key: str) -> str:
    """A registry key as a person says it: "purple_first" -> "purple first"."""
    return str(key).replace("_", " ")


def listing(items: list[str], final: str = "and", dedupe: bool = True) -> str:
    """"a", "a and b", "a, b and c" -- a spoken list, not comma salad.

    An item that contains "and" of its own gets the Oxford comma back, because
    "the bear, the snowman and the tree and place on rack the circle" is one list to
    a reader and two to a listener.

    Repeats are dropped by default, which is right for a list of skills and wrong
    for a list of events: "my last three runs" has to count three even when two of
    them were the same thing. Pass dedupe=False for those.
    """
    items = [i for i in (dict.fromkeys(items) if dedupe else items) if i]
    if len(items) <= 1:
        return items[0] if items else "nothing"
    head, last = ", ".join(items[:-1]), items[-1]
    comma = "," if any(f" {final} " in i for i in items) else ""
    return f"{head}{comma} {final} {last}"


def count(n: int) -> str:
    """A small number as a word: "three", not "3", which a voice reads as a digit."""
    words = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight",
             "nine", "ten")
    return words[n] if 0 <= n < len(words) else str(n)
