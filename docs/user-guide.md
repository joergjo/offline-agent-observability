# Setup guide

The accelerator has three deployment options. Each is a Bicep scenario in [`infra/`](../infra/README.md), deployed by `deploy.sh` or `deploy.ps1` from its parameter file:

| Option | Scenario | Deploys | Use it to |
| --- | --- | --- | --- |
| [Full deployment](#full-deployment) | `01-foundry` | Foundry, Application Insights with OTLP, and the replay collector | Run the reference implementation end to end, including Foundry Insights |
| [Collector for an existing Foundry](#collector-for-an-existing-foundry-deployment) | `02-collector` | The replay collector only | Replay traces into the Application Insights resource that an existing Foundry project already uses |
| [Development](#development-deployment) | `03-development` | Application Insights with OTLP, and the replay collector, without Foundry | Test the store-and-forward flow on one machine, with local storage instead of an upload |

## What every deployment has in common

Run the deployment scripts from the repository root. They need the Azure CLI; Bash also needs `jq`, and PowerShell needs version 7.0 or later. [Prerequisites](prerequisites.md) lists the rest of the software.

Commands are shown for Bash on macOS (**bash**) and PowerShell on Windows (**pwsh**); a block marked **bash or pwsh** works in both.

Copy the scenario's `template.bicepparam` to `replay.bicepparam` in the same directory and edit it. `replay.bicepparam` is git-ignored. Before you deploy for the first time, update the Azure CLI's Bicep tooling to the latest version:

**bash or pwsh**

```bash
az bicep upgrade
```

Then deploy:

**bash**

```bash
./deploy.sh <resource-group> ./infra/<scenario>/replay.bicepparam <location>
```

**pwsh**

```powershell
.\deploy.ps1 -ResourceGroup <resource-group> -ParametersFile .\infra\<scenario>\replay.bicepparam -Location <location>
```

The examples in this guide name the resource group `offline-replay`, or `offline-dev` for the development deployment. You can choose any other name; if you do, use it in every later command that names the resource group, including the commands that delete the deployment.

The script creates the resource group if needed, sets its `SecurityControl` tag to `Ignore` while preserving other tags, deploys the scenario, and then grants the collector's managed identity **Monitoring Metrics Publisher** on the data collection rule (DCR) of the Application Insights destination. The deployer therefore needs permission to assign roles at the DCR's scope. Deploy as a user, not a service principal: the storage module grants the deploying user file-data access to the replay share, which the [SAS helper](quickstart.md#6-create-an-upload-sas-token) relies on.

The script prints a non-secret summary of endpoints and resource names to stderr and the deployment outputs as ARM-style JSON to stdout, so you can capture them with `outputs=$(./deploy.sh ...)` or `ConvertFrom-Json`. A failed stage stops the script and leaves the resources it already created in place.

Every scenario deploys the same replay collector: one replica in Azure Container Apps, reading trace files from the `replay` Azure Files share. [Architecture](architecture.md) and ADRs [0002](decisions/0002-host-replay-collector-in-container-apps.md) and [0003](decisions/0003-azure-files-share-for-trace-handover.md) explain its design. Two deployment properties affect cost and network planning:

- **Network.** The collector's environment runs in a VNet with address space `10.50.0.0/22`: `10.50.0.0/24` is delegated to Container Apps, and `10.50.1.0/27` holds the storage account's private endpoint. The share mounts use that private endpoint. The collector has no ingress, and public storage access stays enabled for authenticated HTTPS uploads from the site. A custom VNet and Private Link incur additional Azure charges.
- **Logs.** Every collector configuration sets the collector's own log level to `debug` on purpose, for troubleshooting. In Azure these logs go to the Container Apps environment's Log Analytics workspace, so expect more log volume and ingestion cost than at `info` level.

## Full deployment

The full deployment creates everything the reference implementation needs: a Foundry project with a judge model, Application Insights with OTLP ingestion enabled and connected to the project, and the replay collector. Follow the [quickstart](quickstart.md), which deploys it and then takes you through registering the agents, recording and uploading traces, and generating Insights.

Read the [Foundry deployment guide](../infra/01-foundry/README.md) before you deploy. It owns the parameters (region, model and quota, the naming seed), the resource names, the permissions the deployer needs, and the outputs. The scenario also creates Cosmos DB, AI Search, agent storage and a model deployment, with the corresponding costs.

Use the deployment scripts rather than deploying `infra/01-foundry/main.bicep` directly: the template alone creates only the Foundry and monitoring stage. The scripts then deploy `02-collector` against the Application Insights destination that stage created.

## Collector for an existing Foundry deployment

This option adds the replay collector to a Foundry deployment you already have. It creates the collector, its storage account and share, the VNet, and a Log Analytics workspace for the Container Apps logs. It creates no Foundry, Application Insights or DCR resources.

The option assumes that:

- Your Foundry project is connected to an Application Insights resource. Foundry reads agent traces from that resource.
- That Application Insights resource has OTLP ingestion enabled. The collector exports to its OTLP traces endpoint, and the deployment does not enable it.

You can enable OTLP ingestion on an existing Application Insights resource directly in the Azure portal, or with the [enable-OTLP tool](../tools/enable-otlp/README.md). The tool prints the two values the collector needs: the OTLP traces endpoint and the DCR resource ID. To use the tool, pass it the resource ID of the Application Insights resource:

**bash**

```bash
./tools/enable-otlp/enable-otlp.sh '/subscriptions/<subscription-id>/resourceGroups/<group>/providers/Microsoft.Insights/components/<app>'
```

**pwsh**

```powershell
.\tools\enable-otlp\enable-otlp.ps1 -ApplicationInsightsResourceId '/subscriptions/<subscription-id>/resourceGroups/<group>/providers/Microsoft.Insights/components/<app>'
```

> [!NOTE]
> Both the enable-OTLP tool and the [Application Insights Bicep code](../infra/modules/monitor.bicep) have been reverse-engineered from the Azure portal's API calls. There is an [official ARM template](https://learn.microsoft.com/en-us/azure/azure-monitor/containers/opentelemetry-protocol-ingestion#deploy-the-data-collection-endpoint-and-rule) for enabling OTLP ingestion, but it does not update the Application Insights resource so that OTLP ingestion capabilities are reflected in the Azure portal.

If OTLP ingestion is already enabled, the tool keeps the existing Azure Monitor workspace link and only prints the values. Copy `infra/02-collector/template.bicepparam` to `replay.bicepparam` and set:

| Parameter | Value |
| --- | --- |
| `namePrefix` | The prefix for the new resource names |
| `tracesEndpoint` | `traceEndpoint` from the tool's output |
| `existingDataCollectionRuleResourceId` | `dataCollectionRuleResourceId` from the tool's output |

Both values must come from the same Application Insights resource. Then deploy:

**bash**

```bash
./deploy.sh offline-replay ./infra/02-collector/replay.bicepparam swedencentral
```

**pwsh**

```powershell
.\deploy.ps1 -ResourceGroup offline-replay -ParametersFile .\infra\02-collector\replay.bicepparam -Location swedencentral
```

The DCR can be in another resource group or a managed resource group; you still need permission to assign roles on it. The new Log Analytics workspace holds only the collector's Container Apps logs, not the replayed traces.

From here, continue with the [quickstart](quickstart.md#3-register-the-sample-agents-in-foundry) from step 3, with two differences: the deployment outputs contain no Foundry values, so set `FOUNDRY_PROJECT_ENDPOINT` to your project's endpoint and `FOUNDRY_MODEL_NAME` to a GPT-5 or newer model deployment in your Foundry resource yourself. The [register-agents](../tools/register-agents/README.md) and [generate-insights](../tools/generate-insights/README.md) READMEs list the permissions those tools need on your project.

## Development deployment

The development deployment tests the store-and-forward flow on one machine, without Foundry and without uploading files. `03-development` creates Application Insights with OTLP ingestion enabled, its DCR, and the replay collector in Container Apps. On your machine, [`compose.full.yaml`](../compose.full.yaml) runs two collectors side by side:

- `collector-local` stands in for the site: it receives OTLP/gRPC on `localhost:4317` and writes rotated trace files to `./file-exporter`.
- `collector-cloud` stands in for the replay collector: it reads `traces-*.jsonl` files from `./inbox` instead of the Azure Files share, keeps its checkpoints and export queue in `./collector-state`, and exports the traces to the Application Insights resource from `03-development`.

Because there is no Foundry project, traces reach Application Insights but no Insights are generated.

### 1. Deploy the development scenario

`03-development` takes only `namePrefix`:

**bash**

```bash
cp infra/03-development/template.bicepparam infra/03-development/replay.bicepparam
outputs=$(./deploy.sh offline-dev ./infra/03-development/replay.bicepparam swedencentral)
```

**pwsh**

```powershell
Copy-Item infra\03-development\template.bicepparam infra\03-development\replay.bicepparam
$outputs = .\deploy.ps1 -ResourceGroup offline-dev -ParametersFile .\infra\03-development\replay.bicepparam -Location swedencentral | ConvertFrom-Json
```

Keep `traceEndpoint` and `dataCollectionRuleResourceId` from the outputs.

### 2. Give the local collector an identity

The Application Insights resource accepts only Microsoft Entra-authenticated telemetry, and `collector-cloud` authenticates with a service principal. Grant a service principal **Monitoring Metrics Publisher** on the DCR. The deployment script does this only for the Container Apps collector. To create a new service principal with that role:

**bash**

```bash
az ad sp create-for-rbac --name <service-principal-name> \
    --role "Monitoring Metrics Publisher" \
    --scopes "$(jq -r .dataCollectionRuleResourceId.value <<< "$outputs")"
```

**pwsh**

```powershell
az ad sp create-for-rbac --name <service-principal-name> `
    --role "Monitoring Metrics Publisher" `
    --scopes $outputs.dataCollectionRuleResourceId.value
```

The command prints the client secret. Store it where only you can read it, not in source control and not in your shell history.

Set these environment variables before you start Compose. The repository ignores `.envrc`, so you can keep them there for [direnv](https://direnv.net/):

| Variable | Value |
| --- | --- |
| `CLIENT_ID` | The service principal's application (client) ID |
| `CLIENT_SECRET` | Its client secret |
| `TENANT_ID` | Its tenant ID |
| `TRACES_ENDPOINT` | `traceEndpoint` from the deployment outputs |

Role assignments can take a few minutes to take effect.

### 3. Start the local collectors

Create the input and state directories, then start both collectors:

**bash**

```bash
mkdir -p inbox collector-state
docker compose -f compose.full.yaml up -d
```

**pwsh**

```powershell
New-Item -ItemType Directory -Force inbox, collector-state | Out-Null
docker compose -f compose.full.yaml up -d
```

Keep `collector-state` for as long as you test: it holds the read positions and pending exports, and an empty directory makes the collector read every file in `inbox` again.

### 4. Record traces and hand them over

Run one or more sample agents as described in [quickstart step 5](quickstart.md#5-run-sample-agents). When `collector-local` has closed at least one file, copy the closed files to the inbox. This copy takes the place of the upload:

**bash**

```bash
cp file-exporter/traces-*-size.jsonl inbox/
```

**pwsh**

```powershell
Copy-Item file-exporter\traces-*-size.jsonl inbox\
```

Copy only the closed `traces-*-size.jsonl` files, not the active `traces-demo-agent.jsonl`. The copy skips the upload scripts' validation, including their 900 KiB per-record limit ([ADR 0010](decisions/0010-limit-uploaded-records-to-900-kib.md)). `collector-cloud` picks up new files within 10 seconds. Check its logs with `docker compose -f compose.full.yaml logs collector-cloud`, and look for the traces in Application Insights (`applicationInsightsName` in the outputs) as in [quickstart step 8](quickstart.md#8-wait-for-ingestion).

The replay collector in Container Apps runs as well. To test the upload path against it, follow [quickstart steps 6 and 7](quickstart.md#6-create-an-upload-sas-token) with this deployment's outputs.

## Operate the replay collector

The sections below apply to every deployment option. They describe how traces reach the share, and what the replay collector keeps, retries and can still lose. The commands themselves are in [quickstart steps 6 and 7](quickstart.md#6-create-an-upload-sas-token).

### Upload closed trace backups

Two roles take part, and they can be on different machines:

- The **issuer** runs `create-upload-sas.sh` or `create-upload-sas.ps1`, signed in with `az login`. The helper requests a [File service user delegation key](https://learn.microsoft.com/rest/api/storageservices/get-user-delegation-key-file) and never reads a storage account key. It clears inherited `AZURE_STORAGE_KEY`, `AZURE_STORAGE_CONNECTION_STRING` and `AZURE_STORAGE_SAS_TOKEN` for the request. The token covers only the named share, allows read and write over HTTPS, and is valid for 60 minutes by default and at most 10080 (seven days, the user delegation key limit). The helper needs an Azure CLI that supports `az storage share generate-sas --as-user`.
- The **uploader** runs `upload-traces.sh` or `upload-traces.ps1` with the token in `AZURE_STORAGE_SAS_TOKEN`. It needs no `az login`, Entra account or account key. The token is deliberately not user-bound, so a storage account that enforces user-bound SAS tokens does not support this setup.

The issuer needs **Storage File Delegator** at storage account scope or higher, plus data access to the share. The storage module grants the deploying user **Storage File Data Privileged Contributor** on the account, which covers data access but grants more than the token's read and write. **Storage File Delegator** has to be granted separately. A delegated SAS can never exceed the issuer's own permissions.

Read permission lets the uploader check whether a file exists; write permission lets it create files, upload ranges and rename. Requests carry `x-ms-file-request-intent: backup`, which applies the issuer's permissions; it does not sign in the uploader.

The token grants read and write on every file in the share, including the collector's state (see [Persistent replay checkpoints](#persistent-replay-checkpoints)). Keep its validity short, transfer it to the uploader securely, and keep it out of source control. The Azure CLI receives the token as a command argument, where local process inspection can see it, so do not enable shell tracing, CLI debug logging or terminal transcripts while it is in use.

For each file, the upload script:

1. Accepts only rotated `traces-*-size.jsonl` backups, never the active `traces-demo-agent.jsonl`.
2. Checks that every non-blank line is a JSON object of at most 900 KiB ([ADR 0010](decisions/0010-limit-uploaded-records-to-900-kib.md)), and uploads nothing from a file that fails. The check covers JSON syntax and shape, not the OTLP schema. The original backup is never changed.
3. Names the upload `traces-<source-id>-<sha256>.jsonl` and skips it if that name already exists.
4. Uploads to `<name>.tmp` with per-range MD5 validation, then publishes the file with a server-side rename ([ADR 0004](decisions/0004-demo-uploader-with-user-delegation-sas.md)).

A failure stops the script, and earlier files may already be published; rerunning it is safe. Keep the source ID stable, run one uploader per source ID at a time, and keep published files in place while reruns still need to detect them. After an uncertain rename, inspect the share before retrying.

Retain local backups until their upload succeeds, and size the exporter's backup retention for the longest offline period. Rotation is size-based, so traces can stay in the active file until enough new telemetry arrives to rotate it.

### Liveness probe

The Container Apps collector has a liveness probe on its `health_check` extension: `GET /` on port 13133, every 10 seconds after a 10-second delay, with a 3-second timeout. Three failed polls restart the container. The probe needs no ingress ([ADR 0008](decisions/0008-add-a-liveness-probe-to-the-replay-collector.md)).

In the pinned Collector v0.165.0, the extension reports healthy from startup until shutdown and ignores the status of individual components. The probe therefore restarts a collector that has exited, hung or lost its health endpoint. It does not detect failed or rejected exports, storage write errors, or a collector that keeps running while it loses records; watch the logs and metrics listed under [Durable replay export queue](#durable-replay-export-queue) for those.

When you upgrade the Collector, check whether components report recoverable errors to the health check. If they do, keep recoverable errors out of the liveness signal, or every long backend outage restarts a collector that is correctly retrying from its durable queue.

### Persistent replay checkpoints

Both replay configurations persist file fingerprints and read offsets with `file_storage/receiver`, with `fsync` enabled. After a restart, the receiver resumes known files at their saved offsets and reads new files from the beginning. Keep the receiver ID, the storage directory and the contents of published files unchanged.

| Runtime | State location |
| --- | --- |
| Compose (`compose.intake.yaml`, `compose.full.yaml`) | `./collector-state`, bind-mounted at `/var/lib/otelcol` |
| Azure Container Apps | The `replay` share, mounted a second time read-write at `/var/lib/otelcol` |

Checkpoints go to `receiver-state/` and the export queue to `exporter-state/`. The extensions create both directories, and neither matches the receiver's `traces-*.jsonl` pattern. In Azure, the state mount sets owner `10001:10001` and owner-only modes through SMB mount options. On Linux, make `./collector-state` writable by UID and GID `10001` before starting Compose, for example with `sudo chown 10001:10001 collector-state`.

Only one collector process may use the state at a time:

- Do not run both Compose replay modes against the same `collector-state`.
- Azure runs one replica in single-revision mode, but revisions can overlap during a deployment. Stop the old revision before a replacement uses the same state.
- The bbolt databases need working file locks, so do not mount the share with `nobrl`. Local container tests do not establish Azure SMB compatibility; check the startup logs for storage or locking errors.

Starting with empty state reads all retained input again, and so does clearing the state while the collector is stopped. Preserve the whole state directory, including the export queue, when containers are recreated. Checkpoints record what was read, not what the backend ingested. Checkpoints and queued records are not written in one transaction, so a crash can duplicate records. Clearing only the queue discards pending exports; clearing only the checkpoints can replay records that are already queued or delivered.

### Durable replay export queue

Both replay configurations persist the Azure Monitor export queue with `file_storage/exporter`, with `fsync` enabled, in `/var/lib/otelcol/exporter-state`. Batching happens after records enter the queue; there is no in-memory `batch` processor ([ADR 0007](decisions/0007-persist-the-replay-export-queue.md)).

| Setting | Value |
| --- | --- |
| Queue capacity | 64 MiB of serialized telemetry, two consumers. The capacity is logical and caps neither the database's size on disk nor process memory. |
| Batching | 64 KiB target, 200 ms flush, 900 KiB maximum. The maximum keeps requests below 1 MB, because Azure Monitor documents no OTLP request size limit. A single larger span cannot be split. |
| Input | At most four files read concurrently |
| Memory limiter | Checks every second, refuses data above the 300 MiB soft limit, forces garbage collection above the 400 MiB hard limit |
| Retry | Transient failures retried without a time limit; permanent rejections not retried |
| Full queue | Intake blocks until capacity is available |

Pending records resume export after a restart. Rebound compaction reclaims unused database space after a backlog drains, using a temporary directory `exporter-state/compaction` on the same filesystem ([ADR 0005](decisions/0005-compact-the-persistent-replay-export-queue.md)). Compaction pauses database access while it runs and needs room for both the original and the compacted database. The logs report `finished compaction` or `compaction failure`. An interrupted compaction can leave scratch files, which are not cleaned up at startup.

The queue makes replay survive crashes and outages, but it does not make it lossless. In the pinned Collector v0.165.0, the OTLP JSON File Receiver [records parsing and downstream errors but returns success to the file reader](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.165.0/receiver/otlpjsonfilereceiver/file.go), so its offset moves on regardless. A memory-limiter refusal, a malformed record, a storage write failure or a permanent rejection can lose records. Malformed JSON can be skipped without an error log or a refused-span count. A receiver's accepted count does not prove that the backend accepted the records, and accepted traces do not guarantee a Foundry Insights finding.

Watch the collector's logs and these internal metrics; Prometheus names can carry a `_total` suffix:

- `otelcol_exporter_queue_size` and `otelcol_exporter_queue_capacity`
- `otelcol_exporter_enqueue_failed_spans`
- `otelcol_exporter_send_failed_spans`
- `otelcol_receiver_refused_spans`

The Azure collector exports none of these by default; [Adapting and extending](adapting-extending.md#alerting-on-replay-failures) describes how to alert on them. Neither configuration deletes or age-filters source files, so keep them available for deliberate recovery, and investigate failures before resetting checkpoints.

The replay regression tests need Python 3 and a running Docker daemon:

```bash
python3 tests/test_receiver_persistence.py
```

They run the pinned Collector with synthetic traces against local output or a local HTTP endpoint. They cover container recreation, recovery of queued exports after abrupt termination, transient and permanent rejection, a full queue, malformed and appended input, new files, and compaction with pending exports followed by delivery and a restart. They do not establish Azure SMB compatibility, crash consistency during compaction, or ingestion into Azure Monitor.

## Delete the Azure resources

Each deployment option puts everything it creates into the resource group you passed to the deployment script, so deleting that resource group removes the deployment. Stop the local collectors first, so nothing keeps writing to the share or exporting to the deleted endpoint. `az group delete` asks for confirmation and waits until Azure has deleted every resource in the group. Your local `file-exporter`, `inbox` and `collector-state` directories stay on disk until you delete them.

### Delete a full deployment

**bash or pwsh**

```bash
docker compose down
az group delete --name offline-replay
```

Azure soft-deletes the Foundry account for 48 hours instead of removing it at once ([recover or purge deleted resources](https://learn.microsoft.com/azure/ai-services/recover-purge-resources)). The account name derives from the resource group, `namePrefix` and `deploymentSeed`, so redeploying with the same values into a resource group of the same name fails until the deleted account is purged. To purge it, use the `foundryAccountName` output, or the `${namePrefix}-foundry-${suffix}` name shown in the portal under the deleted resources:

**bash**

```bash
az cognitiveservices account purge --name <foundry-account-name> \
    --resource-group offline-replay --location swedencentral
```

**pwsh**

```powershell
az cognitiveservices account purge --name <foundry-account-name> `
    --resource-group offline-replay --location swedencentral
```

Purging removes the account and its model deployment permanently. If you passed existing Cosmos DB, AI Search or agent storage resources by resource ID and they are in the same resource group, deleting the group deletes them as well.

### Delete a collector for an existing Foundry

The deployment script granted the collector's managed identity a role on your existing data collection rule, which lives outside the collector's resource group. Remove that role assignment before you delete the resource group, while the identity still exists, using `collectorPrincipalId` and `dataCollectionRuleResourceId` from the deployment outputs:

**bash**

```bash
az role assignment delete --assignee <collector-principal-id> \
    --role "Monitoring Metrics Publisher" --scope <data-collection-rule-resource-id>
az group delete --name offline-replay
```

**pwsh**

```powershell
az role assignment delete --assignee <collector-principal-id> `
    --role "Monitoring Metrics Publisher" --scope <data-collection-rule-resource-id>
az group delete --name offline-replay
```

This leaves your Foundry project and Application Insights resource as they are. If the [enable-OTLP tool](../tools/enable-otlp/README.md) created an Azure Monitor workspace (`amw-<random hex>`) in the Application Insights resource group, it stays in place too: it now backs the OTLP ingestion of that Application Insights resource.

### Delete a development deployment

**bash or pwsh**

```bash
docker compose -f compose.full.yaml down
az group delete --name offline-dev
az ad app delete --id <client-id>
```

The last command deletes the app registration that `az ad sp create-for-rbac` created, together with its service principal and client secret. Its role assignment goes away with the data collection rule. Remove the credentials from `.envrc` as well.
