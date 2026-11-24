# Go sample: Google ADK with Ollama

This Go 1.27 console sample uses Google ADK for Go to run the same fictional,
read-only maintenance-evidence task as the C#, Genkit Go, and Python samples.
ADK's `llmagent`, function tools, in-memory sessions, and runner execute the
agent loop. A small `model.LLM` adapter connects to Ollama's native `/api/chat`
endpoint on `127.0.0.1:11434`, using `gemma4:26b`. No Google Cloud account,
Gemini endpoint, Azure login, or model API key is needed.

**The default agent is intentionally flawed, not production guidance.** All
observations and tools are synthetic. The evidence brief is not a diagnosis,
failure prediction, operating recommendation, or repair procedure. There are
no equipment-control tools, writes, or real archive/sensor connections.

## Prepare before disconnecting

Install Go 1.27 and an Ollama version supporting Gemma 4, review the model
license, and allow enough RAM and disk for the 26B model. While online:

```sh
ollama pull gemma4:26b
cd sample-agents/demo-agent-go-adk
go mod download
go build -o demo-agent-go-adk .
```

Cache collector images before disconnecting too. On site, keep Ollama running
(`ollama serve` if needed). Set `OLLAMA_NO_CLOUD=1` when starting Ollama for
offline-only operation. The application never starts the server, downloads
models, repairs the model cache, or falls back to cloud inference. Missing
models and unreachable servers are visible errors. The inference client
disables proxy routing and redirects; site egress policy is still needed for
network isolation.

From the repository root, start the local collector with
`docker compose up -d collector`. Then, from this sample directory:

```sh
./demo-agent-go-adk                     # intentionally flawed
./demo-agent-go-adk --healthy           # healthy control
./demo-agent-go-adk --runs 3            # default: 10 sequential runs
```

`--runs` accepts a positive integer. Each run starts a fresh ADK session,
conversation, and tool state for PUMP-07's last completed shift.

## Deliberate flaws and expected evidence

| Variant | Expired reads | Refreshes | Successful history reads | Sensor reads | Total tool calls | Archive records |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Flawed | 3 | 1 | 1 | 1 | 6 | 21 (1 relevant) |
| Healthy | 1 | 1 | 1 | 1 | 4 | 1 (1 relevant) |

The flawed recovery callback repeats two extra model/tool rounds after
`snapshot_expired` explicitly reports `retryable=false`. Once refreshed, the
flawed archive adapter drops the caller's asset/shift filters and returns three
pumps over seven shifts, rather than one pump over one shift. Both bugs are
in application code, not instructions asking the model to waste work or claims
that Gemma independently chooses the retries. The healthy control uses the
same task and data with immediate recovery and correctly scoped retrieval.

Before each model call, the policy exposes only the selected tool and appends
a directive. Since Ollama cannot force a named tool, the callback verifies
exactly one expected call, the snapshot, and the requested scope before ADK
executes it. Completion is text-only and is accepted only after all required
evidence has been collected. Empty, premature, or truncated responses fail
the run. Each request disables thinking, uses temperature zero and a
4,096-token context, and limits output to 384 tokens for evidence collection
or 256 for the final brief.

Execution is bounded to eight model calls, 12 tool calls, and ten minutes per
run, with a three-minute HTTP request timeout. Ctrl+C cancels the batch; any
failed run stops it. There are no artificial sleeps or fabricated model
responses, counts, or spans in normal execution.

## Traces

The default service is `example.demoagent.go.adk`. The application prints the
trace ID and exports scenario, ADK agent/model/tool, local evidence-tool, and
outgoing loopback HTTP spans. Agent names are
`MiningMaintenanceAgent-go-adk-flawed` / `MiningMaintenanceAgent-go-adk-healthy`.
The `demo.variant` attribute and agent IDs
`urn:demo:agent:mining-maintenance:go:adk:flawed` /
`urn:demo:agent:mining-maintenance:go:adk:healthy` on the scenario span
also distinguish them.

Compare `demo.tool.calls`, `demo.archive.expired_attempts`,
`demo.archive.returned_records`, and `demo.archive.relevant_records`. The
expired snapshot is a normal business result, not a span error. Model usage
attributes come from Ollama's `prompt_eval_count` and `eval_count`; usage is
omitted if the server does not supply both counts. `demo.tool.result_characters`
is a character count, never an estimated token count.

**Synthetic content capture is always enabled**, including ADK prompts and
responses and local tool arguments/results. Use this sample only with fictional
data and appropriately controlled telemetry storage. ADK's default experimental
OpenTelemetry format can encode message attributes as structured values.

OTLP/gRPC defaults to `http://localhost:4317`; the base collector writes traces
to `file-exporter/out.log`. For HTTP/protobuf:

```sh
export OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
./demo-agent-go-adk --runs 1
```

Trace-specific protocol, endpoint, and header settings take precedence over
generic OTLP settings. A generic HTTP endpoint is the base URL; an explicit
`OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` must include `/v1/traces`. Supply any
collector credentials using standard OTLP environment variables such as
`OTEL_EXPORTER_OTLP_HEADERS`, never source code. Keep export local or on the
site network. Warm the model before comparing steady-state inference times;
a successful flush is not proof of collector receipt or a Foundry Insights
finding.

## Verify without Ollama or cloud services

```sh
go test ./...
```

The tests execute the real ADK runner against scripted HTTP responses and a
local OTLP capture receiver. They cover both trajectories, fresh state across
batches, serialized provider settings and archive evidence, trace relationships,
actual provider-count propagation, invalid calls, failed/truncated responses,
missing usage, and cancellation. They do not download or invoke a model.
