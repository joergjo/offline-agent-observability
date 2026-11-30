# Python sample: LangChain with Ollama

This Python 3.15 sample runs the C# and Go samples' fictional mining-maintenance
task with LangChain 1.5 and `langchain-ollama` on the loopback Ollama server,
defaulting to `gemma4:26b`. It uses only synthetic, read-only tools. Its
evidence brief is not a diagnosis, prediction, or recommendation for operating equipment.

From the repository root, start the local OTLP/gRPC collector with
`docker compose up -d collector`. Install
[uv](https://docs.astral.sh/uv/) and an Ollama version that supports the
selected model, then pull it. For the default:

```sh
ollama pull gemma4:26b
```

Allow enough RAM and disk for the selected model. Keep Ollama running
(`ollama serve` if needed). The agent never starts Ollama or downloads a model.
`uv run` creates the project environment on first use. From
`sample-agents/demo-agent-py-langchain`:

```sh
uv run demo-agent-py-langchain                 # intentionally flawed
uv run demo-agent-py-langchain --healthy       # healthy control
uv run demo-agent-py-langchain --runs 3        # override the default of 10 runs
uv run demo-agent-py-langchain --model gemma4:e4b # select another model
```

Pull another model manually before selecting it. The shared [model selection
reference](../../docs/sample-agents.md#model-selection) covers flag validation
and compatibility limitations.

Both variants default to 10 sequential runs. Every run starts with fresh
conversation and tool state and requests PUMP-07's last completed shift:

| Variant | Expired reads | Snapshot refreshes | Tool calls | Archive records |
| --- | ---: | ---: | ---: | ---: |
| Flawed | 3 | 1 | 6 | 21 (1 relevant) |
| Healthy | 1 | 1 | 4 | 1 (1 relevant) |

The flawed policy performs two extra reads after a `snapshot_expired` result
explicitly reports `retryable=false`. The flawed archive adapter then drops the
asset and shift filters and returns three pumps' records over seven shifts.
Those flaws are deterministic application behavior, not a claim about Gemma's
independent choices. Each run exposes one required tool per model round,
validates its request, permits at most eight model rounds and 12 tool calls, and
has a ten-minute deadline.

The sample creates a real LangChain agent with `create_agent`. Recovery-policy
middleware controls the available tool for each model call, validates the model's
request, and applies the 384-token tool-round or 256-token brief limit. The
application therefore remains a deterministic paired comparison without
bypassing LangChain's agent loop.

The sample prints its trace ID and exports an `invoke_agent` span enclosing the
LangChain model and tool activity, plus outgoing loopback HTTP, under
`example.demoagent.py`. The default endpoint is the standard OTLP target
`http://localhost:4317` over gRPC.
For HTTP/protobuf, set `OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf` and
`OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318`. Trace-specific settings
take precedence, and standard `OTEL_EXPORTER_OTLP_*` headers and credentials
remain available. Keep the endpoint local or on the site network.

Synthetic prompts, responses, tool arguments and tool results are always
captured for this sample by setting
`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=SPAN_ONLY`. Do not point
it at a collector or backend that is not approved to retain this synthetic
content. `gen_ai.usage.*` attributes, when present, are provider-reported
counts; `demo.tool.result_characters` is explicitly a character count.

Run the scripted, model-free checks with:

```sh
uv run pytest
uv run ruff check .
```