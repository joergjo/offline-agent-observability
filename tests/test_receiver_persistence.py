from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from urllib.request import urlopen
import uuid


ROOT = Path(__file__).resolve().parents[1]
IMAGE = "otel/opentelemetry-collector-contrib:0.165.0"


def record(name, number, payload=""):
    return json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": [{
        "traceId": f"{number:032x}",
        "spanId": f"{number:016x}",
        "name": name,
        "startTimeUnixNano": "1795420800000000000",
        "endTimeUnixNano": "1795420800001000000",
        "attributes": [{"key": "synthetic.payload", "value": {"stringValue": payload}}],
    }]}]}]}) + "\n"


class OtlpHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        spans = [
            span for resource in data.get("resourceSpans", [])
            for scope in resource.get("scopeSpans", [])
            for span in scope.get("spans", [])
        ]
        with self.server.lock:
            status = self.server.status
            if any(span["name"] in self.server.reject_names for span in spans):
                status = 503
            self.server.attempts += 1
            if status == 200:
                self.server.accepted.extend(span["name"] for span in spans)
        body = b"{}" if status == 200 else b'{"message":"synthetic rejection"}'
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class ReplayCollector:
    def __init__(self, test, root, config, endpoint, queue=None):
        self.test = test
        self.root = root
        self.process = None
        self.name = f"receiver-export-{uuid.uuid4().hex}"
        self.inbox = root / "inbox"
        self.state = root / "state"
        self.log_path = root / "collector.log"
        self.overlay = root / "test.json"
        self.config = config
        self.input_mount = "/file-exporter" if config == "collector.aca.yaml" else "/inbox"
        self.inbox.mkdir()
        self.state.mkdir()
        self.state.chmod(0o777)
        for directory in ("receiver-state", "exporter-state"):
            path = self.state / directory
            path.mkdir()
            path.chmod(0o777)
        self.overlay.write_text(json.dumps({
            "receivers": {"otlp_json_file": {"poll_interval": "100ms"}},
            "exporters": {"otlp_http/azuremonitor": {
                "traces_endpoint": endpoint,
                "auth": None,
                "encoding": "json",
                "compression": "none",
                "retry_on_failure": {
                    "initial_interval": "100ms", "max_interval": "200ms",
                },
                "sending_queue": queue or {},
            }},
            "service": {
                "extensions": ["file_storage/receiver", "file_storage/exporter"],
                "telemetry": {
                    "logs": {"level": "info"},
                    "metrics": {"readers": [{"pull": {"exporter": {"prometheus": {
                        "host": "0.0.0.0", "port": 8888,
                    }}}}]},
                },
            },
        }))

    def start(self):
        with self.log_path.open("w") as log:
            self.process = subprocess.Popen([
                "docker", "run", "--rm", "--name", self.name,
                "--add-host", "host.docker.internal:host-gateway",
                "-p", "127.0.0.1::8888",
                "-e", "TRACES_ENDPOINT=https://example.invalid/v1/traces",
                "-e", "LOGS_ENDPOINT=https://example.invalid/v1/logs",
                "-e", "METRICS_ENDPOINT=https://example.invalid/v1/metrics",
                "-e", "CLIENT_ID=00000000-0000-0000-0000-000000000001",
                "-e", "TENANT_ID=00000000-0000-0000-0000-000000000002",
                "-e", "CLIENT_SECRET=synthetic",
                "-v", f"{ROOT / 'otel-collector-config' / self.config}:/conf/base.yaml:ro",
                "-v", f"{self.overlay}:/conf/test.json:ro",
                "-v", f"{self.inbox}:{self.input_mount}:ro",
                "-v", f"{self.state}:/var/lib/otelcol:rw",
                IMAGE, "--config=/conf/base.yaml", "--config=/conf/test.json",
            ], stdout=log, stderr=subprocess.STDOUT)
        self.wait_for(lambda: "Everything is ready." in self.log_path.read_text())
        port = subprocess.run(
            ["docker", "port", self.name, "8888/tcp"],
            check=True, capture_output=True, text=True, timeout=10,
        ).stdout.strip().rsplit(":", 1)[1]
        self.metrics_url = f"http://127.0.0.1:{port}/metrics"

    def wait_for(self, predicate):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            self.test.assertIsNone(self.process.poll(), self.log_path.read_text())
            if predicate():
                return
            time.sleep(0.1)
        self.test.fail(f"Timed out waiting for Collector:\n{self.log_path.read_text()}")

    def metric(self, name):
        with urlopen(self.metrics_url, timeout=5) as response:
            lines = response.read().decode().splitlines()
        return sum(
            float(line.rsplit(" ", 1)[1])
            for line in lines
            if line.startswith((name + "{", name + " ", name + "_total{",
                                name + "_total "))
        )

    def stop(self, crash=False):
        command = ["docker", "kill", self.name] if crash else [
            "docker", "stop", "--time", "10", self.name,
        ]
        subprocess.run(command, check=True, capture_output=True, timeout=30)
        self.test.assertEqual(self.process.wait(timeout=30), 137 if crash else 0,
                              self.log_path.read_text())

    def close(self):
        if self.process is not None and self.process.poll() is None:
            subprocess.run(["docker", "rm", "--force", self.name],
                           check=True, capture_output=True, timeout=30)
            self.process.wait(timeout=30)


