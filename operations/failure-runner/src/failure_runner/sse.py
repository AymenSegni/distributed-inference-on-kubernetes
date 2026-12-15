"""Server-sent events: an incremental parser and a terminal-state classifier.

Wire format: the WHATWG HTML "server-sent events" event-stream format (lines
ending in LF, CRLF or CR; `data:` fields concatenated with LF; a blank line
dispatches the event; lines starting with ':' are comments).

OpenAI-compatible chat streaming, as vLLM implements it (source read at
vllm-project/vllm v0.35.0, the B1 execution pin, and v0.34.0, the articles'
source-analysis tag):

- vllm/entrypoints/openai/chat_completion/serving.py: each chunk is
  `data: <json>`; when the generator raises, the server sends
  `data: <ErrorResponse json>` and then `data: [DONE]`, so an error stream also
  ends with [DONE].
- vllm/entrypoints/serve/engine/protocol.py (v0.35.0): ErrorResponse is
  {"error": {"message", "type", "param", "code"}}.
- vllm/v1/engine/__init__.py (v0.35.0): FINISH_REASON_STRINGS is
  ("stop", "length", "abort", "error", "repetition"); "abort" means aborted,
  "error" a retryable request-level error. The OpenAI layer adds "tool_calls".
- llm-d-inference-sim v1.1.0 docs/http-endpoints.md lists stop, length,
  tool_calls, remote_decode and cache_threshold.

Part 11's stream_outcomes.py counted a stream as complete when it saw [DONE]
and any finish_reason. That makes an aborted stream ("abort" then [DONE]) and
a stream with no output a success, and it lost the error classification when
a malformed frame followed an error event (F40). This classifier keeps the
first error, distinguishes every terminal state, and requires each expected
choice to terminate.
"""

from __future__ import annotations

import enum
import json
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator


@dataclass
class SseEvent:
    data: str
    event: str | None = None
    id: str | None = None


class SseParser:
    """Incremental parser. Feed bytes in any chunking; read complete events.

    `finish()` reports whether the stream ended in the middle of an event
    (bytes or fields after the last dispatch), which is an incomplete frame.
    """

    def __init__(self) -> None:
        self._buffer = b""
        self._data: list[str] = []
        self._event: str | None = None
        self._id: str | None = None
        self._pending_fields = False
        self._pending_cr = False
        self.invalid_utf8 = False

    def feed(self, chunk: bytes) -> list[SseEvent]:
        events: list[SseEvent] = []
        self._buffer += chunk
        while True:
            line, rest = self._split_line(self._buffer)
            if line is None:
                break
            self._buffer = rest
            event = self._process_line(line)
            if event is not None:
                events.append(event)
        return events

    def _split_line(self, buffer: bytes) -> tuple[bytes | None, bytes]:
        if self._pending_cr and buffer.startswith(b"\n"):
            buffer = buffer[1:]
        self._pending_cr = False
        for index, byte in enumerate(buffer):
            if byte == 0x0A:  # LF
                return buffer[:index], buffer[index + 1:]
            if byte == 0x0D:  # CR, possibly followed by LF in a later chunk
                if index + 1 < len(buffer):
                    skip = 2 if buffer[index + 1] == 0x0A else 1
                    return buffer[:index], buffer[index + skip:]
                self._pending_cr = True
                return buffer[:index], b""
        return None, buffer

    def _process_line(self, raw: bytes) -> SseEvent | None:
        try:
            line = raw.decode("utf-8")
        except UnicodeDecodeError:
            self.invalid_utf8 = True
            line = raw.decode("utf-8", errors="replace")
        if line == "":
            if not self._pending_fields:
                return None
            event = SseEvent(data="\n".join(self._data), event=self._event, id=self._id)
            self._data, self._event, self._pending_fields = [], None, False
            return event
        if line.startswith(":"):
            return None
        name, _, value = line.partition(":")
        if value.startswith(" "):
            value = value[1:]
        if name == "data":
            self._data.append(value)
            self._pending_fields = True
        elif name == "event":
            self._event = value
            self._pending_fields = True
        elif name == "id":
            self._id = value
        # retry and unknown fields are ignored, as the format specifies
        return None

    def finish(self) -> bool:
        """True if the stream ended inside an event (an incomplete frame)."""
        return bool(self._buffer.strip()) or self._pending_fields


