# ADR 0008: Add a liveness probe to the replay collector

- Status: Accepted
- Recorded: 2026-11-29, against commit `3e7ccdd`

## Decision

The Azure Container Apps replay collector enables the `health_check` extension on port 13133, and the container app defines a liveness probe against it. The probe restarts a collector that has exited, hung or lost its health endpoint. It does not detect lost or rejected exports. The collector still has no ingress. This record adds to [ADR 0002](0002-host-replay-collector-in-container-apps.md), which it does not supersede: it corrects one argument in that record's App Service alternative.

## Context

ADR 0002 hosts the replay collector as one always-on replica with no ingress, and defines no health check or probe. Without a probe, a collector whose process hangs but does not exit is not restarted, and nobody notices. [ADR 0007](0007-persist-the-replay-export-queue.md) adds state that the collector has to keep serving, which makes an unnoticed stall more costly.

ADR 0002 rejected Azure App Service partly because the replay collector "would need its `health_check` extension enabled and exposed only to satisfy that check." With this decision the extension is enabled anyway, so that part of the argument no longer holds. The rest of the App Service rejection still stands: App Service waits for the container to answer HTTP on a port it exposes, and bills per App Service plan. Container Apps probes the container's own address and needs no ingress for it.

## Decision details

| Setting | Value | Defined in |
| --- | --- | --- |
| `health_check.endpoint` | `0.0.0.0:13133` | `otel-collector-config/collector.aca.yaml` |
| Probe type and target | Liveness, HTTP `GET /` on port 13133 | `infra/modules/collector.bicep` |
| Initial delay, period, timeout | 10 s, 10 s, 3 s | `infra/modules/collector.bicep` |
| Failure threshold | 3 failed polls restart the container | `infra/modules/collector.bicep` |

The extension binds to all addresses because the platform probes the container's IP address, not its loopback interface. Without ingress, the port is not reachable from outside the Container Apps environment.

The extension runs in its default, legacy mode. In the pinned Collector v0.165.0 that mode reports healthy from the moment the collector is ready until shutdown, and ignores the status of individual components. The `extension.healthcheck.useComponentStatus` feature gate stays disabled: in a local test against v0.165.0 with the gate enabled, the exporter and receiver kept reporting OK through backend outages, permanent rejections and a full state volume, so the gate adds no signal for this pipeline.

## Consequences

- A collector that exits, hangs, or loses its health endpoint is restarted without manual intervention.
- Failed or rejected exports, storage write errors and the post-compaction reopen failure (ADR 0005) are not detected. A collector in one of these states keeps passing the probe while it loses records. Detecting them needs the collector's logs and internal metrics (ADR 0007).
- Restarts are safe for queued data, because the export queue and checkpoints persist (ADR 0007). A restart during compaction can leave scratch files (ADR 0005).
- The probe's port and path must match the `health_check` endpoint. A test asserts that they do, so a change to one without the other fails the test suite.
- If a later collector version reports recoverable exporter errors to the health check, counting them in the liveness signal would restart the collector during every long backend outage, although it is correctly retrying from its durable queue. Before upgrading, check how the extension reports component errors.
- The local collector configurations also enable `health_check`, but the Compose files define no `healthcheck` for it. Compose restarts the local collectors only when they exit (`restart: unless-stopped`), and only in `compose.yaml` and `compose.full.yaml`.

## Alternatives considered

Running without a probe keeps ADR 0002's original setup, where only a process exit triggers a restart. It was replaced because a hung collector would stay down without being noticed.

Enabling the `extension.healthcheck.useComponentStatus` feature gate, with recoverable or permanent errors counted as unhealthy, was tested locally and rejected for v0.165.0. The components in this pipeline do not report the errors that matter, so the gate changes nothing. Counting recoverable errors would also turn backend outages into restart loops if a later version starts reporting them.

A readiness or startup probe was not evaluated. Without ingress, no traffic is routed to the collector, so readiness has nothing to gate.

## Evidence

- `otel-collector-config/collector.aca.yaml:36-37, 65`: the `health_check` endpoint and its place in the enabled extensions.
- `infra/modules/collector.bicep:118-131`: the liveness probe.
- `tests/test_infra_naming.py:440-449`: the probe matches the `health_check` port and path, and `health_check` is enabled.
- [Setup guide, liveness probe paragraph](../user-guide.md): what the probe detects and misses, and the note on collector upgrades.
- [Health Check extension README at v0.165.0](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.165.0/extension/healthcheckextension/README.md): legacy and component-status behavior, and the feature gate.
- [Health Check extension implementation at v0.165.0](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.165.0/extension/healthcheckextension/healthcheckextension.go): `Ready` and `NotReady` set the reported state; component status is not consulted in legacy mode.
- ADR 0002, "Alternatives considered": the App Service argument this record corrects.
