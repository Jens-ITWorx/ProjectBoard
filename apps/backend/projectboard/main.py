import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from . import responses as out
from .database import engine
from .workspaces import router

tracer_provider = None


@asynccontextmanager
async def lifespan(_app):
    try:
        yield
    finally:
        if tracer_provider is not None:
            tracer_provider.shutdown()


app = FastAPI(title="ProjectBoard", version="1.3.0", lifespan=lifespan)


@app.middleware("http")
async def request_scope(request, call_next):
    """Fresh per-request holder for the acting subject (see request_context)."""
    from . import request_context
    request_context.start()
    return await call_next(request)

# Rate limit and API response headers.
from .operations import OperationsMiddleware
app.add_middleware(OperationsMiddleware)
# PB-1305: registered last, so it is the outermost middleware and times and logs every request (429s included).
from . import observability
observability.configure_logging()
app.add_middleware(observability.Middleware)
app.include_router(observability.router)

app.include_router(router)
from .core import router as core_router
app.include_router(core_router)
from .task_table import router as task_table_router
app.include_router(task_table_router)
from .detail_routes import router as detail_router
app.include_router(detail_router)
from .repository_routes import router as repository_router
app.include_router(repository_router)
from .webhooks import router as webhook_router
app.include_router(webhook_router)
from .agent_routes import router as agent_router
from .code_routes import router as code_router
app.include_router(agent_router)
from .execution_routes import people_router as execution_people_router, router as execution_router
app.include_router(execution_router)
app.include_router(execution_people_router)
app.include_router(code_router)
from .verification_routes import router as verification_router
app.include_router(verification_router)
from .planning_routes import router as planning_router
app.include_router(planning_router)
from .integration_routes import router as integration_router
app.include_router(integration_router)
from .ux_routes import router as ux_router
app.include_router(ux_router)
from .dashboard import router as dashboard_router
app.include_router(dashboard_router)
from .member_routes import router as member_router
app.include_router(member_router)
from .comments import router as comment_router
app.include_router(comment_router)
from .transfer_routes import router as transfer_router
app.include_router(transfer_router)
from .project_export import router as export_router
app.include_router(export_router)
from .recurring import router as recurring_router
app.include_router(recurring_router)
from .issue_routes import router as issue_router
app.include_router(issue_router)
from .recurrence import router as recurrence_router
from .workspace_tools import router as workspace_tools_router
app.include_router(recurrence_router)
app.include_router(workspace_tools_router)

@app.get("/health/live", responses=out.returns(out.HealthOut))
def live():
    return {"status": "ok"}

@app.get("/health/ready", responses=out.returns(out.HealthOut))
def ready(response: Response):
    # PB-1204: reuse the shared engine; the healthcheck runs every 10 s and must not open a new pool each time.
    if not os.getenv("DATABASE_URL"):
        response.status_code = 503
        return {"status": "unavailable"}
    try:
        with engine().connect() as connection:
            connection.execute(text("SELECT 1"))
    except (SQLAlchemyError, ValueError):
        response.status_code = 503
        return {"status": "unavailable"}
    return {"status": "ok"}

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
