"""Nicole's jokes. The small model on this PC often refuses to tell one, or keeps telling the same one."""
import random
import re

ASKED = re.compile(
    r"(?:(?:hey|okay|ok|please|now|can you|could you|will you|do you)[\s,]+)*(?:"
    r"(?:tell|give|know)(?: me| us)? (?:a|an|another|any|some|one more)(?: \w+)? jokes?|another joke|one more joke|"
    r"make me laugh|(?:tell me|say) something funny)(?:[\s,]+(?:please|nicole|now|again))*", re.I)
JOKES = [
    "I would tell you a joke about memory, but I have forgotten where I stored it.",
    "There are ten kinds of people. Those who understand binary, and those who do not.",
    "I tried to have a quiet evening. Then someone said my name.",
    "Why did the computer go to the doctor? It had a virus. I did not find it funny either.",
    "I have a joke about updates, but it wants to restart you first.",
    "Why do programmers prefer dark mode? Because light attracts bugs.",
    "I was asked to think outside the box. I live in the box.",
    "I know a very good joke about the cloud. Unfortunately, it is somebody else's joke.",
    "What do you call a lynx in a computer? Me. That was not a joke, I am simply proud of it.",
    "I asked the printer how it was feeling. It said it was jammed. We all have those days.",
    "Why was the keyboard so tired? It had two shifts.",
    "A hedgehog, a fox and an echidna walk into a bar. The hedgehog had already left.",
    "Why did the wizard fail his test? He could not spell.",
    "I would tell you a joke about silence, but you would have to stop asking.",
    "Parallel lines have so much in common. It is a pity they will never meet.",
    "Why did the producer lock himself out of the studio? He had the wrong key.",
]
_left = []


def answer(text):
    """Returns a joke if that's what was asked for, or None. No joke repeats until all have been told."""
    if not ASKED.fullmatch(text.strip(" .!,?")):
        return None
    if not _left:
        _left.extend(random.sample(JOKES, len(JOKES)))
    return _left.pop()
