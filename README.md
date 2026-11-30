# Offline Agent Observability

Offline Agent Observability is a solution accelerator to make agents running in disconnected environments observable in [Microsoft Foundry](https://ai.azure.com/home) using [OpenTelemetry](https://opentelemetry.io/docs/what-is-opentelemetry/). 

## Motivation

Observability is an essential prerequisite for running AI agents in production. Without observability, it becomes nearly impossible to track an agent's behavior at runtime. Without it, a human operator cannot understand how an agent is reasoning about its environment, what data an agent is using to make decisions, and how an agent is interacting with other systems. And since agents consume tokens when interacting with LLMs, observability is also essential to understand how many tokens are being consumed and hence the cost agents incur.

For cloud-based agents, observability can be easy to implement. Many popular agent frameworks have built-in support for OpenTelemetry. Agent developers just have to bootstrap the OpenTelemetry SDK before creating the agent. Microsoft Foundry even automatically instruments agents running in Foundry's agent service, so that observability is available out of the box for agents running in Foundry.

>For example, the [Microsoft Agent Framework](https://learn.microsoft.com/en-us/agent-framework/agents/observability?pivots=programming-language-csharp), Google's [ADK](https://adk.dev/observability/traces/) and [Genkit](https://genkit.dev/docs/go/observability/getting-started/), [LangChain](https://docs.langchain.com/langsmith/trace-with-opentelemetry), and [Spring AI](https://docs.spring.io/spring-ai/reference/observability/index.html) all have built-in support for OpenTelemetry.

However, what if an agent is deployed in an environment with no standing access to the Internet? On the one hand, this means an agent has to use a locally deployed large language model and a suitable runtime. On the other hand, the agent must still be observable regardless of any technical constraints imposed by its environment. This solution accelerator demonstrates how to implement observability for agents running in such disconnected environments.

## Solution overview

What is a _disconnected_ environment? For the purpose of this solution accelerator, it is any runtime environment that does not provide AI agents (standing) access to the Internet. A disconnected environment could be a mine, a factory, or a ship. These environments typically have only limited IT personnel on site, and the personnel may not have the expertise to operate a locally installed observability backend.

For the purpose of this solution accelerator, we assume that such environments are not entirely disconnected from the Internet. We assume that whatever Internet access is available is too limited for AI agents to send telemetry continuously at runtime, requiring a different approach to shipping telemetry from the disconnected environment to the cloud. The solution accelerator demonstrates how to implement such an approach.

How do we ship agent telemetry from a disconnected environment? We break up the typical OpenTelemetry pipeline into two legs: 

1. The first leg is the _local leg_. Agents running in a disconnected environment export traces to a _local_ OpenTelemetry collector. The local collector then stores the traces as [JSON Lines](https://jsonlines.org) on a local file system or a file share using the [File Exporter](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/main/exporter/fileexporter/README.md). The File Exporter also takes care of rotating log files.<br/><br/>![First Leg](docs/media/first-leg.png)
   

2. The second leg is the _cloud leg_. When there is access to the Internet, the JSONL files containing the agent traces are uploaded to cloud storage. A second, cloud-based OpenTelemetry Collector reads the JSONL files through the [OTLP JSON File Receiver](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/receiver/otlpjsonfilereceiver) and exports them via OTLP to Azure Monitor. The OTLP JSON File Receiver also takes care of keeping track of which files and offsets in files the receiver has already processed.<br/><br/>![Second Leg](docs/media/second-leg.png)

The repository contains all required building blocks to implement observability for agents running in disconnected environments, including:

- [Infrastructure as code](./infra/README.md) to deploy the required cloud resources in Azure. We offer both a complete deployment of Foundry with an OpenTelemetry Collector and a collector-only deployment that can be used with an existing Foundry deployment.
- A script-based uploader to upload traces from the disconnected environment to the cloud-based OpenTelemetry collector.
- [Tools](./tools/README.md) to register the sample agents in Foundry and to generate insights from the uploaded traces.
- [Sample agents](./sample-agents/README.md) that send their traces to a local OpenTelemetry collector. The included sample agents implement the same agentic capabilities but are built using different agent frameworks and programming languages.

## Getting started

To demonstrate the end-to-end flow, the solution accelerator provides a reference implementation that uses your local development machine as a disconnected environment running one or more agents with a locally installed LLM. The sample agents are configured to export traces to a locally running OpenTelemetry collector. Hence, there is no need to actually take your machine offline. All sample agents use Ollama as the LLM provider and default to Google's `gemma4:26b` model. Select another model with [`--model <name>`](docs/sample-agents.md#model-selection).

For the cloud leg, the reference implementation uses an OpenTelemetry Collector hosted in Azure Container Apps and Azure Monitor as the observability backend. We also integrate Microsoft Foundry to continuously evaluate agent performance and proactively identify issues like excessive or failed tool calls. The agents are deliberately flawed to demonstrate how Microsoft Foundry can use the traces to find issues.


➡️&nbsp;Jump to the [quick start guide](docs/quickstart.md) to get the reference implementation up and running in a few minutes.

➡️&nbsp;Check the [user guide](./docs/user-guide.md) to learn about all capabilities provided by the solution accelerator.

➡️&nbsp;Read the [architecture documentation](./docs/architecture.md) to understand why the solution is designed the way it is and how the components interact.

➡️&nbsp;Learn how to extend the solution in the [extension guide](./docs/adapting-extending.md) to add new capabilities or make it production ready.
