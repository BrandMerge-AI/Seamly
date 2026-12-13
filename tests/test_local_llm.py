"""shared/local_llm.py: the brief -> English prompt helper keeps the original when the local model is off."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import httpx  # noqa: E402

from shared import local_llm  # noqa: E402


class _R:
    def __init__(self, code, text):
        self.status_code, self._text = code, text

    def json(self):
        return {"choices": [{"message": {"content": self._text}}]}


def main():
    real = local_llm.httpx.post
    try:
        local_llm.httpx.post = lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("off"))
        assert local_llm.english_placement_prompt("X", "o doză pe masă") is None  # caller keeps the Romanian text
        local_llm.httpx.post = lambda *a, **k: _R(200, '"Add an X can on the table. Keep everything else in the video unchanged."')
        assert local_llm.english_placement_prompt("X", "o doză pe masă").startswith("Add an X can")  # quotes stripped
        local_llm.httpx.post = lambda *a, **k: _R(200, "ok")
        assert local_llm.english_placement_prompt("X", "o doză pe masă") is None  # too short to be an instruction
    finally:
        local_llm.httpx.post = real
    print("local llm ok")


if __name__ == "__main__":
    main()
