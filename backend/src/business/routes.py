from fastapi import APIRouter, Depends, HTTPException

from src.config.settings import Session
from src.routes.dependencies import reviewer
from src.schemas.requests import ConclusionsRequest, SpotCheckRequest
from src.services import spotchecks
from src.services.runs import require

from .bench import make_worklist

router = APIRouter()


@router.get("/domain/bench-checks/{run_id}")
def bench_checks(run_id: str):
    """Return each press's rare-tail review queue and estimated interval limits."""
    with Session() as db:
        run = require(db, run_id)
        if run.status != "succeeded" or not run.result:
            raise HTTPException(409, "密度拟合完成后才能生成压机台架复核单。")
        return {"run_id": run_id, "presses": make_worklist(run.result), "fits": run.result["fits"]}


@router.post("/domain/spot-checks/{run_id}", status_code=201)
def dispatch_spot_check(run_id: str, body: SpotCheckRequest, account=Depends(reviewer)):
    """按名额创建当班抽查派单；同班重试沿用原抽中节拍，并发派单只占一次名额。"""
    return spotchecks.dispatch(run_id, body.quota, account.email)


@router.get("/domain/spot-checks/{run_id}")
def spot_check_details(run_id: str):
    """抽查派单与漏判估算；结论有缺测时标待补测，收齐才出估算结果。"""
    return spotchecks.details(run_id)


@router.post("/domain/spot-checks/{run_id}/conclusions")
def conclude_spot_check(run_id: str, body: ConclusionsRequest, account=Depends(reviewer)):
    """登记抽查结论（正常/异常），可分批补录。"""
    return spotchecks.conclude(run_id, body.outcomes, account.email)


@router.get("/domain/spot-checks/{run_id}/dispatch.csv")
def spot_check_dispatch(run_id: str):
    """混合派单：抽查与例行复测混排，单上不写来源或模型判断。"""
    return spotchecks.dispatch_csv(run_id)
