import os
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from app.migrate import run_migrations
from app.routers import auth, users, jobs, applications, skills, notes, interviews, notifications, careers, analytics

FRONTEND_DIR = Path(__file__).parent.parent.parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create or upgrade the schema with Alembic (see app/migrate.py)
    await run_migrations()

    from app.seed import seed_initial_data
    await seed_initial_data()
    
    yield


app = FastAPI(
    title="Pathfinder v2 API",
    description="IT Career Matching Platform - Connecting Students, Employers, and Advisors",
    version="2.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api")
app.include_router(users.router, prefix="/api")
app.include_router(jobs.router, prefix="/api")
app.include_router(applications.router, prefix="/api")
app.include_router(skills.router, prefix="/api")
app.include_router(notes.router, prefix="/api")
app.include_router(interviews.router, prefix="/api")
app.include_router(notifications.router, prefix="/api")
app.include_router(careers.router, prefix="/api")
app.include_router(analytics.router, prefix="/api")


@app.get("/api/health")
async def health_check():
    return {"status": "healthy", "service": "pathfinder-v2"}


if FRONTEND_DIR.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIR / "assets"), name="static")
    
    FRONTEND_ROOT = FRONTEND_DIR.resolve()

    @app.get("/{full_path:path}")
    async def serve_spa(request: Request, full_path: str):
        file_path = (FRONTEND_ROOT / full_path).resolve()
        # Only serve files that really live inside frontend/dist; "../" paths
        # must not reach source code, uploads or anything else on disk.
        if file_path.is_relative_to(FRONTEND_ROOT) and file_path.is_file():
            return FileResponse(file_path)
        return FileResponse(FRONTEND_ROOT / "index.html")
