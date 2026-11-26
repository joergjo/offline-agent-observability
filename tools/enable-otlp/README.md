# Enable OTLP on Application Insights

These tools link an existing Application Insights resource to an Azure Monitor
workspace using `az rest`. The PATCH changes only
`properties.AzureMonitorWorkspaceResourceId`; it does not replace the resource,
change its Log Analytics association, or alter local-authentication settings.

## Run

Sign in using Azure CLI (`az login`). Bash requires `jq` and runs on macOS/Linux
(or WSL); PowerShell requires version 7.4 or later. Both require Azure CLI.

```bash
APP_INSIGHTS_ID='/subscriptions/<subscription-id>/resourceGroups/<group>/providers/Microsoft.Insights/components/<app>'
./tools/enable-otlp/enable-otlp.sh "$APP_INSIGHTS_ID"

# Optional: select an existing Azure Monitor workspace.
WORKSPACE_ID='/subscriptions/<subscription-id>/resourceGroups/<group>/providers/Microsoft.Monitor/accounts/<workspace>'
./tools/enable-otlp/enable-otlp.sh "$APP_INSIGHTS_ID" "$WORKSPACE_ID"
```

```powershell
$appInsightsId = '/subscriptions/<subscription-id>/resourceGroups/<group>/providers/Microsoft.Insights/components/<app>'
./tools/enable-otlp/enable-otlp.ps1 -ApplicationInsightsResourceId $appInsightsId

$workspaceId = '/subscriptions/<subscription-id>/resourceGroups/<group>/providers/Microsoft.Monitor/accounts/<workspace>'
./tools/enable-otlp/enable-otlp.ps1 -ApplicationInsightsResourceId $appInsightsId -AzureMonitorWorkspaceResourceId $workspaceId
```

Full resource IDs select the target subscriptions without changing the active
Azure CLI account context. The current CLI sign-in must have access to them.
The caller needs Application Insights read/write and Azure Monitor workspace
read permissions, plus workspace write permission in the App Insights resource
group when creating a workspace (for example, Contributor at the relevant
scopes). Resource providers must be registered and the region must support OTLP.
Azure enforces any additional authorization or association requirements.

Without a workspace argument, the tool reuses the current workspace link. If
none exists, it creates `amw-<random hex>` in the App Insights resource group and
location with public network access enabled. A supplied ID explicitly replaces
any different existing link; the old workspace is not deleted.

The tool waits for workspace provisioning before PATCHing, then for the selected
link and nonempty OTLP endpoint/DCR properties, and a successful App Insights
provisioning state when the API reports one. Each stage polls every 10 seconds
for up to 10 minutes (Azure REST calls can add request latency). REST errors and
terminal provisioning failures abort immediately. Progress/errors go to stderr;
stdout contains only the final JSON:

```json
{
  "applicationInsightsResourceId": "/subscriptions/.../providers/Microsoft.Insights/components/app",
  "azureMonitorWorkspaceResourceId": "/subscriptions/.../providers/Microsoft.Monitor/accounts/workspace",
  "traceEndpoint": "https://.../otlp/v1/traces",
  "dataCollectionRuleResourceId": "/subscriptions/.../providers/Microsoft.Insights/dataCollectionRules/rule"
}
```

Use `traceEndpoint` and `dataCollectionRuleResourceId` for the
[`02-collector-only` parameters](../../infra/02-collector-only/template.bicepparam).
The tools do not assign DCR publishing permissions to the collector; the root
deployment scripts handle that. Provisioned properties do not establish collector
receipt, successful ingestion, query availability, or Foundry Insights findings.

Failures do not roll back the link or delete Azure resources. The tool reports a
new workspace's ID before creation and again on subsequent failure, including
uncertain creation outcomes. After a timeout, inspect the resource before
retrying. If workspace creation succeeded but linking failed, supply that ID on
the next run to avoid creating another workspace.

## Offline checks

Tests use a mock Azure CLI and mock polling delays; they never contact Azure.

```bash
python3 -m unittest discover -s tools/enable-otlp/tests
bash -n tools/enable-otlp/enable-otlp.sh
shellcheck tools/enable-otlp/enable-otlp.sh
```

PowerShell tests use installed `pwsh`, or skip when it is absent. To run them
with Docker instead, pull an official PowerShell image first, then set
`POWERSHELL_TEST_IMAGE`:

```bash
docker pull --platform linux/amd64 mcr.microsoft.com/powershell:7.4-ubuntu-22.04
POWERSHELL_TEST_IMAGE=mcr.microsoft.com/powershell:7.4-ubuntu-22.04 \
  python3 -m unittest discover -s tools/enable-otlp/tests
```

The test containers have networking disabled and mount only this tool directory
and temporary mock fixtures, not Azure credentials.
