# Infrastructure

Bicep templates for the Azure resources that receive replayed traces. Each numbered directory is one deployment scenario, which `deploy.sh` or `deploy.ps1` in the repository root deploys from its parameter file. The [setup guide](../docs/user-guide.md) explains how to choose and deploy a scenario.

| Directory | Purpose |
| --- | --- |
| [`01-foundry`](01-foundry/README.md) | Complete deployment: a Foundry project, Application Insights with OTLP enabled, and the replay collector |
| [`02-collector`](02-collector/) | Replay collector only, for an existing Application Insights destination |
| [`03-development`](03-development/) | Replay collector with its own Application Insights, without Foundry |
| [`modules`](modules/) | Modules the scenarios share: storage and file share, replay collector, network, and monitoring |

Each scenario directory holds a `main.bicep` and a `template.bicepparam`, which you copy to create your own parameter file for deployment.
