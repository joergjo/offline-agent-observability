# Offline Agent Observability

This is a solution accelerator to make agents running in disconnected environments observable with OpenTelemetry. 

## Motivation

Observability is one of the cornerstones of running AI agents in production.  Without observability, it becomes nigh impossible to track an agent's behavior at runtime. In that regard, agents are no different from any other software system that needs to be monitored and maintained. The need for observability is even more pronounced with AI agents though. One cannot understand how an agent is reasoning about its environment, what data it is using to make decisions, and how it is interacting with other systems without observability in place. And since agents consume tokens when interacting with LLMs, observability is also important to understand how many tokens are being consumed and how much it costs to run an agent in production. 

For cloud based agents, observability is often easy to implement. Many popular agent frameworks have built-in support for [OpenTelemetry](https://opentelemetry.io/docs/what-is-opentelemetry/), which reduces the effort to enable tracing to bootstrap the OpenTelemetry SDK before creating the agent in code. 

Some platforms like Microsoft Foundry even automatically instrument agents running in their agent service. And once an agent is instrumented, it can export traces to a cloud-based OpenTelemetry collector or an OpenTelemetry ingestion endpoint of a cloud-based monitoring system like Azure Monitor, Datadog, Grafana Cloud etc. 

>For example, the [Microsoft Agent Framework](https://learn.microsoft.com/en-us/agent-framework/agents/observability?pivots=programming-language-csharp), Google's [ADK](https://adk.dev/observability/traces/) and [Genkit](https://genkit.dev/docs/go/observability/getting-started/), [LangChain](https://docs.langchain.com/langsmith/trace-with-opentelemetry), and [Spring AI](https://docs.spring.io/spring-ai/reference/observability/index.html) all have built-in support for OpenTelemetry.

However, in disconnected environments where agents do not have access to the Internet, implementing observability becomes a challenge. This solution accelerator demonstrates how to implement observability for agents running in disconnected environments using OpenTelemetry.

## Solution Overview

What is a _disconnected_ environment? For the purpose of this solution accelerator, it is any runtime environment where agents do not have (reliable) access to the Internet, and therefore cannot reach a cloud-hosted OpenTelemetry collector or an OpenTelemetry ingestion endpoint of a cloud-based monitoring system. A disconnected environment could be a mine, a factory, a ship, or any other environment where the agents are running in isolation. 

This does _not_ mean that there is no Internet access in the environment at all, but it cannot be relied upon for the agent to send telemetry data to a cloud-based monitoring system continuously.

This solution accelerator demonstrates how to implement observability for agents running in disconnected environments using the OpenTelemetry [collector](https://opentelemetry.io/docs/collector/), Azure Monitor, and Microsoft Foundry as backend. This combination not only provides us a production-grade observability backend, but also allows us continuously evaluate agent performance and proactively identify issues like excessive or failed tool calls, .

It consists of 

- [sample agents](./sample-agents.md) that record traces, metrics, and logs using OpenTelemetry, and export them to a local OpenTelemetry collector,
- [infrastructure as code](./infrastructure-as-code.md) to deploy cloud backend with Azure Monitor, Microsoft Foundry, and cloud-based OpenTelemetry collector that runs as Azure Container Apps.

The solution accelerator uses your local development machine to simulate a disconnected environment. Since the sample agents export traces only to a locally running OpenTelemetry collector, there is no need to take your machine offline to run the sample agents. 

TODO: How does it work?

## Setup

### Prerequisites

- A Windows 11 PC or Mac (Apple Silicon) running macOS 27 with at least 16 GB of RAM and 20 GB of free disk space for the sample agents to run. The sample agents download a large LLM model (~10 GB) to run locally, which requires sufficient disk space and memory. Your machine must also support GPU acceleration for the LLM model to run efficiently. The sample agents will not run on machines that do not support GPU acceleration.
- Azure CLI installed and logged in to your Azure subscription.
- [.NET 10 SDK](https://dotnet.microsoft.com/en-us/download/dotnet/10.0)
- [Docker](https://docs.docker.com/get-docker/) and [Docker Compose](https://docs.docker.com/compose/)
- At least 16 GB of RAM and 20 GB of free disk space for the sample agents to run. The sample agents download a large LLM model (~10 GB) to run locally, which requires sufficient disk space and memory.

### Cloud backend

The Azure Container Apps collector uses its system-assigned managed identity to
publish traces. Use `deploy.sh` or `deploy.ps1` to deploy the infrastructure
and grant the collector the Monitoring Metrics Publisher role on the data
collection rule that Azure provisions for Application Insights. The scripts
assign the role directly after Bicep completes because the managed resource
group blocks nested ARM deployments. The deployer needs permission to assign
the role at the rule's scope. The collector uses the OTLP traces endpoint
returned by Application Insights.

TO DO

### Local disconnected environment

TO DO

## Run at the disconnected site

To DO

## Adopting the Solution Accelerator

TO DO
