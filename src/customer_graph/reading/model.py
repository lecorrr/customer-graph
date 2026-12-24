"""A finder that asks a language model. The answer has a fixed form; whether it is true is for ``checks``."""

import hashlib
import threading
from importlib import resources
from xml.sax.saxutils import escape, quoteattr

from anthropic import Anthropic, AnthropicError, AnthropicFoundry
from pydantic import BaseModel, ValidationError

from customer_graph.models import Spend
from customer_graph.reading.seen import FinderFailed, Reading, SeenConcern, SeenPromise, SeenTerm

LONGEST_ANSWER = 8000
ATTEMPTS = 2


class _Terms(BaseModel):
    terms: list[SeenTerm]


class _Promises(BaseModel):
    promises: list[SeenPromise]


class _Concerns(BaseModel):
    concerns: list[SeenConcern]


class ModelFinder:
    def __init__(self, client: Anthropic | AnthropicFoundry, model: str) -> None:
        self._client = client
        self._model = model
        folder = resources.files("customer_graph.reading") / "prompts"
        self._prompts = {name: (folder / f"{name}.md").read_text() for name in ("terms", "promises", "concerns")}
        words = "".join(self._prompts[name] for name in sorted(self._prompts))
        self.name = f"{model} prompts {hashlib.sha256(words.encode()).hexdigest()[:8]}"
        self.spend = Spend()
        self._lock = threading.Lock()

    def terms(self, reading: Reading) -> list[SeenTerm]:
        return self._ask("terms", reading, _Terms).terms

    def promises(self, reading: Reading) -> list[SeenPromise]:
        return self._ask("promises", reading, _Promises).promises

    def concerns(self, reading: Reading) -> list[SeenConcern]:
        return self._ask("concerns", reading, _Concerns).concerns

    def _ask[Answer: BaseModel](self, task: str, reading: Reading, form: type[Answer]) -> Answer:
        problem = ""
        for _ in range(ATTEMPTS):
            try:
                message = self._client.messages.parse(
                    model=self._model,
                    max_tokens=LONGEST_ANSWER,
                    system=self._prompts[task],
                    messages=[{"role": "user", "content": as_xml(reading)}],
                    output_format=form,
                    output_config={"effort": "low"},
                )
            except ValidationError:
                problem = "the answer does not have the agreed form"
                continue
            except AnthropicError as e:
                raise FinderFailed(f"{reading.document}: {e}") from e
            with self._lock:
                self.spend.add(self._model, message.usage)
            if message.stop_reason == "end_turn" and message.parsed_output is not None:
                return message.parsed_output
            problem = f"the model stopped with '{message.stop_reason}'"
        raise FinderFailed(f"{reading.document}: {problem}")


def as_xml(reading: Reading) -> str:
    """The document in tags, with its own angle brackets escaped, so that it cannot close them."""
    lines = [f"<document title={quoteattr(reading.title)}>"]
    for passage in reading.passages:
        heading = f"{escape(passage.heading)}\n" if passage.heading else ""
        lines.append(f'<passage number="{passage.number}">\n{heading}{escape(passage.text)}\n</passage>')
    return "\n".join([*lines, "</document>"])
