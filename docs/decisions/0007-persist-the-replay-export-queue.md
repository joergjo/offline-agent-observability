# ADR 0007: Persist the replay export queue and accept at-least-once delivery

- Status: Accepted
- Recorded: 2026-11-29, against commit `fd7f2ed`

## Decision

Both replay collectors keep pending exports in a persistent, file-backed sending queue on the same writable mount as the receiver checkpoints. They retry transient export failures without a time limit, stop reading input while the queue is full, and bound memory with a `memory_limiter` processor. Delivery to Azure Monitor is at least once: a restart can send records again, and the known loss paths listed under Consequences remain.

## Context

Store and forward ([ADR 0001](0001-store-and-forward-with-collector-file-components.md)) exists because the backend is not always reachable, so the replay collector has to survive long backend outages and restarts without dropping the traces it has already read. Before this decision, the replay pipeline used the in-memory `batch` processor and the exporter's default queue and retry settings (`git show 394c366^:config/collector.aca.yaml`). Records the receiver had read but not yet exported were held only in memory and were lost when the process stopped.

The receiver's checkpoints do not close that gap. In the pinned Collector v0.165.0, the OTLP JSON File Receiver records parsing and downstream errors but returns success to the file reader, so its saved offset moves past a record whether or not the record reached the backend ([`file.go` at v0.165.0](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.165.0/receiver/otlpjsonfilereceiver/file.go), as cited in the [setup guide](../user-guide.md#durable-replay-export-queue)). Whatever the receiver hands on has to be made durable after the receiver.

The Azure collector runs as one replica with 0.5 GiB of memory ([ADR 0002](0002-host-replay-collector-in-container-apps.md)), and its only writable storage is the `replay` Azure Files share ([ADR 0003](0003-azure-files-share-for-trace-handover.md)).

## Decision details

`otel-collector-config/collector.aca.yaml` and `otel-collector-config/collector.intake.yaml` use the same policy:

| Setting | Value | Purpose |
| --- | --- | --- |
| `sending_queue.storage` | `file_storage/exporter`, `fsync: true`, in `/var/lib/otelcol/exporter-state` | Keep pending exports across restarts and crashes |
| `sending_queue.sizer`, `queue_size` | `bytes`, 64 MiB | Bound the logical queue size |
| `sending_queue.num_consumers` | 2 | Concurrent export requests |
| `sending_queue.block_on_overflow` | `true` | Block intake when the queue is full instead of rejecting data |
| `sending_queue.batch` | 64 KiB minimum, 900 KiB maximum, 200 ms flush | Batch after durable enqueue; replaces the `batch` processor |
| `retry_on_failure.max_elapsed_time` | `0s` | Retry transient failures without a time limit |
| `memory_limiter` | 400 MiB limit, 100 MiB spike, 1 s check | Refuse data above the 300 MiB soft limit, within the 0.5 GiB container |
| `otlp_json_file.max_concurrent_files` | 4 | Bound concurrent input reads |

The queue lives beside `receiver-state/` on the writable `/var/lib/otelcol` mount: a bind mount of `./collector-state` in Compose, and the `replay-state` mount of the `replay` share in Container Apps. [ADR 0005](0005-compact-the-persistent-replay-export-queue.md) covers compaction of the queue database.

The live-forwarding configuration, `otel-collector-config/collector.azure.yaml`, is not covered by this decision. It still uses the `batch` processor with no memory limiter and no persistent queue.

## Consequences

- Records that reached the queue survive collector restarts, crashes and backend outages of any length, and are exported once the backend accepts them again.
- Delivery is at least once, not exactly once. Receiver checkpoints and queued records are not written in one transaction, so a crash between the two can send a record twice. Clearing only the checkpoints replays records that may already be queued or delivered.
- Records can still be lost, because the receiver acknowledges them regardless of what happens downstream:
  - the memory limiter refuses them;
  - they are malformed, which can happen without an error log or a refused-span count;
  - writing them to the queue fails;
  - the backend rejects them permanently, which is not retried;
  - the queue database cannot be reopened after compaction (ADR 0005).
