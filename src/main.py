import os
from contextlib import asynccontextmanager
from logging import getLogger

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

# Import the router from agent.py
from .agent import router


load_dotenv()
logger = getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifecycle manager for the application."""
    port = os.getenv("BL_SERVER_PORT", 8000)
    logger.info(f"Server running on port {port}")
    yield
    logger.info("Server shutting down")


# Initialize FastAPI
app = FastAPI(title="GitRepo Inspector Agent", lifespan=lifespan)

# Add CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include the agent logic routes
app.include_router(router)

# Auto-instrumentation for Blaxel Observability
# Exclude health checks to keep logs clean
FastAPIInstrumentor.instrument_app(app, exclude_spans=["receive", "send", "health"])
