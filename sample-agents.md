
# Sample Agents

## Microsoft Agent Framework with C# 

The C# sample in [`sample-agents/demo-agent-cs`](sample-agents/demo-agent-cs) is a .NET 10 console demonstration of Microsoft Agent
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

### Prepare Before Disconnecting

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

## Genkit with Go

The [Go sample](sample-agents/demo-agent-go/README.md) runs the same paired
scenario with Genkit, Ollama and Gemma 4, and exports detailed traces over OTLP.