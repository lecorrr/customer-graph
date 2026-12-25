"""Logs and traces as they leave the process, the traces through the real exporter."""

import json
import logging
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import grpc
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
    ExportTraceServiceResponse,
)
from opentelemetry.proto.collector.trace.v1.trace_service_pb2_grpc import (
    TraceServiceServicer,
    add_TraceServiceServicer_to_server,
)

from customer_graph.cli import REFRESHED
from customer_graph.telemetry import JsonLines

PROGRAM = """
import logging
from opentelemetry import trace
from customer_graph.telemetry import set_up_logging, set_up_tracing
set_up_logging(as_json=True)
set_up_tracing("customer-graph-test", "1.2.3")
with trace.get_tracer("test").start_as_current_span("question") as span:
    span.set_attribute("steps", 3)
    logging.getLogger("customer_graph").info("answered", extra={"claims": 2})
trace.get_tracer_provider().shutdown()
"""


def test_a_line_holds_what_was_given_with_it_and_the_error():
    try:
        raise ValueError("bad\nnews")
    except ValueError:
        record = logging.makeLogRecord(
            {"msg": "failed %s", "args": ("twice",), "customer": "C-1", "levelname": "ERROR"}
        )
        record.exc_info = sys.exc_info()
    line = JsonLines().format(record)
    assert "\n" not in line
    read = json.loads(line)
    assert (read["message"], read["customer"], read["level"]) == ("failed twice", "C-1", "ERROR")
    assert read["error"].endswith("ValueError: bad\nnews")
    assert "trace" not in read


def test_a_span_reaches_the_collector_and_the_log_names_its_trace():
    received: list[ExportTraceServiceRequest] = []

    class Collector(TraceServiceServicer):
        def Export(self, request, context):
            received.append(request)
            return ExportTraceServiceResponse()

    server = grpc.server(ThreadPoolExecutor(1))
    add_TraceServiceServicer_to_server(Collector(), server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    environment = os.environ | {"OTEL_EXPORTER_OTLP_ENDPOINT": f"http://127.0.0.1:{port}"}
    run = subprocess.run(
        [sys.executable, "-c", PROGRAM], env=environment, capture_output=True, text=True, timeout=60, check=True
    )
    server.stop(None).wait()
    (request,) = received
    resource, span = request.resource_spans[0].resource, request.resource_spans[0].scope_spans[0].spans[0]
    names = {a.key: a.value.string_value for a in resource.attributes}
    assert (span.name, span.attributes[0].value.int_value) == ("question", 3)
    assert (names["service.name"], names["service.version"]) == ("customer-graph-test", "1.2.3")
    line = json.loads(run.stderr)
    assert (line["claims"], line["trace"]) == (2, span.trace_id.hex())


def test_the_alert_looks_for_what_a_good_refresh_writes():
    """The words stand in two places, in Python and in Bicep. This holds them together."""
    alert = (Path(__file__).resolve().parents[2] / "infra/modules/monitor.bicep").read_text()
    record = logging.makeLogRecord({"msg": REFRESHED, "levelname": "INFO", "failed": {}, "fetched": {"jira": 3}})
    line = JsonLines().format(record)
    assert REFRESHED in alert
    assert '"failed": {}' in line
    assert '"failed": {}' in alert
    error = JsonLines().format(logging.makeLogRecord({"msg": "x", "levelname": "ERROR"}))
    assert '"level": "ERROR"' in error
    assert '"level": "ERROR"' in alert


def test_the_library_behind_the_search_reports_to_nobody(tmp_path):
    """onnxruntime sends events to Microsoft unless it is told not to before it is loaded. It keeps them, and
    a number for the machine, in the home folder."""
    environment = {"HOME": str(tmp_path), "TMPDIR": str(tmp_path), "PATH": os.environ["PATH"]}
    subprocess.run([sys.executable, "-c", "import customer_graph.graph"], env=environment, timeout=60, check=True)
    assert list(tmp_path.iterdir()) == []
