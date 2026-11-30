# Architecture decision records

Each record states one design decision, its context, its consequences and the alternatives that were rejected. Accepted records are not edited; a changed decision gets a new record that supersedes the old one.

| ADR | Decision | Status |
| --- | --- | --- |
| [0001](0001-store-and-forward-with-collector-file-components.md) | Store and forward traces with the collector's file exporter and file receiver | Accepted |
| [0002](0002-host-replay-collector-in-container-apps.md) | Host the replay collector as a single-replica Azure Container Apps app | Accepted |
| [0003](0003-azure-files-share-for-trace-handover.md) | Hand trace files to the replay collector through an Azure Files share | Accepted |
| [0004](0004-demo-uploader-with-user-delegation-sas.md) | Ship demo upload scripts that use a user delegation SAS | Accepted |
| [0005](0005-compact-the-persistent-replay-export-queue.md) | Compact the persistent replay export queue after a backlog drains | Accepted |
| [0006](0006-retain-storage-keys-for-container-apps-mounts.md) | Retain storage keys for Container Apps file-share mounts | Accepted |
| [0007](0007-persist-the-replay-export-queue.md) | Persist the replay export queue and accept at-least-once delivery | Accepted |
| [0008](0008-add-a-liveness-probe-to-the-replay-collector.md) | Add a liveness probe to the replay collector | Accepted |
| [0009](0009-keep-live-forwarding-without-durable-buffering.md) | Keep the live-forwarding collector without durable buffering | Superseded by ADR 0011 |
| [0010](0010-limit-uploaded-records-to-900-kib.md) | Limit uploaded trace records to 900 KiB | Accepted |
| [0011](0011-remove-the-live-forwarding-collector.md) | Remove the live-forwarding collector | Accepted |
| [0012](0012-foundry-template.md) | Vendor the Foundry Standard Agent Setup template | Accepted |

To add a record, copy [`adr-template.md`](adr-template.md) to the next free number and add a row to the table above.
