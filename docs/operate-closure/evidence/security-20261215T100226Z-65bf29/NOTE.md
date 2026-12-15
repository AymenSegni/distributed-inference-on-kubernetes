# Run on the Part 9 manifests as first written

This run used `manifests/09-security/20-client-traffic-policies.yaml` before `connection.bufferLimit: 4Mi` was added, so its `bodies.json` shows Envoy's 32 KiB default answering 413. Run 20261215T101307Z-05468d repeats every case on the corrected manifests.

Two harness defects affected this run's files, not its observations. Its own manifest step stopped on an environment-capture error, so `environment.yaml` has no lab-built image IDs and this MANIFEST.sha256 was written after the run, on 15 December 2026, together with this note. Its recorder port-forward outlived the run, so `port-forward-recorder.log` also holds connection lines from later runs. Both defects are fixed in tests/security/lab/run.sh.
