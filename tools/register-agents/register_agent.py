import argparse
import os

from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import ExternalAgentDefinition
from azure.core.exceptions import AzureError, ResourceNotFoundError
from azure.identity import DefaultAzureCredential


def resolve_project_endpoint(project_endpoint: str | None = None) -> str:
    endpoint = project_endpoint if project_endpoint is not None else os.environ.get("FOUNDRY_PROJECT_ENDPOINT", "")
    if not endpoint.strip():
        raise ValueError("Set FOUNDRY_PROJECT_ENDPOINT to your Foundry project endpoint.")
    return endpoint.strip()


def register_agent(agent_name: str, agent_id: str, project_endpoint: str | None = None) -> None:
    """Register an external agent, or skip an existing registration with the same identifiers."""
    endpoint = resolve_project_endpoint(project_endpoint)
    if not agent_name.strip() or not agent_id.strip():
        raise ValueError("Agent name and agent ID must not be empty.")

    with (
        DefaultAzureCredential() as credential,
        AIProjectClient(endpoint=endpoint, credential=credential) as project,
    ):
        try:
            existing = project.agents.get(agent_name=agent_name)
        except ResourceNotFoundError:
            project.agents.create_version(
                agent_name=agent_name,
                definition=ExternalAgentDefinition(otel_agent_id=agent_id),
            )
            print(f"Registered: {agent_name} ({agent_id})")
        else:
            if existing.name != agent_name:
                raise ValueError(f"Foundry returned agent {existing.name!r} instead of {agent_name!r}.")
            latest = existing.versions.latest
            if latest is None:
                raise ValueError(
                    f"Agent {agent_name!r} exists without a latest registration; refusing to overwrite it."
                )
            definition = latest.definition
            if not isinstance(definition, ExternalAgentDefinition) or definition.otel_agent_id != agent_id:
                raise ValueError(
                    f"Agent {agent_name!r} already exists with a different definition or otel_agent_id; "
                    "refusing to overwrite it."
                )
            print(f"Skipped (already registered): {agent_name} ({agent_id})")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Register one external agent using FOUNDRY_PROJECT_ENDPOINT and DefaultAzureCredential.",
    )
    parser.add_argument("agent_name", help="Exact agent name emitted by the sample.")
    parser.add_argument("agent_id", help="Agent URN emitted as gen_ai.agent.id; registered as otel_agent_id.")
    args = parser.parse_args()
    try:
        register_agent(args.agent_name, args.agent_id)
    except (AzureError, ValueError) as error:
        parser.exit(1, f"Registration failed: {error}\n")


if __name__ == "__main__":
    main()
