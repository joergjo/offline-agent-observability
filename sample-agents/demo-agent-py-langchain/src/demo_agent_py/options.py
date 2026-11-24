import argparse
from dataclasses import dataclass


@dataclass(frozen=True)
class DemoOptions:
    healthy: bool
    runs: int

    @classmethod
    def parse(cls, args: list[str]) -> DemoOptions:
        parser = argparse.ArgumentParser(
            prog="demo-agent-py-langchain",
            description="Offline mining-site maintenance observability demo (Python 3.15)",
        )
        parser.add_argument("--healthy", action="store_true", help="use the healthy recovery and archive control")
        parser.add_argument("--runs", type=positive_integer, default=10, help="number of sequential runs (default: 10)")
        namespace = parser.parse_args(args)
        return cls(healthy=namespace.healthy, runs=namespace.runs)


def positive_integer(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("--runs requires a positive integer") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("--runs requires a positive integer")
    return parsed
