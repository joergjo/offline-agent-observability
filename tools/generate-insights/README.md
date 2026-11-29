# Generate Foundry Insights on demand

This standalone Python 3.15 uv tool analyzes already-ingested traces for one
registered agent in Microsoft Foundry. It uses the
[Azure SDK on-demand sample](https://github.com/Azure/azure-sdk-for-python/blob/main/sdk/ai/azure-ai-projects/samples/agent_insights/sample_agent_insights_on_demand.py)
as its API template, without creating demo agents, emitting traces, resolving
findings, or deleting monitors.

## Prerequisites

- An existing Foundry project with the intended Application Insights resource
  connected, a registered agent, and queryable representative traces.
- A GPT-5-or-newer GPT judge deployment. Mini/nano variants are supported;
  larger models generally provide better insight quality. The deployment name,
  not necessarily the model catalog name, is used below.
- The calling identity needs Foundry User on the project or parent resource
  and appropriate telemetry query permissions.
- The **project managed identity**, independently of the caller, needs model
  deployment-read/inference access and telemetry query access. The
  [`01-foundry` deployment](../../infra/01-foundry/README.md) grants it
  **Foundry User on the parent Foundry resource**, plus Log Analytics Reader
  and Privileged Monitoring Data Reader on the connected Application Insights.
  For models hosted in a different account, grant model access there as well.
  Protected `AppGenAIContent` requires Privileged Monitoring Data Reader at the
  queried resource/workspace scope. Allow time for new role assignments to propagate.
- [uv](https://docs.astral.sh/uv/) and credentials usable by
  `DefaultAzureCredential`: `az login` for local use, or standard managed
  identity/service-principal environment configuration. Never put credentials
  in the script.

See the [official Insights guide](https://learn.microsoft.com/en-us/azure/foundry/observability/how-to/agent-insights)
for supported regions, models, and permissions.

## Usage

From the repository root:

```sh
export FOUNDRY_PROJECT_ENDPOINT="https://<resource>.services.ai.azure.com/api/projects/<project>"
export FOUNDRY_MODEL_NAME="gpt-5.4"
uv sync --project tools/generate-insights
uv run --project tools/generate-insights tools/generate-insights/generate_insights.py \
  MiningMaintenanceAgent-cs-maf-flawed

# Select a retained monitor explicitly and expand the trace window.
uv run --project tools/generate-insights tools/generate-insights/generate_insights.py \
  MiningMaintenanceAgent-cs-maf-flawed --monitor-id "<monitor-id>" --lookback-hours 24
```

With the root deployment outputs captured, use `foundryProjectEndpoint.value`
and `foundryModelDeploymentName.value` instead of hardcoded values. These reflect
your configured project and model, including overrides.

Register the sample agents' identifiers with the
[registration tools](../register-agents/README.md) and send traces using the
existing collector/replay route first. Emitted `gen_ai.agent.id` must match the
registration's `otel_agent_id`.

The default lookback is **3 hours**, explicitly sent to the API rather than
using its 168-hour default. Fractional hours are allowed; the range is greater
than zero through 2,160 hours. The window uses trace timestamps, not upload time:
replaying old traces does not make them recent. This tool neither uploads
telemetry nor waits for ingestion.

Without `--monitor-id`, the tool enumerates monitors for the exact agent name,
reuses the sole match, or creates a scheduling-disabled monitor if none exists.
Multiple matches fail with candidate IDs; choose one explicitly. An explicit
monitor must belong to the requested agent. `FOUNDRY_MODEL_NAME` is required
only for creation; a reused monitor retains its existing model, priorities,
schedule, history, and findings. Effective settings are printed.

Do not initialize the same agent's monitor concurrently: discovery and creation
are not atomic. Service conflicts and configuration/authentication/permission
errors exit nonzero rather than overwriting state.

The tool starts one on-demand run, prints monitor/run IDs before waiting, and
reports completed status, trace counts, created/updated/reopened insight counts,
and service-reported token usage. It then prints all **active insights in that
monitor**, including available details, evidence, and recommendations as JSON.
These are cumulative retained findings, not only findings newly created by this
run. Missing optional details and zero findings are legitimate; a successful run
does not guarantee an Insights finding or prove collector receipt.

Monitors and insights remain available in Foundry. No settings or insight
statuses are updated, and no fixes are applied. Existing scheduled analysis is
left unchanged, even if enabled. Analysis incurs cloud/model charges.
Interrupting the local process does not cancel the remote run; use its printed
identifiers to inspect it before starting another.

The reusable `generate_insights(...)` function accepts explicit project endpoint
and model deployment values, returns the SDK run result, and raises on failure.

## Development

From this directory:

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

Tests use SDK models, in-memory transports, and mocked clients; no Azure login,
cloud calls, trace upload, or model download is needed.
