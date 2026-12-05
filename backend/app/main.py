from fastapi import FastAPI

from app.routes import router


app = FastAPI(
    title="Contract Intelligence API",
    description="Contract management APIs for metadata, taxonomy, and document versions.",
    version="0.1.0",
)
app.include_router(router)
