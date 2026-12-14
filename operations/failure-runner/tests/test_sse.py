"""SSE parser and stream classifier fixtures (F40).

Covers the three stream fixtures of mission specification 7.5 (abort with
[DONE]; error followed by malformed data; empty output with terminal markers)
and the protocol edge cases of 7.3.
"""

from __future__ import annotations

import json

import pytest

from failure_runner.sse import (
    SseParser,
    Terminal,
    before_stream_outcome,
    classify_bytes,
    iter_chunks,
    outcome_category,
)


def chunk(content: str | None = None, finish: str | None = None, index: int = 0, tool_calls: list | None = None) -> str:
    delta: dict = {}
    if content is not None:
        delta["content"] = content
    if tool_calls is not None:
        delta["tool_calls"] = tool_calls
    return "data: " + json.dumps({"choices": [{"index": index, "delta": delta, "finish_reason": finish}]}) + "\n\n"


DONE = "data: [DONE]\n\n"
ERROR = 'data: {"error": {"message": "KV load failed", "type": "InternalServerError", "param": null, "code": 500}}\n\n'


def classify(text: str, **kwargs):
    return classify_bytes([text.encode()], **kwargs)


def test_normal_stop():
    out = classify(chunk("Hello") + chunk(" world", "stop") + DONE)
    assert out.terminal is Terminal.COMPLETE_STOP and out.success
    assert out.done_markers == 1 and out.content_chars == 11


def test_length_is_complete():
    assert classify(chunk("abc") + chunk("d", "length") + DONE).terminal is Terminal.COMPLETE_LENGTH


def test_abort_with_done_is_not_success():
    """Fixture: abort with [DONE]. Part 11 counted it complete."""
    out = classify(chunk("partial") + chunk(None, "abort") + DONE)
    assert out.terminal is Terminal.ABORTED and not out.success


def test_error_finish_reason():
    assert classify(chunk("x") + chunk(None, "error") + DONE).terminal is Terminal.ERROR_FINISH


def test_vllm_error_event_then_done_is_error():
    out = classify(chunk("x") + ERROR + DONE)
    assert out.terminal is Terminal.ERROR_EVENT
    assert out.error_type == "InternalServerError" and out.error_code == 500


def test_error_then_malformed_keeps_the_first_classification():
    """Fixture: error followed by malformed data. Part 11 reported 'truncated'."""
    out = classify(ERROR + "data: {not json\n\n" + DONE)
    assert out.terminal is Terminal.ERROR_EVENT
    assert "malformed JSON in data field" in out.secondary


def test_empty_output_with_terminal_markers_is_not_success():
    """Fixture: empty output with terminal markers. Part 11 counted it complete."""
    out = classify(chunk(None, "stop") + DONE)
    assert out.terminal is Terminal.EMPTY_OUTPUT and not out.success


def test_missing_done_is_truncated():
    assert classify(chunk("a") + chunk("b", "stop")).terminal is Terminal.TRUNCATED


def test_eof_in_the_middle_of_a_frame_is_truncated():
    assert classify(chunk("a") + 'data: {"choices": [{"index": 0, "del').terminal is Terminal.TRUNCATED


def test_duplicate_done_is_invalid_protocol():
    assert classify(chunk("a", "stop") + DONE + DONE).terminal is Terminal.INVALID_PROTOCOL


def test_data_after_done_is_invalid_protocol():
    assert classify(chunk("a", "stop") + DONE + chunk("late")).terminal is Terminal.INVALID_PROTOCOL


def test_done_without_finish_reason_is_incomplete():
    assert classify(chunk("a") + DONE).terminal is Terminal.INCOMPLETE


def test_every_expected_choice_must_terminate():
    text = chunk("a", "stop", index=0) + chunk("b", index=1) + DONE
    assert classify(text, expected_choices=2).terminal is Terminal.INCOMPLETE
    text = chunk("a", "stop", index=0) + chunk("b", "stop", index=1) + DONE
    assert classify(text, expected_choices=2).terminal is Terminal.COMPLETE_STOP


def test_unexpected_choice_index_is_invalid():
    assert classify(chunk("a", "stop", index=3) + DONE).terminal is Terminal.INVALID_PROTOCOL


def test_content_after_finish_reason_is_invalid():
    assert classify(chunk("a", "stop") + chunk("more") + DONE).terminal is Terminal.INVALID_PROTOCOL


def test_tool_calls_need_workload_policy():
    text = chunk(tool_calls=[{"index": 0, "function": {"name": "lookup"}}]) + chunk(None, "tool_calls") + DONE
    assert classify(text).terminal is Terminal.TOOL_CALLS_NOT_ALLOWED
    assert classify(text, tool_calls_allowed=True).terminal is Terminal.COMPLETE_TOOL_CALLS


def test_unknown_finish_reason_is_unexpected():
    assert classify(chunk("a", "repetition") + DONE).terminal is Terminal.UNEXPECTED_FINISH
    assert classify(chunk("a", "cache_threshold") + DONE).terminal is Terminal.UNEXPECTED_FINISH


def test_transport_error_mid_stream_is_truncated():
    out = classify_bytes([chunk("a").encode()], ending="transport_error")
    assert out.terminal is Terminal.TRUNCATED


def test_timeout_mid_stream():
    assert classify_bytes([chunk("a").encode()], ending="timeout").terminal is Terminal.TIMEOUT_MID_STREAM


def test_error_then_reset_keeps_error():
    out = classify_bytes([ERROR.encode()], ending="transport_error")
    assert out.terminal is Terminal.ERROR_EVENT
    assert any("truncated" in note for note in out.secondary)


def test_before_stream_failures_are_categorized():
    assert outcome_category(before_stream_outcome(http_status=503, kind="http").terminal) == "failed_before_stream"
    assert before_stream_outcome(http_status=None, kind="connection").terminal is Terminal.CONNECTION_ERROR
    assert before_stream_outcome(http_status=None, kind="timeout").terminal is Terminal.TIMEOUT_BEFORE_HEADERS


@pytest.mark.parametrize("size", [1, 2, 3, 7, 64])
def test_partial_frames_at_any_split(size):
    text = (chunk("Hel") + chunk("lo", "stop") + DONE).replace("\n", "\r\n")
    out = classify_bytes(iter_chunks(text.encode(), size))
    assert out.terminal is Terminal.COMPLETE_STOP and out.content_chars == 5


def test_multiline_data_and_comments():
    parser = SseParser()
    events = parser.feed(b": keep-alive\ndata: {\"a\":\ndata: 1}\n\n")
    assert len(events) == 1 and json.loads(events[0].data) == {"a": 1}


def test_cr_line_endings_split_across_chunks():
    parser = SseParser()
    assert parser.feed(b"data: x\r") == []
    events = parser.feed(b"\n\r\n")
    assert [e.data for e in events] == ["x"]


def test_invalid_utf8_is_invalid_protocol():
    out = classify_bytes([b"data: \xff\xfe\n\n", DONE.encode()])
    assert out.terminal is Terminal.INVALID_PROTOCOL


def test_evidence_holds_no_generated_text():
    out = classify(chunk("confidential ticket text", "stop") + DONE)
    assert "confidential" not in json.dumps(out.to_record())
