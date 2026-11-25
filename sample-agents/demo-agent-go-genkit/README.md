# Go sample: Genkit with Ollama

This Go 1.27 console agent runs the C# sample's fictional mining-maintenance
task using Genkit and `gemma4:26b` on the local Ollama server
(`127.0.0.1:11434`). It uses only synthetic, read-only tools. Its evidence
brief is not a diagnosis, prediction, or recommendation for operating equipment.

From the repository root, start the local OTLP/gRPC collector with
`docker compose up -d collector`. Before disconnecting, install Go 1.27 and a
version of Ollama that supports Gemma 4, then prepare the model and build:

```sh
ollama pull gemma4:26b
cd sample-agents/demo-agent-go-genkit
go build -o demo-agent-go-genkit .
```

Allow enough RAM and disk for the 26B model. On the disconnected machine, keep
Ollama running (start it with `ollama serve` if needed). The Go agent never
pulls models. For offline-only Ollama operation, set `OLLAMA_NO_CLOUD=1` when
starting the server.

```sh
./demo-agent-go-genkit                  # intentionally flawed
./demo-agent-go-genkit --healthy        # healthy control
./demo-agent-go-genkit --runs 3         # override the default of 10 runs
```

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
`gen_ai.operation.name=invoke_agent`, variant-specific agent identity and the
scenario counters. It encloses the existing Genkit model rounds and tool spans
under `example.demoagent.go`; the policy-constrained execution is unchanged.
Compare the `demo.*` counts
and `gen_ai.usage.*` token counts reported by Ollama. The default target is
`http://localhost:4317` (OTLP/gRPC); the base Compose collector writes traces
to `file-exporter/out.log`. For an HTTP/protobuf receiver, set
`OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf` and
`OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318`. Trace-specific OTLP
settings take precedence; an HTTP `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` must
include `/v1/traces`. Set any collector credentials via `OTEL_EXPORTER_OTLP_HEADERS`.
Keep the endpoint local or on the site network. Traces always include synthetic
prompts, model responses, tool arguments and results, and raw Genkit action
inputs and outputs. Use only synthetic data with this sample.
