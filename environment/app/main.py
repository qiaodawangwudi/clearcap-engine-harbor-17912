"""FastAPI service exposing ClearCap-Engine clearing capacity & liquidity endpoints."""
from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.db import resolve_db_path
from app.services.batch_query import query_merchant_batches
from app.services.liquidity_analytics import compute_liquidity_rollups
from app.services.settlement_service import commit_settlement_batch
from app.workers.hold_reaper import reap_expired_holds

app = FastAPI(title="ClearCap-Engine", version="1.0.0")


class SettlementCommitReq(BaseModel):
    batch_id: str
    hold_cents: int
    idem_key: str
    db_path: str | None = None


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "db": str(resolve_db_path())}


@app.get("/merchants/{merchant_id}/batches")
def api_batches(merchant_id: str, status: str = "pending", page: int = 1, page_size: int = 20, db_path: str | None = None) -> dict:
    return query_merchant_batches(db_path, merchant_id, status=status, page=page, page_size=page_size)


@app.get("/analytics/liquidity")
def api_liquidity(merchant_id: str | None = None, db_path: str | None = None) -> dict:
    rows = compute_liquidity_rollups(db_path=db_path, merchant_id=merchant_id)
    return {"count": len(rows), "rows": rows}


@app.post("/settlements/commit")
def api_commit_settlement(req: SettlementCommitReq) -> dict:
    try:
        return commit_settlement_batch(req.db_path, req.batch_id, req.hold_cents, req.idem_key)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/holds/reap")
def api_reap_holds(now_utc: str | None = None, batch_size: int = 200, db_path: str | None = None) -> dict:
    return reap_expired_holds(db_path=db_path, now_utc=now_utc, batch_size=batch_size)
