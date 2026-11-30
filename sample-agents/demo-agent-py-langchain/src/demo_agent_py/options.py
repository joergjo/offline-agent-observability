import argparse
from dataclasses import dataclass

from demo_agent_py.ollama_model import DEFAULT_MODEL_NAME


@dataclass(frozen=True)
class DemoOptions:
    healthy: bool
    runs: int
    model: str = DEFAULT_MODEL_NAME

    @classmethod
    def parse(cls, args: list[str]) -> DemoOptions:
        parser = argparse.ArgumentParser(
            prog="demo-agent-py-langchain",
            description="Offline mining-site maintenance observability demo (Python 3.15)",
        )
        parser.add_argument("--healthy", action="store_true", help="use the healthy recovery and archive control")
        parser.add_argument("--runs", type=positive_integer, default=10, help="number of sequential runs (default: 10)")
        parser.add_argument(
            "--model", type=non_empty_name, default=DEFAULT_MODEL_NAME,
            help=f"Ollama model (default: {DEFAULT_MODEL_NAME})",
        )
        namespace = parser.parse_args(args)
        return cls(healthy=namespace.healthy, runs=namespace.runs, model=namespace.model)


def non_empty_name(value: str) -> str:
    if value == "":
        raise argparse.ArgumentTypeError("--model requires a non-empty name")
    return value


def positive_integer(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("--runs requires a positive integer") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("--runs requires a positive integer")
    return parsed
