"""The real HTTP load client against a loopback server (no external network)."""

from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from failure_runner.clock import SystemClock
from failure_runner.load import HttpLoadGenerator, LoadProfile, RequestRecord, Target, stream_request

PROFILE = LoadProfile(id="t", kind="functional-fast", rate_rps=20, max_tokens=4, request_timeout_s=3, max_concurrency=8,
                      ttft_bound_s=2, total_bound_s=3)

NORMAL = (b'data: {"choices":[{"index":0,"delta":{"content":"hi"},"finish_reason":null}]}\n\n'
          b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"length"}]}\n\ndata: [DONE]\n\n')


class Handler(BaseHTTPRequestHandler):
    mode = "normal"
    seen_auth: list[str | None] = []

    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        Handler.seen_auth.append(self.headers.get("Authorization"))
        if self.mode == "reject":
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("x-inference-pod", "support-assistant-kserve-abc")
        if self.mode == "cut":
            self.end_headers()
            self.wfile.write(NORMAL[:60])
            self.wfile.flush()
            self.connection.shutdown(2)
            return
        if self.mode == "hang":
            self.end_headers()
            self.wfile.write(NORMAL[:60])
            self.wfile.flush()
            time.sleep(5)
            return
        self.send_header("Content-Length", str(len(NORMAL)))
        self.end_headers()
        self.wfile.write(NORMAL)

    def log_message(self, *args):  # noqa: D401
        return


@pytest.fixture
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()


def one(server, mode: str, token: str | None = None) -> RequestRecord:
    Handler.mode = mode
    clock = SystemClock()
    target = Target(f"http://127.0.0.1:{server.server_address[1]}", "/v1/chat/completions", "support-assistant", token)
    record = RequestRecord(seq=0, request_id="fr-test", profile="t", submitted_utc="2026-12-14T12:00:00Z", submitted_s=clock.monotonic())
    stream_request(target, PROFILE, record, clock)
    return record


def test_normal_stream(server):
    record = one(server, "normal")
    assert record.terminal == "complete_length" and record.success
    assert record.served_by == "support-assistant-kserve-abc" and record.first_data_s is not None


def test_rejection_before_stream(server):
    record = one(server, "reject")
    assert record.terminal == "http_error" and record.http_status == 500 and record.category == "failed_before_stream"


def test_cut_stream_is_truncated(server):
    record = one(server, "cut")
    assert record.terminal == "truncated" and not record.success


def test_hung_stream_times_out_within_the_bound(server):
    start = time.monotonic()
    record = one(server, "hang")
    assert record.terminal == "timeout_mid_stream" and time.monotonic() - start < PROFILE.request_timeout_s + 2


def test_connection_refused():
    sock_srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = sock_srv.server_address[1]
    sock_srv.server_close()
    clock = SystemClock()
    record = RequestRecord(seq=0, request_id="x", profile="t", submitted_utc="z", submitted_s=clock.monotonic())
    stream_request(Target(f"http://127.0.0.1:{port}", "/x", "m"), PROFILE, record, clock)
    assert record.terminal == "connection_error"


def test_token_is_sent_and_never_recorded(server):
    record = one(server, "normal", token="synthetic-test-token")
    assert Handler.seen_auth[-1] == "Bearer synthetic-test-token"
    assert "synthetic-test-token" not in str(record.to_json())
    assert Target("http://127.0.0.1:1", "/x", "m", "synthetic-test-token").describe()["authenticated"] is True


def test_generator_issues_at_rate_and_stops(server):
    Handler.mode = "normal"
    clock = SystemClock()
    target = Target(f"http://127.0.0.1:{server.server_address[1]}", "/v1/chat/completions", "m")
    load = HttpLoadGenerator(target, PROFILE, clock)
    load.start()
    time.sleep(0.6)
    assert load.alive()
    assert load.stop(5)
    records = load.snapshot()
    assert 5 <= len(records) <= 16 and all(r.finished for r in records)
    assert len({r.request_id for r in records}) == len(records)
