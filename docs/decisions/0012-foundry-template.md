# ADR 0012: Vendor the Foundry Standard Agent Setup template

- Status: Accepted
- Recorded: 2026-11-30, against commit `419b82f`

## Decision

The `01-foundry` scenario deploys Microsoft Foundry from a vendored copy of the [Standard Agent Setup](https://github.com/microsoft-foundry/foundry-samples/tree/17cd7b5b39412c4afb6f5805fd6ecd7f6ee12629/infrastructure/infrastructure-setup-bicep/41-standard-agent-setup) sample, pinned to revision `17cd7b5`, in `infra/01-foundry/vendor/standard-agent-setup`. The sample uses public networking. A wrapper, `infra/01-foundry/main.bicep`, turns off the sample's own Application Insights and connects Foundry to the OTLP-enabled Application Insights resource from `infra/modules/monitor.bicep`.

## Context

The accelerator needs a Foundry resource for its end-to-end flow: replayed traces land in Application Insights, and Foundry Insights analyzes them. Any Foundry network topology (public, private or hybrid) meets that need, as long as Foundry is connected to an Application Insights resource that receives the replayed traces. That resource must accept OTLP from the replay collector ([ADR 0002](0002-host-replay-collector-in-container-apps.md)), so the accelerator has to provision it itself rather than take whatever a template creates.

## Decision details

- Source: `microsoft-foundry/foundry-samples`, `infrastructure/infrastructure-setup-bicep/41-standard-agent-setup`, revision `17cd7b5b39412c4afb6f5805fd6ecd7f6ee12629`. The MIT license and upstream README are kept, and `.gitattributes` checks the tree out with LF line endings so it stays byte-identical to upstream.
- Local changes: only the vendored `main.bicep` differs from upstream. It uses the shared name prefix and a stable suffix, and adds the outputs the wrapper needs. All 13 child modules are unchanged. The [Foundry guide](../../infra/01-foundry/README.md#upstream-provenance) lists the differences.
- Integration lives outside the vendored tree. The wrapper sets the sample's built-in `deployApplicationInsights` parameter to `false`, deploys monitoring through `infra/modules/monitor.bicep`, and adds the Application Insights connection and role assignments in `infra/01-foundry/modules/`.

## Consequences

- Foundry and its dependent resources (Cosmos DB, AI Search, agent Storage) are reachable over public endpoints. This is acceptable for a reference implementation; a deployment that needs private networking has to replace the template.
- The scenario deploys more than tracing needs, and every resource adds cost.
- Moving to Basic Agent Setup is a possible future simplification, since that template supports Application Insights too (see Alternatives considered). It uses the same `deployApplicationInsights` parameter, so the wrapper could turn off the template's own Application Insights as it does here. The template provisions only a Foundry (Cognitive Services) account, a model deployment and a project ([upstream `main`](https://github.com/microsoft-foundry/foundry-samples/tree/main/infrastructure/infrastructure-setup-bicep/40-basic-agent-setup), checked 2026-11-30), so the move would remove the Cosmos DB, AI Search and agent Storage resources and their cost. Its default model is gpt-4o, which Foundry Insights does not support; the wrapper would have to keep overriding the model as it does today. A move would be recorded in a new ADR that supersedes this one.
- Updating from upstream means replacing the child modules unchanged and reapplying the documented changes to `main.bicep` by hand. No test checks the vendored tree against upstream.
- Foundry is connected to Application Insights the same way the sample does it, but the connection points to a resource the accelerator owns. That keeps the OTLP settings in one module, which `03-development` also uses.

## Alternatives considered

- [Basic Agent Setup](https://github.com/microsoft-foundry/foundry-samples/tree/17cd7b5b39412c4afb6f5805fd6ecd7f6ee12629/infrastructure/infrastructure-setup-bicep/40-basic-agent-setup) was rejected because a test deployment showed no Application Insights support. The template does support Application Insights through the same `deployApplicationInsights` parameter, which defaults to `true` ([upstream `main`](https://github.com/microsoft-foundry/foundry-samples/tree/main/infrastructure/infrastructure-setup-bicep/40-basic-agent-setup), checked 2026-11-30); the test deployment did not reveal it. The rejection therefore rests on a mistaken premise, and switching to this template is a candidate future simplification (see Consequences).
- The private-network setups in [`infrastructure-setup-bicep`](https://github.com/microsoft-foundry/foundry-samples/tree/17cd7b5b39412c4afb6f5805fd6ecd7f6ee12629/infrastructure/infrastructure-setup-bicep) were rejected because reaching a private Foundry resource needs a jump host or VPN, which makes the reference implementation harder to deploy and use.

## Evidence

- `infra/01-foundry/main.bicep:63-84`: the vendored module call with `deployApplicationInsights: false` and `deploymentTimestamp: deploymentSeed`.
- `infra/01-foundry/main.bicep:94-124`: monitoring from `infra/modules/monitor.bicep`, the Application Insights connection, and the role assignments.
- `infra/01-foundry/vendor/standard-agent-setup/main.bicep:76,200-212`: the upstream `deployApplicationInsights` parameter and the modules it controls.
- `infra/01-foundry/README.md`, "Upstream provenance": the pinned revision, the changes to `main.bicep`, and the unchanged child modules.
- `infra/01-foundry/README.md`, "Resources, permissions, and outputs": the deployed resources, their cost, and public networking.
- `.gitattributes:3`: LF line endings for the vendored tree.
