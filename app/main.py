from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from contextlib import asynccontextmanager
import time
import asyncio
from redis.exceptions import RedisError
from app.auth.sessions import redis
import logging
from uuid import uuid4
from app.config import settings
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.database import engine
from app.api.v1.api import api_router

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Starting up Utility Meter API...")
    if not settings.enable_redis:
        logger.warning("Staging local session store active; use exactly one process and replica")
    
    yield
    
    # Shutdown
    logger.info("Shutting down Utility Meter API...")


# Create FastAPI app
app = FastAPI(
    title="Utility Meter Reading Management System",
    description="A comprehensive API for managing utility meter readings, agents, assignments, and approvals",
    version="1.0.0",
    docs_url="/docs" if settings.enable_api_docs else None,
    redoc_url="/redoc" if settings.enable_api_docs else None,
    openapi_url="/openapi.json" if settings.enable_api_docs else None,
    lifespan=lifespan
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=settings.cors_allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Add trusted host middleware
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=settings.trusted_hosts
)


# Request timing middleware
@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    start_time = time.time()
    response = await call_next(request)
    process_time = time.time() - start_time
    response.headers["X-Process-Time"] = str(process_time)
    if request.url.path.startswith("/api/v1/auth/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
    return response


# Global exception handler
@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        headers=exc.headers,
        content={
            "success": False,
            "error": exc.detail,
            "status_code": exc.status_code
        }
    )


# Never echo token/password inputs or validation contexts.
@app.exception_handler(RequestValidationError)
async def request_validation_handler(request: Request, exc: RequestValidationError):
    errors = [{"loc": item["loc"], "msg": item["msg"], "type": item["type"]} for item in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors},
                        headers={"Cache-Control": "no-store"})


# Fallback handler for any unhandled exceptions
@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    error_id = uuid4().hex
    logger.error("Unhandled API error %s", error_id, exc_info=exc)
    return JSONResponse(
        status_code=500,
        content={
            "success": False,
            "error": "Internal server error",
            "error_id": error_id,
            "status_code": 500,
        },
    )


# Include API routes
app.include_router(api_router, prefix="/api/v1")


# Health check endpoint
@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "timestamp": time.time(),
        "version": "1.0.0"
    }


@app.get("/ready")
async def readiness_check():
    try:
        async with engine.connect() as connection:
            await asyncio.wait_for(connection.execute(text("SELECT PostGIS_Version()")), timeout=5)
        if not await asyncio.wait_for(redis.ping(), timeout=3):
            return JSONResponse(status_code=503, content={"status": "unavailable"})
    except (SQLAlchemyError, RedisError, OSError, TimeoutError):
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return {"status": "ready"}


# Root endpoint
@app.get("/")
async def root():
    return {
        "message": "Utility Meter Reading Management System API",
        "version": "1.0.0",
        "docs": "/docs" if settings.enable_api_docs else None,
        "health": "/health"
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, proxy_headers=True,
                forwarded_allow_ips=settings.forwarded_allow_ips)
