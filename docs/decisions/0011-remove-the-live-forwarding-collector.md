# ADR 0011: Remove the live-forwarding collector

- Status: Accepted
- Recorded: 2026-11-29, against commit `66a7260`

## Decision

The accelerator no longer ships a live-forwarding collector. `compose.azure.yaml` and `otel-collector-config/collector.azure.yaml` are removed. Local development tests the store-and-forward path instead: `compose.full.yaml` runs the local collector and a local replay collector side by side, and the replay collector exports to the Application Insights resource that `infra/03-development` deploys. This supersedes [ADR 0009](0009-keep-live-forwarding-without-durable-buffering.md).

## Context

ADR 0009 kept live forwarding as a test route for connected developer machines and exempted it from the durable-queue hardening of [ADR 0007](0007-persist-the-replay-export-queue.md). It also recorded that results from live forwarding do not show how the store-and-forward path behaves. The accelerator's delivery path is store and forward ([ADR 0001](0001-store-and-forward-with-collector-file-components.md)), so a development route that bypasses it tests the wrong thing.

## Decision details

- Removed: `compose.azure.yaml` and `otel-collector-config/collector.azure.yaml`.
- Development path: `compose.full.yaml`, with `otel-collector-config/collector.yaml` writing to `./file-exporter` and `otel-collector-config/collector.intake.yaml` replaying from `./inbox`, authenticated with a service principal through `azure_auth`. The [setup guide](../user-guide.md#development-deployment) describes it.

## Consequences

- There is no route that forwards OTLP from a local machine to Azure Monitor without writing files first.
- Every local test that reaches Azure Monitor exercises the replay receiver, its checkpoints and the durable export queue.
- Testing locally needs a service principal with Monitoring Metrics Publisher on the development DCR, plus the `inbox` and `collector-state` directories.

## Alternatives considered

Keeping live forwarding as in ADR 0009 was rejected because it is not the path the accelerator depends on, and maintaining it adds a configuration that the documentation has to explain and the tests do not cover.

## Evidence

- `compose.full.yaml`: the `collector-local` and `collector-cloud` services and their mounts.
- `otel-collector-config/collector.intake.yaml`: the `otlp_json_file` receiver on `/inbox/traces-*.jsonl` and the service principal `azure_auth` extension.
- ADR 0009, Consequences: live forwarding does not show how the store-and-forward path behaves.
