import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
import uuid


ROOT = Path(__file__).resolve().parents[1]
IMAGE = "otel/opentelemetry-collector-contrib:0.165.0"


def record(name, number):
    return json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": [{
        "traceId": f"{number:032x}",
        "spanId": f"{number:016x}",
        "name": name,
        "startTimeUnixNano": "1795420800000000000",
        "endTimeUnixNano": "1795420800001000000",
    }]}]}]}) + "\n"


class ReceiverPersistenceTests(unittest.TestCase):
    def test_compose_receiver_resumes(self):
        self.check_restarts("collector.intake.yaml", "/inbox")

    def test_azure_receiver_resumes(self):
        self.check_restarts("collector.aca.yaml", "/file-exporter")

    def check_restarts(self, config, input_mount):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inbox, state, output = (root / name for name in ("inbox", "state", "output"))
            for path in (inbox, state, output):
                path.mkdir()
            # The image runs as UID 10001, not the host user.
            state.chmod(0o777)
            output.chmod(0o777)
            checkpoints = state / "receiver-state"
            checkpoints.mkdir()
            checkpoints.chmod(0o777)
            overlay = root / "test.json"
            overlay.write_text(json.dumps({
                "receivers": {"otlp_json_file": {"poll_interval": "100ms"}},
                "processors": {"batch": {"timeout": "100ms"}},
                "exporters": {"file/test": {
                    "path": "/output/traces.jsonl", "format": "json",
                    "flush_interval": "100ms",
                }},
                "service": {
                    "extensions": ["file_storage/receiver"],
                    "pipelines": {"traces": {"exporters": ["file/test"]}},
                    "telemetry": {"logs": {"level": "info"}},
                },
            }))
            name = f"receiver-persistence-{uuid.uuid4().hex}"
            exported = output / "traces.jsonl"
            log_path = root / "collector.log"
            process = None

            def names():
                if not exported.exists():
                    return []
                batches = [json.loads(line) for line in exported.read_text().splitlines()]
                return [
                    span["name"] for batch in batches
                    for resource in batch.get("resourceSpans", [])
                    for scope in resource.get("scopeSpans", [])
                    for span in scope.get("spans", [])
                ]

            def wait_for(predicate):
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    self.assertIsNone(process.poll(), log_path.read_text())
                    if predicate():
                        return
                    time.sleep(0.1)
                self.fail(f"Timed out waiting for Collector:\n{log_path.read_text()}")

            def start():
                nonlocal process
                exported.unlink(missing_ok=True)
                with log_path.open("w") as log:
                    process = subprocess.Popen([
                        "docker", "run", "--rm", "--name", name,
                        "-e", "CLIENT_ID=00000000-0000-0000-0000-000000000001",
                        "-e", "TENANT_ID=00000000-0000-0000-0000-000000000002",
                        "-e", "CLIENT_SECRET=synthetic",
                        "-e", "TRACES_ENDPOINT=https://example.invalid/v1/traces",
                        "-e", "LOGS_ENDPOINT=https://example.invalid/v1/logs",
                        "-e", "METRICS_ENDPOINT=https://example.invalid/v1/metrics",
                        "-v", f"{ROOT / 'config' / config}:/conf/base.yaml:ro",
                        "-v", f"{overlay}:/conf/test.json:ro",
                        "-v", f"{inbox}:{input_mount}:ro",
                        "-v", f"{state}:/var/lib/otelcol:rw",
                        "-v", f"{output}:/output:rw",
                        IMAGE, "--config=/conf/base.yaml", "--config=/conf/test.json",
                    ], stdout=log, stderr=subprocess.STDOUT)
                wait_for(lambda: "Everything is ready." in log_path.read_text())

            def stop(crash=False):
                command = ["docker", "kill", name] if crash else [
                    "docker", "stop", "--time", "10", name,
                ]
                subprocess.run(command, check=True, capture_output=True, timeout=30)
                self.assertEqual(process.wait(timeout=30), 137 if crash else 0,
                                 log_path.read_text())

            def assert_idle():
                time.sleep(1)
                self.assertIsNone(process.poll(), log_path.read_text())
                self.assertEqual(names(), [], log_path.read_text())

            source = inbox / "traces-first.jsonl"
            source.write_text(record("first", 1))
            try:
                start()
                wait_for(lambda: names() == ["first"])
                stop()
                start()
                assert_idle()
                with source.open("a") as stream:
                    stream.write(record("appended", 2))
                (inbox / "traces-second.jsonl").write_text(record("new-file", 3))
                wait_for(lambda: sorted(names()) == ["appended", "new-file"])
                time.sleep(0.5)
                stop(crash=True)

                start()
                assert_idle()
                (inbox / "traces-third.jsonl").write_text(record("after-crash", 4))
                wait_for(lambda: names() == ["after-crash"])
                stop()
            finally:
                if process is not None and process.poll() is None:
                    subprocess.run(["docker", "rm", "--force", name],
                                   check=True, capture_output=True, timeout=30)
                    process.wait(timeout=30)


if __name__ == "__main__":
    unittest.main()