class Terminal(str, enum.Enum):
    COMPLETE_STOP = "complete_stop"
    COMPLETE_LENGTH = "complete_length"
    COMPLETE_TOOL_CALLS = "complete_tool_calls"
    EMPTY_OUTPUT = "empty_output"
    TOOL_CALLS_NOT_ALLOWED = "tool_calls_not_allowed"
    ABORTED = "aborted"
    ERROR_EVENT = "error_event"
    ERROR_FINISH = "error_finish"
    UNEXPECTED_FINISH = "unexpected_finish"
    INCOMPLETE = "incomplete"
    TRUNCATED = "truncated"
    INVALID_PROTOCOL = "invalid_protocol"
    HTTP_ERROR = "http_error"
    CONNECTION_ERROR = "connection_error"
    TIMEOUT_BEFORE_HEADERS = "timeout_before_headers"
    TIMEOUT_MID_STREAM = "timeout_mid_stream"


SUCCESS = {Terminal.COMPLETE_STOP, Terminal.COMPLETE_LENGTH, Terminal.COMPLETE_TOOL_CALLS}
BEFORE_STREAM = {Terminal.HTTP_ERROR, Terminal.CONNECTION_ERROR, Terminal.TIMEOUT_BEFORE_HEADERS}


def outcome_category(terminal: Terminal) -> str:
    """Coarse category for analysis: success, failed_before_stream, failed_in_stream, protocol_violation."""
    if terminal in SUCCESS:
        return "success"
    if terminal in BEFORE_STREAM:
        return "failed_before_stream"
    if terminal is Terminal.INVALID_PROTOCOL:
        return "protocol_violation"
    return "failed_in_stream"


