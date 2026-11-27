# Offline Agent Observability

This is a solution accelerator to make agents running in disconnected environments observable with OpenTelemetry. 

## Motivation

Observability is one of the cornerstones of running AI agents in production.  Without observability, it becomes nigh impossible to track an agent's behavior at runtime. In that regard, agents are no different from any other software system that needs to be monitored and maintained. The need for observability is even more pronounced with AI agents though. One cannot understand how an agent is reasoning about its environment, what data it is using to make decisions, and how it is interacting with other systems without observability in place. And since agents consume tokens when interacting with LLMs, observability is also important to understand how many tokens are being consumed and how much it costs to run an agent in production. 

For cloud based agents, observability is often easy to implement. Many popular agent frameworks have built-in support for [OpenTelemetry](https://opentelemetry.io/docs/what-is-opentelemetry/), which reduces the effort to enable tracing to bootstrap the OpenTelemetry SDK before creating the agent in code. 

Some platforms like Microsoft Foundry even automatically instrument agents running in their agent service. And once an agent is instrumented, it can export traces to a cloud-based OpenTelemetry collector or an OpenTelemetry ingestion endpoint of a cloud-based monitoring system like Azure Monitor, Datadog, Grafana Cloud etc. 

>For example, the [Microsoft Agent Framework](https://learn.microsoft.com/en-us/agent-framework/agents/observability?pivots=programming-language-csharp), Google's [ADK](https://adk.dev/observability/traces/) and [Genkit](https://genkit.dev/docs/go/observability/getting-started/), [LangChain](https://docs.langchain.com/langsmith/trace-with-opentelemetry), and [Spring AI](https://docs.spring.io/spring-ai/reference/observability/index.html) all have built-in support for OpenTelemetry.

However, in disconnected environments where agents do not have access to the Internet, implementing observability becomes a challenge. This solution accelerator demonstrates how to implement observability for agents running in disconnected environments using OpenTelemetry.

## Solution Overview

What is a _disconnected_ environment? For the purpose of this solution accelerator, it is any runtime environment where agents do not have (reliable) access to the Internet, and therefore cannot reach a cloud-hosted OpenTelemetry collector or an OpenTelemetry ingestion endpoint of a cloud-based monitoring system. A disconnected environment could be a mine, a factory, a ship, or any other environment where the agents are running in isolation. 

This does _not_ mean that there is no Internet access in the environment at all, but it cannot be relied upon for the agent to send telemetry data to a cloud-based monitoring system continuously.

This solution accelerator demonstrates how to implement observability for agents running in disconnected environments using the OpenTelemetry [collector](https://opentelemetry.io/docs/collector/), Azure Monitor, and Microsoft Foundry as backend. This combination not only provides us a production-grade observability backend, but also allows us continuously evaluate agent performance and proactively identify issues like excessive or failed tool calls, .

It consists of 

- [sample agents](./sample-agents.md) that record traces, metrics, and logs using OpenTelemetry, and export them to a local OpenTelemetry collector,
- [infrastructure as code](./infrastructure-as-code.md) to deploy cloud backend with Azure Monitor, Microsoft Foundry, and cloud-based OpenTelemetry collector that runs as Azure Container Apps.

The solution accelerator uses your local development machine to simulate a disconnected environment. Since the sample agents export traces only to a locally running OpenTelemetry collector, there is no need to take your machine offline to run the sample agents. 

TODO: How does it work?

After replayed traces are queryable in the Application Insights resource
connected to Foundry, use [`generate-insights`](tools/generate-insights/README.md)
to run ad hoc analysis for a registered agent and review detailed findings.

## Setup

### Prerequisites

- A Windows 11 PC or Mac (Apple Silicon) running macOS 27 with at least 16 GB of RAM and 20 GB of free disk space for the sample agents to run. The sample agents download a large LLM model (~10 GB) to run locally, which requires sufficient disk space and memory. Your machine must also support GPU acceleration for the LLM model to run efficiently. The sample agents will not run on machines that do not support GPU acceleration.
- Azure CLI installed and logged in to your Azure subscription.
- [.NET 10 SDK](https://dotnet.microsoft.com/en-us/download/dotnet/10.0)
- [Go 1.27](https://go.dev/dl/) for the Genkit and Google ADK samples
- [Python 3.15](https://www.python.org/downloads/) and [uv](https://docs.astral.sh/uv/) for the LangChain sample
- [Docker](https://docs.docker.com/get-docker/) and [Docker Compose](https://docs.docker.com/compose/)
- At least 16 GB of RAM and 20 GB of free disk space for the sample agents to run. The sample agents download a large LLM model (~10 GB) to run locally, which requires sufficient disk space and memory.

### Cloud backend

Three deployment setups are available:

- [`01-foundry`](infra/01-foundry/README.md) deploys the complete pinned Foundry
  Standard Agent Setup, OTLP-enabled Application Insights, and the replay
  collector. The root scripts deploy Foundry/monitoring first, then reuse
  `02-collector`.
- [`02-collector`](infra/02-collector/) deploys the replay collector,
  ACA environment, storage, and a Log Analytics workspace for ACA logs. It uses
  an existing Application Insights destination and creates no Foundry,
  Application Insights, Azure Monitor workspace, or data collection rule.
- [`03-development`](infra/03-development/) additionally creates Application
  Insights and its monitoring resources, without Foundry.

The scenarios reuse [`infra/modules/`](infra/modules/):
`storage.bicep` owns the storage account,
file share, and storage role assignment; `collector.bicep` owns the Container
App, environment, diagnostics, and environment storage mounts.
`network.bicep` owns the collector VNet, Azure Files private endpoint, and linked
private DNS zone.
[`monitor.bicep`](infra/modules/monitor.bicep) owns the Foundry/development
monitoring resources. Existing resource names and root outputs are unchanged.

Both collector and development deployments use VNet `10.50.0.0/22`, with
`10.50.0.0/24` dedicated and delegated to Container Apps and `10.50.1.0/27`
reserved for private endpoints. The remaining address space is unallocated for
expansion. The Foundry + collector flow uses the same networking through
`02-collector`; the separate Foundry resources are unchanged.

The replay storage account's `file` private endpoint and VNet-linked
`privatelink.file.core.windows.net` DNS zone route both SMB mounts (TCP 445)
over the private network using the normal storage hostname. Public storage
network access remains enabled for authenticated HTTPS test uploads from
outside the VNet; it does not grant anonymous access. Existing upload commands
and permissions are unchanged. The collector still has no ingress, and its
environment retains external networking and internet egress for Azure Monitor
and platform services. Custom-VNet Container Apps infrastructure and Private
Link incur additional Azure charges.

The Azure Container Apps collector uses its system-assigned managed identity to
publish traces. Use `deploy.sh` or `deploy.ps1` to deploy the infrastructure
and grant the collector the Monitoring Metrics Publisher role on the data
collection rule that Azure provisions for Application Insights. The scripts
assign the role directly after Bicep completes because the managed resource
group blocks nested ARM deployments. The deployer needs permission to assign
the role at the rule's scope. The collector uses the OTLP traces endpoint
returned by Application Insights.

The deployment scripts require Azure CLI; Bash also requires `jq`, and
PowerShell requires version 7.0 or later. Deploy as a user: the shared Storage
module assigns file-data permissions to the deployer's user principal.

For **Foundry + collector**, copy `infra/01-foundry/template.bicepparam` to
`infra/01-foundry/replay.bicepparam`. Configure its required `location`, model
availability/quota, and stable `deploymentSeed`; normally match `location` to
the resource-group location passed below. `namePrefix` is shared by all newly
created top-level resources, normalized and length-limited for Storage. The first
Foundry project defaults to `offline-agents`, independently of the prefix.

```bash
./deploy.sh offline-replay ./infra/01-foundry/replay.bicepparam westeurope
```

```powershell
./deploy.ps1 -ResourceGroup offline-replay -ParametersFile ./infra/01-foundry/replay.bicepparam -Location westeurope
```

The sample also provisions Cosmos DB, AI Search, agent Storage, a model, and
capability hosts, with corresponding costs and permissions. Read the
[scenario guide](infra/01-foundry/README.md) before deploying. Managed OTLP is
enabled by Bicep; this flow does not call the enable-OTLP tools. Deploying
`01-foundry/main.bicep` alone creates only the Foundry/monitoring stage.

For **collector-only**, copy `infra/02-collector/template.bicepparam` to
`infra/02-collector/replay.bicepparam` and replace the synthetic placeholders.
The main module requires `namePrefix`, `tracesEndpoint` (the full HTTPS URL from
the existing Application Insights `OTLPTracesEndpoint`), and
`existingDataCollectionRuleResourceId` (its `DataCollectionRuleResourceId`).
An optional `storageAccountName` lets the full scenario supply its prefixed
replay account name; leave it unset to retain standalone Storage naming.
The endpoint and DCR must belong to the same existing destination. That
destination must already have managed OTLP ingestion enabled; the collector
setup does not configure it. Use the [enable-OTLP tools](tools/enable-otlp/README.md)
to link an existing App Insights resource to an Azure Monitor workspace and obtain
its endpoint/DCR details. The new Log Analytics workspace receives ACA logs,
not the replayed agent traces. The deployer needs role-assignment permission on
the existing DCR, even when it is outside the collector's resource group.

Run from the repository root:

```bash
./deploy.sh offline-replay ./infra/02-collector/replay.bicepparam westeurope
```

```powershell
./deploy.ps1 -ResourceGroup offline-replay -ParametersFile ./infra/02-collector/replay.bicepparam -Location westeurope
```

For **development**:

Copy `infra/03-development/template.bicepparam` to
`infra/03-development/replay.bicepparam` and edit the values. Run either
deployment script from the repository root:

```bash
./deploy.sh offline-replay ./infra/03-development/replay.bicepparam westeurope
```

```powershell
./deploy.ps1 -ResourceGroup offline-replay -ParametersFile ./infra/03-development/replay.bicepparam -Location westeurope
```

TO DO

### Local disconnected environment

TO DO

## Run at the disconnected site

To DO

### Upload closed trace backups

Use `upload-traces.sh` with Bash, `jq`, Azure CLI, and `shasum`
installed, or `upload-traces.ps1` with PowerShell 7.4+, `jq`, and Azure CLI.
PowerShell 7.4's byte-preserving native output redirection and `jq --binary`
keep staged files UTF-8 without a BOM and LF-terminated on Windows as well.
Both versions produce the same staged bytes and content-derived filenames.
The Azure SMB file share must already exist. Supply a short-lived
share SAS token through `AZURE_STORAGE_SAS_TOKEN`, with only read and write
permissions (`rw`). Read permits existence checks; write also permits creating
files, uploading ranges, and renaming. Separate create, delete, and list
permissions are unnecessary. See Microsoft's
[share permission definitions](https://learn.microsoft.com/rest/api/storageservices/create-service-sas#permissions-for-a-share)
and [operation permission table](https://learn.microsoft.com/rest/api/storageservices/create-account-sas#file-service).
Do not
put the token in source control or enable shell tracing or debug logging;
Azure CLI receives it in command arguments, which can be visible
to local process inspection. These calls use SAS authentication; `az rest`
explicitly disables automatic Microsoft Entra authorization.
For File service user-delegation SAS, the uploaders also send
`x-ms-file-request-intent: backup` on existence checks, file creation,
range uploads, and rename. The storage commands use `--backup-intent`;
the REST rename sets the header explicitly. This selects backup semantics
using the issuer's permissions; it does not sign in the uploader or add an
Entra bearer token.

Generate a token using `create-upload-sas.sh`. It defaults to 60 minutes of
validity, permits HTTPS only, and scopes access to the specified existing
share, not the whole storage account. The optional third argument sets the
validity in minutes (at most seven days, the user-delegation key limit).
It prints only the token to stdout, suitable for command
substitution:

```bash
AZURE_STORAGE_SAS_TOKEN=$(./create-upload-sas.sh <storage-account> replay 60) || exit
export AZURE_STORAGE_SAS_TOKEN
```

Run the helper on the **issuer** machine, using Azure CLI with
`az storage share generate-sas --as-user` support (currently preview) and `jq`.
Sign in using `az login` with a user, service principal, or managed identity.
The helper uses `--auth-mode login --as-user --backup-intent` to request a
[File service user-delegation key](https://learn.microsoft.com/rest/api/storageservices/get-user-delegation-key-file);
it does not retrieve storage account keys. Inherited `AZURE_STORAGE_KEY`,
`AZURE_STORAGE_CONNECTION_STRING`, and `AZURE_STORAGE_SAS_TOKEN` credentials
are cleared for the issuance command.

The issuer needs **Storage File Delegator** at storage-account scope (or
higher) to obtain the delegation key, plus file data-access permissions for
the replay share. Bicep assigns **Storage File Data Privileged Contributor**
to the user initiating deployment at the created storage account's scope.
Deploy while signed in as a user with permission to create role assignments
at that scope; this assignment is not intended for service-principal or
managed-identity deployments. **Storage File Delegator** must still be
granted separately. **Storage File Data Privileged Contributor** is a built-in
option for data access, but grants more than the uploader's `rw`; use a
custom role if the issuer also needs least-privilege read/write access with
the required backup-semantics data actions. A delegated SAS cannot exceed
the issuer's permissions.

Transfer the generated token securely to the separate **uploader** machine
and set `AZURE_STORAGE_SAS_TOKEN` there. Neither upload script requires
`az login`, an Entra account, or an account key. The token is deliberately
not user-bound: a user-bound SAS would require the uploader to present an
Entra bearer token as well. If the storage account enforces user-bound SAS
tokens, this anonymous-uploader scenario is not supported.

The helper does not create the share, save credentials, or change the active
Azure subscription. The token grants read/write access to all files in the
share, so use a dedicated replay share and keep validity short. Do not print
the captured variable or enable shell tracing, CLI debug logging, or a
terminal transcript while generating or using credentials.

```bash
# Set AZURE_STORAGE_SAS_TOKEN securely before running.
./upload-traces.sh <storage-account> replay site-01 \
    ./file-exporter/traces-demo-agent-*-size.jsonl
```

```powershell
# Set $env:AZURE_STORAGE_SAS_TOKEN securely before running.
./upload-traces.ps1 -StorageAccount <storage-account> -Share replay `
    -SourceId site-01 -Backup './file-exporter/traces-demo-agent-*-size.jsonl'
```

The scripts accept only size-rotated `traces-*-size.jsonl` backups, not the
actively written `traces-demo-agent.jsonl`. It validates one JSON object per
line, skips blank lines, and writes a private temporary staged copy with a
newline after every record. Incomplete JSON or a record exceeding the Azure
receiver's current default `max_log_size` of 1 MiB aborts that file's upload.
This checks JSON syntax and object shape, not OTLP schema. `jq` reserializes
the records; the original backup is never changed.

`az storage file upload` uploads each staged file to
`traces-<source-id>-<sha256>.jsonl.tmp` in the share root, with per-range
MD5 validation enabled. Only after upload succeeds does the script publish it
using `az rest` and the Azure Files [Rename File REST API](https://learn.microsoft.com/rest/api/storageservices/rename-file).
The rename pins Storage service version `2026-10-06` in both `x-ms-version`
and the SAS request's `api-version` query parameter; it does not change the
SAS token's signed `sv` value. Microsoft's
[versioning reference](https://learn.microsoft.com/rest/api/storageservices/versioning-for-the-azure-storage-services)
lists `2026-10-06` as the latest GA SDK default, deployed globally except
for a small number of tenants in the two US EUAP regions. `2026-04-06`
is the latest fully deployed version; newer versions have regional rollouts.
The existence check and upload use their Azure CLI SDK-selected versions.
The Azure collector watches `traces-*.jsonl`, so it cannot read the temporary
upload. Content-derived names let reruns skip already published files; keep
the source ID stable and the published files immutable. A rerun can repeat
an interrupted temporary upload. Run only one uploader per source ID at a
time, and do not remove published files while they are still needed for
retry detection. After an uncertain rename outcome, inspect the share before
retrying. A failure stops the script; earlier files may already be published.

Schedule this command when connectivity is available. Retain local backups
until transfer succeeds, and size the exporter's backup retention for the
longest offline period. Rotation is size-based, so low-volume data can stay
in the active file until more telemetry triggers rotation. This script does
not finalize that file, change collector configuration, or guarantee
exactly-once ingestion. Persistent receiver checkpoints reduce replay after
restarts, but do not acknowledge successful delivery to Azure Monitor.

### Persistent replay checkpoints

Both replay receiver configurations use `file_storage/receiver` to persist
file fingerprints and read offsets, with `fsync` enabled. On restart, the
receiver resumes known files at their saved offsets and reads new files from
the beginning. Keep the receiver ID, storage directory, and published file
contents stable.

| Runtime | Persistent location |
| --- | --- |
| Compose intake (`compose.intake.yaml`) or cloud simulation (`compose.full.yaml`) | Separate bind mount `./collector-state` at `/var/lib/otelcol`; checkpoints are in `./collector-state/receiver-state/` |
| Azure Container Apps | `receiver-state/` in the existing `replay` Azure Files share, mounted read/write at `/var/lib/otelcol` through a second storage definition |

Compose reads trace input from `./inbox`, mounted at `/inbox` read-only.
The Azure collector retains its read-only `/file-exporter` input mount.
The extension creates `receiver-state/` automatically; that directory does
not match the receiver's `traces-*.jsonl` glob. The additional Azure mount
exposes the same share read/write, so these paths are not a security boundary:
the share-scoped uploader SAS can also access the state directory.

Create `inbox` and `collector-state` before starting Compose. On Linux,
ensure `collector-state` is writable by the image's UID/GID `10001:10001`
(for example, `sudo chown 10001:10001 collector-state`). Azure's state mount
sets that ownership and owner-only file/directory modes through SMB mount
options. Redeploy `infra/03-development/main.bicep` to apply the Azure mount and config changes;
no separate share or pre-created state directory is needed.

Only **one Collector process** may use this checkpoint database. Do not run
both Compose replay modes against the same `collector-state` concurrently.
Azure remains configured for one replica and single-revision mode, but
revisions can overlap during deployment: stop the old revision before
starting a replacement that uses the same state. The bbolt database requires
working filesystem locks; do not disable SMB byte-range locking with `nobrl`.
Check startup logs for storage/locking failures on the actual Azure mount;
local container tests do not establish Azure SMB compatibility.

Existing in-memory offsets cannot be migrated: the first start with empty
state reads all retained input again. Losing or deliberately clearing state
while the Collector is stopped likewise replays retained files. Preserve the
state directory across container recreation. Checkpoints record reads, not
backend ingestion: a crash can still duplicate records since the last saved
offset or lose data already checkpointed but still in the in-memory batch or
exporter queue. This is not an exactly-once delivery mechanism.

Run the restart regression tests with Python 3 and a running Docker daemon:

```bash
python3 tests/test_receiver_persistence.py
```

They run the pinned Collector with synthetic traces and local output instead
of Azure authentication/export, exercising both receiver configs through
container recreation and abrupt termination without replaying checkpointed
records, as well as appended input and newly arrived files.

## Adopting the Solution Accelerator

TO DO
