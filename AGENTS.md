# Repository guide

This solution accelerator shows how agents in disconnected environments record OpenTelemetry traces locally and replay them to Azure Monitor and Microsoft Foundry when connectivity is available. The [README](README.md) describes the intended architecture. Check code and configuration before treating a documented capability as implemented. Deployment and upload guidance is in [`docs/user-guide.md`](docs/user-guide.md).

## Layout

| Path | Purpose |
| --- | --- |
| `sample-agents/` | Four sample agents of the same scenario: C# Agent Framework (`demo-agent-cs-maf`), Go Genkit (`demo-agent-go-genkit`), Go ADK (`demo-agent-go-adk`), Python LangChain (`demo-agent-py-langchain`). Index in [`sample-agents/README.md`](sample-agents/README.md), scenario overview in [`docs/sample-agents.md`](docs/sample-agents.md); each sample has its own README. |
| `compose*.yaml`, `otel-collector-config/` | Local and replay OpenTelemetry Collector setups (see below). |
| `infra/` | Bicep: `01-foundry`, `02-collector`, `03-development`, shared `modules/`. |
| `deploy.sh` / `deploy.ps1` | Deploy a scenario selected by its `.bicepparam` file. |
| `upload-traces.sh` / `.ps1`, `create-upload-sas.sh` / `.ps1` | Issue a user-delegation SAS and upload closed trace backups to Azure Files. |
| `tools/` | `enable-otlp` (standalone), `register-agents` and `generate-insights` (Python, `uv`). |
| `tests/` | Offline tests for deployment scripts, Bicep naming, trace upload and collector checkpoint persistence. |
| `docs/` | User docs: quickstart, prerequisites, setup guide (`user-guide.md`), architecture overview, sample-agent scenario, and adapting and extending. Design decisions are ADRs in `docs/decisions/`; copy `adr-template.md` for a new one. Put the scenario storyboard in `docs/storyboard.md`, which does not exist yet. |

`file-exporter/`, `inbox/`, `collector-state/` and `.envrc` are git-ignored runtime or secret files. Never commit or print their contents. `.envrc` holds service principal credentials and endpoints.

## Sample agents

