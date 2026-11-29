# Foundry + replay collector

The root deployment scripts compose the complete Standard Agent Setup with the
existing replay collector. They deploy this scenario's Foundry/monitoring stage,
then deploy [`02-collector`](../02-collector/main.bicep) with the returned endpoint,
DCR, collector prefix, and collector Storage name, and grant the collector
Monitoring Metrics Publisher on that DCR. This does not call the standalone
enable-OTLP tools or PATCH App Insights from a script.

## Deploy

Copy `template.bicepparam` to `replay.bicepparam` and edit it. From the repository
root:

```bash
./deploy.sh offline-replay ./infra/01-foundry/replay.bicepparam swedencentral
```

```powershell
./deploy.ps1 -ResourceGroup offline-replay -ParametersFile ./infra/01-foundry/replay.bicepparam -Location swedencentral
```

Azure CLI is required; Bash also needs `jq`, and PowerShell needs 7.0 or later.
`main.bicep` alone creates only the Foundry/monitoring stage, not the collector.
Use the root scripts for the complete scenario. The scripts resolve the collector
template relative to their own location, not to the caller's working directory.

`location` is an explicit Bicep parameter constrained to the pinned sample's
supported regions. Normally match it to the root script's resource-group location
argument. Foundry and its monitoring use the parameter; the collector uses the
resource group's actual location. Bicep's strict enum typing prevents using
`resourceGroup().location` directly as the sample's region input.

Verify availability and subscription quota for the configured model, version,
SKU, and capacity. This wrapper defaults to GPT-5.2, version `2025-12-11`,
`GlobalStandard`, capacity `250`. Capacity is in units of 1,000 tokens per
minute, so the default rate limit is 250,000 tokens per minute; the
deployment fails if your subscription's quota for the model is lower. Region constraints do not guarantee model
availability, access, or quota. GPT-5 or a newer GPT model is required for
[on-demand Insights](../../tools/generate-insights/README.md). The vendored
sample's defaults are unchanged; this wrapper and its example parameters
override them. Existing parameter files retain their explicit model/version;
edit both values to select GPT-5.2. GPT-4.1 must be updated to a compatible
model/version for Insights. Changing the model
creates a new deployment; it does not delete the old one.

Keep `deploymentSeed` unchanged on reruns. It replaces the upstream timestamp
input. The stable four-character suffix derives from the resource group ID, full
`namePrefix`, and seed, including the full prefix even when Storage truncates it.
Changing the prefix or seed selects new Foundry/dependency and replay Storage
names; it does not delete old resources.

`namePrefix` is the common naming root for all newly created top-level
infrastructure resources. Use 2-22 lowercase letters, digits, and nonconsecutive
hyphens, starting with a letter and ending with a letter or digit.

| Resource | Name |
| --- | --- |
| Foundry account | `${namePrefix}-foundry-${suffix}` |
| Cosmos DB / AI Search | `${namePrefix}-cosmos-${suffix}` / `${namePrefix}-search-${suffix}` |
| Agent / replay Storage | `${storagePrefix}agt${suffix}` / `${storagePrefix}rpl${suffix}` |
| First Foundry project | `offline-agents` by default, independently configurable |

`storagePrefix` is `namePrefix` with hyphens removed, truncated to 17 characters.
The three-character purpose code and four-character suffix keep each Storage
account within Azure's 24-character lowercase-alphanumeric limit. Monitoring
and ACA resources retain their `${namePrefix}-...` names.

The first project's actual name has no prefix or uniqueness suffix. Its display
name defaults to `firstProjectName`, with an optional `displayName` override.
Existing resources supplied by ID are reused without renaming. Scoped child
names, deployment records, GUID role assignments, and platform-generated
resources are not subject to the common top-level prefix convention.

**Existing deployments:** remove `aiServices` from older parameter files; it is
replaced by the shared `namePrefix`. The corrected naming and project default
select new Foundry/dependency/Storage resources rather than renaming old ones.
An existing collector can switch to a new, empty replay share. Old resources and
data remain; no data is migrated or copied automatically.

The wrapper also accepts project description/display name, capability-host names,
and existing Cosmos DB, Search, and agent Storage resource IDs. Those optional
resources retain the upstream requirements; an existing Cosmos DB account needs
capacity for the three agent containers (see the
[upstream README](vendor/standard-agent-setup/README.md)).

## Resources, permissions, and outputs

The setup includes Foundry account/project, model deployment, Cosmos DB, AI
Search, agent Storage, capability hosts, connections, and role assignments, plus
workspace-based App Insights, Azure Monitor workspace, and collector ACA/Files
infrastructure. These resources incur costs; this is not the minimal collector
scenario. Networking follows the upstream public-network setup.

The upstream sample requires Foundry Account Owner and Role Based Access
Administrator permissions. Also grant permission to create the monitoring/ACA/
Storage resources and assign the collector publishing role on the managed DCR,
which may reside in a separate managed resource group. Resource providers must
be registered. Deploy as a user: the existing shared Storage module assigns a
file-data role to `deployer().objectId` with principal type `User`.

The Foundry stage also assigns **Foundry User**
(`53ca6127-db72-4b80-b1b0-d745d6d5456d`) to `deployer().objectId` on the parent
Foundry account, granting the deploying user data-plane access to its projects.
Existing project-identity role assignments remain unchanged. The caller must
already have permission to create resources and role assignments; this grant
does not bootstrap deployment permissions. It takes effect on deployment and
may require time for Azure RBAC propagation.

