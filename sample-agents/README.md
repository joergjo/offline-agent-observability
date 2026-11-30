# Sample agents

Each sample implements the same synthetic maintenance-triage agent with a different framework and language. The samples run against a local Ollama model and send their traces to the local OpenTelemetry Collector. [Sample agents](../docs/sample-agents.md) describes the shared scenario and its deliberate flaws; [model selection](../docs/sample-agents.md#model-selection) covers the common `--model <name>` flag.

| Directory | Framework and language | Purpose |
| --- | --- | --- |
| [`demo-agent-cs-maf`](demo-agent-cs-maf/README.md) | Microsoft Agent Framework, C# | .NET console sample with its tests |
| [`demo-agent-go-adk`](demo-agent-go-adk/README.md) | Google ADK, Go | Go console sample with its tests |
| [`demo-agent-go-genkit`](demo-agent-go-genkit/README.md) | Genkit, Go | Go console sample with its tests |
| [`demo-agent-py-langchain`](demo-agent-py-langchain/README.md) | LangChain, Python | Python console sample with its tests |
