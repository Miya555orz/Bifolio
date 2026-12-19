from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .local_llm import LocalLLMError

async def check_browser_origin(request: Request):
    # A cross-origin form can submit a POST even though it cannot read the response.
    origin = request.headers.get("origin")
    if request.method == "POST" and origin and origin != f"{request.url.scheme}://{request.url.netloc}":
        raise HTTPException(403, "Open Bifolio to manage its local model.")


router = APIRouter(prefix="/api/local-llm", dependencies=[Depends(check_browser_origin)])


class StartRequest(BaseModel):
    model: str = Field(min_length=1, max_length=180)


@router.get("/status")
async def status(request: Request):
    return request.app.state.local_llm.status()


@router.post("/start")
async def start(request: Request, options: StartRequest):
    try:
        return await request.app.state.local_llm.start(options.model)
    except LocalLLMError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.post("/stop")
async def stop(request: Request):
    return await request.app.state.local_llm.stop()


@router.post("/download", status_code=202)
async def download(request: Request):
    try:
        return await request.app.state.local_llm.start_download()
    except LocalLLMError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("/download/status")
async def download_status(request: Request):
    return dict(request.app.state.local_llm.download)

