
# Sample Agents

To register the flawed sample identities as external agents in Microsoft Foundry, use
the [Python registration helpers](tools/register-agents/README.md). Registration
is a separate, connected setup step; the samples still run locally without Azure
authentication.

## Microsoft Agent Framework with C# 

The C# sample in [`sample-agents/demo-agent-cs-maf`](sample-agents/demo-agent-cs-maf) is a .NET 10 console demonstration of Microsoft Agent
Framework, **Ollama with Gemma 4**, and OpenTelemetry trace export over OTLP. It
simulates maintenance triage for a dewatering pump at an Internet-disconnected
mine. Inference, tools, data and the telemetry collector stay on the site.
There is no Azure-hosted agent, cloud inference endpoint, Azure login or API key.

The integration follows the
[Agent Framework Ollama provider](https://learn.microsoft.com/agent-framework/integrations/by-component/model-providers/ollama):
OllamaSharp supplies `IChatClient` through Ollama's native API at
`http://127.0.0.1:11434`, using the same `gemma4:26b` model as the Go sample.
Agent Framework runs the function-calling loop and executes the C# tools locally.
Provider-specific options are isolated in `OllamaModel.cs`; `DemoScenario`
accepts an `IChatClient` and optional provider options so Foundry Local support
can be added again without coupling the scenario or tools to its model lifecycle.

**This agent is intentionally inefficient, not production guidance.** All data is
synthetic and generated in-process: there are no real historian, archive or
inventory connections. It is not a validated failure predictor. Its brief is for
training only, not operating decisions, physical maintenance or repair procedures.
The agent has no equipment-control or write tools.

The demo has two variants of the **same one-shift evidence task**: a flawed
recovery policy and archive adapter (default), and a healthy control (`--healthy`).
The flaws live in C# orchestration, not instructions asking the model to waste
work. Tool calls and inference are real; no spans, token counts or final answers
are fabricated. Each request uses a 4,096-token context with thinking disabled.
Allow enough RAM and disk for the 26B model. Local inference or OTLP export
does not establish Foundry Insights detection.

### Prepare Before Disconnecting

```bash
ollama pull gemma4:26b
cd sample-agents/demo-agent-cs-maf
dotnet restore DemoAgent.Maf.slnx
dotnet build src/DemoAgent.Maf -c Release
```

Install an Ollama version supporting Gemma 4 and review the model license.
Keep Ollama running on the disconnected machine (`ollama serve` if needed).
Set `OLLAMA_NO_CLOUD=1` when starting the server for offline-only operation.
Model downloading is handled by `ollama pull`, not by the app; there is no
`--prepare` command or model-cache repair. The previous `FOUNDRY_LOCAL_MODEL`
and `FOUNDRY_LOCAL_CACHE` settings no longer apply.
Cache .NET dependencies and collector/dashboard images before disconnecting.
The app sends `think: false`, `num_ctx: 4096` and `temperature: 0` on each request,
including tool continuations. The flawed variant returns 21 short archive
records, only one of which is relevant.

Point OTLP at a **local or site-network** collector, not a cloud endpoint:

```bash
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317
export OTEL_EXPORTER_OTLP_PROTOCOL=grpc
dotnet run --project src/DemoAgent.Maf -c Release --no-build --no-restore
```

The normal run **never calls the model download API**. A missing model or
unreachable Ollama server is a visible error, not an automatic download.
Ollama owns model loading and caching; the app does not start or stop the server.
Use site egress policy to enforce complete network isolation; this sample is
not a network sandbox.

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

Run both variants; synthetic-content capture is always enabled for analysis:

```bash
# Flawed recovery and unfiltered archive query
dotnet run --project src/DemoAgent.Maf -c Release --no-build --no-restore

# Healthy recovery and correctly scoped query
dotnet run --project src/DemoAgent.Maf -c Release --no-build --no-restore -- --healthy

# Override the default of 10 runs
dotnet run --project src/DemoAgent.Maf -c Release --no-build --no-restore -- --runs 3
```

Both variants default to 10 sequential runs; `--runs <count>` accepts a positive
integer. Each run uses a fresh conversation and tool state, an expired cached
snapshot and identical fictional data. They request PUMP-07's last completed shift, recover a current archive
snapshot, read history and obtain a compact sensor summary before writing a brief.
The recovery policy exposes one tool per model round and appends a directive
for that round. Ollama cannot force a named tool, so the app verifies that the
model requests exactly the selected tool (and archive snapshot) before execution.
It switches to text-only completion once evidence is collected. The default
policy mistakenly requests additional archive reads before allowing refresh,
despite the explicit nonretryable result. This demonstrates a broken agent
policy, not an assertion that Gemma independently chooses to retry.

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
Model span durations include actual local inference work. Warm Ollama's model
before comparing steady-state runs: a cold request can include model loading.

Traces include the root scenario, Agent Framework agent invocation, each model
request, local tool work and outgoing loopback HTTP calls. The root and local
tools carry `demo.variant`. Agent names use `MiningMaintenanceAgent-<lang>-<framework>-<variant>`,
where the implementation is `cs-maf`, `py-langchain`, `go-genkit`, or `go-adk`
and the variant is `flawed` or `healthy`, for example
`MiningMaintenanceAgent-cs-maf-flawed`.
Agent names, `demo.variant`, and agent IDs distinguish the variants.
Agent IDs use `urn:demo:agent:mining-maintenance:<lang>:<framework>:<variant>`,
for example `urn:demo:agent:mining-maintenance:cs:maf:flawed`.
These stable IDs identify the implementation and variant, not an individual run.
MAF sets the ID on its agent; the other samples set `gen_ai.agent.id` on the
scenario span.

Content capture is **always enabled**. Agent/chat instrumentation includes
synthetic messages and local spans include `gen_ai.tool.call.arguments` and
`gen_ai.tool.call.result`. Use this only with synthetic data and appropriately
controlled telemetry storage. Enabling capture does not grant the cloud analyzer
permission to read protected content.

Each run's intentional inefficiency remains bounded: one conversation, at most eight
function-invocation iterations, at most 12 executed tool calls, 384 output tokens
per collection request, 256 for the text-only completion, a ten-minute deadline
and Ctrl+C cancellation of the entire batch. A failed run stops the batch.
Missing required tool evidence or hitting a limit is
an error, not a successful maintenance brief.
These are guardrails, not a token budget or an operational safety system.

## LangChain with Python

The [Python sample](sample-agents/demo-agent-py-langchain/README.md) uses Python 3.15,
uv, LangChain 1.5, `langchain-ollama`, and the same local `gemma4:26b` model to
run the C# sample's paired maintenance-evidence scenario. Its default variant
deliberately retries a nonretryable expired snapshot and drops archive filters;
`--healthy` is the control. LangChain model and tool spans, outgoing HTTP spans,
an `invoke_agent` span for the `create_agent` graph, and the scenario's `demo.*`
evidence are exported over OTLP to the local collector. Synthetic content
capture is always enabled for this sample.

## Genkit with Go

The [Go sample](sample-agents/demo-agent-go-genkit/README.md) runs the same paired
scenario with Genkit, Ollama and Gemma 4, and exports detailed traces over OTLP.

## Google ADK with Go

The [ADK Go sample](sample-agents/demo-agent-go-adk/README.md) uses Google ADK's
LLM agent, function tools, and runner with the same local Ollama `gemma4:26b`
model and synthetic maintenance-evidence task. The default deliberately retries
a nonretryable expired snapshot and drops archive filters; `--healthy` is the
control. Both variants default to ten sequential runs, with `--runs` to override.
ADK agent/model/tool spans, local evidence spans, and outgoing loopback HTTP
spans are exported over OTLP to the local collector with synthetic content
capture always enabled. No Google Cloud credentials or cloud inference are used.