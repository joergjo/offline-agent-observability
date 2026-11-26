# Register sample agents in Microsoft Foundry

These Python helpers register metadata for agents running outside Foundry. They
do not host or invoke the agents, upload traces, or change local inference.
The independent uv project uses Python 3.15, matching the LangChain sample.

## Setup and usage

Install [uv](https://docs.astral.sh/uv/) and use an existing Foundry project.
The identity used for registration needs the **Foundry User** role on that
project (previously named **Azure AI User**).
Both helpers authenticate through `DefaultAzureCredential`: sign in with
`az login` for local use, or configure a managed identity or service principal
through its standard environment variables. Do not put credentials in the scripts.

From the repository root:

```sh
export FOUNDRY_PROJECT_ENDPOINT="https://<resource>.services.ai.azure.com/api/projects/<project>"
uv sync --project tools/register-agents

# Register the flawed variant of every sample.
uv run --project tools/register-agents tools/register-agents/register_sample_agents.py

# Or register just one name/URN pair.
uv run --project tools/register-agents tools/register-agents/register_agent.py \
  MiningMaintenanceAgent-cs-maf-flawed \
  urn:demo:agent:mining-maintenance:cs:maf:flawed
```

Both CLIs read `FOUNDRY_PROJECT_ENDPOINT`. The reusable
`register_agent(agent_name, agent_id, project_endpoint=None)` function also accepts
an explicit endpoint; an omitted endpoint comes from that environment variable.
The batch function resolves the endpoint once and passes it to each registration.

The batch covers only the `flawed` variants of `cs-maf`, `go-genkit`, `go-adk`,
and `py-langchain`. It does not register healthy variants or delete existing
registrations. Names and URNs match the sample instrumentation.
Every URN is passed unchanged as `ExternalAgentDefinition.otel_agent_id`:
for example, `urn:demo:agent:mining-maintenance:cs:maf:flawed`.

Rerunning skips existing external agents whose name and `otel_agent_id` match.
A conflicting definition or ID fails without overwriting the registration.
Missing configuration, authentication, permission, and service errors exit
nonzero. A failed batch stops immediately; earlier registrations remain and are
skipped on the next run. Do not run registration concurrently: lookup followed by
creation is not an atomic create-if-absent operation.

Registration uses the Foundry SDK's `agents.create_version` API, which creates an
internal revision even though external agents appear versionless to users.
The helpers avoid that call for existing matching registrations.

## Telemetry is separate

The project must have the intended Application Insights resource connected.
Replay the samples' traces to that resource using the repository's existing
collector/replay route. Foundry matches the registration's `otel_agent_id` to
`gen_ai.agent.id` on the agent's invocation span. Registration alone does not
transfer telemetry or establish trace visibility or an Insights finding.

See Microsoft's
[external-agent registration guide](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/register-external-agent).

## Development

Run from this directory:

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

Tests use the real SDK with an in-memory transport or mocked clients; no Azure
login, cloud calls, or model downloads are required.
