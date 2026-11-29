# ADR 0001: Store and forward traces with the collector's file exporter and file receiver

- Status: Accepted
- Recorded: 2026-11-28, against commit `ebb9344`

## Decision

The solution accelerator moves traces from the disconnected site to Azure as files, using only standard OpenTelemetry Collector components. At the site, a local collector writes the traces it receives to OTLP JSON Lines files with the `file` exporter. In Azure, a second collector reads those files with the `otlp_json_file` receiver and exports the traces to Azure Monitor. Both collectors run the `otel/opentelemetry-collector-contrib:0.165.0` image. The unit of transfer is one closed, rotated file.

## Context

The agents run where there is no standing Internet access, so they cannot export to a cloud collector or a cloud OTLP endpoint. Connectivity is occasional, and a site may already have its own channel for moving files out. The design needs a durable local store and a transfer format that any file channel can carry.

The guiding principle of the accelerator is to combine existing tools instead of writing new ones. A file is the interface that the collector already supports at both ends.

## Decision details

The local collector receives OTLP/gRPC on port 4317 and writes `traces-demo-agent.jsonl` in JSON format. It rotates the file at 1 MB and keeps at most 100 rotated backups (`otel-collector-config/collector.yaml:13-20`). A rotated backup is named `traces-demo-agent-<timestamp>-size.jsonl` and is never written again, which makes it safe to transfer.

1 MB was chosen as a small size that rotates often enough to demonstrate the end-to-end flow. The `file` exporter can write larger files, and sites with high trace volume or long offline periods may need larger limits.

The Azure collector reads `traces-*.jsonl` from its file share, polls every 10 seconds, starts at the beginning of each new file and keeps its read position in `file_storage` (`otel-collector-config/collector.aca.yaml:1-18`). ADR 0002 covers where that collector runs and ADR 0003 covers the share.

Only the traces pipeline is enabled. Metrics and logs can be collected and exported in the same way, but the solution accelerator focuses on traces since they provide the most insight.

## Consequences

- Agents and frameworks need no changes: they export standard OTLP to a local endpoint.
- Neither side contains custom ingestion code; the behavior is set by collector configuration.
- Any channel that can move a file can carry the traces, including a site's existing file exchange.
- Traces reach Azure only after their file has rotated. The file that the local collector is still writing is never transferred, so the delay before transfer depends on how fast 1 MB of traces accumulates.
- Local retention is bounded. With `max_backups: 100`, the exporter deletes the oldest backup once more than 100 exist, so roughly the oldest traces beyond 100 MB are lost if they have not been transferred by then. Sites with long offline periods or high trace volume need larger limits.
- Metrics and logs are not carried. Adding them needs new pipelines and exporters at both ends.

## Alternatives considered

A custom uploader or ingestion service was rejected because it would add code to maintain where collector components already exist.

## Evidence

- `otel-collector-config/collector.yaml`: local receiver, `file/traces` exporter, rotation limits.
- `otel-collector-config/collector.aca.yaml`: `otlp_json_file` receiver and `file_storage/receiver` extension.
- `otel-collector-config/collector.intake.yaml`: the same replay pattern for local testing, reading `/inbox/traces-*.jsonl`.
- `compose.yaml`, `infra/modules/collector.bicep:11`: collector image version.
