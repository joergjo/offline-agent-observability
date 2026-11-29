# ADR 0006: Retain storage keys for Container Apps file-share mounts

- Status: Accepted
- Recorded: 2026-11-29, against commit `93615a3`

## Decision

Keep storage account key authentication for the Azure Container Apps collector's SMB Azure Files mounts. Do not adopt managed-identity mount authentication while that Container Apps feature remains in preview. This records the reason for the existing authentication choice in [ADR 0003](0003-azure-files-share-for-trace-handover.md); it does not supersede the decision to use Azure Files.

## Context

Managed-identity SMB mounts are supported in Azure Container Apps, but still in preview as checked on 2026-11-29. Microsoft Learn's [storage mounts guide](https://learn.microsoft.com/en-us/azure/container-apps/storage-mounts) states:

> For new SMB file mounts, use **managed identity authentication (preview)** instead of storage account keys.

The [Azure Files mount tutorial](https://learn.microsoft.com/en-us/azure/container-apps/storage-mounts-azure-files), checked on the same date, confirms:

> This tutorial uses managed identity authentication (preview), which we recommend for new SMB file mounts. The managed identity belongs to the Container Apps environment.

Although Microsoft recommends this mode for new mounts, we choose not to depend on this preview feature. This is a decision about Container Apps SMB mount authentication, not a claim that all Azure Files identity-based access is in preview.

## Decision details

Both environment storage definitions in `infra/modules/collector.bicep` obtain the account key through `storageAccount.listKeys().keys[0].value`: `replay` mounts the share read-only, and `replay-state` mounts the same share read-write. `infra/modules/storage.bicep` retains `allowSharedKeyAccess: true`.

The collector app's system-assigned managed identity remains responsible for export to Azure Monitor through `azure_auth`; it does not authenticate either SMB mount. A future identity-based mount would use an identity assigned to the Container Apps environment, not the individual collector app, as documented in the storage mounts guide checked on 2026-11-29.

## Consequences

- The existing mount configuration remains unchanged and does not depend on preview managed-identity SMB mount authentication.
- Account keys remain credentials that must be protected and rotated. The storage mounts guide, checked on 2026-11-29, identifies eliminating key retrieval, storage, and rotation as benefits of the identity-based alternative.
- The read-only trace mount does not make the account key read-only. The collector still has writable access to the same share through the state mount, as recorded in ADR 0003.
- Revisit this decision when Container Apps managed-identity SMB mounts become generally available, checking deployment compatibility and the environment identity's required permissions before migrating.

## Alternatives considered

Using the Container Apps environment's system-assigned managed identity would remove the account key from the mount configuration. It is technically supported in preview, but rejected here because we do not accept that preview dependency. A user-assigned environment identity uses the same preview mount authentication feature and does not resolve this constraint.

Changing the storage protocol or collector host solely to avoid this preview dependency was not evaluated for this decision.

## Evidence

- `infra/modules/collector.bicep:58-82`: read-only and read-write SMB storage definitions, both using the account key.
- `infra/modules/collector.bicep:84-89`: the collector app's system-assigned managed identity.
- `infra/modules/storage.bicep:24-33, 51-56`: Shared Key access enabled and the SMB share definition.
- `otel-collector-config/collector.aca.yaml:33-35, 39-43`: managed-identity authentication for the Azure Monitor exporter.
- [Use storage mounts in Azure Container Apps](https://learn.microsoft.com/en-us/azure/container-apps/storage-mounts), checked 2026-11-29: preview designation, environment identity ownership, supported identity types, and key-management benefits.
- [Create an Azure Files storage mount in Azure Container Apps](https://learn.microsoft.com/en-us/azure/container-apps/storage-mounts-azure-files), checked 2026-11-29: explicit preview designation and environment system-assigned identity example.
