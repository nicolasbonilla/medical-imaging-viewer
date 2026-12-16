"""
Start-up script of the server container (Cloud Run, Dockerfile CMD).

What it does: sets ENVIRONMENT=production when it is not set, checks that the web framework (fastapi, uvicorn,
pydantic) imports, and starts uvicorn with one worker on $PORT (default 8080).

What it does NOT do (PRB-038: this comment used to say it "defers heavy library imports until first request"):
uvicorn imports `app.main` before it serves anything, and `app.main` imports every route module, which import
numpy, scipy, nibabel and pydicom at module level (measured 2026-12-16: all four loaded by `import app.main`).
Only some libraries are imported inside the functions that use them (for example SimpleITK, OpenCV, nilearn, pandas).
Start-up time is therefore that of importing the whole application; Cloud Run's start-up CPU boost (--cpu-boost in
cloudbuild.yaml) shortens it.
"""
import os
import sys

# Set production environment
os.environ.setdefault("ENVIRONMENT", "production")

# Verify critical imports only (fast imports)
try:
    import fastapi
    import uvicorn
    import pydantic
    print("✓ Core framework imports successful", file=sys.stderr)
except ImportError as e:
    print(f"✗ Critical import failed: {e}", file=sys.stderr)
    sys.exit(1)

# Run the application (uvicorn imports app.main, and with it the route modules, before serving)
if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", 8080))

    # Cloud Run optimized configuration
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=port,
        workers=1,
        timeout_keep_alive=60,
        access_log=True,
        log_level="info"
    )
