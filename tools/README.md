# Tools

Helpers that run on a connected machine. Each tool is a standalone project with its own README and tests. The scripts that issue upload tokens and upload trace files are in the repository root, not here.

| Directory | Purpose |
| --- | --- |
| [`register-agents`](register-agents/README.md) | Registers the sample agents in Microsoft Foundry so their traces can be analyzed |
| [`generate-insights`](generate-insights/README.md) | Runs Foundry Insights on demand for one registered agent's ingested traces |
| [`enable-otlp`](enable-otlp/README.md) | Links an existing Application Insights resource to an Azure Monitor workspace to enable OTLP ingestion. The `01-foundry` and `03-development` deployments do this themselves |
