"""FastAPI demo UI and JSON API."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .catalog import category_counts, load_catalog, products, to_csv
from .config import Settings, load_settings
from .evalkit import dataset_profile
from .paths import kb_dir, reports_dir
from .report import baseline_metrics, render_report
from .service import ChatService

STATIC = Path(__file__).resolve().parent / "static"


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str | None = None
    domain: str | None = None


class ResetIn(BaseModel):
    session_id: str | None = None


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    app = FastAPI(title="衡策保险助手", version="0.1.0")
    app.state.service = ChatService(settings)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/api/meta")
    def meta() -> dict:
        profile = dataset_profile()
        base = baseline_metrics()
        llm = _read_llm_report()
        return {
            "name": "衡策",
            "llm": settings.llm_enabled,
            "model": settings.model if settings.llm_enabled else None,
            "provider": settings.provider if settings.llm_enabled else None,
            "product_count": len(products()),
            "categories": category_counts(),
            "disclaimer": load_catalog().get("disclaimer"),
            "kb_docs": sorted(path.name for path in kb_dir().glob("*.md")),
            "eval_size": profile["size"],
            "baseline_accuracy": base["accuracy"],
            "baseline_correct": base["correct"],
            "by_domain": {
                key: {
                    "accuracy": item["accuracy"],
                    "correct": item["correct"],
                    "n": item["n"],
                }
                for key, item in (base.get("by_domain") or {}).items()
            },
            "llm_accuracy": None if not llm else llm["metrics"]["accuracy"],
        }

    @app.post("/api/chat")
    async def chat(body: ChatIn) -> JSONResponse:
        payload = await app.state.service.answer(body.message, body.session_id, body.domain)
        return JSONResponse(payload)

    @app.post("/api/session/reset")
    def reset(body: ResetIn) -> dict:
        return {"session_id": app.state.service.reset(body.session_id)}

    @app.get("/api/catalog.csv")
    def catalog_csv() -> Response:
        return Response(
            content=to_csv(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=sample-products.csv"},
        )

    @app.get("/report")
    def report() -> HTMLResponse:
        return HTMLResponse(render_report(_read_llm_report()))

    return app


def _read_llm_report() -> dict | None:
    path = reports_dir() / "latest.json"
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("kind") != "llm":
        return None
    return payload


app = create_app()


def main() -> None:
    import uvicorn

    settings = load_settings()
    print(f"衡策保险助手: http://127.0.0.1:{settings.port}")
    if settings.llm_enabled:
        print(f"模型: {settings.provider} / {settings.model}")
    else:
        print("未检测到模型密钥，将使用规则路由和结构化工具。")
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")
