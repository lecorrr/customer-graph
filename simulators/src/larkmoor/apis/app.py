"""One web application with a path for each system."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from larkmoor.apis import clari, control, entra, graph, jira, pages, salesforce, servicenow
from larkmoor.apis.office import Office, Refused


def create_app(office: Office) -> FastAPI:
    app = FastAPI(title="Larkmoor's systems, simulated", docs_url=None, redoc_url=None)

    @app.exception_handler(Refused)
    async def refuse(_: Request, refusal: Refused) -> JSONResponse:
        return JSONResponse(refusal.body, refusal.status, headers=refusal.headers)

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok", "now": office.now.isoformat()}

    for system in (salesforce, clari, jira, servicenow, graph, entra, pages, control):
        app.include_router(system.router(office))
    return app
