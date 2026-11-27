# Offline Agent Observability

Offline Agent Observability is a solution accelerator to make agents running in disconnected environments observable in [Microsoft Foundry](https://ai.azure.com/home) using [OpenTelemetry](https://opentelemetry.io/docs/what-is-opentelemetry/). 

## Motivation

Observability is one of the cornerstones of running AI agents in production. Without observability, it becomes nearly impossible to track an agent's behavior at runtime. Without observability in place, a human operator cannot understand how an agent is reasoning about its environment, what data the agent is using to make decisions, and how the agent is interacting with other systems. And since agents consume tokens when interacting with LLMs, observability is also important to understand how many tokens are being consumed and hence the cost agents incur. 

For cloud-based agents, observability can be easy to implement. Many popular agent frameworks have built-in support for [OpenTelemetry](https://opentelemetry.io/docs/what-is-opentelemetry/), which reduces the effort of enabling tracing to bootstrapping the OpenTelemetry SDK before creating the agent in code. Microsoft Foundry even automatically instruments agents running in Foundry's agent service. 

Once an agent is instrumented, it can export traces to a cloud-based OpenTelemetry collector or an OpenTelemetry ingestion endpoint of a cloud-based monitoring system like Azure Monitor, Datadog, or Grafana Cloud. 

>For example, the [Microsoft Agent Framework](https://learn.microsoft.com/en-us/agent-framework/agents/observability?pivots=programming-language-csharp), Google's [ADK](https://adk.dev/observability/traces/) and [Genkit](https://genkit.dev/docs/go/observability/getting-started/), [LangChain](https://docs.langchain.com/langsmith/trace-with-opentelemetry), and [Spring AI](https://docs.spring.io/spring-ai/reference/observability/index.html) all have built-in support for OpenTelemetry.

However, what if an agent runs in a disconnected environment with no standing access to the Internet? Here, implementing observability becomes a challenge. This solution accelerator demonstrates how to implement observability for agents running in disconnected environments.

## Solution Overview

What is a _disconnected_ environment? For the purpose of this solution accelerator, it is any runtime environment where agents do not have (standing) access to the Internet, and therefore cannot reach a cloud-hosted OpenTelemetry collector or an OpenTelemetry ingestion endpoint of a cloud-based monitoring system. A disconnected environment could be a mine, a factory, a ship, or any other environment where the agents are running in isolation and standing access to the Internet is not practical or even impossible. 

This does _not_ mean that there is no Internet access in the environment at all. Hence, we assume that there is occasional access to the Internet.

How does it work? We break up the typical OpenTelemetry pipeline into two legs: the first leg is the local leg, where the agents running in the disconnected environment export traces to a _local_ OpenTelemetry collector. The local collector then stores the traces as [JSON Lines](https://jsonlines.org) on a local file system or a file share. 

![First Leg](docs/media/first-leg.png)

The second leg is the cloud leg. When there is occasional access to the Internet, the traces are uploaded to a cloud-based OpenTelemetry ingestion endpoint. Our implementation uses an OpenTelemetry Collector hosted in Azure Container Apps and Azure Monitor as the observability backend. We also integrate Microsoft Foundry to continuously evaluate agent performance and proactively identify issues like excessive or failed tool calls.

![Second Leg](docs/media/second-leg.png)

This solution accelerator contains all required building blocks to implement observability for agents running in disconnected environments, including:

- [Infrastructure as code](./infra/README.md) to deploy the required cloud resources in Azure. We offer both a complete deployment of Foundry with an OpenTelemetry Collector and a collector-only deployment that can be used with an existing Foundry deployment.
- [Tools](./tools/README.md) to upload traces from the disconnected environment to the cloud-based OpenTelemetry collector, and to generate insights from the uploaded traces in Foundry.
- [Sample agents](./sample-agents/README.md) that record traces using OpenTelemetry and export them to a local OpenTelemetry collector. The included sample agents implement the same agentic capabilities, but are built using different agent frameworks and programming languages.

To demonstrate the end-to-end flow, the solution accelerator uses your local development machine to simulate a disconnected environment. Since the sample agents are configured to export traces to a locally running OpenTelemetry collector, there is no need to actually take your machine offline. All sample agents use Ollama as the LLM provider and Google's `gemma4:26b` model. The agents are deliberately flawed to demonstrate how Microsoft Foundry can use the traces to find issues.


## Prerequisites

### Hardware

To try out the solution accelerator end-to-end, you need either a Windows PC or a Mac. 
  
  - Mac: Apple Silicon running macOS 27 with at least 32 GB unified memory and 20 GB of free disk space for model downloads.
  - Windows: Windows 10 (22H2) or newer, and a graphics card with at least 24 GB of VRAM, such as an NVIDIA RTX 3090, 4090 or 5090, or a Radeon RX 7900 XTX.

These high-end GPUs are only required to run the sample agents with the `gemma4:26b` model. We also provide sample trace files for each agent, so you can run the solution accelerator without running one of the demo agents. The sample trace files are located in the [`sample-traces`](./sample-traces) folder.

>If you don't have a suitable GPU but at least 16 GB of RAM, you can also try to run the sample agents with a smaller model such as `gemma4:e4b`. The samples currently hardcode `gemma4:26b`, so you need to change the model name in each sample's code first. Ollama can run models on CPU only, but performance may suffer significantly.

### Software

- The [Azure CLI](https://learn.microsoft.com/en-us/cli/azure/install-azure-cli?view=azure-cli-latest) installed and logged in to your Azure subscription. The deployment scripts compile the Bicep templates with the Azure CLI's built-in [Bicep](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/install#azure-cli) support, which the CLI installs on first use.
- [jq](https://jqlang.org/download/), which the deployment, SAS and upload scripts use to process JSON.
- [Ollama](https://ollama.com/download) to run the `gemma4:26b` model locally for the sample agents. Pull the model with `ollama pull gemma4:26b` before you go offline.
- The [uv](https://docs.astral.sh/uv/getting-started/installation/) Python package and project manager to run Python-based tools and sample agents.
- [Docker Desktop](https://docs.docker.com/desktop/) to run the local OpenTelemetry collector.
- A shell to run the scripts in the repository root:
  - On macOS and Linux, Bash. The upload script also uses `shasum`, which ships with macOS. On Linux, it is part of Perl.
  - On Windows, [PowerShell 7.4 or later](https://learn.microsoft.com/en-us/powershell/scripting/install/installing-powershell-on-windows). `create-upload-sas.sh` has no PowerShell version yet, so you also need Bash from [WSL](https://learn.microsoft.com/en-us/windows/wsl/install) or [Git for Windows](https://git-scm.com/downloads/win) to create SAS tokens.

The following software components are only required if you want to run the additional sample agents that are built using different agent frameworks and programming languages:

- [.NET 10 SDK](https://dotnet.microsoft.com/en-us/download/dotnet/10.0) for .NET-based agents.
- [Go 1.27](https://go.dev/dl/) for Go-based agents.


## Setup

Jump to our [quick start guide](docs/quickstart.md) to get the solution accelerator's demo environment up and running in a few minutes. The [setup guide](./docs/setup-guide.md) documents all deployment options.
