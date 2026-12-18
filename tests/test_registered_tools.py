"""Tools named in the system prompt are actually registered. No network."""

import re
import sys
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import tools

PROMPT = Path("docs/system_prompt.txt")


def test_extension_tool_is_registered_and_prompt_tools_exist():
    names = {item["function"]["name"] for item in tools.TOOLS}
    assert "draft_extension_request" in names
    text = PROMPT.read_text(encoding="utf-8")
    mentioned = set(re.findall(r"\bcall ([a-z][a-z0-9_]*)", text))
    mentioned.update(re.findall(r"\bthen ([a-z][a-z0-9_]*_[a-z0-9_]*)", text))
    missing = sorted(mentioned - names)
    assert not missing, missing
