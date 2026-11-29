# Setup guide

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

Every collector configuration in `otel-collector-config/` deliberately sets the
collector's own log level to `debug`, including the Azure Container Apps
collector, to simplify troubleshooting. In Azure, these logs go to the
Container Apps environment's Log Analytics workspace, so expect a higher log
volume and ingestion cost than at `info` level.

The Azure Container Apps collector has a liveness probe on the `health_check`
extension (`GET /` on port 13133), polled every 10 seconds after a 10-second
delay, with a 3-second timeout. Three failed polls restart the container. The
probe needs no ingress. In the pinned Collector v0.165.0, the extension
reports healthy from startup until shutdown and ignores the status of
individual components. The probe therefore detects a collector that has
exited, hung, or lost its health endpoint. It does not detect failed or
rejected exports, storage write errors, or a collector that keeps running
while it loses records. Detect those through Collector logs and the internal
metrics listed under
[Durable replay export queue](#durable-replay-export-queue). Enabling the
`extension.healthcheck.useComponentStatus` feature gate does not change this:
in a local test with v0.165.0, the exporter and receiver reported OK during
backend outages, permanent rejections and a full state volume. When you
upgrade the Collector, check whether components report recoverable errors to
the health check. If they do, keep recoverable errors out of the liveness
signal, or set the recovery duration well above expected backend outages:
otherwise every long outage restarts a collector that is correctly retrying
from its durable queue.

The deployment scripts require Azure CLI; Bash also requires `jq`, and
PowerShell requires version 7.0 or later. Deploy as a user: the shared Storage
module assigns file-data permissions to the deployer's user principal.
Both helpers print a non-secret summary to stderr and return ARM-style JSON on
stdout. The Foundry outputs include the project/model endpoints and selected
model deployment name; see the [Foundry guide](../infra/01-foundry/README.md#resources-permissions-and-outputs).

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

Generate a token using `create-upload-sas.sh` or `create-upload-sas.ps1`. Both
default to 60 minutes of validity, permit HTTPS only, and scope access to the
specified existing share, not the whole storage account. The optional third
Bash argument or PowerShell `-ValidityMinutes` sets the validity in minutes
(at most seven days, the user-delegation key limit). Both print only the token
to stdout, suitable for command substitution:

```bash
AZURE_STORAGE_SAS_TOKEN=$(./create-upload-sas.sh <storage-account> replay 60) || exit
export AZURE_STORAGE_SAS_TOKEN
```

```powershell
$env:AZURE_STORAGE_SAS_TOKEN = ./create-upload-sas.ps1 -StorageAccount <storage-account> `
    -Share replay -ValidityMinutes 60
```

Run the helper on the **issuer** machine, using Azure CLI with
`az storage share generate-sas --as-user` support (currently preview).
Bash also requires `jq`; the PowerShell helper requires PowerShell 7.0+ but no `jq`.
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
newline after every record. Incomplete JSON or a record larger than 900 KiB
aborts that file's upload. That is the replay exporter's batch maximum, so no
single record forces a request above 1 MB.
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
The storage extensions create `receiver-state/` and `exporter-state/`
automatically. Neither directory matches the receiver's `traces-*.jsonl` glob.
The additional Azure mount
exposes the same share read/write, so these paths are not a security boundary:
the share-scoped uploader SAS can also access both state directories.

Create `inbox` and `collector-state` before starting Compose. On Linux,
ensure `collector-state` is writable by the image's UID/GID `10001:10001`
(for example, `sudo chown 10001:10001 collector-state`). Azure's state mount
sets that ownership and owner-only file/directory modes through SMB mount
options. The collector configuration is embedded by `infra/modules/collector.bicep`;
redeploy the collector through your existing setup to apply configuration changes.
No separate share or pre-created state directory is needed.

Only **one Collector process** may use these state databases. Do not run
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
entire state directory across container recreation, including the export queue
described below. Checkpoints record reads, not backend ingestion. Receiver
checkpoints and queued records are not one transaction, so a crash can still
duplicate records. Clearing only the queue discards pending exports; clearing
only checkpoints can replay records that are already queued or delivered.
This is not an exactly-once delivery mechanism.

### Durable replay export queue

Both replay configurations persist the Azure Monitor export queue through
`file_storage/exporter`, with `fsync` enabled, in
`/var/lib/otelcol/exporter-state`. This is `./collector-state/exporter-state/`
for Compose and `exporter-state/` in the existing Azure Files share for Container
Apps. Exporter batching happens after records enter the durable queue; there is
no separate in-memory batch processor.

The queue holds up to 64 MiB of serialized telemetry, with two export
consumers. This logical capacity does not cap the database's allocated size or
process memory. Batches target 64 KiB, flush after 200 ms, and have a 900 KiB
splitting limit, which deliberately keeps requests below 1 MB because Azure
Monitor documents no OTLP request size limit; a single oversized span cannot be
split into smaller spans. The receiver reads at most four files concurrently. A
memory limiter checks every second, refuses data above the 300 MiB soft limit,
and forces garbage collection above the 400 MiB hard limit, leaving headroom in
the 0.5 GiB Azure container. These settings do not change the receiver's
per-record limits or uploader validation.

Transient export failures are retried without a time limit. When the queue is
full, intake blocks until capacity becomes available rather than immediately
rejecting queued data. Persisted pending records resume export after a Collector
restart. Permanent rejection is not retried. Inspect Collector logs and internal
metrics, particularly `otelcol_exporter_queue_size`,
`otelcol_exporter_queue_capacity`, `otelcol_exporter_enqueue_failed_spans`,
`otelcol_exporter_send_failed_spans`, and `otelcol_receiver_refused_spans`.
Prometheus counter names can include a `_total` suffix.

The exporter database uses rebound compaction to reclaim unused space after a
backlog drains. The extension compares total database size with estimated live
data, rather than using the queue metric alone. [ADR 0005](decisions/0005-compact-the-persistent-replay-export-queue.md#decision-details)
records the configured thresholds and check interval.

The extension creates `/var/lib/otelcol/exporter-state/compaction` for temporary
databases on the same mounted filesystem as the queue. It pauses database access
while compacting, and needs space for both the original and compacted database.
Collector logs report `finished compaction` on success or `compaction failure`
on a failed attempt. Startup compaction and startup scratch-file cleanup are
disabled. Interrupted compaction can leave scratch files in that directory.
Compaction does not delete uploaded traces or receiver checkpoints.

This improves crash recovery for queued records, but does not guarantee lossless
replay. In the pinned Collector v0.165.0, the OTLP JSON File Receiver
[records parsing and downstream errors but returns success to the file reader](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.165.0/receiver/otlpjsonfilereceiver/file.go).
Memory-limit refusal, malformed records, storage write failure, or permanent
export rejection can still lose records despite saved offsets. A receiver
accepted counter is not proof of backend acceptance. Malformed JSON can be
skipped without an error log or a positive refused-span counter because parsing
fails before the receiver has a span count. Keep source files available
for deliberate recovery, and investigate failures before resetting checkpoints.
Neither configuration deletes or age-filters source files. OTLP acceptance
does not establish that Foundry Insights produced a finding.

Run the replay regression tests with Python 3 and a running Docker daemon:

```bash
python3 tests/test_receiver_persistence.py
```

They run the pinned Collector with synthetic traces and local output or a local
HTTP endpoint instead of Azure authentication/export. Both receiver configs
are exercised through container recreation, queued export recovery after abrupt
termination, transient and permanent rejection, queue saturation, malformed
input, appended input, and newly arrived files. They also measure database
shrinkage during rebound compaction while some exports remain pending, then
verify their delivery and a subsequent restart. These tests do not establish
Azure SMB compatibility, crash consistency during compaction, or Azure ingestion.