- A memory-limiter refusal is silent loss, while running out of memory without the limiter would restart the collector and re-read from the last checkpoint, which means duplicates instead of loss. This decision keeps the memory limiter and accepts the silent-loss risk in exchange for bounded memory.
- During a long outage the queue fills, the receiver stops reading, and new trace files wait on the share. Nothing is dropped, but the backlog grows with the outage and the share has to hold it.
- The 64 MiB queue size is logical. It does not cap the database's allocated size on disk or the process's memory.
- Only one collector process may own the state. The Azure app runs one replica in single-revision mode, but revisions can overlap during a deployment, so the old revision must stop before a replacement uses the same state. bbolt needs working SMB byte-range locks, so the mount must not use `nobrl`.
- The queue shares the `replay` share with uploaded traces, so the share-scoped upload SAS (ADR 0003, [ADR 0004](0004-demo-uploader-with-user-delegation-sas.md)) can read, change or delete pending exports and checkpoints. The state directories are not a security boundary. This decision accepts that risk instead of moving the state to a separate share.
- Loss and backlog are visible only in the collector's logs and internal metrics (`otelcol_exporter_queue_size`, `otelcol_exporter_enqueue_failed_spans`, `otelcol_exporter_send_failed_spans`, `otelcol_receiver_refused_spans`). The liveness probe does not detect them, and the Azure collector does not export its internal metrics anywhere.
- Microsoft Learn documents no request size limit for the Azure Monitor OTLP endpoint, as checked on 2026-11-29. This decision deliberately assumes that requests should stay below 1 MB, and sets the batch maximum to 900 KiB to leave headroom. A single span larger than that cannot be split and still produces a larger request.
- Local Docker tests cover restart and crash recovery, full-queue blocking, transient and permanent rejection, and malformed input for both configurations. They do not establish behavior on an Azure Files SMB mount or ingestion into Azure Monitor.

## Alternatives considered

Keeping the in-memory `batch` processor and queue loses every record that has been read but not exported when the collector stops. That contradicts the purpose of store and forward, so it was replaced.

A finite `retry_on_failure.max_elapsed_time` drops a batch once the time elapses, which turns a long backend outage into data loss. Unlimited retry was chosen because outages are the expected case for this accelerator.

Setting `block_on_overflow: false` rejects data when the queue is full. Because the receiver still acknowledges the rejected records, they would be lost; blocking keeps them in the source files instead.

Running without the memory limiter would trade silent loss on refusal for duplicates after an out-of-memory restart. It was rejected in favor of bounded memory, as described under Consequences.

Keeping the collector state on a separate share, mounted only by the collector, would put the queue and checkpoints out of reach of the upload SAS. It was rejected; the remaining risk is accepted and recorded under Consequences.

## Evidence

- `otel-collector-config/collector.aca.yaml:9, 12-16, 23-26, 44-58, 69`: concurrent file limit, memory limiter, exporter storage, retry and queue settings, and the pipeline's processors.
- `otel-collector-config/collector.intake.yaml:12-16, 23, 48-62, 73`: the same policy for local replay.
- `otel-collector-config/collector.azure.yaml:7-8, 36-44`: the live-forwarding configuration still uses the `batch` processor.
- `git show 394c366^:config/collector.aca.yaml`: the replay configuration before this decision, with the `batch` processor and default queue.
- `infra/modules/collector.bicep:71-82, 132-160`: the writable state mount, its permissions, and the single-replica scale settings.
- `tests/test_receiver_persistence.py:181-185, 297-374`: restart resume, crash recovery with transient failure, full-queue blocking, malformed input and permanent rejection, for both configurations.
- [Setup guide, "Persistent replay checkpoints" and "Durable replay export queue"](../user-guide.md#durable-replay-export-queue): operating constraints, loss paths and the metrics to watch.
- [Azure Monitor service limits](https://learn.microsoft.com/en-us/azure/azure-monitor/fundamentals/service-limits), checked 2026-11-29: no request size limit listed for OTLP ingestion.
- [OTLP JSON File Receiver `file.go` at v0.165.0](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.165.0/receiver/otlpjsonfilereceiver/file.go): the receiver returns success to the file reader despite parsing and downstream errors.