Storage and logs serve distinct purposes:

- The sample's agent Storage holds agent-service data; collector Storage holds
  the `replay` Azure Files share. They are separate accounts.
- `${namePrefix}-foundry-law` backs App Insights telemetry;
  `${namePrefix}-law` holds ACA diagnostics.
- `${namePrefix}-foundry-amw` is the managed OTLP Azure Monitor workspace.

[`infra/modules/monitor.bicep`](../modules/monitor.bicep), also used by development,
sets the App Insights workspace link, enables ingestion mode, and disables local
authentication. The upstream sample's own App Insights deployment is disabled to
avoid duplicate destinations. The wrapper creates its Foundry App Insights
connection using the sample's connection pattern and reuses its project identity
Log Analytics Reader and Privileged Monitoring Data Reader assignments.

The wrapper also grants **Foundry User** to the **project managed identity**
on the parent Foundry account. This permits model access for Insights analysis;
it is separate from the calling user's or application's project permissions.
The assignment uses a deterministic name and does not change vendored modules.
Allow time for RBAC propagation before running Insights.

That connection uses the upstream `ApiKey`/connection-string representation.
With local ingestion authentication disabled, hosted agents that export directly
must support and be configured for Entra-authenticated telemetry; this scenario
does not add hosted-agent SDK configuration or publisher roles. The replay
collector uses its managed identity and the explicit DCR publishing role.

The scripts return combined ARM-style outputs (`type`/`value`), including Foundry
account/project IDs, App Insights/monitoring IDs, trace endpoint/DCR, collector
principal/app name, and replay Storage/share names. No connection string is
exposed. These outputs do not prove collector receipt, ingestion, query
availability, or Foundry Insights findings.

The Foundry stage also returns `foundryProjectName`, `foundryProjectEndpoint`,
`foundryModelEndpoint`, `foundryModelDeploymentName`, and `foundryModelVersion`.
The endpoint wrapper reads the provisioned resources' endpoint properties.
Use the project endpoint for registration and Insights. The model endpoint is
the Azure OpenAI base URL (for example, `https://<account>.openai.azure.com/`);
append `openai/v1/` for the [OpenAI v1 API](https://learn.microsoft.com/en-us/azure/foundry/how-to/develop/sdk-overview).
The model deployment name is the selected `modelName` parameter, including
overrides, not necessarily the default.

After all stages and the publishing-role assignment succeed, both root scripts
print a concise allowlisted summary of endpoints/model and replay/monitoring
resources to stderr. JSON stdout remains suitable for command substitution or
`ConvertFrom-Json`. Collector-only and development summaries omit Foundry
values. SAS tokens, keys and connection strings are not part of the summary.

Failures stop later stages and retain provisioned resources. Inspect the failed
deployment before retrying with the same seed. No resources are automatically
deleted or rolled back, and no trace files are transferred.

## Upstream provenance

The vendored Bicep source is from
[microsoft-foundry/foundry-samples, Standard Agent Setup](https://github.com/microsoft-foundry/foundry-samples/tree/17cd7b5b39412c4afb6f5805fd6ecd7f6ee12629/infrastructure/infrastructure-setup-bicep/41-standard-agent-setup),
revision `17cd7b5b39412c4afb6f5805fd6ecd7f6ee12629`.
Its [MIT license](vendor/standard-agent-setup/LICENSE) and README are retained.
Generated `azuredeploy.json` is not vendored; the Bicep source is compiled locally.
`.gitattributes` checks the vendored tree out with LF line endings, so the
unchanged files stay byte-identical to the pinned upstream revision regardless of
`core.autocrlf`.

Only `main.bicep` differs from upstream: it uses the common prefix and stable
prefix-aware suffix, normalizes Storage names, keeps the project name independent
(default `offline-agents`), and adds composition outputs for account name/ID,
project ID/principal ID, and the replay Storage name. All 13 child modules are
unchanged. The wrapper passes `deployApplicationInsights=false` and
`deploymentTimestamp=deploymentSeed`; the monitoring/connection integration and
deploying-user role assignment are outside the vendored tree.

Current Bicep reports the upstream project's `capabilityHostKind` property as a
schema warning (BCP037). The sample's resource definition is retained. Compilation
and offline tests do not establish that preview APIs or capability hosts will
deploy successfully in a specific subscription.

## Offline validation

```bash
az bicep build --file infra/01-foundry/main.bicep --stdout
az bicep build-params --file infra/01-foundry/template.bicepparam --stdout
python3 -B -m unittest discover -s tests -p test_deploy.py
python3 -B -m unittest discover -s tests -p test_infra_naming.py
shellcheck deploy.sh
```

Naming tests compile all three entry points and evaluate their naming bindings
with offline scope/hash stubs; they check prefix propagation, service limits,
project defaults, and preserved standalone Storage names. They do not reproduce
Azure's exact `uniqueString` hash.

The script tests mock Azure CLI and never deploy resources. To exercise PowerShell
without a host installation, use the isolated runtime documented in the
[enable-OTLP checks](../../tools/enable-otlp/README.md#offline-checks), setting
`POWERSHELL_TEST_IMAGE` for the deployment tests as well. Containers disable
networking and mount only the relevant script/template and mock fixtures.
