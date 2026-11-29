import argparse

from azure.core.exceptions import AzureError

from register_agent import register_agent, resolve_project_endpoint

SAMPLE_AGENTS = (
    ("MiningMaintenanceAgent-cs-maf-flawed", "urn:demo:agent:mining-maintenance:cs:maf:flawed"),
    ("MiningMaintenanceAgent-go-genkit-flawed", "urn:demo:agent:mining-maintenance:go:genkit:flawed"),
    ("MiningMaintenanceAgent-go-adk-flawed", "urn:demo:agent:mining-maintenance:go:adk:flawed"),
    ("MiningMaintenanceAgent-py-langchain-flawed", "urn:demo:agent:mining-maintenance:py:langchain:flawed"),
)


def register_sample_agents(project_endpoint: str | None = None) -> None:
    """Register only the flawed samples' identifiers, stopping on the first failure."""
    endpoint = resolve_project_endpoint(project_endpoint)
    for agent_name, agent_id in SAMPLE_AGENTS:
        register_agent(agent_name, agent_id, endpoint)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Register the four flawed samples' identifiers using "
            "FOUNDRY_PROJECT_ENDPOINT and DefaultAzureCredential."
        ),
    )
    parser.parse_args()
    try:
        register_sample_agents()
    except (AzureError, ValueError) as error:
        parser.exit(1, f"Registration failed: {error}\n")


if __name__ == "__main__":
    main()
