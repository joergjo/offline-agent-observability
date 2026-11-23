import json
import uuid
from collections.abc import Callable
from typing import Any

from langchain.tools import BaseTool, tool
from opentelemetry import trace
from opentelemetry.trace import Span, Status, StatusCode

from demo_agent_py.telemetry import INSTRUMENTATION_SCOPE

ASSET_ID = "PUMP-07"
EXPIRED_SNAPSHOT = "snapshot-previous-shift"


class DemoTools:
    def __init__(self, healthy: bool = False, tracer: trace.Tracer | None = None) -> None:
        self.healthy = healthy
        self.tracer = tracer or trace.get_tracer(INSTRUMENTATION_SCOPE)
        self.current_snapshot = f"snapshot-{uuid.uuid4().hex}"
        self.calls = 0
        self.expired_snapshot_attempts = 0
        self.snapshot_refreshes = 0
        self.archive_records = 0
        self.relevant_archive_records = 0
        self.sensor_summary_read = False

    @property
    def variant(self) -> str:
        return "healthy" if self.healthy else "flawed"

    def create_tools(self) -> dict[str, BaseTool]:
        @tool("get_current_snapshot")
        def get_current_snapshot() -> str:
            """Obtain the current local maintenance-archive snapshot ID."""
            return self._run_tool("get_current_snapshot", {}, self._get_current_snapshot, 1)

        @tool("read_maintenance_history")
        def read_maintenance_history(snapshotId: str, assetId: str, shiftCount: int) -> str:  # noqa: N803
            """Read synthetic records. An expired snapshot cannot succeed on retry; obtain a current ID first."""
            arguments = {"snapshotId": snapshotId, "assetId": assetId, "shiftCount": shiftCount}
            return self._run_tool("read_maintenance_history", arguments, lambda: self._read_history(arguments))

        @tool("read_sensor_summary")
        def read_sensor_summary(assetId: str, shiftCount: int) -> str:  # noqa: N803
            """Read a compact synthetic sensor summary for the requested completed shifts."""
            arguments = {"assetId": assetId, "shiftCount": shiftCount}
            return self._run_tool("read_sensor_summary", arguments, lambda: self._read_sensors(arguments), 1)

        return {
            "get_current_snapshot": get_current_snapshot,
            "read_maintenance_history": read_maintenance_history,
            "read_sensor_summary": read_sensor_summary,
        }

    def _get_current_snapshot(self) -> dict[str, Any]:
        self.snapshot_refreshes += 1
        return {"status": "ok", "snapshotId": self.current_snapshot}

    def _read_history(self, arguments: dict[str, Any]) -> dict[str, Any]:
        snapshot_id = arguments["snapshotId"]
        asset_id = arguments["assetId"]
        shift_count = arguments["shiftCount"]
        self._validate_scope(asset_id, shift_count)
        if snapshot_id not in {EXPIRED_SNAPSHOT, self.current_snapshot}:
            raise ValueError("Unknown synthetic snapshot. Obtain its ID using get_current_snapshot.")
        if snapshot_id == EXPIRED_SNAPSHOT:
            self.expired_snapshot_attempts += 1
            return {
                "status": "snapshot_expired",
                "snapshotId": snapshot_id,
                "retryable": False,
                "recovery": (
                    "Call get_current_snapshot, then read with the returned ID. Retrying this ID cannot succeed."
                ),
            }
        if self.snapshot_refreshes == 0:
            raise ValueError("Obtain the current snapshot using get_current_snapshot first.")

        assets = [asset_id] if self.healthy else [ASSET_ID, "PUMP-08", "PUMP-09"]
        shifts = shift_count if self.healthy else 7
        records = [
            {
                "assetId": asset,
                "shift": shift,
                "observation": (
                    "Lubricant follow-up pending; no technician inspection recorded."
                    if asset == ASSET_ID and shift == 1
                    else "Routine fictional archive entry; unrelated to the requested asset/shift."
                ),
            }
            for asset in assets
            for shift in range(1, shifts + 1)
        ]
        self.archive_records = len(records)
        self.relevant_archive_records = sum(
            record["assetId"] == asset_id and record["shift"] <= shift_count for record in records
        )
        return {
            "status": "ok",
            "snapshotId": snapshot_id,
            "requestedScope": {"assetId": asset_id, "shiftCount": shift_count},
            "returnedScope": {"assetIds": assets, "shiftCount": shifts},
            "records": records,
        }

    def _read_sensors(self, arguments: dict[str, Any]) -> dict[str, Any]:
        asset_id = arguments["assetId"]
        shift_count = arguments["shiftCount"]
        self._validate_scope(asset_id, shift_count)
        self.sensor_summary_read = True
        return {
            "status": "ok",
            "assetId": asset_id,
            "shiftCount": shift_count,
            "vibrationChangeMmPerSecond": 0.7,
            "bearingTemperatureChangeCelsius": 4,
            "flowChangeLitresPerSecond": -4,
            "evidenceGap": "No validated predictive model or current lubricant analysis.",
            "disclaimer": "Fictional observations only; not operating limits, predictions or operational advice.",
        }

    def _run_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        operation: Callable[[], dict[str, Any]],
        record_count: int | None = None,
    ) -> str:
        self.calls += 1
        if self.calls > 12:
            raise RuntimeError("The demo's 12-tool-call safety limit was exceeded.")
        print(f"  Local tool: {name} (call {self.calls})")
        with self.tracer.start_as_current_span(f"local_tool.{name}") as span:
            span.set_attribute("demo.variant", self.variant)
            span.set_attribute("demo.tool.call_number", self.calls)
            span.set_attribute("gen_ai.tool.name", name)
            span.set_attribute("gen_ai.tool.call.arguments", _json(arguments))
            try:
                result = operation()
                if result.get("status") == "snapshot_expired":
                    span.set_attribute("demo.tool.outcome", "snapshot_expired")
                    span.set_attribute("demo.tool.retryable", False)
                if name == "read_maintenance_history" and result.get("status") == "ok":
                    returned_scope = result["returnedScope"]
                    span.set_attribute("demo.archive.query_assets", ",".join(returned_scope["assetIds"]))
                    span.set_attribute("demo.archive.query_shifts", returned_scope["shiftCount"])
                    span.set_attribute("demo.archive.relevant_records", self.relevant_archive_records)
                serialized = _json(result)
                actual_record_count = (
                    record_count if record_count is not None else self._default_record_count(name, result)
                )
                span.set_attribute("demo.tool.result_characters", len(serialized))
                span.set_attribute("demo.tool.result_records", actual_record_count)
                span.set_attribute("gen_ai.tool.call.result", serialized)
                return serialized
            except Exception as exc:
                _record_failure(span, exc)
                raise

    @staticmethod
    def _default_record_count(name: str, result: dict[str, Any]) -> int:
        if name == "read_maintenance_history":
            return len(result.get("records", []))
        return 0

    @staticmethod
    def _validate_scope(asset_id: str, shift_count: int) -> None:
        if asset_id != ASSET_ID:
            raise ValueError("Only the synthetic target PUMP-07 is available.")
        if shift_count != 1:
            raise ValueError("The synthetic task supports only the last completed shift (1).")


def _json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True)


def _record_failure(span: Span, exc: Exception) -> None:
    span.record_exception(exc)
    span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
