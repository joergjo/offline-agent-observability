# Architecture

## Philosophy

The solution accelerator combines existing and established tools instead of inventing new ones. Hence, it uses the capabilities of the OpenTelemetry Collector to provide a file-based trace ingestion.

## Running the OpenTelemetry Collector in Azure

At first glance, Azure offers a plethora of options to run the OpenTelemetry Collector in the cloud. We chose Azure Container Apps because it is a fully managed service that can run containerized applications without the need to manage infrastructure. It also provides built-in support for scaling and monitoring, which makes it easy to deploy and manage the OpenTelemetry Collector in the cloud.

While the store-and--forward approach of the solution accelerator naturally fits into batch processing, Azure Container Apps Jobs are not suitable for this use case. The OpenTelemetry Collector is designed to run continuously like a Windows service or UNIX daemon, and so are its receivers including the File Receiver.

## Azure Blobs and Azure Files

The solution accelerator uses Azure Files to store the JSONL files containing the agent traces. Azure Blobs may seem like an even better fit, since it offers SFTP and NFS 3 protocol heads. Alas, mounting Blobs storage is not supported by Azure Container Apps, so we have to stick with traditional file based I/O. 

This is also the reason why we chose to eschew using the OpenTelemetry Collector's [Azure Blob Receiver](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/receiver/azureblobreceiver). A blob based implementation is worth exploring if mounting Blob storage in Azure Container Apps was supported, or if you were to run the OpenTelemetry Collector in Azure Kubernetes Service. AKS supports mounting Blob storage through its [Azure Blob storage CSI driver](https://learn.microsoft.com/en-us/azure/aks/csi-storage-drivers?pivots=azure-blob).

## Uploader

The uploader included in the solution accelerator is a shell script that uploads the JSONL files from the disconnected environment to the cloud-based OpenTelemetry Collector. It uses a SAS token to authenticate with Azure Files and uploads the JSONL files using the Azure CLI.

A real-world solution will likely use a different approach, especially since disconnected environments may already have some sort of secure file exchange mechanism in place. The uploader is provided as a convenience to demonstrate the end-to-end flow of the solution accelerator. Integrating such an existing file exchange mechanism with the solution accelerator may require additional "glue code" or automation to copy JSONL files from the file transfer platform to Azure Files, or if feasible, mount a file share provided by the file exchange platform.

A more sophisticated approach using only Azure Storage can use Azure Blobs and SFTP to upload the JSONL files to a blob container. Azure Blob storage [emits an event](https://learn.microsoft.com/en-us/azure/event-grid/event-schema-blob-storage?tabs=event-grid-event-schema#microsoftstorageblobcreated-event-sftp-1) whenever a blob has been written by and SFTP upload. An Azure Function can then be triggered by this event to [copy the files to Azure Files within the storage service](https://learn.microsoft.com/en-us/rest/api/storageservices/put-range-from-url).  

