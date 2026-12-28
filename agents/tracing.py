"""Send agent traces to Phoenix, if it is running (`phoenix serve`, port 6006)."""

import json
import socket
from contextlib import contextmanager

from openinference.instrumentation.pydantic_ai import OpenInferenceSpanProcessor
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from pydantic_ai import Agent
from pydantic_ai.models.instrumented import InstrumentationSettings


def start_tracing(project, host="localhost", port=6006):
    """Send traces to this Phoenix project. Returns whether Phoenix was found.

    Traces stay on this machine.
    """
    try:
        socket.create_connection((host, port), timeout=1).close()
    except OSError:
        return False
    resource = Resource({"openinference.project.name": project})
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(OpenInferenceSpanProcessor())
    exporter = OTLPSpanExporter(f"http://{host}:{port}/v1/traces")
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    # Pictures are saved as files instead. In traces they show as text, and every call
    # repeats them.
    Agent.instrument_all(InstrumentationSettings(include_binary_content=False))
    return True


@contextmanager
def search_span(name, question, details):
    """The top row of a search in Phoenix. Yields a function that sets its output.

    `details` is shown as metadata, which can be filtered on, such as
    `metadata["run"] == "20261221-1418"`.
    """
    attributes = {
        "openinference.span.kind": "CHAIN",
        "input.value": question,
        "metadata": json.dumps(details),
    }
    tracer = trace.get_tracer("image_search")
    with tracer.start_as_current_span(name, attributes=attributes) as span:
        yield lambda text: span.set_attribute("output.value", text)
