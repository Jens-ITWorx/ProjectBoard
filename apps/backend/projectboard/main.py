import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Response
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from .workspaces import router

tracer_provider = None


@asynccontextmanager
async def lifespan(_app):
    try:
        yield
    finally:
        if tracer_provider is not None:
            tracer_provider.shutdown()


app = FastAPI(title="ProjectBoard", version="1.1.0", lifespan=lifespan)
from .operations import OperationsMiddleware,metrics
from fastapi.responses import PlainTextResponse
app.add_middleware(OperationsMiddleware)
app.include_router(router)
from .core import router as core_router
app.include_router(core_router)
from .detail_routes import router as detail_router
app.include_router(detail_router)
from .repository_routes import router as repository_router
app.include_router(repository_router)
from .webhooks import router as webhook_router
app.include_router(webhook_router)
from .agent_routes import router as agent_router
app.include_router(agent_router)
from .verification_routes import router as verification_router
app.include_router(verification_router)
from .planning_routes import router as planning_router
app.include_router(planning_router)
from .integration_routes import router as integration_router
app.include_router(integration_router)
from .ux_routes import router as ux_router
app.include_router(ux_router)
from .transfer_routes import router as transfer_router
app.include_router(transfer_router)
from .project_export import router as export_router
app.include_router(export_router)
from .recurring import router as recurring_router
app.include_router(recurring_router)
from .issue_routes import router as issue_router
app.include_router(issue_router)

@app.get("/health/live")
def live():
    return {"status": "ok"}

@app.get("/health/ready")
def ready(response: Response):
    url = os.getenv("DATABASE_URL")
    if not url:
        response.status_code = 503
        return {"status": "unavailable"}
    engine = None
    try:
        engine = create_engine(url, connect_args={"connect_timeout": 3})
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except (SQLAlchemyError, ValueError):
        response.status_code = 503
        return {"status": "unavailable"}
    finally:
        if engine is not None:
            engine.dispose()
    return {"status": "ok"}

@app.get("/metrics",include_in_schema=False)
def operational_metrics():
    return PlainTextResponse(metrics())

if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    def omit_query(span, scope):
        if span.is_recording() and scope.get("query_string"):
            span.set_attribute("http.url", scope["path"])
            span.set_attribute("http.target", scope["path"])
            span.set_attribute("url.query", "")

    tracer_provider = TracerProvider(
        resource=Resource.create({"service.name": os.getenv("OTEL_SERVICE_NAME", "projectboard")}),
    )
    tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=tracer_provider,
        excluded_urls=r"/health/(?:live|ready)(?:\?|$),/metrics(?:\?|$)",
        server_request_hook=omit_query,
        exclude_spans=["receive", "send"],
    )
