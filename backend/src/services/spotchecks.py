from fastapi import HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.business.spotcheck import build_plan, summarize
from src.config.settings import Session
from src.constants.workflow import Stage
from src.models.base import new_id
from src.models.run import Run
from src.models.spotcheck import SpotPlan
from src.services import runs
from src.services.audit import record
from src.utils.csv_data import render_csv

DISPATCH_HEADER = ["order", "sample_id", "press", "stock", "interval_s"]


def lookup(db, run_id):
    return db.scalar(select(SpotPlan).where(SpotPlan.run_id == run_id))


def dispatch(run_id, quota, actor):
    """创建当班抽查派单。同班重试沿用已抽中的节拍；并发派单名额只占一次。"""
    with Session.begin() as db:
        run = db.scalar(select(Run).where(Run.id == run_id).with_for_update())
        if run is None:
            raise HTTPException(404, "计算单不存在。")
        if run.status != Stage.SUCCEEDED.value or not run.result:
            raise HTTPException(409, "密度拟合完成后才能安排抽查派单。")
        existing = lookup(db, run_id)
        if existing is not None:
            return summarize(existing)
        try:
            fields = build_plan(run.result["rows"], quota, seed=new_id())
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        plan = SpotPlan(run_id=run_id, quota=quota, created_by=actor, **fields)
        db.add(plan)
        record(db, actor, "spotcheck_dispatched", run_id)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            existing = lookup(db, run_id)
            if existing is None:
                raise
            return summarize(existing)
        return summarize(plan)


def conclude(run_id, outcomes, actor):
    """登记抽查结论，可分批补录；行锁保证并发登记不互相覆盖。"""
    with Session.begin() as db:
        plan = db.scalar(select(SpotPlan).where(SpotPlan.run_id == run_id).with_for_update())
        if plan is None:
            raise HTTPException(404, "尚未安排抽查派单。")
        samples = [dict(sample) for sample in plan.samples]
        known = {sample["sample_id"]: sample for sample in samples}
        unknown = [item.sample_id for item in outcomes if item.sample_id not in known]
        if unknown:
            raise HTTPException(422, f"结论样本不属于本次抽查：{'、'.join(unknown)}。")
        for item in outcomes:
            known[item.sample_id]["outcome"] = item.outcome.value
        plan.samples = samples
        record(db, actor, "spotcheck_conclusions", run_id)
        return summarize(plan)


def details(run_id):
    with Session() as db:
        runs.require(db, run_id)
        plan = lookup(db, run_id)
        if plan is None:
            raise HTTPException(404, "尚未安排抽查派单。")
        return summarize(plan)


def dispatch_csv(run_id):
    """混合派单：抽查与例行复测洗牌混排，单上不写来源或模型判断。"""
    with Session() as db:
        runs.require(db, run_id)
        plan = lookup(db, run_id)
        if plan is None:
            raise HTTPException(409, "创建抽查派单后才能下载混合派单。")
        rows = [{"order": order, **item} for order, item in enumerate(plan.dispatch, start=1)]
        contents = render_csv(rows, DISPATCH_HEADER, protect=True)
        return Response(
            "\ufeff" + contents,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{run_id}-dispatch.csv"'},
        )
