import pytest

from demo_agent_py.options import DemoOptions


def test_options() -> None:
    assert DemoOptions.parse([]) == DemoOptions(False, 10)
    assert DemoOptions.parse(["--healthy"]) == DemoOptions(True, 10)
    assert DemoOptions.parse(["--healthy", "--runs", "3"]) == DemoOptions(True, 3)
    assert DemoOptions.parse(["--runs", "1", "--healthy"]) == DemoOptions(True, 1)


@pytest.mark.parametrize("arguments", [["--runs"], ["--runs", "0"], ["--runs", "-1"], ["--runs", "abc"]])
def test_invalid_options_exit(arguments: list[str]) -> None:
    with pytest.raises(SystemExit):
        DemoOptions.parse(arguments)
