# Offline mining-site agent observability

The C# sample lives in [`sample-agents/demo-agent-cs`](sample-agents/demo-agent-cs).
The sibling directories `demo-agent-go` and `demo-agent-py` are placeholders.
Shared Collector configuration and Azure deployment files stay at the repository root.

The C# sample is a .NET 10 console demonstration of Microsoft Agent
Framework, **Foundry Local**, and OpenTelemetry trace export over OTLP. It
simulates maintenance triage for a dewatering pump at an Internet-disconnected
mine. Inference, tools, data and the telemetry collector stay on the site.
There is no Azure-hosted agent, cloud inference endpoint, Azure login or API key.

The integration follows the
[Foundry Local Agent Framework sample](https://github.com/microsoft-foundry/Foundry-Local-Lab/blob/main/csharp/SingleAgent.cs):
the Foundry Local SDK loads a model and exposes a loopback-only OpenAI-compatible
endpoint; the OpenAI chat adapter supplies `IChatClient` to Agent Framework.
Agent Framework runs the function-calling loop and executes the C# tools locally.

**This agent is intentionally inefficient, not production guidance.** All data is
synthetic and generated in-process: there are no real historian, archive or
inventory connections. It is not a validated failure predictor. Its brief is for
training only, not operating decisions, physical maintenance or repair procedures.
The agent has no equipment-control or write tools.

The demo has two variants of the **same one-shift evidence task**: a flawed
recovery policy and archive adapter (default), and a healthy control (`--healthy`).
The flaws live in C# orchestration, not instructions asking the model to waste
work. Tool calls and inference are real; no spans, token counts or final answers
are fabricated. The context is bounded for Qwen3.5-9B on an 18 GB M3 Pro. Both variants have
completed real local inference and OTLP export on that machine with the
preparation repair below; this does not establish Foundry Insights detection.
The native macOS warnings remain unresolved; see the native-library section.

## Prepare before disconnecting

Use .NET 10 on a platform supported by the Foundry Local SDK, with enough RAM and
disk for the selected model. The NuGet source is configured in the C# sample's `NuGet.Config`:
`https://packagefeedproxy.microsoft.io/nuget/v3/index.json`.

While online, start from the repository root:

```bash
cd sample-agents/demo-agent-cs
dotnet restore offline-agent-telemetry.slnx
export FOUNDRY_LOCAL_MODEL=qwen3.5-9b
dotnet run --project src/DemoAgent -- --prepare
dotnet build src/DemoAgent -c Release
```

`--prepare` explicitly downloads an uncached model, loads it once to check the
runtime, and unloads it. It does not by itself prove successful tool calling.
Downloads may be several GB. Review the selected model's
license before preparation. Use a **tool-calling-capable** model; a model that
only generates text cannot reliably drive this demo. The default is
`qwen3.5-9b`; other aliases depend on the catalog, hardware and SDK version.
Unset or update any older `FOUNDRY_LOCAL_MODEL=phi-4-mini` environment override.
The app sends `chat_template_kwargs.enable_thinking=false` on every model
request, including tool continuations. Qwen3.5 otherwise generates reasoning
before tool calls or a final answer, potentially exhausting the output budget.
Use a model supporting function calls and explicit tool selection. The flawed
variant returns 21 short archive records, only one of which is relevant; it does
not paste previous reports or run multiple rewrite stages.

### Qwen3.5 package preparation

The tested `qwen3.5-9b-generic-gpu:4` package omits GenAI's tool/reasoning
boundary IDs, despite including their tokens in `tokenizer.json`. Its runtime
end-of-sequence list also omits the chat-end token named in `tokenizer_config.json`.
Without those fields, structured tool calls fail with a missing-marker error
or generation fails to stop at the end of an assistant turn.

For Qwen3.5, `--prepare` restores only missing boundary IDs and adds the
tokenizer's chat-end ID to the existing stop-token list in `genai_config.json`.
IDs are read from the downloaded tokenizer, not hardcoded. Existing conflicting
boundary IDs are rejected, not overwritten. Other configuration is preserved.
The original is retained as `genai_config.demoagent.original.json` beside the
config, and replacement uses a temporary file. No model weights or native
binaries are changed. This modifies the selected cache, including a shared
cache if `FOUNDRY_LOCAL_CACHE` is set; use an app-specific copy if that is undesirable.
Already-correct metadata is left untouched. A normal run never repairs files:
it tells you to rerun `--prepare` if metadata is missing.

The SDK uses its application-specific cache under `~/.DemoAgent` by default.
Set `FOUNDRY_LOCAL_CACHE` to reuse an existing compatible model cache; use the
same setting during preparation and the offline run. On Windows, prepare any
required hardware execution providers on the target machine before isolation.
Cache the SDK/runtime dependencies and collector/dashboard image as well as the
model before disconnecting. For another target architecture, restore/publish
for that platform and prepare its compatible model variant separately.

## Run at the disconnected site

Run the `dotnet` commands below from `sample-agents/demo-agent-cs`.

Point OTLP at a **local or site-network** collector, not a cloud endpoint:

```bash
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317
export OTEL_EXPORTER_OTLP_PROTOCOL=grpc
dotnet run --project src/DemoAgent -c Release --no-build --no-restore
```

The normal run **never calls the model download API**. A missing cached model
is a visible error telling you to prepare while online. The native runtime is
managed by the app and disposed on exit. No separately running Foundry CLI
service is needed. Use site egress policy to enforce complete network isolation,
including any behavior of native dependencies; this sample is not a network
sandbox.

For HTTP/protobuf collectors instead:

```bash
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
export OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf
```

The exporter honors standard OTLP environment variables, including
`OTEL_EXPORTER_OTLP_HEADERS` and trace-specific settings. A generic HTTP endpoint
is the base URL; `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`, if used, must include
`/v1/traces`. Keep collector credentials in the environment, not source code.

An optional local trace viewer is the Aspire standalone dashboard. Pull its
image while online, then run it on site:

```bash
docker run --rm --name mining-agent-dashboard \
  -p 127.0.0.1:18888:18888 -p 127.0.0.1:4317:18889 \
  mcr.microsoft.com/dotnet/aspire-dashboard:latest
```

Open the authenticated dashboard URL/token printed by the container. Select
service `example.demoagent`, then find the trace ID printed by the app.

Run both variants, with synthetic-content capture explicitly enabled for analysis:

```bash
# Flawed recovery and unfiltered archive query
dotnet run --project src/DemoAgent -c Release --no-build --no-restore -- --capture-content

# Healthy recovery and correctly scoped query
dotnet run --project src/DemoAgent -c Release --no-build --no-restore -- --healthy --capture-content
```

Both use a fresh conversation, an expired cached snapshot and identical fictional
data. They request PUMP-07's last completed shift, recover a current archive
snapshot, read history and obtain a compact sensor summary before writing a brief.
The recovery policy selects one available tool per model round and switches to
text-only completion once evidence is collected. The default policy mistakenly
forces additional archive reads before allowing refresh, despite the explicit
nonretryable result. This demonstrates a broken agent policy, not an assertion
that Qwen independently chooses to retry.

## What to demonstrate

| Deliberate flaw | Where it happens | Evidence in the trace |
|---|---|---|
| No-progress retries | `RecoveryPolicyChatClient` ignores `retryable=false` until three rejected model/tool rounds; the healthy policy refreshes after one | Identical snapshot/asset/shift arguments, repeated `snapshot_expired` results, two unnecessary model/tool round trips |
| Filter loss and context overfetch | The flawed archive adapter discards the requested asset/shift filters when constructing its query | `requestedScope` is one pump/shift; `returnedScope` is three pumps/seven shifts; 21 records instead of one, increased subsequent model input |

Expected completed trajectories:

| Variant | Expired reads | Snapshot refreshes | Successful history reads | Sensor reads | Total tool calls | Archive records |
|---|---|---|---|---|---|---|
| Flawed | 3 | 1 | 1 | 1 | 6 | 21 (1 relevant) |
| Healthy | 1 | 1 | 1 | 1 | 4 | 1 (1 relevant) |

The archive's expired-snapshot response is a **business outcome**, not an
exception or infrastructure outage: its span is not falsely marked Error.
The flaw is repeating a request after learning it cannot succeed, while a
recovery tool exists. Both variants eventually recover and can produce a
grounded brief. The overfetch bug is in the adapter, not model-generated filters.
There are no artificial sleeps; additional latency comes from actual model work.

`gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens` are emitted by the
chat-client instrumentation **when the model server returns usage information**.
These are real provider counts, not character-based token estimates. If a
runtime/model does not report usage, those attributes may be absent.
`demo.*characters` attributes are explicitly character counts, not tokens.
Model span durations include actual local inference work. Compare steady-state
scenario/model spans, not `foundry_local.startup`, which includes model loading.

Traces include the root scenario, Agent Framework agent invocation, each model
request, local tool work and outgoing loopback HTTP calls. The root and local
tools carry `demo.variant`; agent names/IDs are stable and distinct:
`MiningMaintenanceAgent-flawed` / `mining-maintenance-flawed` and
`MiningMaintenanceAgent-healthy` / `mining-maintenance-healthy`.

Content capture is **off by default**. With `--capture-content`, agent/chat
instrumentation includes synthetic messages and local spans include
`gen_ai.tool.call.arguments` and `gen_ai.tool.call.result`. Use this only with
synthetic data and appropriately controlled telemetry storage. These switches
do not grant the cloud analyzer permission to read protected content.

The intentional inefficiency remains bounded: one conversation, at most eight
function-invocation iterations, at most 12 executed tool calls, 384 output tokens
per collection request, 256 for the text-only completion, a ten-minute deadline
and Ctrl+C cancellation. Missing required tool evidence or hitting a limit is
an error, not a successful maintenance brief.
These are guardrails, not a token budget or an operational safety system.

### Analyze with Foundry Insights

When using the existing collector's cloud export, repeat both variants to
collect representative traces. Select the flawed agent and verify that the
analysis window includes its completed runs. Inspect one ingested trace for
the requested scope, unchanged rejected arguments, explicit nonretryable result
and returned records; verify analysis access to protected `AppGenAIContent`
when applicable.

Prioritize latency, cost/tokens, tool usage and context. Suggested custom
analysis instructions:

> Flag retries of unchanged tool arguments after an explicit nonretryable
> result when a working recovery tool is available. Flag archive retrieval
> exceeding the asset/time scope requested by the user. Explain the avoidable
> tool/model calls and context growth using the trace evidence.

[Foundry Insights](https://learn.microsoft.com/azure/foundry/observability/how-to/agent-insights)
is probabilistic: no scenario or number of runs guarantees a finding. Its judge
model is separate from local Qwen inference. Independently compare tool-call
counts, returned/relevant records, actual token usage, durations and final
evidence. The console prints the counts and trace ID for each run. These provide
a reproducible demonstration even if Insights generates no findings.

The exporter flushes before exit and prints OTLP exporter warnings/errors.
A successful flush does **not** prove collector delivery; check the dashboard
or collector itself. Without a reachable collector, export diagnostics are
expected; the agent can still perform local inference.

## Replay completed traces into Azure Monitor

The offline agent and capture Collector stay at the site. On the connected
side, [`infra/main.bicep`](infra/main.bicep) creates a Consumption Container App
with no ingress, a read-only classic Azure Files mount, and a new Azure Monitor
destination (Application Insights, Log Analytics, and an OTLP collection
endpoint and rule). The app runs one replica of the same stock Collector image
as `compose.yaml`. Its managed identity writes traces to the collection rule;
no client secret or Application Insights connection string is needed.
Azure Monitor routes Container Apps console and system logs to the
`ContainerAppConsoleLogs` and `ContainerAppSystemLogs` tables in the same Log
Analytics workspace. The file replay pipeline still sends only traces.

Choose a region that supports Container Apps and
[native Azure Monitor OTLP ingestion](https://learn.microsoft.com/azure/azure-monitor/containers/opentelemetry-protocol-ingestion).
The deploying identity needs permission to create the resources, read the
dedicated storage account's keys, and create the role assignment on the
collection rule. The SMB mount uses a storage account key held by the Container
Apps environment. The share and ingestion endpoints are network-accessible
but require authentication; the app has no inbound endpoint.

Sign in to the Azure CLI (`az login`) and use Bicep CLI 0.49.2 or newer for
local type checking of the Storage API version. From the repo root, choose
one of the examples below. The scripts use the currently selected Azure CLI
subscription (`az account show`). Replace the resource group name with your
own value. Edit `replay.bicepparam` after copying the
[parameter template](infra/template.bicepparam) to set `namePrefix`. Keep the
copy alongside `main.bicep` so `using './main.bicep'` resolves.
Pass the Azure region as the third Bash argument or as `-Location` in
PowerShell. Both scripts run `az group create`; if the group already exists,
pass its current region. Bicep deploys the resources in that same region.
Remove `param location` if you set it in an older parameter file.
Creating a group requires permission at subscription scope.
Both scripts create billable resources and print the deployment outputs.

```bash
cp infra/template.bicepparam infra/replay.bicepparam
# Edit infra/replay.bicepparam before deploying.
RG='my-resource-group'
bash ./deploy.sh "$RG" infra/replay.bicepparam eastus2
```

```powershell
Copy-Item infra/template.bicepparam infra/replay.bicepparam
# Edit infra/replay.bicepparam before deploying.
./deploy.ps1 -ResourceGroup 'my-resource-group' `
    -ParametersFile infra/replay.bicepparam -Location 'eastus2'
```

The steps below use Bash commands. Keep the same Azure CLI subscription
selected and set `RG` to the resource group used for deployment.

1. Stop the offline capture Collector gracefully before copying
   `file-exporter/out.log` so it can flush and close the file. Keep a source
   copy. Use synthetic data for smoke tests and review traces for sensitive
   content before transferring them across the site boundary.
2. Set `APP` to the `collectorAppName` deployment output. Check that the app
   is running (`az containerapp show --resource-group "$RG" --name "$APP"`)
   and give the new identity's role assignment time to propagate before
   publishing input.
3. Use a separate write-capable client to mount the `fileShareName` share in
   `storageAccountName` from the deployment outputs. Create `inbox/` on the
   share. Copy the completed file as a unique `inbox/<run-id>.partial`, then
   rename it on the **same share** to `inbox/<run-id>.jsonl`. The Collector
   ignores the staging name and reads the final file from the beginning.
   Never write directly to a matching name or overwrite a published file.
4. Open Logs on the `logAnalyticsWorkspaceName` workspace and query for the
   trace ID printed by the offline agent. Set the time range to include the
   **original span timestamps**, not just the replay time.

   ```kusto
   OTelSpans
   | where TraceId =~ "<trace-id>"
   | project TimeGenerated, TraceId, SpanId, ParentSpanId, Name
   | order by TimeGenerated asc
   ```

5. Once the expected spans are present, check for export errors with
   `az containerapp logs show --resource-group "$RG" --name "$APP" --tail 50`.
   Stop the **app**, not just its log stream, using the
   [Container Apps stop API](https://learn.microsoft.com/rest/api/resource-manager/containerapps/container-apps/stop?view=rest-resource-manager-containerapps-2026-07-01):

   ```bash
   app_id=$(az containerapp show --resource-group "$RG" --name "$APP" --query id -o tsv)
   az rest --method post \
     --url "https://management.azure.com${app_id}/stop?api-version=2026-07-01"
   az rest --method get \
     --url "https://management.azure.com${app_id}?api-version=2026-07-01" \
     --query properties.runningStatus -o tsv
   ```

   Confirm the status is `Stopped`; recheck if it is still transitioning.
   Move processed files out of `inbox/` before starting the app again. For
   another replay, use the same POST command with `/start` instead of `/stop`.

The stock file receiver is alpha and keeps polling at EOF. It can reread
files on modification or restart; this workflow does not provide exactly-once
delivery. Stop the app between replays to avoid idle compute usage. Stopping it
doesn't delete files or monitoring resources. If you deployed into a dedicated
resource group, you can delete that group when you no longer need its data;
in a shared group, delete only the resources created for this replay.

## macOS native-library warning

Foundry Local 2.3.1's macOS native dependencies each contain the Objective-C
class `MATStreamingSessionDelegate`. Loading these shipped libraries together
can print "Class ... is implemented in both" before inference starts. These
are native SDK packaging warnings, separate from the demo's explicit
incomplete-tool-workflow error. Changing the model does not remove them.

The current feed has no newer Foundry Local package containing a verified fix.
The sample does not hide stderr, suppress Objective-C diagnostics, delete
required libraries, or patch signed vendor binaries. Resolving the duplicate
class definitions requires corrected upstream native builds. The warning also
appears in an [upstream report](https://github.com/microsoft/Foundry-Local/issues/1184)
about the macOS CLI; that issue's symlink fix addresses library resolution,
not the duplicate class definitions.

## Automated checks

From the repository root:

```bash
cd sample-agents/demo-agent-cs
dotnet test --solution offline-agent-telemetry.slnx
```

Tests use Microsoft.Testing.Platform v2 with xUnit.net v3.
The C# sample's `global.json` selects the native MTP runner for .NET 10's `dotnet test`;
the VSTest SDK and adapter are not required. Collect coverage with Coverlet's
MTP extension:

```bash
dotnet test --solution offline-agent-telemetry.slnx --coverlet --coverlet-output-format cobertura
```

Coverage reports are written under the test runner's results directory.

Tests use a scripted `IChatClient` and a captured OpenAI HTTP transport, not a
downloaded model or cloud service. The transport test checks that thinking is
disabled in the actual serialized requests, including tool continuations.
Preparation tests cover token metadata, original-config preservation,
idempotence, conflicting/missing metadata and read-only normal runs.
They exercise the real Agent Framework loop and C# tools, verify both recovery
trajectories and query scopes, explicit serialized tool selection, provider token
attributes, and OTLP HTTP/protobuf serialization through a capture transport.
They also check input rejection, cancellation, call limits, default content
exclusion and explicit synthetic-content export. Fixture token counts are test
data, not performance measurements. They do not prove a specific local model's
tool-calling quality, actual dashboard delivery or Insights detection.
