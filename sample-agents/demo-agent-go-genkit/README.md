# Go sample: Genkit with Ollama

This Go 1.27 console agent runs the C# sample's fictional mining-maintenance
task using Genkit on the local Ollama server (`127.0.0.1:11434`), defaulting
to `gemma4:26b`. It uses only synthetic, read-only tools. Its evidence
brief is not a diagnosis, prediction, or recommendation for operating equipment.
The sample calls `genkit.Generate` with returned tool requests and runs the
agent loop itself, instead of using Genkit's agent feature, which is in beta.
Each model round therefore allows exactly one tool call, and a run needs no
separate tool-call cap.

From the repository root, start the local OTLP/gRPC collector with
`docker compose up -d collector`. Install Go 1.27 and a version of Ollama
that supports the selected model, then pull it. For the default:

```sh
ollama pull gemma4:26b
```

Allow enough RAM and disk for the selected model. Keep Ollama running (start it
with `ollama serve` if needed). The Go agent never pulls models. Then, from
`sample-agents/demo-agent-go-genkit`:

```sh
go run .                   # intentionally flawed
go run . --healthy         # healthy control
go run . --runs 3          # override the default of 10 runs
go run . --model gemma4:e4b # select another model
```

Pull another model manually before selecting it. The shared [model selection
reference](../../docs/sample-agents.md#model-selection) covers flag validation
and compatibility limitations.

Both variants default to 10 sequential runs. `--runs <count>` accepts a positive
integer. Every run starts with fresh conversation and tool state and requests
fictional PUMP-07's last completed shift:

| Variant | Expired reads | Snapshot refreshes | Total tool calls | Archive records |
| --- | ---: | ---: | ---: | ---: |
| Flawed | 3 | 1 | 6 | 21 (1 relevant) |
| Healthy | 1 | 1 | 4 | 1 (1 relevant) |

The flawed recovery policy allows two extra reads after the archive reports
`snapshot_expired` with `retryable=false`. After refreshing, the flawed archive
adapter drops the asset and shift filters and sends three pumps' worth of
records over seven shifts back to the model. These are flaws in the app,
not behavior attributed to Gemma. The expired-snapshot result is a business
outcome, not a span error. Both variants stop if the model fails to call the
required tool or does not return a brief. Each run has a ten-minute deadline;
a failed run stops the batch, and Ctrl+C cancels the entire batch.

The agent prints the trace ID and exports one manually instrumented `INTERNAL`
root span per run named `invoke_agent <agent-name>`, with
`gen_ai.operation.name=invoke_agent`, variant-specific agent identifiers and the
scenario counters. It encloses the existing Genkit model rounds and tool spans
under `example.demoagent.go`; the policy-constrained execution is unchanged.
Compare the `demo.*` counts
and `gen_ai.usage.*` token counts reported by Ollama. The default target is
`http://localhost:4317` (OTLP/gRPC); the base Compose collector writes traces
to `file-exporter/traces-demo-agent.jsonl`. For an HTTP/protobuf receiver, set
`OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf` and
`OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318`. Trace-specific OTLP
settings take precedence; an HTTP `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` must
include `/v1/traces`. Set any collector credentials via `OTEL_EXPORTER_OTLP_HEADERS`.
Keep the endpoint local or on the site network. Traces always include synthetic
prompts, model responses, tool arguments and results, and raw Genkit action
inputs and outputs. Use only synthetic data with this sample.
