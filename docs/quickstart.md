# Quickstart

This guide runs the whole reference implementation on one machine. You deploy Foundry and the cloud collector, record traces from the sample agents with a local collector, upload them to Azure, and ask Foundry to generate Insights from them. Most of the time goes into waiting for the deployment and for ingestion.

It assumes your machine meets the [hardware and software requirements](prerequisites.md), and that you also have:

- `jq` for trace uploads, and Bash or PowerShell 7.4 or later.
- Ollama running locally with the model pulled: `ollama pull gemma4:26b` for the default model. To choose another, see [model selection](sample-agents.md#model-selection). You don't need Ollama if you use the [sample traces](#5c-or-use-the-sample-traces) instead.
- An Azure subscription in which you can create resources and role assignments. The [Foundry deployment README](../infra/01-foundry/README.md#resources-permissions-and-outputs) lists the exact permissions.

Each step shows the commands for Bash on macOS (**bash**) and for PowerShell on Windows (**pwsh**). A block marked **bash or pwsh** works in both. After step 1, run all commands from the repository root, and keep the same terminal session open so the shell variables carry from one step to the next.

> [!NOTE]
> The deployment creates billable resources, including a GPT-5.2 model deployment by default, Cosmos DB, AI Search and Azure Container Apps. Generating Insights also incurs model charges.

## 1. Clone the repository

**bash or pwsh**

```bash
git clone https://github.com/joergjo/offline-agent-observability.git
cd offline-agent-observability
```

## 2. Deploy Foundry and the cloud collector

Sign in, then copy the parameter template and review it:

**bash**

```bash
az login
cp infra/01-foundry/template.bicepparam infra/01-foundry/replay.bicepparam
```

**pwsh**

```powershell
az login
Copy-Item infra\01-foundry\template.bicepparam infra\01-foundry\replay.bicepparam
```

In `replay.bicepparam`, check at least `namePrefix`, `location` and the model settings. The default is `gpt-5.2`, version `2025-12-11`, with a rate limit of 250,000 tokens per minute (`modelCapacity = 250`). Insights needs GPT-5 or newer, so verify model availability and quota in your region. Existing parameter files retain their explicit model settings until you edit them. Keep `deploymentSeed` unchanged if you redeploy later. `replay.bicepparam` is git-ignored.

Before you deploy for the first time, update the Azure CLI's Bicep tooling to the latest version:

**bash or pwsh**

```bash
az bicep upgrade
```

Deploy and keep the outputs. Use the same region as `location`. This quickstart names the resource group `offline-replay`. You can choose any other name; if you do, use it in every later command that names the resource group, including the clean-up step.

**bash**

```bash
outputs=$(./deploy.sh offline-replay ./infra/01-foundry/replay.bicepparam swedencentral)
```

**pwsh**

```powershell
$outputs = .\deploy.ps1 -ResourceGroup offline-replay -ParametersFile .\infra\01-foundry\replay.bicepparam -Location swedencentral | ConvertFrom-Json
```

The script deploys Foundry and monitoring first, then the collector in Azure Container Apps. It then gives the collector permission to publish to the data collection rule. Progress and a non-secret endpoint/model and replay-resource summary go to stderr; the deployment outputs are printed as JSON on stdout.

## 3. Register the sample agents in Foundry

Export the returned project endpoint, then register the flawed variant of all four sample agents as external agents:

**bash**

```bash
export FOUNDRY_PROJECT_ENDPOINT=$(jq -r .foundryProjectEndpoint.value <<< "$outputs")
uv run --project tools/register-agents tools/register-agents/register_sample_agents.py
```

**pwsh**

```powershell
$env:FOUNDRY_PROJECT_ENDPOINT = $outputs.foundryProjectEndpoint.value
uv run --project tools\register-agents tools\register-agents\register_sample_agents.py
```

You can safely run the tool again: existing matching registrations are skipped. Foundry links traces to an agent by matching the registration's ID with the `gen_ai.agent.id` attribute on its spans. See the [register-agents README](../tools/register-agents/README.md) for details.

Once registered, Foundry shows the agents as _external_ agents.

![External agents in Foundry](media/agents-in-foundry.png)

## 4. Start the local collector

**bash or pwsh**

```bash
docker compose up -d
```

The collector listens for OTLP/gRPC on `localhost:4317` and writes traces as JSON Lines to `file-exporter/traces-demo-agent.jsonl`. When that file reaches 1 MB, the collector closes it and renames it to `traces-demo-agent-<timestamp>-size.jsonl`. Only these closed files are uploaded in step 7.

From here until step 6, nothing needs Azure: the agents and the local collector stand in for the disconnected site.

## 5. Run sample agents

### 5a. Run the model

Open a second terminal window and start the model with Ollama:

**bash or pwsh**

```bash
ollama run gemma4:26b
```

For another model, use its name in the Ollama commands and pass `--model <name>` to each agent below. C# application flags follow the `--` separator, for example `dotnet run --project src/DemoAgent.Maf -c Release -- --model gemma4:e4b` from its sample directory.

### 5b. Run one or more agents

Each agent runs the same maintenance-triage task 10 times by default. The default variant is deliberately flawed; `--healthy` runs the control variant. Only the flawed agents are registered, so run the default variant to get Insights.

Run any of these commands from the repository root. Each one changes into the sample's directory, runs the agent and returns to the root.

**bash**

```bash
# C# / Agent Framework
(cd sample-agents/demo-agent-cs-maf && dotnet run --project src/DemoAgent.Maf -c Release)
# Go / Genkit
(cd sample-agents/demo-agent-go-genkit && go run .)
# Go / ADK
(cd sample-agents/demo-agent-go-adk && go run .)
# Python / LangChain
(cd sample-agents/demo-agent-py-langchain && uv run demo-agent-py-langchain)
```

**pwsh**

```powershell
# C# / Agent Framework
Push-Location sample-agents\demo-agent-cs-maf; dotnet run --project src\DemoAgent.Maf -c Release; Pop-Location
# Go / Genkit
Push-Location sample-agents\demo-agent-go-genkit; go run .; Pop-Location
# Go / ADK
Push-Location sample-agents\demo-agent-go-adk; go run .; Pop-Location
# Python / LangChain
Push-Location sample-agents\demo-agent-py-langchain; uv run demo-agent-py-langchain; Pop-Location
```

[Sample agents](sample-agents.md) explains the scenario, the deliberate flaws and what to look for in the traces.

Before you continue, check that the collector has closed at least one file:

**bash**

```bash
ls file-exporter/traces-*-size.jsonl
```

**pwsh**

```powershell
Get-ChildItem file-exporter\traces-*-size.jsonl
```

One run of 10 usually writes about 1 MB of traces. If no closed file exists yet, run an agent again.

### 5c. Or use the sample traces

If your machine can't run the model, skip steps 4, 5a and 5b. The [`sample-traces`](../sample-traces) folder holds one closed trace file per sample, recorded with the flawed variant between 08:56 and 09:14 UTC on 30 November 2026. Their names already match the `traces-*-size.jsonl` pattern the upload scripts accept. Upload them in step 7, and widen the analysis window in step 9.

> [!NOTE]
> The sample traces keep their original timestamps, so they age. Step 9 can analyze them only until 28 February 2027. After that date, record your own traces with the sample agents instead.

## 6. Create an upload SAS token

Create a short-lived user delegation SAS token for the collector's Azure Files share. It is signed with your Microsoft Entra identity, not a storage account key:

**bash**

```bash
storage=$(jq -r .storageAccountName.value <<< "$outputs")
share=$(jq -r .fileShareName.value <<< "$outputs")
sas=$(./create-upload-sas.sh "$storage" "$share" 60)
```

**pwsh**

```powershell
$storage = $outputs.storageAccountName.value
$share = $outputs.fileShareName.value
$sas = .\create-upload-sas.ps1 -StorageAccount $storage -Share $share -ValidityMinutes 60
```

The validity period is in minutes (default 60, maximum 10080). Both helpers print only the token; capture it rather than displaying it, and keep shell tracing, debug logging and terminal transcripts disabled. The issuer needs Storage File Delegator plus file data-access permissions; see the [user guide](user-guide.md#upload-closed-trace-backups).

## 7. Upload the traces

Export the token and upload the closed trace files. The source ID (`site-01` here) identifies where the traces came from and becomes part of the uploaded file names:

**bash**

```bash
export AZURE_STORAGE_SAS_TOKEN="$sas"
./upload-traces.sh "$storage" "$share" site-01 file-exporter/traces-*-size.jsonl
```

**pwsh**

```powershell
$env:AZURE_STORAGE_SAS_TOKEN = $sas
.\upload-traces.ps1 -StorageAccount $storage -Share $share `
    -SourceId site-01 -Backup 'file-exporter\traces-*-size.jsonl'
```

If you use the sample traces, upload them instead:

**bash**

```bash
./upload-traces.sh "$storage" "$share" site-01 sample-traces/traces-*-size.jsonl
```

**pwsh**

```powershell
.\upload-traces.ps1 -StorageAccount $storage -Share $share `
    -SourceId site-01 -Backup 'sample-traces\traces-*-size.jsonl'
```

The script checks each file before uploading it and names the upload after a hash of its contents. Files that were already uploaded are skipped, so you can run it again after recording more traces. The collector in Azure Container Apps reads new files from the share and sends their traces to Azure Monitor.

## 8. Wait for ingestion

It usually takes a few minutes for the traces to appear in Application Insights. To check, open the Application Insights resource (`applicationInsightsName` in the outputs) in the Azure portal and use **Transaction search** or **Logs** to look for spans from the sample agents. You can also open the agent in the Foundry portal and look for its traces.

A successful upload does not mean the traces have been ingested yet. Wait until you can see them before you continue.

Once ingested, select one of the agents you have run to see its traces.

![Agent traces](media/trace-in-foundry.png)

## 9. Generate Insights in Foundry

Run an on-demand Insights analysis for one registered agent. `FOUNDRY_MODEL_NAME` is the judge model's deployment name, returned as `foundryModelDeploymentName` (`gpt-5.2` by default):

**bash**

```bash
export FOUNDRY_MODEL_NAME=$(jq -r .foundryModelDeploymentName.value <<< "$outputs")
uv run --project tools/generate-insights tools/generate-insights/generate_insights.py \
  MiningMaintenanceAgent-cs-maf-flawed
```

**pwsh**

```powershell
$env:FOUNDRY_MODEL_NAME = $outputs.foundryModelDeploymentName.value
uv run --project tools\generate-insights tools\generate-insights\generate_insights.py `
  MiningMaintenanceAgent-cs-maf-flawed
```

Replace `cs-maf` with `go-genkit`, `go-adk` or `py-langchain` for the other samples.

The tool creates a monitor for the agent if none exists and starts an analysis run. It waits for the run to finish, then prints the run summary and all active Insights as JSON. By default, it analyzes traces from the last 3 hours, measured by when the traces were recorded, not when they were uploaded. If you recorded them earlier, add `--lookback-hours 24`. For the [sample traces](#5c-or-use-the-sample-traces), set `--lookback-hours` to the number of hours since 08:00 UTC on 30 November 2026. The tool accepts at most 2,160 hours (90 days), so it can't analyze the sample traces after 28 February 2027.

Expect Insights about the deliberate flaws: retrying a snapshot that has expired and can't be retried, and archive queries without filters. A run can still finish with no findings. See the [generate-insights README](../tools/generate-insights/README.md) for options and the required permissions.

To see the generated Insights in the Foundry portal, open the agent and select **Insights**. 

![Foundry Insights](media/generated-insights.png)

> [!TIP]
> If the tool fails with an authorization error right after deployment, wait a few minutes for the role assignments to take effect and try again.

## Delete the Azure resources

When you no longer need the deployment, stop the local collector and delete the resource group. This removes every Azure resource the deployment created:

**bash or pwsh**

```bash
docker compose down
az group delete --name offline-replay
```

`az group delete` asks for confirmation and returns when Azure has deleted the resources. The traces in `file-exporter/` stay on disk until you delete them.

Azure keeps the deleted Foundry account in a soft-deleted state for 48 hours. To deploy again with the same `namePrefix` and `deploymentSeed` before then, purge it first, as described in the [user guide](user-guide.md#delete-a-full-deployment).
