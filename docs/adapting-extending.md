# Adapting and extending

## Upload through Blob Storage SFTP

Sites that can use SFTP but not the Azure CLI can upload trace files to a Blob Storage container with SFTP enabled, and let Azure copy them to the `replay` share. This variant is not implemented in the accelerator.

Blob Storage [emits a `BlobCreated` event](https://learn.microsoft.com/azure/event-grid/event-schema-blob-storage?tabs=event-grid-event-schema#microsoftstorageblobcreated-event-sftp-1) when an SFTP upload writes a blob. An Azure Function triggered by that event can copy the blob to the share inside the storage service with [Put Range From URL](https://learn.microsoft.com/rest/api/storageservices/put-range-from-url), so the data does not pass through the Function.

The copy must keep two guarantees of the shipped upload scripts ([ADR 0004](decisions/0004-demo-uploader-with-user-delegation-sas.md)). The replay collector must only see complete files, so the Function writes under a name that does not match `traces-*.jsonl` and renames the file when the copy is done. Each file must also be published once, so the Function derives the final name from the content and skips names that already exist.

## Running the replay collector on Azure Kubernetes Service

If a team already runs Azure Kubernetes Service, it can host the replay collector there instead of in Azure Container Apps. The collector can mount the `replay` share with a CSI driver. The limitation that one replica must read from the share at a time remains. In Kubernetes, use a single replica Deployment and assign each Deployment its own replay share.

## Alerting on replay failures

The accelerator deploys no alerts. The replay collector can lose or hold back traces while it keeps running and passing its liveness probe ([ADR 0007](decisions/0007-persist-the-replay-export-queue.md), [ADR 0008](decisions/0008-add-a-liveness-probe-to-the-replay-collector.md)), so an operator only notices if something watches its logs or metrics. Two extensions close that gap.

### Alert on collector logs

This works with what is deployed today. The Container Apps environment sends its logs to a Log Analytics workspace through a diagnostic setting with resource-specific tables (`infra/modules/collector.bicep`). The collector's own output lands in [`ContainerAppConsoleLogs`](https://learn.microsoft.com/azure/azure-monitor/reference/tables/containerappconsolelogs), with the message in the `Log` column and the app in `ContainerAppName`. Platform events such as restarts land in [`ContainerAppSystemLogs`](https://learn.microsoft.com/azure/azure-monitor/reference/tables/containerappsystemlogs), with the cause in `Reason`.

These collector messages are worth alerting on. All of them were observed in the local replay tests or are emitted by the pinned v0.165.0 components:

| Message | Level | Meaning |
| --- | --- | --- |
| `Exporting failed. Dropping data.` | error | The backend rejected a batch permanently; those records are lost |
| `Exporting failed. Will retry the request after interval.` | info | A transient failure; a sustained rate means the backend is unreachable and the queue is filling |
| `save offsets` | error | The receiver cannot write its checkpoints, for example because the state volume is full |
| `compaction failure` | error | Compacting the export queue failed; see ADR 0005 for the case where the queue stays unusable |

A [log search alert rule](https://learn.microsoft.com/azure/azure-monitor/alerts/alerts-types) can run a query like this one every few minutes and fire when it returns rows:

```kusto
ContainerAppConsoleLogs
| where ContainerAppName == "<prefix>-collector"
| where Log contains "\terror\t" or Log contains "Dropping data"
| summarize Errors = count() by bin(TimeGenerated, 5m)
```

The collector writes tab-separated console logs, so `\terror\t` matches the level field. Check against a few real rows that `Log` keeps the tabs before relying on it. A second rule on `Exporting failed. Will retry` with a higher threshold catches long outages. The collector logs at `debug` level on purpose ([setup guide](user-guide.md)), so filter on the messages above rather than on log volume.

### Export the collector's internal metrics

The collector also reports its own metrics, such as `otelcol_exporter_queue_size`, `otelcol_exporter_send_failed_spans`, `otelcol_exporter_enqueue_failed_spans` and `otelcol_receiver_refused_spans`. These are more direct than log messages: they show how full the queue is, and they count refused records that never reach a log line. In the shipped configuration they are only exposed inside the container.

To use them, add a periodic OTLP reader to `service.telemetry.metrics` in `otel-collector-config/collector.aca.yaml`, as described in the [Collector's internal telemetry documentation](https://opentelemetry.io/docs/collector/internal-telemetry/), and point it at a destination that accepts OTLP metrics. The deployment provisions only an OTLP traces endpoint, so this needs a metrics destination and a role assignment for the collector's managed identity. Alert on the queue size approaching its 64 MiB capacity and on any increase of the failure counters. This variant is not implemented in the accelerator.
