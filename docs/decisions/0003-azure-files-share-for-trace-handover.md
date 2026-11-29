# ADR 0003: Hand trace files to the replay collector through an Azure Files share

- Status: Accepted
- Recorded: 2026-11-28, against commit `ebb9344`

## Decision

Uploaded trace files land on an SMB Azure Files share named `replay`. The replay collector mounts that share and reads the files with ordinary file I/O. The design does not use Blob Storage or the collector's Azure Blob receiver.

## Context

The `otlp_json_file` receiver reads from a local file system path, so the files must appear on a volume that the collector container mounts. Azure Container Apps can mount Azure Files shares and ephemeral storage, but not Blob Storage (sourced from [Use storage mounts in Azure Container Apps](https://learn.microsoft.com/azure/container-apps/storage-mounts), checked 2026-11-28).

Blob Storage would otherwise suit the upload side, because it offers SFTP and NFS 3.0 endpoints.

## Decision details

`infra/modules/storage.bicep` creates the `replay` share with `enabledProtocols: 'SMB'`. `infra/modules/collector.bicep` mounts it twice:

| Mount | Path | Access | Holds |
| --- | --- | --- | --- |
| `replay` | `/file-exporter` | Read-only | Uploaded `traces-*.jsonl` files |
| `replay-state` | `/var/lib/otelcol` | Read and write | The receiver's checkpoints in `receiver-state/` |

Both mounts authenticate with the storage account key, which the template reads with `listKeys()`. A private endpoint carries the SMB traffic inside the virtual network. Public network access stays enabled for authenticated uploads from outside it (ADR 0004).

## Consequences

- The receiver needs no Azure-specific code or credentials to read files.
- Checkpoints live on the same share as the traces, so they survive replica restarts.
- Shared Key access stays enabled on the storage account (`allowSharedKeyAccess: true`), because the Container Apps mounts use the account key.
- The read-only mount protects the trace files only on that mount. The collector can still write anywhere on the share through the `replay-state` mount, which points at the same share.
- Moving to Blob Storage would require a different collector host or a different receiver.

## Alternatives considered

Blob Storage with a Blob mount was rejected because Container Apps cannot mount Blob Storage. On Azure Kubernetes Service, the [Azure Blob storage CSI driver](https://learn.microsoft.com/azure/aks/csi-storage-drivers?pivots=azure-blob) makes a Blob-based design possible.

The collector's [Azure Blob receiver](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/receiver/azureblobreceiver) was also not used. It reads blobs through the Storage API rather than a mount, so it works in Container Apps. However, relying on receivers and exporters that use traditional file I/O is simpler, especially for development. 

Azure Container Apps also supports NFS. We didn't consider NFS since Azure Files with SMB 3 encrypts traffic at the network level and does not require a more expensive storage tier like NFS. The more cost effective HDD-based `Microsoft.FileShares` is still in preview and not supported as mount target in Azure Container Apps.

## Evidence

- `infra/modules/storage.bicep:11-55`: share name, protocol, Shared Key and network settings.
- `infra/modules/collector.bicep:58-82, 118-146`: the two environment storage definitions and volume mounts.
- `otel-collector-config/collector.aca.yaml:3, 16`: the receiver's include pattern and checkpoint directory.
