"""Reproduce the defects of the harness published in Part 11, then show the runner's answer.

The published `run-exercise.sh` and `stream_outcomes.py` are kept byte for
byte in tests/legacy/ (with a provenance header). These tests run them
against stubs for kubectl, curl, inference-perf and sleep, in a temporary
directory, offline. Each test asserts the *defective* behavior first, so a
future edit that silently "fixes" the fixture is caught, and then asserts what
the new runner does with the same situation.

Two of the fixtures concern rules Part 11 states in prose rather than code
(the CI gate "fails if any row says differs", and the stream assertion "no
more than the streams in flight on the killed pod"); those rules are
implemented literally here and labelled as such.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from failure_runner.lifecycle import decide_verdict
from failure_runner.model import EXIT_CODES, AssertionResult, AssertionStatus, CleanupStatus, Verdict
from failure_runner.prometheus import PrometheusClient, ReadingStatus
from failure_runner.sse import Terminal, classify_bytes

pytestmark = pytest.mark.legacy

LEGACY = Path(__file__).resolve().parent / "legacy"
SCRIPT = LEGACY / "run-exercise.sh.published"
STREAMS = LEGACY / "stream_outcomes.py.published"

if shutil.which("jq") is None or shutil.which("bash") is None:
    if os.environ.get("FAILURE_RUNNER_REQUIRE_LEGACY") == "1":
        raise RuntimeError("bash and jq are required for the legacy reproductions")
    pytest.skip("bash or jq not installed", allow_module_level=True)

STUBS = {
    "kubectl": r"""#!/usr/bin/env bash
echo "kubectl $*" >> "$STUB_LOG"
case "$*" in
  "config current-context") echo "${STUB_CONTEXT}" ;;
  get\ deploy*) echo "${STUB_IMAGE:-ghcr.io/llm-d/llm-d-inference-sim:v1.1.0}" ;;
  scale*) exit "${STUB_SCALE_RC:-0}" ;;
  wait*) exit "${STUB_WAIT_RC:-0}" ;;
  get\ endpoints*) echo "${STUB_ENDPOINTS:-}" ;;
  rollout*) exit "${STUB_ROLLOUT_RC:-0}" ;;
esac
""",
    "curl": r"""#!/usr/bin/env bash
echo "curl $*" >> "$STUB_LOG"
[ -n "${STUB_CURL_RC:-}" ] && exit "${STUB_CURL_RC}"
printf '%s' "${STUB_PROM_BODY}"
""",
    "inference-perf": r"""#!/usr/bin/env bash
echo "inference-perf $*" >> "$STUB_LOG"
for stage in 0 1 2; do
  var="STUB_STAGE${stage}"
  value="${!var:-0}"
  [ "$value" = "missing" ] && continue
  printf '{"failures": {"count": %s}}' "$value" > "results/current/stage_${stage}_lifecycle_metrics.json"
done
""",
    "sleep": "#!/usr/bin/env bash\nexit 0\n",
}

PICKER_EXERCISE = r"""
PICKER=deployment/support-assistant-kserve-router-scheduler
inject()  { kubectl scale "$PICKER" -n support --replicas=0; }
prove()   { kubectl wait --for=delete pod -n support \
              -l app.kubernetes.io/component=llminferenceservice-router-scheduler --timeout=90s
            [[ -z "$(kubectl get endpoints support-assistant-epp-service -n support \
              -o jsonpath='{.subsets[*].addresses[*].ip}')" ]]; }
restore() { echo restore >> "$STUB_LOG"; kubectl scale "$PICKER" -n support --replicas=1; }
recovered() { kubectl rollout status "$PICKER" -n support --timeout=5s >/dev/null 2>&1; }
assert()  { local during=$1 after=$2
            [[ "$during" -gt 0 && "$after" -eq 0 ]]; }
