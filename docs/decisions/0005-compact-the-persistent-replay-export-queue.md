# ADR 0005: Compact the persistent replay export queue after a backlog drains

- Status: Accepted
- Recorded: 2026-11-29, against commit `08b6772`

## Decision

Both replay collector configurations enable the File Storage extension's rebound compaction for the persistent exporter queue. Compaction reclaims unused database space after the backlog drains, while preserving pending exports. Temporary databases stay on the same mounted filesystem as the queue database. Receiver checkpoints and uploaded trace files are outside the compaction scope.

## Context

The always-on replay collector needs a way to reclaim database space without waiting for a restart. It stores pending exports in `exporter-state/` on the same writable mount as the receiver state. The [setup guide](../user-guide.md#durable-replay-export-queue) owns the queue's capacity and retry behavior.

The File Storage extension uses bbolt, where removing entries leaves pages available for reuse. Compaction copies live entries into a smaller database. This behavior is sourced from the [pinned v0.165.0 implementation](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.165.0/extension/storage/filestorage/client.go), checked 2026-11-29.

[ADR 0002](0002-host-replay-collector-in-container-apps.md) keeps the Azure collector running as one replica. [ADR 0003](0003-azure-files-share-for-trace-handover.md) places its state on an Azure Files share. Local Compose replay uses a writable bind mount instead.

## Decision details

`file_storage/exporter` in `otel-collector-config/collector.aca.yaml` and `otel-collector-config/collector.intake.yaml` has the same policy:

| Setting | Value | Purpose |
| --- | --- | --- |
| `on_rebound` | `true` | Compact during operation when the database meets both size conditions |
| `rebound_needed_threshold_mib` | `32` | Require a total database size of at least this many MiB |
| `rebound_trigger_threshold_mib` | `8` | Require estimated live data of at most this many MiB |
| `check_interval` | `5s` | Check eligibility periodically |
| `directory` | `/var/lib/otelcol/exporter-state/compaction` | Keep the temporary database on the queue's mounted filesystem |

Eligibility uses the database's total size and its estimated live size, calculated by subtracting free-page allocation. It does not use the export queue's serialized-byte metric or a historical high-water-mark flag. The pinned `shouldCompact` implementation defines these conditions.

The extension takes an exclusive compaction lock, copies live entries with `bbolt.Compact`, closes both databases, replaces the original file, and reopens it. Storage operations wait while this lock is held. Same-filesystem replacement uses rename; cross-filesystem replacement falls back to non-atomic truncation and copying. These implementation details were checked against v0.165.0 on 2026-11-29.

Existing directory creation and `fsync` remain enabled. The writable `/var/lib/otelcol` mount contains both the queue and its compaction directory, so no additional mount is needed. Startup compaction and startup temporary-file cleanup retain their disabled defaults.

## Consequences

- The extension can return unused database space to the filesystem during normal collector operation.
- Compaction adds I/O and pauses access to the exporter database while it copies and replaces that database.
- The filesystem needs temporary space for the original database and the compacted copy at the same time.
- The dedicated scratch directory avoids the implementation's cross-filesystem copy fallback. It does not establish crash consistency on Azure SMB.
- Pending exports remain in the compacted database. Compaction does not remove source traces, acknowledge backend ingestion, or repair the replay failure paths described in the setup guide.
- An interrupted process can leave scratch files. Startup cleanup stays disabled, so those files require separate operator attention.
- If the database cannot be reopened after the compacted file replaces it, the extension returns an error and keeps the closed database. Every later exporter storage operation fails while the collector keeps running. Because the receiver acknowledges records regardless of downstream errors, new traces are lost until the collector restarts. The liveness probe does not detect this state; the `compaction failure` log entry reports it. The local tests do not cover this path.
- Local Docker tests measure database shrinkage, preserve held exports, and reopen the compacted database after a restart.

## Alternatives considered

Leaving compaction disabled permits bbolt to reuse free pages. We did not select it because the database can retain allocated space after a backlog drains.

Startup-only compaction reclaims space when the collector restarts. We did not select it because the collector runs continuously and the chosen policy reclaims space without waiting for a restart.

An external database-maintenance job was not evaluated or benchmarked. It would need coordinated exclusive access to the queue database; the built-in extension already owns the database and its compaction lock.

Deleting database files is not a compaction mechanism: it discards pending exports. Deleting uploaded trace files is a separate retention decision.

## Evidence

- `otel-collector-config/collector.aca.yaml:23-32`, `otel-collector-config/collector.intake.yaml:23-32`: exporter storage, compaction directory, thresholds, and check interval.
- `infra/modules/collector.bicep:71-82, 132-160`: the writable state mount and its filesystem permissions.
- `tests/test_receiver_persistence.py:375-433`: no compaction while the backlog remains large, measured database shrinkage with held exports, subsequent delivery, and restart recovery for both configurations.
- [File Storage README at v0.165.0](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.165.0/extension/storage/filestorage/README.md): compaction settings and disabled startup defaults.
- [Storage initialization at v0.165.0](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.165.0/extension/storage/filestorage/extension.go): automatic creation of the database and compaction directories.
- [Storage client at v0.165.0](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.165.0/extension/storage/filestorage/client.go): `shouldCompact`, `getDbSize`, `Compact`, and `moveFileWithFallback`; lines 286-293 keep the closed database when reopening fails.
