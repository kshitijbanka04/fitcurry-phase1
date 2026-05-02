"""
FastAPI entry point for the Fashion Intelligence Layer backend.

Loads world_model.json + builds the catalog at startup. Holds shared state.
"""
import os
import json
import logging
from pathlib import Path
from contextlib import asynccontextmanager

# Load .env file before anything else (so USE_SUPABASE etc. are picked up)
try:
    from dotenv import load_dotenv
    # Look for .env in backend/ (parent of app/)
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.exists():
        load_dotenv(env_path)
        print(f"Loaded .env from {env_path}")
except ImportError:
    pass  # python-dotenv optional

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.services.catalog import Catalog
from app.routes import feed, chat, events, refine, session

logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(levelname)s | %(name)s | %(message)s')
logger = logging.getLogger(__name__)


# ============================================================================
# Startup: load world model + build catalog
# ============================================================================

WORLD_MODEL_PATH = os.environ.get(
    'WORLD_MODEL_PATH',
    str(Path(__file__).resolve().parent.parent / 'world_model.json'),
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load resources at startup, clean up at shutdown."""
    logger.info(f"Loading world model from {WORLD_MODEL_PATH}")
    
    if not Path(WORLD_MODEL_PATH).exists():
        raise FileNotFoundError(f"world_model.json not found at {WORLD_MODEL_PATH}")
    
    with open(WORLD_MODEL_PATH) as f:
        world_model = json.load(f)
    
    logger.info(f"World model loaded: version={world_model['version']}, {len(world_model['clusters'])} clusters")
    
    # Build catalog (5K SKUs + ~100 AI-seeded outfits)
    catalog = Catalog(world_model, n_skus=5000)
    
    # Make available to all routes via app.state
    app.state.world_model = world_model
    app.state.catalog = catalog
    
    logger.info("Backend ready")
    yield
    logger.info("Shutting down")


app = FastAPI(
    title="Fashion Intelligence Layer",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS — allow Next.js dev server
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000", "http://127.0.0.1:3000",
        "http://localhost:3001", "http://127.0.0.1:3001",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception(f"Unhandled exception on {request.url.path}: {exc}")
    return JSONResponse(
        status_code=500,
        content={"error": str(exc), "type": type(exc).__name__}
    )


@app.get("/")
async def root():
    return {
        "service": "Fashion Intelligence Layer",
        "version": "1.0.0",
        "status": "running",
        "endpoints": [
            "POST /session/start",
            "GET /feed?user_id=...&anchor_id=...&k=...",
            "POST /chat",
            "POST /events",
            "GET /refine/{user_id}",
            "POST /refine",
            "GET /outfits/{outfit_id}",
            "GET /products/{product_id}",
        ],
    }


@app.get("/health")
async def health(request: Request):
    catalog = request.app.state.catalog
    return {
        "status": "healthy",
        "n_products": len(catalog.products),
        "n_outfits": len(catalog.outfits),
        "world_model_version": request.app.state.world_model['version'],
    }


# Routes
app.include_router(session.router, tags=["session"])
app.include_router(feed.router, tags=["feed"])
app.include_router(chat.router, tags=["chat"])
app.include_router(events.router, tags=["events"])
app.include_router(refine.router, tags=["refine"])
