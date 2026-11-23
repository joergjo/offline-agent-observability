import signal
import sys
import time
from contextlib import contextmanager
from types import FrameType

from demo_agent_py.ollama_model import MODEL_NAME, create_model
from demo_agent_py.options import DemoOptions
from demo_agent_py.scenario import MaintenanceScenario
from demo_agent_py.telemetry import configure_telemetry
from demo_agent_py.tools import DemoTools


def main() -> None:
    options = DemoOptions.parse(sys.argv[1:])

    telemetry = configure_telemetry()
    try:
        model = create_model()
        print(f"Local Ollama model: {MODEL_NAME}")
        print(
            "Synthetic evidence brief: "
            f"{'healthy control' if options.healthy else 'flawed recovery and archive overfetch'}."
        )
        print("Synthetic-content trace capture: ENABLED.")
        for run_number in range(1, options.runs + 1):
            print(f"Run {run_number}/{options.runs}")
            tools = DemoTools(healthy=options.healthy, tracer=telemetry.provider.get_tracer("demo-agent-py"))
            scenario = MaintenanceScenario(tools, tracer=telemetry.provider.get_tracer("demo-agent-py"))
            with run_deadline(600):
                brief = scenario.run(model)
            print(brief)
        exit_code = 0
    except KeyboardInterrupt:
        print("Demo cancelled.", file=sys.stderr)
        exit_code = 130
    except TimeoutError:
        print("Demo exceeded its ten-minute run limit.", file=sys.stderr)
        exit_code = 130
    except Exception as exc:
        print(
            f"Demo failed ({type(exc).__name__}): {exc}. "
            f"Ensure Ollama is running locally and run 'ollama pull {MODEL_NAME}' before disconnecting.",
            file=sys.stderr,
        )
        exit_code = 1
    finally:
        if not telemetry.shutdown():
            print("Timed out flushing telemetry. Some spans may not have been exported.", file=sys.stderr)
    raise SystemExit(exit_code)


@contextmanager
def run_deadline(seconds: int):
    def timed_out(_signum: int, _frame: FrameType | None) -> None:
        raise TimeoutError(f"run exceeded {seconds} seconds")

    if not hasattr(signal, "SIGALRM"):
        yield
        return
    previous_handler = signal.getsignal(signal.SIGALRM)
    previous_deadline = signal.alarm(0)
    started = time.monotonic()
    signal.signal(signal.SIGALRM, timed_out)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous_handler)
        if previous_deadline:
            remaining = int(previous_deadline - (time.monotonic() - started))
            signal.alarm(max(1, remaining))


if __name__ == "__main__":
    main()