"""


def workspace(tmp_path: Path, exercise_body: str = PICKER_EXERCISE, **env: str) -> tuple[Path, dict[str, str]]:
    work = tmp_path / "work"
    (work / "exercises").mkdir(parents=True)
    (work / "exercises" / "picker-unavailable.sh").write_text(exercise_body)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in STUBS.items():
        path = bin_dir / name
        path.write_text(body)
        path.chmod(0o755)
    environment = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}", "STUB_LOG": str(tmp_path / "calls.log"), "STUB_CONTEXT": "kind-failure-tests",
        "STUB_STAGE0": "0", "STUB_STAGE1": "12", "STUB_STAGE2": "0", "HOME": str(tmp_path),
    }
    environment.update(env)
    return work, environment


def run_published(work: Path, env: dict[str, str], timeout: float = 20) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(SCRIPT), "picker-unavailable", "kind-failure-tests", "ci"], cwd=work, env=env,
                          capture_output=True, text=True, timeout=timeout)


def csv_rows(work: Path) -> list[str]:
    path = work / "failure-exercises.csv"
    return path.read_text().splitlines() if path.exists() else []


def calls(tmp_path: Path) -> str:
    path = tmp_path / "calls.log"
    return path.read_text() if path.exists() else ""


def test_published_script_happy_path_writes_match(tmp_path):
    work, env = workspace(tmp_path)
    proc = run_published(work, env)
    assert proc.returncode == 0, proc.stderr
    assert csv_rows(work)[-1].split(",")[7] == "match"


def test_failing_assertion_exits_zero(tmp_path):
    """Defect: a failed assertion writes 'differs' and exits 0."""
    work, env = workspace(tmp_path, STUB_STAGE1="0")  # FailOpen: no failures while the picker is gone
    proc = run_published(work, env)
    assert proc.returncode == 0
    assert csv_rows(work)[-1].split(",")[7] == "differs"
    # The runner: a FAIL is exit 1.
    verdict, _ = decide_verdict(not_run=None, skipped=None, errors=[], inconclusive=[],
                                assertions=[AssertionResult("A2", "r", AssertionStatus.FAIL, 0, 12)], cleanup=CleanupStatus.VERIFIED)
    assert EXIT_CODES[verdict] == 1


def test_broken_baseline_still_gives_match(tmp_path):
    """Defect: the baseline stage is never read; a service failing from the start yields 'match'."""
    work, env = workspace(tmp_path, STUB_STAGE0="240")
    proc = run_published(work, env)
    assert proc.returncode == 0 and csv_rows(work)[-1].split(",")[7] == "match"
    work2, env2 = workspace(tmp_path / "b", STUB_STAGE0="missing")
    proc2 = run_published(work2, env2)
    assert proc2.returncode == 0 and csv_rows(work2)[-1].split(",")[7] == "match"
    # The runner never injects without a qualified baseline: see test_lifecycle.test_baseline_with_too_few_successes_is_inconclusive.


def test_intermediate_proof_failure_is_masked(tmp_path):
    """Defect: `kubectl wait` fails inside prove(), but only the last command's status counts."""
    work, env = workspace(tmp_path, STUB_WAIT_RC="1")
    proc = run_published(work, env)
    assert "kubectl wait" in calls(tmp_path)
    assert proc.returncode == 0 and csv_rows(work)[-1].split(",")[7] == "match"


def test_failure_in_during_loses_the_row(tmp_path):
    """Defect: set -e ends the script inside the fault window; no row, no record."""
    body = PICKER_EXERCISE + "during() { return 1; }\n"
    work, env = workspace(tmp_path, body)
    proc = run_published(work, env)
    assert proc.returncode != 0
    assert csv_rows(work) == []
    assert calls(tmp_path).count("restore") == 1  # the EXIT trap restored, but nothing records it


def test_missing_metric_reads_as_zero(tmp_path):
    """Defect: promq's `// "0"` makes an empty result, an API error and a real zero identical."""
    promq = next(line for line in SCRIPT.read_text().splitlines() if line.startswith("promq()"))
    follow = SCRIPT.read_text().splitlines()
    promq = "\n".join(follow[follow.index(promq):follow.index(promq) + 2])
    _, env = workspace(tmp_path)
    outputs = {}
    bodies = {
        "real_zero": '{"status":"success","data":{"resultType":"vector","result":[{"metric":{},"value":[1,"0"]}]}}',
        "empty": '{"status":"success","data":{"resultType":"vector","result":[]}}',
        "api_error": '{"status":"error","errorType":"bad_data","error":"parse error"}',
    }
    for name, body in bodies.items():
        script = f'PROM=http://localhost:9090\n{promq}\npromq "sum(x)"\n'
        proc = subprocess.run(["bash", "-c", script], env={**env, "STUB_PROM_BODY": body}, capture_output=True, text=True, timeout=10)
        outputs[name] = proc.stdout.strip()
    assert outputs == {"real_zero": "0", "empty": "0", "api_error": "0"}

    def transport_for(body):
        return lambda url, timeout: (400 if "error" in body else 200, body.encode())

    statuses = {name: PrometheusClient("http://127.0.0.1:9090", transport=transport_for(b)).query("sum(x)").status for name, b in bodies.items()}
    assert statuses == {"real_zero": ReadingStatus.OK, "empty": ReadingStatus.EMPTY, "api_error": ReadingStatus.API_ERROR}


def test_early_load_exit_gives_match(tmp_path):
    """Defect: a load generator that sent nothing in the fault and recovery stages yields zero failures."""
    body = PICKER_EXERCISE.replace('[[ "$during" -gt 0 && "$after" -eq 0 ]]; }', '[[ "$during" -eq 0 && "$after" -eq 0 ]]; }')
    work, env = workspace(tmp_path, body, STUB_STAGE1="0", STUB_STAGE2="0")
    proc = run_published(work, env)
    assert proc.returncode == 0 and csv_rows(work)[-1].split(",")[7] == "match"
    # The runner: see test_lifecycle.test_early_load_exit_is_inconclusive.


