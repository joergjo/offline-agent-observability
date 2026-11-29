# ADR 0009: Keep the live-forwarding collector without durable buffering

- Status: Superseded by ADR 0011
- Recorded: 2026-11-29, against commit `6aa81f1`

## Decision

The live-forwarding collector (`compose.azure.yaml` with `otel-collector-config/collector.azure.yaml`) keeps its in-memory `batch` processor and the exporter's default in-memory queue and retry. It gets no memory limiter, persistent queue or unlimited retry. Live forwarding is a test route for connected machines, not part of the store-and-forward path, so losing data in it is acceptable. The hardening in [ADR 0007](0007-persist-the-replay-export-queue.md) applies only to the replay collectors.

## Context

The accelerator's delivery path is store and forward ([ADR 0001](0001-store-and-forward-with-collector-file-components.md)): traces are written to files at the site and replayed later by a collector in Azure. ADR 0007 makes that replay durable because the files are the only copy and the backend may be unreachable for a long time.

Live forwarding is an alternative for a developer machine that is online. It receives OTLP/gRPC on port 4317 and forwards traces, metrics and logs directly to Azure Monitor, authenticating with a service principal through `azure_auth`. It writes no files, so nothing replays what it loses, but the agents sending to it are expected to be run again for a test rather than relied on for a record.

## Decision details

`otel-collector-config/collector.azure.yaml` stays as it is:

- The `batch` processor in each of the traces, metrics and logs pipelines.
- `otlp_http/azuremonitor` without `retry_on_failure` or `sending_queue` settings, so the exporter uses its defaults: an in-memory queue and a retry that gives up after a finite time.
- No `memory_limiter` and no `file_storage` extension. `compose.azure.yaml` mounts no state volume.

## Consequences

- Telemetry buffered in memory is lost when the collector stops or crashes.
- A backend outage longer than the default retry window drops the affected batches.
- Without a memory limiter, a burst of telemetry can exhaust the container's memory and crash the collector.
- The route stays simple: no state directory to create, own or clean up, and no single-owner constraint on state.
- Results from live forwarding do not show how the store-and-forward path behaves. Use `compose.intake.yaml` or the Azure replay collector to test recovery and delivery.
- If a deployment starts relying on live forwarding as its delivery path, this decision no longer fits and the configuration needs the ADR 0007 treatment.

## Alternatives considered

Applying the ADR 0007 configuration (memory limiter, persistent queue on a state volume, unlimited retry, blocking on a full queue) to live forwarding would make it durable. It was rejected because live forwarding is not the path the accelerator depends on, and the change would add a state volume and its operating constraints to a test route.

## Evidence

- `otel-collector-config/collector.azure.yaml:1-45`: the OTLP receiver, `batch` processor, service principal authentication, exporter without queue or retry settings, and the three pipelines.
- `compose.azure.yaml:1-12`: the configuration mount and environment, with no state volume.
- `docs/architecture.md:37`: `compose.azure.yaml` forwards live OTLP instead of writing files.
- ADR 0007, Decision details: the replay-only scope of the durable queue.
