"""Isolated test-only API; no production app lifespan, project store or jobs."""
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from backend.penb_extended_methods import router

app = FastAPI(title='RE:BUILD isolated source-method test API')
app.include_router(router)


@app.exception_handler(ValueError)
async def invalid(request, exc):
    return JSONResponse({'detail': str(exc)}, status_code=422)