def test_failed_restoration_leaves_no_record(tmp_path):
    """Defect: restore fails, set -e exits, the trap retries once, and nothing records the dirty cluster."""
    work, env = workspace(tmp_path, STUB_SCALE_RC="0")
    body = PICKER_EXERCISE.replace("restore() { echo restore >> \"$STUB_LOG\"; kubectl scale \"$PICKER\" -n support --replicas=1; }",
                                   "restore() { echo restore >> \"$STUB_LOG\"; return 1; }")
    (work / "exercises" / "picker-unavailable.sh").write_text(body)
    proc = run_published(work, env)
    assert proc.returncode != 0
    assert csv_rows(work) == []
    assert calls(tmp_path).count("restore") == 2


def test_recovery_wait_is_unbounded(tmp_path):
    """Defect: `until recovered; do sleep 5; done` never ends when recovery never comes."""
    work, env = workspace(tmp_path, STUB_ROLLOUT_RC="1")
    with pytest.raises(subprocess.TimeoutExpired):
        run_published(work, env, timeout=3)


def test_context_name_alone_authorizes_a_mutation(tmp_path):
    """Defect: any cluster whose kubeconfig context carries the expected name is accepted."""
    work, env = workspace(tmp_path, STUB_CLUSTER_ID="production-cluster")
    run_published(work, env)
    assert "kubectl scale deployment/support-assistant-kserve-router-scheduler -n support --replicas=0" in calls(tmp_path)
    # The runner: see test_lifecycle.test_mismatched_sandbox_refuses_before_any_mutation.


def test_stack_column_is_hard_coded(tmp_path):
    """Defect: the stack column states versions the script never checked (stale composition goes unnoticed)."""
    work, env = workspace(tmp_path, STUB_IMAGE="ghcr.io/example/unrelated:v9")
    run_published(work, env)
    row = csv_rows(work)[-1]
    assert "kserve=v0.21.0 router=v0.10.0 aigw=v1.1.0" in row and "unrelated:v9" in row


def legacy_ci_gate(csv_text: str) -> bool:
    """Part 11, prose: 'The job fails if any row says differs.' Implemented literally."""
    return not any(",differs," in line for line in csv_text.splitlines())


def test_missing_and_duplicate_rows_pass_the_published_gate():
    """Defect: missing, duplicated and empty results all pass the published CI rule."""
    row = "2026-12-14,picker-unavailable,ci,2026-12-14T12:00:00Z,12,0,30,match,\"stack\""
    assert legacy_ci_gate("")
    assert legacy_ci_gate(row + "\n" + row)
    # The runner: see test_aggregate (missing -> HOLD, duplicate -> ERROR, empty plan -> ERROR).


SSE_BODIES = {
    "abort_with_done": b'data: {"choices":[{"index":0,"delta":{"content":"par"},"finish_reason":null}]}\n\n'
                       b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"abort"}]}\n\ndata: [DONE]\n\n',
    "error_then_malformed": b'data: {"error":{"message":"m","type":"InternalServerError","param":null,"code":500}}\n\n'
                            b'data: {not json\n\ndata: [DONE]\n\n',
    "empty_with_markers": b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n',
}


class _Handler(BaseHTTPRequestHandler):
    body = b""

    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *args):  # noqa: D401
        return


def serve(body: bytes) -> tuple[ThreadingHTTPServer, str]:
    handler = type("H", (_Handler,), {"body": body})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/v1/chat/completions"


@pytest.mark.parametrize("name,published,ours", [
    ("abort_with_done", "complete", Terminal.ABORTED),
    ("error_then_malformed", "truncated", Terminal.ERROR_EVENT),
    ("empty_with_markers", "complete", Terminal.EMPTY_OUTPUT),
])
def test_published_stream_classifier_defects(name, published, ours):
    """Defects: abort with [DONE] and empty output count as complete; an error followed by malformed data becomes 'truncated'."""
    server, url = serve(SSE_BODIES[name])
    try:
        proc = subprocess.run([sys.executable, "-I", str(STREAMS), url, "support-assistant", "4"], capture_output=True, text=True, timeout=30)
    finally:
        server.shutdown()
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == {published: 4}
    assert classify_bytes([SSE_BODIES[name]]).terminal is ours


def test_published_stream_output_cannot_tie_failures_to_a_victim():
    """Defect: the output is counts only, so 'no more than the streams in flight on the killed pod' passes with zero streams on it."""
    counts = Counter({"complete": 64})
    in_flight_on_victim = 0
    assert sum(v for k, v in counts.items() if k != "complete") <= in_flight_on_victim
    # The runner: stream-interrupted picks the victim from in-flight streams and is INCONCLUSIVE without one.


def test_loopback_only():
    with pytest.raises(AssertionError):
        socket.create_connection(("192.0.2.1", 9), timeout=0.1)
    assert Verdict.PASS.value == "PASS"
