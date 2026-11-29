# Architecture

The solution accelerator splits the OpenTelemetry pipeline into two legs that are joined by files. At the disconnected site, agents export traces to a local collector, which writes them to rotated JSON Lines files. When connectivity is available, closed files are uploaded to an Azure Files share, and a collector in Azure Container Apps reads them and exports the traces to Azure Monitor, where Microsoft Foundry analyzes them. The accelerator combines existing tools instead of writing new ones; the [decision records](decisions/README.md) explain each choice.

## Local leg

![Agents at the site export OTLP to a local collector, which writes trace files to the local file system](media/first-leg.png)

The sample agents export OTLP/gRPC to the local collector on port 4317. The collector writes `traces-demo-agent.jsonl` and rotates it at 1 MB into `traces-demo-agent-<timestamp>-size.jsonl`, keeping at most 100 rotated files. Only rotated files are transferred ([ADR 0001](decisions/0001-store-and-forward-with-collector-file-components.md)).

## Cloud leg

![Uploaded trace files on Azure Files are read by a collector in Container Apps and exported to Azure Monitor and Foundry](media/second-leg.png)

The upload scripts publish each closed file to the `replay` share under a name derived from its content hash ([ADR 0004](decisions/0004-demo-uploader-with-user-delegation-sas.md)). One collector replica in Container Apps mounts the share, reads new `traces-*.jsonl` files, records its position in a checkpoint store on the same share and exports the traces over OTLP/HTTP ([ADR 0002](decisions/0002-host-replay-collector-in-container-apps.md), [ADR 0003](decisions/0003-azure-files-share-for-trace-handover.md)). Application Insights stores the traces, and Foundry Insights analyzes the registered agents' traces on demand.

The collector also persists pending exports on the share and batches from that
queue. Read checkpoints and export state are separate: neither acknowledges
successful backend ingestion. The [replay setup guide](user-guide.md#durable-replay-export-queue)
describes resource limits, retry behavior, state ownership, and remaining failure
paths. Source files are not automatically deleted.

## Components

| Component | Runs at | Defined in |
| --- | --- | --- |
| Sample agents | Site | `sample-agents/` |
| Local collector | Site | `compose.yaml`, `otel-collector-config/collector.yaml` |
| SAS and upload scripts | Site, when connected | `create-upload-sas.*`, `upload-traces.*` |
| `replay` file share | Azure | `infra/modules/storage.bicep` |
| Replay collector | Azure Container Apps | `infra/modules/collector.bicep`, `otel-collector-config/collector.aca.yaml` |
| Virtual network and private endpoint | Azure | `infra/modules/network.bicep` |
| Application Insights and data collection rule | Azure | `infra/modules/monitor.bicep` |
| Foundry project and judge model | Azure | `infra/01-foundry/` |
| Agent registration and Insights tools | Any connected machine | `tools/register-agents/`, `tools/generate-insights/` |

For local testing without Azure Container Apps, `compose.full.yaml` runs the local collector and the replay pattern side by side on the developer machine, replaying from a local folder instead of the share. The [setup guide](user-guide.md) describes the deployment options, this development path and the network layout.

## Identities

| Identity | Used by | Grants |
| --- | --- | --- |
| The uploader's Entra user | `create-upload-sas.*` | Signs a share-scoped user delegation SAS token |
| SAS token | `upload-traces.*` | Read and write on the `replay` share until it expires |
| Storage account key | Container Apps share mounts | SMB access to the `replay` share |
| Replay collector's managed identity | `azure_auth` in the replay collector | Monitoring Metrics Publisher on the data collection rule |
| Service principal | `compose.full.yaml`, `compose.intake.yaml` | Publishing from a local collector to Azure Monitor |
| The developer's Entra user | `tools/register-agents`, `tools/generate-insights` | Foundry User on the project |

The sample agents hold no Azure credentials.
