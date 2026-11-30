import pytest

from demo_agent_py.options import DemoOptions


def test_options(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL_NAME", "ignored:latest")
    assert DemoOptions.parse([]) == DemoOptions(False, 10)
    assert DemoOptions.parse(["--healthy"]) == DemoOptions(True, 10)
    assert DemoOptions.parse(["--healthy", "--runs", "3"]) == DemoOptions(True, 3)
    assert DemoOptions.parse(["--runs", "1", "--healthy"]) == DemoOptions(True, 1)
    assert DemoOptions.parse(["--healthy", "--model", "custom:latest", "--runs", "3"]) == DemoOptions(
        True, 3, "custom:latest"
    )
    assert DemoOptions.parse(["--runs", "3", "--model", "custom:latest", "--healthy"]) == DemoOptions(
        True, 3, "custom:latest"
    )


@pytest.mark.parametrize(
    "arguments",
    [["--runs"], ["--runs", "0"], ["--runs", "-1"], ["--runs", "abc"], ["--model"], ["--model", ""]],
)
def test_invalid_options_exit(arguments: list[str]) -> None:
    with pytest.raises(SystemExit):
        DemoOptions.parse(arguments)
