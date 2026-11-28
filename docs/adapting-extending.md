# Adapting and extending

## Upload through Blob Storage SFTP

Sites that can use SFTP but not the Azure CLI can upload trace files to a Blob Storage container with SFTP enabled, and let Azure copy them to the `replay` share. This variant is not implemented in the accelerator.

Blob Storage [emits a `BlobCreated` event](https://learn.microsoft.com/azure/event-grid/event-schema-blob-storage?tabs=event-grid-event-schema#microsoftstorageblobcreated-event-sftp-1) when an SFTP upload writes a blob. An Azure Function triggered by that event can copy the blob to the share inside the storage service with [Put Range From URL](https://learn.microsoft.com/rest/api/storageservices/put-range-from-url), so the data does not pass through the Function.

The copy must keep two guarantees of the shipped upload scripts ([ADR 0004](decisions/0004-demo-uploader-with-user-delegation-sas.md)). The replay collector must only see complete files, so the Function writes under a name that does not match `traces-*.jsonl` and renames the file when the copy is done. Each file must also be published once, so the Function derives the final name from the content and skips names that already exist.

## Running the replay collector on Azure Kubernetes Service

If a team already runs Azure Kubernetes Service, it can host the replay collector there instead of in Azure Container Apps. The collector can mount the `replay` share with a CSI driver. The limitation that one replica must read from the share at a time remains. In Kubernetes, use a single replica Deployment and assign each Deployment its own replay share.