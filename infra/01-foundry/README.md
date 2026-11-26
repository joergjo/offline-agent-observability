# Foundry + replay collector

The root deployment scripts compose the complete Standard Agent Setup with the
existing replay collector. They deploy this scenario's Foundry/monitoring stage,
then deploy [`02-collector`](../02-collector/main.bicep) with the returned endpoint,
DCR, and collector prefix, and grant the collector Monitoring Metrics Publisher
on that DCR. This does not call the standalone enable-OTLP tools or PATCH App
Insights from a script.

## Deploy

Copy `template.bicepparam` to `replay.bicepparam` and edit it. From the repository
root:

```bash
./deploy.sh offline-replay ./infra/01-foundry/replay.bicepparam westeurope
```

```powershell
./deploy.ps1 -ResourceGroup offline-replay -ParametersFile ./infra/01-foundry/replay.bicepparam -Location westeurope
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
SKU, and capacity. The sample defaults to GPT-4.1, version `2025-04-14`,
`GlobalStandard`, capacity `40`. Region constraints do not guarantee model
availability or quota.

Keep `deploymentSeed` unchanged on reruns. It replaces the upstream timestamp
input, stabilizing its resource-group-specific name suffix. Changing the seed
selects new Foundry/dependency names; it does not delete old resources.
`namePrefix` independently controls monitoring and collector names. The sample's
`aiServices` account prefix is limited to nine characters.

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

Failures stop later stages and retain provisioned resources. Inspect the failed
deployment before retrying with the same seed. No resources are automatically
deleted or rolled back, and no trace files are transferred.

## Upstream provenance

The vendored Bicep source is from
[microsoft-foundry/foundry-samples, Standard Agent Setup](https://github.com/microsoft-foundry/foundry-samples/tree/17cd7b5b39412c4afb6f5805fd6ecd7f6ee12629/infrastructure/infrastructure-setup-bicep/41-standard-agent-setup),
revision `17cd7b5b39412c4afb6f5805fd6ecd7f6ee12629`.
Its [MIT license](vendor/standard-agent-setup/LICENSE) and README are retained.
Generated `azuredeploy.json` is not vendored; the Bicep source is compiled locally.

The only source change in the vendored tree is four top-level composition
outputs in `main.bicep`: account name/ID and project ID/principal ID. All 13 child
modules are unchanged. The wrapper passes `deployApplicationInsights=false` and
`deploymentTimestamp=deploymentSeed`; the monitoring/connection integration is
outside the vendored tree.

Current Bicep reports the upstream project's `capabilityHostKind` property as a
schema warning (BCP037). The sample's resource definition is retained. Compilation
and offline tests do not establish that preview APIs or capability hosts will
deploy successfully in a specific subscription.

## Offline validation

```bash
az bicep build --file infra/01-foundry/main.bicep --stdout
az bicep build-params --file infra/01-foundry/template.bicepparam --stdout
python3 -B -m unittest discover -s tests -p test_deploy.py
shellcheck deploy.sh
```

The script tests mock Azure CLI and never deploy resources. To exercise PowerShell
without a host installation, use the isolated runtime documented in the
[enable-OTLP checks](../../tools/enable-otlp/README.md#offline-checks), setting
`POWERSHELL_TEST_IMAGE` for the deployment tests as well. Containers disable
networking and mount only the relevant script/template and mock fixtures.
