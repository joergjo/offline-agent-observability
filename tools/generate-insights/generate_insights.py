import argparse
import json
import math
import os
import uuid

from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import AgentInsightMonitor, AgentInsightRunResult, AgentInsightStatus, JobStatus
from azure.core.exceptions import AzureError
from azure.core.serialization import AzureJSONEncoder
from azure.identity import DefaultAzureCredential


def select_monitor(
    project: AIProjectClient,
    agent_name: str,
    monitor_id: str | None,
    model_deployment_name: str | None,
) -> AgentInsightMonitor:
    if monitor_id is None:
        matches = list(project.agent_insight_monitors.list(agent_name=agent_name))
        if len(matches) > 1:
            ids = ", ".join(monitor.id for monitor in matches)
            raise ValueError(f"Multiple monitors for {agent_name!r}: {ids}. Select one with --monitor-id.")
        if matches:
            monitor_id = matches[0].id

    if monitor_id is not None:
        monitor = project.agent_insight_monitors.get(monitor_id)
    else:
        model = model_deployment_name if model_deployment_name is not None else os.environ.get("FOUNDRY_MODEL_NAME", "")
        if not model.strip():
            raise ValueError("Set FOUNDRY_MODEL_NAME to a GPT-5-or-newer deployment name to create a monitor.")
        project.agents.get(agent_name=agent_name)
        monitor = project.agent_insight_monitors.create(
            agent_name=agent_name,
            model_deployment_name=model.strip(),
            enabled=False,
        )

    if monitor.agent_name != agent_name:
        raise ValueError(f"Monitor {monitor.id!r} belongs to {monitor.agent_name!r}, not {agent_name!r}.")
    return monitor


def generate_insights(
    agent_name: str,
    *,
    monitor_id: str | None = None,
    lookback_hours: float = 3,
    project_endpoint: str | None = None,
    model_deployment_name: str | None = None,
) -> AgentInsightRunResult:
    """Run analysis on existing telemetry, retaining the monitor and its findings."""
    endpoint = project_endpoint if project_endpoint is not None else os.environ.get("FOUNDRY_PROJECT_ENDPOINT", "")
    if not endpoint.strip():
        raise ValueError("Set FOUNDRY_PROJECT_ENDPOINT to your Foundry project endpoint.")
    if not agent_name.strip():
        raise ValueError("Agent name must not be empty.")
    if monitor_id is not None and not monitor_id.strip():
        raise ValueError("Monitor ID must not be empty.")
    if not math.isfinite(lookback_hours) or not 0 < lookback_hours <= 2160:
        raise ValueError("Lookback hours must be finite, greater than zero, and at most 2160.")

    with (
        DefaultAzureCredential() as credential,
        AIProjectClient(endpoint=endpoint.strip(), credential=credential) as project,
    ):
        operations = project.agent_insight_monitors
        monitor = select_monitor(project, agent_name, monitor_id, model_deployment_name)
        print(
            f"Monitor: {monitor.id}; agent: {monitor.agent_name}; "
            f"model: {monitor.model_deployment_name}; scheduled analysis enabled: {monitor.enabled}",
            flush=True,
        )
        poller = operations.begin_create_run(
            monitor.id,
            lookback_hours=lookback_hours,
            operation_id=str(uuid.uuid4()),
        )
        run_id = poller.details["run_id"]
        if not run_id:
            raise ValueError(f"Service did not return a run ID for monitor {monitor.id!r}.")
        print(f"Run: {run_id}; lookback hours: {lookback_hours}", flush=True)
        result = poller.result()
        completed_run = operations.get_run(monitor.id, run_id)
        print(f"Run status: {completed_run.status}")
        if completed_run.status != JobStatus.SUCCEEDED:
            raise ValueError(
                f"Insights run {run_id!r} did not succeed: {json.dumps(completed_run.as_dict(), cls=AzureJSONEncoder)}"
            )
        if result is None or result.token_usage is None:
            raise ValueError(f"Insights run {run_id!r} succeeded without the required result/token usage.")
        print(f"Traces in window: {result.traces_in_window}")
        print(f"Traces analyzed: {result.traces_analyzed}")
        print(
            f"Insights created: {result.insights_created}; "
            f"updated: {result.insights_updated}; reopened: {result.insights_reopened}"
        )
        usage = result.token_usage
        print(f"Token usage: input={usage.input_tokens}; output={usage.output_tokens}; total={usage.total_tokens}")
        insights = list(
            operations.list_insights(
                monitor.id,
                statuses=[AgentInsightStatus.ACTIVE],
                include_details=True,
            )
        )
        print(f"Active insights in retained monitor: {len(insights)}")
        for insight in insights:
            print(json.dumps(insight.as_dict(), cls=AzureJSONEncoder, indent=2))
        return result


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Foundry Insights for an existing agent using DefaultAzureCredential.",
    )
    parser.add_argument("agent_name", help="Exact registered agent name with ingested traces.")
    parser.add_argument("--monitor-id", help="Reuse this monitor without changing its settings.")
    parser.add_argument(
        "--lookback-hours", type=float, default=3, help="Trace history to analyze: >0 to 2160 (default: 3)."
    )
    args = parser.parse_args()
    try:
        generate_insights(args.agent_name, monitor_id=args.monitor_id, lookback_hours=args.lookback_hours)
    except (AzureError, ValueError) as error:
        parser.exit(1, f"Insights generation failed: {error}\n")


if __name__ == "__main__":
    main()