All samples run the same synthetic, read-only maintenance-triage task against Ollama on loopback (`http://127.0.0.1:11434`). They accept `--model <name>`; see [model selection](docs/sample-agents.md#model-selection) for defaults and validation. They export traces only, over OTLP/gRPC to `localhost:4317` by default, and honor the standard `OTEL_EXPORTER_OTLP_*` variables.

- **Runtime boundaries:** The app owns the model client and OTLP export, not the Ollama server or model lifecycle. Models are pulled with `ollama pull` during setup; the app never downloads or repairs a model. Keep inference on loopback and app telemetry pointed at a local or site collector. In C#, provider options live in `OllamaModel.cs` and the scenario depends only on `IChatClient`, so Foundry Local can be added back independently.
- **Paired comparison:** The default run deliberately retries a nonretryable expired snapshot and drops archive filters; `--healthy` is the control. Keep these flaws in code and identical across all samples (C#: `DemoScenario.cs`, `DemoTools.cs`). Preserve bounded execution (round and tool-call limits) and cancellation, and treat missing required evidence as an incomplete run. The brief reports evidence and gaps, never operating or repair advice.
- **Trace evidence:** Payload capture stays enabled, and all data stays synthetic. An expired snapshot is a business outcome, not a span error. Keep agent identifiers distinct per sample and variant, and distinguish provider-reported token counts from character counts.
- **Cross-sample changes:** A change to the scenario, tools or flaws usually has to be made in all four samples. Check each one rather than assuming parity.

## Collector pipelines

All collectors use `otel/opentelemetry-collector-contrib:0.165.0`. Read each compose file together with its config. Every config deliberately sets the collector's own log level to `debug` for troubleshooting; keep it that way.

| Compose | Config | Behavior |
| --- | --- | --- |
| `compose.yaml` | `collector.yaml` | Receives OTLP/gRPC on 4317 and writes rotated JSON Lines to `file-exporter/traces-demo-agent.jsonl`. The metrics and logs pipelines are commented out. |
| `+ compose.intake.yaml` | `collector.intake.yaml` | Replays `inbox/traces-*.jsonl` with `otlp_json_file`, checkpointing to `collector-state/`. |
| `compose.full.yaml` | `collector.yaml` + `collector.intake.yaml` | Runs the local and replay collectors side by side; the development path, exporting to the Application Insights resource from `03-development`. |
| (Azure Container Apps) | `collector.aca.yaml` | Replays `traces-*.jsonl` from a read-only Azure Files SMB mount, keeping receiver checkpoints and the persistent export queue on a read-write mount of the same share. A liveness probe checks the `health_check` extension on port 13133. Both mounts use the storage account key; the managed identity only authenticates export to Azure Monitor. See [ADR 0003](docs/decisions/0003-azure-files-share-for-trace-handover.md). |

The local replay routes authenticate with the service principal (`CLIENT_ID`, `CLIENT_SECRET`, `TENANT_ID`) through `azure_auth`. That is separate from the sample apps, which never authenticate to Azure. Load the OpenTelemetry Collector skill before changing a pipeline.

## Azure infrastructure

- `01-foundry`: Foundry (vendored Standard Agent Setup) plus monitoring, followed by the collector. See [its README](infra/01-foundry/README.md).
- `02-collector`: collector only, for an existing OTLP endpoint and DCR. It creates a separate Log Analytics workspace for Azure Container Apps logs.
- `03-development`: monitoring without Foundry.

`deploy.sh <rg> <file.bicepparam> <location>` (or `deploy.ps1`) picks the scenario from the parameter file. Users copy `template.bicepparam` to a git-ignored `replay.bicepparam`. When the Foundry stage returns outputs, the script deploys `02-collector` with them and then assigns the collector its role on the DCR. `01-foundry` and `03-development` enable OTLP through `modules/monitor.bicep`, so the full flow never calls `tools/enable-otlp`. Keep the vendored sample's provenance (`vendor/`, line endings set in `.gitattributes`) and the stable naming seed. Deployment provisions resources; it does not transfer trace files.

**Deployment outputs:** Keep ARM-style JSON on stdout and the allowlisted non-secret summary on stderr. Use returned Foundry project/model endpoints and the deployment name for subsequent steps; their definitions and model defaults are in the [Foundry guide](infra/01-foundry/README.md#resources-permissions-and-outputs). SAS issuance is separate: both helpers use issuer login and temporarily clear inherited Storage credentials; PowerShell restores them even after failure.

## Verify changes

Every test runs offline, with no model download or cloud call. Run the tests for every area you touch.

| Area | Command (from the directory shown) |
| --- | --- |
| C# sample | `dotnet test --solution DemoAgent.Maf.slnx` (`sample-agents/demo-agent-cs-maf`, .NET 10, Microsoft.Testing.Platform/xUnit with a scripted chat client and capture transports) |
| Go samples | `go test ./...` (`sample-agents/demo-agent-go-genkit`, `sample-agents/demo-agent-go-adk`) |
| Python sample and tools | `uv run pytest` and `uv run ruff check .` (`sample-agents/demo-agent-py-langchain`, `tools/register-agents`, `tools/generate-insights`) |
| Scripts, infra, collector | `python3 -m unittest discover -s tests` (repo root). Needs Docker and `az bicep`; it uses a fake Azure CLI. |
| enable-otlp | `python3 -m unittest discover -s tools/enable-otlp/tests` and `bash -n tools/enable-otlp/enable-otlp.sh` |

When checking live behavior, separate three facts: local inference completed, the collector received the trace, and Foundry Insights produced a finding. A passing test or exporter flush does not prove collector receipt, and an ingested trace does not guarantee an Insights finding. Compare variants by tool counts, archive scope, reported token usage and steady-state spans, not by model startup time.

## Skills and conventions

Skills live in `.agents/skills/`, are linked into `.claude/skills/` and are pinned in `skills-lock.json`. Load the matching skill before changing code in its area, and prefer it over memory for API and package names:

- Microsoft Agent Framework: C# sample
- Genkit Go: Genkit sample
- OpenTelemetry Collector: `otel-collector-config/`, compose files
- Microsoft Foundry: Foundry code, registration, Insights
- Azure Monitor, Azure Container Apps, Azure Files, Azure Blob Storage: `infra/` and the upload scripts

There is no installed skill for Google ADK or LangChain; use the official docs for those.

Write commit messages with the conventional-commit skill (`type(scope): summary`, for example `feat(infra): …`).