@contextmanager
def exporting_collector(test, config, status=503, queue=None):
    server = ThreadingHTTPServer(("0.0.0.0", 0), OtlpHandler)
    server.lock = threading.Lock()
    server.status = status
    server.reject_names = set()
    server.attempts = 0
    server.accepted = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory() as directory:
            endpoint = f"http://host.docker.internal:{server.server_port}/v1/traces"
            collector = ReplayCollector(test, Path(directory), config, endpoint, queue)
            try:
                yield collector, server
            finally:
                collector.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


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
                        "-v", f"{ROOT / 'otel-collector-config' / config}:/conf/base.yaml:ro",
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

    def test_export_queue_survives_crash_and_transient_failure(self):
        for config in ("collector.intake.yaml", "collector.aca.yaml"):
            with self.subTest(config=config), exporting_collector(self, config) as (
                collector, server
            ):
                expected = [f"queued-{number}" for number in range(1, 6)]
                source = collector.inbox / "traces-queued.jsonl"
                source.write_text("".join(
                    record(name, number) for number, name in enumerate(expected, 1)
                ))
                collector.start()
                collector.wait_for(lambda: server.attempts >= 2 and
                                   collector.metric("otelcol_receiver_accepted_spans") == 5)
                self.assertEqual(server.accepted, [])
                self.assertTrue(any((collector.state / "exporter-state").iterdir()))
                collector.stop(crash=True)
                attempts = server.attempts
                collector.start()
                collector.wait_for(lambda: server.attempts > attempts)
                with server.lock:
                    server.status = 200
                collector.wait_for(lambda: sorted(server.accepted) == sorted(expected))
                self.assertEqual(collector.metric("otelcol_receiver_accepted_spans"), 0)
                self.assertEqual(collector.metric("otelcol_exporter_enqueue_failed_spans"), 0)
                self.assertTrue(source.exists())
                collector.stop()
                self.assertEqual(sorted(server.accepted), sorted(expected))

    def test_full_queue_blocks_and_recovers(self):
        queue = {
            "queue_size": 4096,
            "num_consumers": 1,
            "batch": {"min_size": 1, "max_size": 4096},
        }
        for config in ("collector.intake.yaml", "collector.aca.yaml"):
            with self.subTest(config=config), exporting_collector(
                self, config, queue=queue
            ) as (collector, server):
                expected = [f"backlog-{number}" for number in range(1, 21)]
                source = collector.inbox / "traces-backlog.jsonl"
                source.write_text("".join(
                    record(name, number, "q" * 1500)
                    for number, name in enumerate(expected, 1)
                ))
                collector.start()
                collector.wait_for(lambda: server.attempts >= 2 and
                                   collector.metric("otelcol_exporter_queue_size") >= 3000)
                self.assertLessEqual(collector.metric("otelcol_exporter_queue_size"), 4096)
                self.assertLess(collector.metric("otelcol_receiver_accepted_spans"), 20)
                self.assertEqual(collector.metric("otelcol_exporter_enqueue_failed_spans"), 0)
                with server.lock:
                    server.status = 200
                collector.wait_for(lambda: sorted(server.accepted) == sorted(expected))
                self.assertEqual(collector.metric("otelcol_receiver_refused_spans"), 0)
                self.assertEqual(collector.metric("otelcol_exporter_enqueue_failed_spans"), 0)
                self.assertTrue(source.exists())
                collector.stop()
                self.assertEqual(sorted(server.accepted), sorted(expected))

    def test_malformed_input_is_skipped_and_permanent_rejection_is_observable(self):
        for config in ("collector.intake.yaml", "collector.aca.yaml"):
            with self.subTest(config=config), exporting_collector(
                self, config, status=400
            ) as (collector, server):
                source = collector.inbox / "traces-rejected.jsonl"
                source.write_text('{"resourceSpans":invalid}\n' + record("rejected", 1))
                collector.start()
                collector.wait_for(
                    lambda: collector.metric("otelcol_exporter_send_failed_spans") >= 1
                )
                self.assertEqual(server.accepted, [])
                self.assertIn("Exporting failed. Dropping data.", collector.log_path.read_text())
                self.assertEqual(collector.metric("otelcol_receiver_accepted_spans"), 1)
                # Parsing fails before a span count is available to refused-span telemetry.
                self.assertEqual(collector.metric("otelcol_receiver_refused_spans"), 0)
                self.assertTrue(source.exists())
                collector.stop()

    def test_rebound_compaction_preserves_pending_exports(self):
        for config in ("collector.intake.yaml", "collector.aca.yaml"):
            with self.subTest(config=config), exporting_collector(self, config) as (
                collector, server
            ):
                expected = [f"compact-{number}" for number in range(1, 161)]
                source = collector.inbox / "traces-compaction.jsonl"
                with source.open("w") as stream:
                    for number, name in enumerate(expected, 1):
                        stream.write(record(name, number, "q" * (256 * 1024)))
                collector.start()
                collector.wait_for(lambda: server.attempts >= 2 and
                                   collector.metric("otelcol_receiver_accepted_spans") == 160)
                databases = [
                    path for path in (collector.state / "exporter-state").iterdir()
                    if path.is_file()
                ]
                self.assertEqual(len(databases), 1)
                database = databases[0]
                allocated_size = database.stat().st_size
                self.assertGreaterEqual(allocated_size, 32 * 1024 * 1024)
                self.assertGreater(collector.metric("otelcol_exporter_queue_size"),
                                   8 * 1024 * 1024)
                deadline = time.monotonic() + 6
                collector.wait_for(lambda: time.monotonic() >= deadline)
                self.assertNotIn("finished compaction", collector.log_path.read_text())

                held = set(expected[-8:])
                with server.lock:
                    server.reject_names = held
                    server.status = 200
                collector.wait_for(lambda: "finished compaction" in
                                   collector.log_path.read_text())
                self.assertLess(database.stat().st_size, allocated_size)
                self.assertTrue(held.isdisjoint(server.accepted))
                self.assertGreater(len(server.accepted), 0)
                self.assertTrue(source.exists())
                self.assertTrue((collector.state / "exporter-state" / "compaction").is_dir())
                self.assertNotIn("compaction failure", collector.log_path.read_text())
                with server.lock:
                    server.reject_names.clear()
                collector.wait_for(lambda: sorted(server.accepted) == sorted(expected))
                with source.open("a") as stream:
                    stream.write(record("after-compaction", 161))
                expected.append("after-compaction")
                collector.wait_for(lambda: sorted(server.accepted) == sorted(expected))
                collector.stop()
                self.assertEqual(sorted(server.accepted), sorted(expected))

                collector.start()
                (collector.inbox / "traces-after-restart.jsonl").write_text(
                    record("after-compaction-restart", 162)
                )
                expected.append("after-compaction-restart")
                collector.wait_for(lambda: sorted(server.accepted) == sorted(expected))
                self.assertEqual(collector.metric("otelcol_exporter_enqueue_failed_spans"), 0)
                self.assertTrue(source.exists())
                collector.stop()
                self.assertEqual(sorted(server.accepted), sorted(expected))


if __name__ == "__main__":
    unittest.main()
