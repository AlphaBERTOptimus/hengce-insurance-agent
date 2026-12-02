"""FastAPI demo UI and JSON API."""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .catalog import category_counts, load_catalog, products, to_csv
from .config import Settings, load_settings
from .evalkit import dataset_profile
from .family.cjk_font import CjkFontError
from .paths import kb_dir, reports_dir
from .report import baseline_metrics, render_report
from .schema import Decision
from .service import ChatService

STATIC = Path(__file__).resolve().parent / "static"
logger = logging.getLogger(__name__)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str | None = None
    domain: str | None = None
    market: str | None = None
    currency: str | None = None


class ResetIn(BaseModel):
    session_id: str | None = None


class ConfirmIn(BaseModel):
    advisor_name: str = Field(min_length=1, max_length=40)


class PlanExampleIn(BaseModel):
    session_id: str | None = None
    market: str = "cn"
    currency: str = "HKD"


class DisplayIn(BaseModel):
    currency: str = "HKD"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    app = FastAPI(title="衡策保险助手", version="0.1.0")
    app.state.service = ChatService(settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["https://alphabertoptimus.github.io"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.exception_handler(CjkFontError)
    def missing_cjk_font(_request, exc: CjkFontError) -> JSONResponse:
        logger.warning("%s", exc)
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=500)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/studio")
    def studio() -> FileResponse:
        return FileResponse(STATIC / "studio.html")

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
        payload = await app.state.service.answer(
            body.message,
            body.session_id,
            body.domain,
            market=body.market,
            currency=body.currency,
        )
        return JSONResponse(payload)

    @app.post("/api/preferences/clear")
    def preferences_clear(body: ResetIn) -> JSONResponse:
        return JSONResponse(app.state.service.clear_preferences(body.session_id))

    @app.post("/api/session/reset")
    def reset(body: ResetIn) -> dict:
        return {"session_id": app.state.service.reset(body.session_id)}

    @app.post("/api/plan/example")
    def plan_example(body: PlanExampleIn) -> JSONResponse:
        session_id, session = app.state.service.session(body.session_id)
        market = body.market if body.market in {"cn", "hk"} else "cn"
        decision = Decision(
            intents=["family_plan"],
            domains=["insurance"],
            routes=[("insurance", "family_plan")],
            rationale="一键载入虚构三口之家。" if market == "cn" else "一鍵載入虛構跨境家庭。",
            router="rule",
        )
        payload = app.state.service._family_plan(
            session_id,
            session,
            "用示例家庭做家庭保障规划",
            decision,
            time.perf_counter(),
            settings,
            market=market,
            currency=body.currency,
        )
        return JSONResponse(payload)

    class AdvisorGapIn(BaseModel):
        name: str = ""
        age: int | None = None
        slots: dict[str, float] = {}
        text: str | None = None

    @app.post("/api/advisor-gap")
    def advisor_gap(body: AdvisorGapIn) -> dict:
        """「工小财」客户缺口测算：8 槽位、5 险种、确定性公式、纯文字输出。"""
        from .family.advisor_gap import ASK_TEXT, extract_slots, missing_required, run, validate

        slots: dict[str, float] = dict(body.slots or {})
        if body.text:
            for key, value in extract_slots(body.text).items():
                slots.setdefault(key, float(value))
        if not body.age:
            return {"ok": False, "stage": "age", "message": "请提供客户当前年龄。"}
        missing = missing_required(slots)
        if missing:
            return {"ok": False, "stage": "slots", "missing": missing, "message": ASK_TEXT}
        warnings = validate(slots, age=body.age)
        blocking = [w for w in warnings if any(t in w for t in ("大于 0", "50–70", "大于当前年龄", "负数"))]
        if blocking:
            return {"ok": False, "stage": "validate", "errors": blocking}
        result = run(body.name, body.age, slots)
        result["warnings"] = warnings
        return {"ok": True, "result": result}

    @app.post("/api/plan/{plan_id}/display")
    def plan_display(plan_id: str, body: DisplayIn) -> JSONResponse:
        from .family.pdf_report import build_pdf
        from .family.planner import PLAN_DIR
        from .service import _public_plan

        stored = app.state.service.plans.get(plan_id)
        if not stored or not stored.get("plan"):
            return JSONResponse({"ok": False, "error": "找不到这份规划"}, status_code=404)
        plan = stored["plan"]
        if plan.get("market") == "hk":
            plan["currency"] = body.currency if body.currency in {"HKD", "USD"} else "HKD"
            build_pdf(plan, PLAN_DIR / f"{plan_id}.pdf")
        return JSONResponse({"answer": stored.get("answer") or "", "family_plan": _public_plan(stored)})

    @app.get("/api/plan/{plan_id}.pdf")
    def plan_pdf(plan_id: str) -> FileResponse:
        from .family.planner import PLAN_DIR

        if not re.fullmatch(r"[0-9a-f]{32}", plan_id or ""):
            return JSONResponse({"ok": False, "error": "报告不存在"}, status_code=404)
        path = PLAN_DIR / f"{plan_id}.pdf"
        if not path.is_file():
            return JSONResponse({"ok": False, "error": "报告不存在"}, status_code=404)
        return FileResponse(path, media_type="application/pdf", filename=f"family-plan-{plan_id}.pdf")

    @app.post("/api/plan/{plan_id}/confirm")
    def plan_confirm(plan_id: str, body: ConfirmIn) -> JSONResponse:
        stored = app.state.service.plans.get(plan_id)
        if not stored or not stored.get("plan"):
            return JSONResponse({"ok": False, "error": "找不到这份规划"}, status_code=404)
        from .family.planner import plan_family

        stored_plan = stored["plan"]
        result = plan_family(
            stored["profile"],
            "",
            draft=False,
            advisor_name=body.advisor_name,
            plan_id=plan_id,
            market=stored_plan.get("market") or "cn",
            currency=stored_plan.get("currency") or "CNY",
        )
        app.state.service.plans[plan_id] = result
        return JSONResponse(
            {
                "ok": True,
                "draft": False,
                "pdf_url": f"/api/plan/{plan_id}.pdf",
                "advisor_name": body.advisor_name,
            }
        )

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

    @app.get("/intents")
    def intents_page() -> HTMLResponse:
        from .intent_tree import render_intent_html

        return HTMLResponse(render_intent_html())

    @app.get("/api/intents")
    def intents_api() -> dict:
        from .intent_tree import public_catalog

        return public_catalog()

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
