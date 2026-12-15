# Lab experiments of 15 December 2026, B1 CPU lab

Investigations of two observations from the security runs, kept apart from the cases.

## Request body size (F58)

`bodies-default-buffer.json`: contract-review requests through the gateway with Part 9's ClientTrafficPolicies as first written. 31 KiB was served; 32 KiB and more got 413 "Payload Too Large" from Envoy, whose default connection buffer of 32 KiB the processor's buffered body mode runs into. The processor itself allows 4 MiB.

`bodies-4mi-buffer.json`: the same after adding `connection.bufferLimit: 4Mi` to both ClientTrafficPolicies (now in manifests/09-security/20-client-traffic-policies.yaml). Everything up to 4095 KiB was served; 4097 KiB and 5 MiB got 413 with the processor's own `body_too_large` error.

## Requests that match no route (F57)

`envoy-filter-layout.json` summarizes the proxy's configuration (filter names and enabled state only). On both listeners the Endpoint Picker's ext_proc filter is enabled at the listener, while authentication, authorization, rate limiting and tenant-salt are switched on per route, and the recorder route disables the picker. A request that matches no route, or no virtual host, therefore passes through the picker with no credential check. Envoy AI Gateway v1.1.0 inserts the filter this way (`internal/extensionserver/post_translate_modify.go`, `patchListenerWithInferencePoolFilters` and `patchVirtualHostWithInferencePool`, commit c217da8a539570ba3f6014a60c2687c29a945f1f); the code of Agent Router v1.3.0 (commit d63bb19f04ff775d251b8a2ad2c1fa7840c4f634) builds and inserts it the same way. The runs' `unrouted.json` records the requests themselves.
