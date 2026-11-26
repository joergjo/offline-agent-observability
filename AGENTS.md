# Repository guide

This solution accelerator shows how agents in disconnected environments can record OpenTelemetry locally and replay traces to Azure when connectivity is available. The [README](README.md) describes the intended architecture; the docs and implementation are still in progress. Check the code and configuration before treating a documented capability as implemented.

## Sample agents

The [C#/.NET 10](sample-agents/demo-agent-cs-maf/) sample uses Microsoft Agent Framework; the [Go](sample-agents/demo-agent-go-genkit/) sample uses Genkit. Both use Ollama with `gemma4:26b`. Use [sample-agents.md](sample-agents.md) for model preparation, run commands, and expected trajectories.

- **Runtime:** `Program.cs` owns the Ollama client and OTLP export, not the server or model lifecycle. Keep inference on loopback and app telemetry pointed at a local or site collector. Download models externally with `ollama pull` before disconnecting; the app never downloads or repairs models. Keep provider options in `OllamaModel.cs` and the scenario behind `IChatClient` so Foundry Local can be added back independently.
- **Paired comparison:** In `DemoScenario.cs` and `DemoTools.cs`, preserve the same synthetic, read-only task for both variants. The default deliberately retries a nonretryable expired snapshot and drops archive filters; `--healthy` is the control. Keep the flaws in code, preserve bounded execution and cancellation, and treat missing required evidence as an incomplete run. The brief reports evidence and gaps, not operating advice.
- **Trace evidence:** Keep payload capture always enabled and synthetic-only. Treat an expired snapshot as a business outcome, not a span error. Preserve distinct agent identities and distinguish actual provider token counts from character counts.

## Collector and cloud replay

- **Local capture:** Read [`compose.yaml`](compose.yaml) with [`config/collector.yaml`](config/collector.yaml). The base collector receives OTLP/gRPC and writes `/file-exporter/out.log`. The C# sample emits traces only, even though the base collector also accepts metrics and logs.
- **Compose forwarding:** Read each override with its matching collector config. `compose.azure.yaml` forwards live OTLP; `compose.intake.yaml` replays traces from `/file-exporter/out.log`. These routes use service principal credentials, separate from the sample app.
- **Azure replay:** Use [`01-foundry`](infra/01-foundry/README.md) for Foundry and monitoring followed by the collector, [`02-collector`](infra/02-collector/main.bicep) for an existing endpoint/DCR, or [`03-development`](infra/03-development/main.bicep) for monitoring without Foundry. The root scripts select by parameter file; Foundry-stage outputs trigger reuse of `02-collector`, then the common DCR role assignment. Foundry/development reuse [`monitor.bicep`](infra/modules/monitor.bicep) to enable OTLP; the full flow does not call the enable-OTLP tools. Preserve the pinned sample's provenance and stable naming seed. Collector-only creates a separate LAW for ACA logs. Shared [`collector/storage modules`](infra/modules/) and [`config/collector.aca.yaml`](config/collector.aca.yaml) replay backups from read-only Azure Files using managed identity. Deployment provisions resources, not file transfer.

For framework changes, read the [Microsoft Agent Framework skill](.agents/skills/microsoft-agent-framework/SKILL.md). For collector pipeline changes, read the [OpenTelemetry Collector skill](.agents/skills/otel-collector/SKILL.md).

## Verify behavior changes

Run `dotnet test --solution DemoAgent.Maf.slnx` from `sample-agents/demo-agent-cs-maf` with .NET 10. Use the existing Microsoft.Testing.Platform/xUnit tests, scripted chat client, and capture transports to verify both trajectories, serialized requests, and OTLP payloads without a model download or cloud service.

When checking live behavior, distinguish completed local inference, collector receipt, and Foundry Insights findings. A passing test or exporter flush does not establish collector receipt; an ingested trace does not guarantee an Insights finding. Compare both variants using observable tool counts, archive scope, reported token usage, and steady-state spans rather than model startup time.

## Skills

Agent skills for the Microsoft Agent Framework, Genkit Go, Google ADK, Azure Container Apps, Azure Files, Azure Blob Storage, Azure Monitor, and the OpenTelemetry collector are installed. Load the matching skill before writing or changing code in that area, and prefer it over memory for API names, package names and usage patterns.

Use the Foundry skill for creating code and configuration for Microsoft Foundry.

Use the conventional commit skill for commit messages. 

## Documentation

Use the `docs/decisions` directory for design decisions, and the `docs/storyboard.md` file for scenario and storyboard documentation.