# The picker patch, 15 December 2026, B1 CPU lab

Tests of an EnvoyPatchPolicy that keeps the Endpoint Picker off requests that match no route (F57). The case run with the patch applied is [security-20261215T115122Z-25c8a2](../security-20261215T115122Z-25c8a2/): eight of nine cases pass, the route allowlist included.

## Test A: disable the existing filter

`test-a-status.json` and `test-a-envoy-gateway-log.txt`: a patch that only sets `disabled` on the picker's filter is accepted but not programmed ("No jsonPointers were found"). Envoy Gateway v1.8.1 applies EnvoyPatchPolicy before the extension hook in which Envoy AI Gateway adds the filter (`internal/xds/translator/translator.go`, lines 161 and 169), so the filter does not exist yet when the patch runs.

## Test B: insert it disabled, enable it per route

[manifests/09-security/45-endpoint-picker-per-route.yaml](../../../../manifests/09-security/45-endpoint-picker-per-route.yaml) inserts a filter of the same name, disabled, and enables it on the inference route only. Envoy AI Gateway finds it and adds no other.

- `filter-layout-with-patch.json`: one picker filter per listener, disabled at the listener, enabled on both inference routes; the recorder route keeps the AI Gateway's own override. The inserted filter's configuration was compared with the one the AI Gateway generates before the patch: identical apart from `disabled`.
- `picker-calls.jsonl`: gRPC requests to the picker's cluster (Envoy's `upstream_rq_total`) per batch of five requests, without and with the patch. Unrouted requests: 400 from the picker and five picker requests without it; 404 and none with it. Requests to the inference route with a token: 200 and five picker requests either way. Requests to the inference route without a credential: 401 and five picker requests either way. Authentication refuses them before the picker's request phase, so those streams carry only the 401 response; that residual is the same with and without the patch.