@dataclass
class StreamOutcome:
    terminal: Terminal
    http_status: int | None
    done_markers: int = 0
    data_events: int = 0
    content_chars: int = 0
    tool_call_deltas: int = 0
    finish_reasons: dict[int, str] = field(default_factory=dict)
    error_type: str | None = None
    error_code: Any = None
    secondary: list[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return self.terminal in SUCCESS

    def to_record(self) -> dict[str, Any]:
        """Structured evidence without any generated text."""
        return {
            "terminal": self.terminal.value,
            "category": outcome_category(self.terminal),
            "http_status": self.http_status,
            "done_markers": self.done_markers,
            "data_events": self.data_events,
            "content_chars": self.content_chars,
            "tool_call_deltas": self.tool_call_deltas,
            "finish_reasons": {str(k): v for k, v in sorted(self.finish_reasons.items())},
            "error_type": self.error_type,
            "error_code": self.error_code,
            "secondary": self.secondary,
        }


class StreamClassifier:
    """Classify one chat-completions stream from its events and how it ended.

    Feed events with `on_event`, then call one of `on_eof`, `on_transport_error`
    or `on_timeout`. The first error seen wins: later malformed data is kept as
    a secondary observation and never replaces it.
    """

    def __init__(self, *, expected_choices: int = 1, tool_calls_allowed: bool = False) -> None:
        if expected_choices < 1:
            raise ValueError("expected_choices must be >= 1")
        self.expected_choices = expected_choices
        self.tool_calls_allowed = tool_calls_allowed
        self.outcome = StreamOutcome(terminal=Terminal.INCOMPLETE, http_status=200)
        self._first_error: Terminal | None = None
        self._after_done = False

    def _record_error(self, terminal: Terminal, note: str) -> None:
        if self._first_error is None:
            self._first_error = terminal
        else:
            self.outcome.secondary.append(note)

    def on_event(self, event: SseEvent) -> None:
        data = event.data
        if self._after_done:
            self._record_error(Terminal.INVALID_PROTOCOL, "data after [DONE]")
            if data.strip() == "[DONE]":
                self.outcome.done_markers += 1
            return
        if data.strip() == "[DONE]":
            self.outcome.done_markers += 1
            self._after_done = True
            return
        self.outcome.data_events += 1
        try:
            chunk = json.loads(data)
        except json.JSONDecodeError:
            self._record_error(Terminal.INVALID_PROTOCOL, "malformed JSON in data field")
            return
        if not isinstance(chunk, dict):
            self._record_error(Terminal.INVALID_PROTOCOL, "data is not a JSON object")
            return
        if "error" in chunk:
            error = chunk.get("error")
            if isinstance(error, dict):
                if self.outcome.error_type is None:
                    self.outcome.error_type = str(error.get("type"))[:100]
                    self.outcome.error_code = error.get("code")
            self._record_error(Terminal.ERROR_EVENT, "error event")
            return
        choices = chunk.get("choices")
        if choices is None:
            return  # e.g. a usage-only chunk
        if not isinstance(choices, list):
            self._record_error(Terminal.INVALID_PROTOCOL, "choices is not a list")
            return
        for choice in choices:
            if not isinstance(choice, dict):
                self._record_error(Terminal.INVALID_PROTOCOL, "choice is not an object")
                continue
            index = choice.get("index", 0)
            if not isinstance(index, int) or not 0 <= index < self.expected_choices:
                self._record_error(Terminal.INVALID_PROTOCOL, f"unexpected choice index {index!r}")
                continue
            if index in self.outcome.finish_reasons:
                self._record_error(Terminal.INVALID_PROTOCOL, f"choice {index} continued after its finish_reason")
                continue
            delta = choice.get("delta") or {}
            if isinstance(delta, dict):
                content = delta.get("content")
                if isinstance(content, str):
                    self.outcome.content_chars += len(content)
                reasoning = delta.get("reasoning") or delta.get("reasoning_content")
                if isinstance(reasoning, str):
                    self.outcome.content_chars += len(reasoning)
                tool_calls = delta.get("tool_calls")
                if isinstance(tool_calls, list):
                    self.outcome.tool_call_deltas += len(tool_calls)
            reason = choice.get("finish_reason")
            if reason is not None:
                self.outcome.finish_reasons[index] = str(reason)

    def _finalize(self, end: Terminal | None) -> StreamOutcome:
        o = self.outcome
        if self._first_error is not None:
            o.terminal = self._first_error
            if end is not None:
                o.secondary.append(f"stream then ended: {end.value}")
            return o
        if end is not None:
            o.terminal = end
            return o
        if o.done_markers == 0:
            o.terminal = Terminal.TRUNCATED
            return o
        reasons = o.finish_reasons
        if len(reasons) < self.expected_choices:
            o.terminal = Terminal.INCOMPLETE
            return o
        values = set(reasons.values())
        if "error" in values:
            o.terminal = Terminal.ERROR_FINISH
        elif "abort" in values:
            o.terminal = Terminal.ABORTED
        elif not values <= {"stop", "length", "tool_calls"}:
            o.terminal = Terminal.UNEXPECTED_FINISH
        elif "tool_calls" in values:
            o.terminal = Terminal.COMPLETE_TOOL_CALLS if self.tool_calls_allowed else Terminal.TOOL_CALLS_NOT_ALLOWED
        elif o.content_chars == 0 and o.tool_call_deltas == 0:
            o.terminal = Terminal.EMPTY_OUTPUT
        elif "length" in values:
            o.terminal = Terminal.COMPLETE_LENGTH
        else:
            o.terminal = Terminal.COMPLETE_STOP
        return o

    def on_eof(self, *, incomplete_frame: bool = False) -> StreamOutcome:
        if incomplete_frame:
            if self.outcome.done_markers:
                self._record_error(Terminal.INVALID_PROTOCOL, "partial frame after [DONE]")
            else:
                return self._finalize(Terminal.TRUNCATED)
        return self._finalize(None)

    def on_transport_error(self) -> StreamOutcome:
        if self.outcome.done_markers:
            return self._finalize(None)
        return self._finalize(Terminal.TRUNCATED)

    def on_timeout(self) -> StreamOutcome:
        return self._finalize(Terminal.TIMEOUT_MID_STREAM)


def before_stream_outcome(*, http_status: int | None, kind: str) -> StreamOutcome:
    """Outcome of a request that failed before any stream byte."""
    terminal = {
        "http": Terminal.HTTP_ERROR,
        "connection": Terminal.CONNECTION_ERROR,
        "timeout": Terminal.TIMEOUT_BEFORE_HEADERS,
    }[kind]
    return StreamOutcome(terminal=terminal, http_status=http_status)


def classify_bytes(chunks: Iterable[bytes], *, ending: str = "eof", expected_choices: int = 1,
                   tool_calls_allowed: bool = False) -> StreamOutcome:
    """Classify a complete byte stream. `ending` is eof, transport_error or timeout."""
    parser = SseParser()
    classifier = StreamClassifier(expected_choices=expected_choices, tool_calls_allowed=tool_calls_allowed)
    for chunk in chunks:
        for event in parser.feed(chunk):
            classifier.on_event(event)
    if parser.invalid_utf8:
        classifier._record_error(Terminal.INVALID_PROTOCOL, "invalid UTF-8")
    if ending == "transport_error":
        return classifier.on_transport_error()
    if ending == "timeout":
        return classifier.on_timeout()
    return classifier.on_eof(incomplete_frame=parser.finish())


def iter_chunks(data: bytes, size: int) -> Iterator[bytes]:
    for start in range(0, len(data), size):
        yield data[start:start + size]
