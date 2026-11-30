# C# sample: Microsoft Agent Framework with Ollama

This .NET 10 console sample uses Microsoft Agent Framework to run the same
fictional, read-only maintenance-evidence task as the Genkit Go, ADK Go, and
Python samples. A `ChatClientAgent` with function invocation executes the C#
tools locally. OllamaSharp supplies the `IChatClient` through Ollama's native
API on `127.0.0.1:11434`, defaulting to `gemma4:26b`, as described for the
[Agent Framework Ollama provider](https://learn.microsoft.com/agent-framework/integrations/by-component/model-providers/ollama).
No Azure login, cloud inference endpoint, or model API key is needed.

**The default agent is intentionally flawed, not production guidance.** All
observations and tools are synthetic. The evidence brief is not a diagnosis,
failure prediction, operating recommendation, or repair procedure. There are
no equipment-control tools, writes, or real archive/sensor connections.

Provider-specific options live in `OllamaModel.cs`. The scenario depends only
on `IChatClient`, so another local provider can be added without changing the
scenario or tools.

## Prepare

Install the .NET 10 SDK and an Ollama version supporting the selected model,
review its license, and allow enough RAM and disk. To use
the default model, pull it:

```sh
ollama pull gemma4:26b
```

Keep Ollama running (`ollama serve` if needed). The application never starts
or stops the server, downloads models, or repairs the model cache. Missing
models and unreachable servers are visible errors.

From the repository root, start the local collector with
`docker compose up -d collector`. Then, from `sample-agents/demo-agent-cs-maf`:

```sh
dotnet run --project src/DemoAgent.Maf -c Release                 # intentionally flawed
dotnet run --project src/DemoAgent.Maf -c Release -- --healthy    # healthy control
dotnet run --project src/DemoAgent.Maf -c Release -- --runs 3     # default: 10 sequential runs
dotnet run --project src/DemoAgent.Maf -c Release -- --model gemma4:e4b  # select another model
```

Pull another model manually before selecting it. The shared [model selection
reference](../../docs/sample-agents.md#model-selection) covers flag validation
and compatibility limitations.

`--runs` accepts a positive integer, and `--help` lists all options. Each run
starts a fresh session, conversation, and tool state for PUMP-07's last
completed shift.

## Deliberate flaws and expected evidence

| Variant | Expired reads | Refreshes | Successful history reads | Sensor reads | Total tool calls | Archive records |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Flawed | 3 | 1 | 1 | 1 | 6 | 21 (1 relevant) |
| Healthy | 1 | 1 | 1 | 1 | 4 | 1 (1 relevant) |

The flawed `RecoveryPolicyChatClient` repeats two extra model/tool rounds after
`snapshot_expired` explicitly reports `retryable=false`. Once refreshed, the
flawed archive adapter drops the caller's asset/shift filters and returns three
pumps over seven shifts, rather than one pump over one shift. Both bugs are in
application code (`DemoScenario.cs`, `DemoTools.cs`), not instructions asking
the model to waste work or claims that Gemma independently chooses the
retries. The healthy control uses the same task and data with immediate
recovery and correctly scoped retrieval.

Before each model call, the policy exposes only the selected tool and appends
a directive. Since Ollama cannot force a named tool, the application verifies
that the model requests exactly the selected tool and snapshot before
execution. Completion is text-only and is accepted only after all required
evidence has been collected. Each request disables thinking, uses temperature
zero and a 4,096-token context, and limits output to 384 tokens for evidence
collection or 256 for the final brief.

Execution is bounded to eight function-invocation iterations, 12 tool calls,
and ten minutes per run, with a three-minute HTTP request timeout. Ctrl+C
cancels the batch; any failed run stops it. There are no artificial sleeps or
fabricated model responses, counts, or spans.

## Traces

The service is `example.demoagent`. The application prints the trace ID and
exports a `demo.mine_maintenance` scenario span, Agent Framework agent
invocation and chat spans, local tool spans, and outgoing loopback HTTP spans.
Agent names are `MiningMaintenanceAgent-cs-maf-flawed` /
`MiningMaintenanceAgent-cs-maf-healthy`. The `demo.variant` attribute and the
agent IDs `urn:demo:agent:mining-maintenance:cs:maf:flawed` /
`urn:demo:agent:mining-maintenance:cs:maf:healthy`, which Agent Framework sets
on its agent, also distinguish them.

Compare `demo.tool.calls`, `demo.archive.expired_attempts`,
`demo.archive.returned_records`, and `demo.archive.relevant_records`. The
expired snapshot is a normal business result, not a span error.
`gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens` are provider
counts, present only when Ollama reports usage. `demo.tool.result_characters`
is a character count, never an estimated token count.

**Synthetic content capture is always enabled**, including prompts, responses,
and tool arguments/results. Use this sample only with fictional data and
appropriately controlled telemetry storage.

OTLP/gRPC defaults to `http://localhost:4317`. For HTTP/protobuf:

```sh
export OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
dotnet run --project src/DemoAgent.Maf -c Release -- --runs 1
```

Trace-specific OTLP settings take precedence over generic ones. A generic HTTP
endpoint is the base URL; an explicit `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`
must include `/v1/traces`. Supply any collector credentials using standard
OTLP environment variables such as `OTEL_EXPORTER_OTLP_HEADERS`, never source
code. Keep export local or on the site network. Warm the model before
comparing steady-state inference times; a successful flush is not proof of
collector receipt or a Foundry Insights finding.

## Verify without Ollama or cloud services

```sh
dotnet test --solution DemoAgent.Maf.slnx
```

The tests run on Microsoft.Testing.Platform with xUnit. They drive the agent
with a scripted chat client and capture its Ollama requests and OTLP exports
in process. They cover both trajectories, fresh state across repeated runs,
stopping on failure or cancellation, the Ollama request settings, exported
tool trajectories and content, and rejection of skipped tools, invalid tool
requests, and truncated briefs. They do not download or invoke a model.
