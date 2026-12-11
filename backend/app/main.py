from fastapi import FastAPI

from app.risk_routes import router as risk_router
from app.routes import router
from app.test_diagnostics import router as test_diagnostics_router


app = FastAPI(
    title="Contract Intelligence API",
    description="Contract management APIs for metadata, taxonomy, and document versions.",
    version="0.1.0",
)
app.include_router(router)
app.include_router(risk_router)
app.include_router(test_diagnostics_router)
