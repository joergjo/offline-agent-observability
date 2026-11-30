# Sample agents

Four sample agents run the same synthetic maintenance-evidence task, each with a different agent framework and language. The default variant of every sample contains the same two deliberate flaws, and `--healthy` runs a control without them. The traces of the two variants differ in measurable ways, which is what Foundry Insights is meant to detect after the traces are replayed to Azure.

| Sample | Framework and language |
| --- | --- |
| [`demo-agent-cs-maf`](../sample-agents/demo-agent-cs-maf/README.md) | Microsoft Agent Framework, C# |
| [`demo-agent-go-adk`](../sample-agents/demo-agent-go-adk/README.md) | Google ADK, Go |
| [`demo-agent-go-genkit`](../sample-agents/demo-agent-go-genkit/README.md) | Genkit, Go |
| [`demo-agent-py-langchain`](../sample-agents/demo-agent-py-langchain/README.md) | LangChain, Python |

Each sample's README covers its setup, run commands, implementation and tests.

## The scenario

Each run asks the agent for a short evidence brief on fictional dewatering pump PUMP-07 at an Internet-disconnected mine, covering its last completed shift. To write the brief, the agent reads the pump's maintenance history from an archive and a sensor summary. The cached archive snapshot it starts with has expired, so it has to obtain a current snapshot before the history read can succeed.

Inference, tools, data and the collector all stay on the site. Every sample uses a local Ollama server at `127.0.0.1:11434`, and exports traces over OTLP to the local collector.

All data is synthetic and generated in process. The tools are read-only, and none of them controls equipment. The brief reports evidence and gaps only. It is not a diagnosis, failure prediction, operating decision or repair procedure, and the samples are not production guidance.

## Model selection

Every sample accepts `--model <name>` and defaults to `gemma4:26b` when the flag is omitted. A missing or empty value is a command-line error. Non-empty values are passed verbatim, including whitespace; the samples do not read `MODEL_NAME`.

Pull the selected model manually before running an agent, for example `ollama pull gemma4:e4b`. From the corresponding sample directory, these commands select that model in Bash or PowerShell:

```sh
# C# / Agent Framework
dotnet run --project src/DemoAgent.Maf -c Release -- --model gemma4:e4b
# Go / Genkit or ADK
go run . --model gemma4:e4b
# Python / LangChain
uv run demo-agent-py-langchain --model gemma4:e4b
```

The flag combines with `--healthy` and `--runs <count>`. Model selection leaves the inference settings and scenario unchanged. The samples do not check model availability or compatibility, download models, or switch to another model after a failure; request failures remain visible. Another model may fail to complete the scenario.

## Deliberate flaws

| Flaw | Where it happens | Evidence in the trace |
| --- | --- | --- |
| No-progress retries | The flawed recovery policy ignores `retryable=false` and reads the expired snapshot three times before refreshing; the healthy policy refreshes after one | Repeated reads with identical snapshot, asset and shift arguments, repeated `snapshot_expired` results, and two unnecessary model/tool rounds |
| Filter loss and overfetch | The flawed archive adapter drops the requested asset and shift filters when it builds its query | The request covers one pump and one shift; the result covers three pumps and seven shifts, with 21 records instead of one and more model input afterwards |

Both flaws are in application code, not in instructions that ask the model to waste work. The samples do not claim that Gemma chooses the retries on its own. Because Ollama cannot force a named tool, each sample exposes one tool per model round and checks the model's request before running it. Both variants eventually recover and can produce a grounded brief.

Expected trajectory of a completed run:

| Variant | Expired reads | Snapshot refreshes | Successful history reads | Sensor reads | Total tool calls | Archive records |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Flawed | 3 | 1 | 1 | 1 | 6 | 21 (1 relevant) |
| Healthy | 1 | 1 | 1 | 1 | 4 | 1 (1 relevant) |

Every run is bounded to eight model rounds and ten minutes. The C#, ADK and Python samples also cap a run at 12 tool calls; the Genkit sample allows one tool call per round, because it drives the loop itself instead of using Genkit's beta agent feature. A missing piece of required evidence or a hit limit fails the run instead of producing a brief, and a failed run stops the batch. These limits are guardrails, not a token budget or a safety system.

## Agent identifiers

Each sample and variant has its own stable identifiers:

| Attribute | Pattern | Example |
| --- | --- | --- |
| Agent name | `MiningMaintenanceAgent-<lang>-<framework>-<variant>` | `MiningMaintenanceAgent-cs-maf-flawed` |
| Agent ID | `urn:demo:agent:mining-maintenance:<lang>:<framework>:<variant>` | `urn:demo:agent:mining-maintenance:cs:maf:flawed` |
| `demo.variant` | `flawed` or `healthy` | `flawed` |

The implementations are `cs-maf`, `go-adk`, `go-genkit` and `py-langchain`. The IDs identify an implementation and variant, not an individual run. Agent Framework sets the ID on its agent; the other samples set `gen_ai.agent.id` on the scenario span.

Foundry analyzes only agents registered in the project. [`register-agents`](../tools/register-agents/README.md) registers the flawed variant of each sample under these names and IDs, and [`generate-insights`](../tools/generate-insights/README.md) runs Foundry Insights for one of them. Registration is a separate step on a connected machine; the samples themselves run without Azure authentication.

## Reading the traces

Compare the variants with the scenario span's counters:

- `demo.tool.calls`
- `demo.archive.expired_attempts`
- `demo.archive.returned_records`
- `demo.archive.relevant_records`

Keep these distinctions in mind when interpreting them:

- **Business outcome, not error.** The expired-snapshot result is a normal response from the archive, so its span is not marked as an error. The flaw is retrying after learning that the request cannot succeed.
- **Tokens and characters.** `gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens` are counts reported by Ollama and are absent when it reports none. `demo.*characters` attributes are character counts, not token estimates.
- **Latency.** There are no artificial sleeps, so extra latency comes from real model work. Warm the model before comparing steady-state runs, because a cold request includes model loading.
- **Content capture.** Every sample always captures synthetic prompts, responses, tool arguments and tool results in its spans. Send them only to telemetry storage approved for that content. Capturing content does not grant the cloud analyzer permission to read protected data.
- **Separate facts.** A completed local run, a trace received by the collector and a Foundry Insights finding are three separate facts. A successful exporter flush proves none of the later ones.
