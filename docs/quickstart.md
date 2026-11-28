# Quickstart

This guide runs the whole demo on one machine. You deploy Foundry and the cloud collector, record traces from the sample agents with a local collector, upload them to Azure, and ask Foundry to generate Insights from them. Most of the time goes into waiting for the deployment and for ingestion.

It assumes your machine meets the [hardware and software requirements](../README.md#prerequisites), and that you also have:

- `jq` (Bash only) or PowerShell 7.4 or later.
- Ollama running locally with the model pulled: `ollama pull gemma4:26b`.
- An Azure subscription in which you can create resources and role assignments. The [Foundry deployment README](../infra/01-foundry/README.md#resources-permissions-and-outputs) lists the exact permissions.

Run all commands from the repository root, and keep the same terminal session open so the shell variables carry from one step to the next.

> [!NOTE]
> The deployment creates billable resources, including a GPT-5 model deployment, Cosmos DB, AI Search and Azure Container Apps. Generating Insights also incurs model charges.

## 1. Deploy Foundry and the cloud collector

Sign in, then copy the parameter template and review it:

```bash
az login
cp infra/01-foundry/template.bicepparam infra/01-foundry/replay.bicepparam
```

In `replay.bicepparam`, check at least `namePrefix`, `location` and the model settings. Insights needs GPT-5 or newer, so make sure the model has quota in your region. Keep `deploymentSeed` unchanged if you redeploy later. `replay.bicepparam` is git-ignored.

Deploy and keep the outputs. Use the same region as `location`:

```bash
outputs=$(./deploy.sh offline-replay ./infra/01-foundry/replay.bicepparam westeurope)
```

```powershell
$outputs = ./deploy.ps1 -ResourceGroup offline-replay -ParametersFile ./infra/01-foundry/replay.bicepparam -Location westeurope | ConvertFrom-Json
```

The script deploys Foundry and monitoring first, then the collector in Azure Container Apps. It then gives the collector permission to publish to the data collection rule. Progress goes to stderr; the deployment outputs are printed as JSON on stdout.

## 2. Register the sample agents in Foundry

Build the project endpoint from the outputs and export it:

```bash
account=$(jq -r .foundryAccountName.value <<< "$outputs")
project=$(jq -r .foundryProjectResourceId.value <<< "$outputs")
export FOUNDRY_PROJECT_ENDPOINT="https://${account}.services.ai.azure.com/api/projects/${project##*/}"
```

```powershell
$project = ($outputs.foundryProjectResourceId.value -split '/')[-1]
$env:FOUNDRY_PROJECT_ENDPOINT = "https://$($outputs.foundryAccountName.value).services.ai.azure.com/api/projects/$project"
```

Register the flawed variant of all four sample agents as external agents:

```bash
uv sync --project tools/register-agents
uv run --project tools/register-agents tools/register-agents/register_sample_agents.py
```

You can safely run the tool again: existing matching registrations are skipped. Foundry links traces to an agent by matching the registration's ID with the `gen_ai.agent.id` attribute on its spans. See the [register-agents README](../tools/register-agents/README.md) for details.

## 3. Start the local collector

```bash
docker compose up -d
```

The collector listens for OTLP/gRPC on `localhost:4317` and writes traces as JSON Lines to `file-exporter/traces-demo-agent.jsonl`. When that file reaches 1 MB, the collector closes it and renames it to `traces-demo-agent-<timestamp>-size.jsonl`. Only these closed files are uploaded in step 6.

From here until step 5, nothing needs Azure: the agents and the local collector stand in for the disconnected site.

## 4. Run sample agents

### 4a. Run the model

Open a terminal window and start the model with Ollama:

```bash
ollama run gemma4:26b
```

### 4b. Run one or more agents
Each agent runs the same maintenance-triage task 10 times by default. The default variant is deliberately flawed; `--healthy` runs the control variant. Only the flawed agents are registered, so run the default variant to get Insights.

| Sample | Command |
| --- | --- |
| C# / Agent Framework | `cd sample-agents/demo-agent-cs-maf && dotnet run --project src/DemoAgent.Maf -c Release` |
| Go / Genkit | `cd sample-agents/demo-agent-go-genkit && go run .` |
| Go / ADK | `cd sample-agents/demo-agent-go-adk && go run .` |
| Python / LangChain | `cd sample-agents/demo-agent-py-langchain && uv sync && uv run demo-agent-py-langchain` |

Return to the repository root afterwards. On Windows, the Go binaries are named `demo-agent-go-genkit.exe` and `demo-agent-go-adk.exe`.

The [sample agents README](../sample-agents/README.md) explains the scenario, the deliberate flaws and what to look for in the traces.

Before you continue, check that the collector has closed at least one file:

```bash
ls file-exporter/traces-*-size.jsonl
```

One run of 10 usually writes about 1 MB of traces. If no closed file exists yet, run an agent again.

## 5. Create an upload SAS token

Create a short-lived user delegation SAS token for the collector's Azure Files share. It is signed with your Microsoft Entra identity, not a storage account key:

```bash
storage=$(jq -r .storageAccountName.value <<< "$outputs")
share=$(jq -r .fileShareName.value <<< "$outputs")
sas=$(./create-upload-sas.sh "$storage" "$share" 60)
```

The last argument is the validity period in minutes (default 60, maximum 10080).

> [!NOTE]
> There is no PowerShell version of `create-upload-sas.sh` yet; it will be added shortly. On Windows, run the Bash script from WSL or Git Bash and copy the token into the next step.

## 6. Upload the traces

Export the token and upload the closed trace files. The source ID (`site-01` here) identifies where the traces came from and becomes part of the uploaded file names:

```bash
export AZURE_STORAGE_SAS_TOKEN="$sas"
./upload-traces.sh "$storage" "$share" site-01 file-exporter/traces-*-size.jsonl
```

```powershell
$env:AZURE_STORAGE_SAS_TOKEN = '<token from step 5>'
./upload-traces.ps1 -StorageAccount $outputs.storageAccountName.value -Share $outputs.fileShareName.value `
    -SourceId site-01 -Backup 'file-exporter/traces-*-size.jsonl'
```

The script checks each file before uploading it and names the upload after a hash of its contents. Files that were already uploaded are skipped, so you can run it again after recording more traces. The collector in Azure Container Apps reads new files from the share and sends their traces to Azure Monitor.

## 7. Wait for ingestion

It usually takes a few minutes for the traces to appear in Application Insights. To check, open the Application Insights resource (`applicationInsightsName` in the outputs) in the Azure portal and use **Transaction search** or **Logs** to look for spans from the sample agents. You can also open the agent in the Foundry portal and look for its traces.

A successful upload does not mean the traces have been ingested yet. Wait until you can see them before you continue.

## 8. Generate Insights in Foundry

Run an on-demand Insights analysis for one registered agent. `FOUNDRY_MODEL_NAME` is the judge model's deployment name, which is the `modelName` parameter (`gpt-5` by default):

```bash
export FOUNDRY_MODEL_NAME=gpt-5
uv sync --project tools/generate-insights
uv run --project tools/generate-insights tools/generate-insights/generate_insights.py \
  MiningMaintenanceAgent-cs-maf-flawed
```

Replace `cs-maf` with `go-genkit`, `go-adk` or `py-langchain` for the other samples.

The tool creates a monitor for the agent if none exists and starts an analysis run. It waits for the run to finish, then prints the run summary and all active Insights as JSON. By default it analyzes traces from the last 3 hours, measured by when the traces were recorded, not when they were uploaded. If you recorded them earlier, add `--lookback-hours 24`.

Expect Insights about the deliberate flaws: retrying a snapshot that has expired and can't be retried, and archive queries without filters. A run can still finish with no findings. See the [generate-insights README](../tools/generate-insights/README.md) for options and the required permissions.

> [!TIP]
> If the tool fails with an authorization error right after deployment, wait a few minutes for the role assignments to take effect and try again.

## Clean up

Stop the local collector, and delete the resource group when you no longer need it:

```bash
docker compose down
az group delete --name offline-replay
```

The traces in `file-exporter/` stay on disk until you delete them.
