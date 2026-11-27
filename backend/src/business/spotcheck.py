"""常规节拍抽查：按名额不等概率抽样、混合派单与漏判估算。

师傅当班能额外复测的节拍有限，从判为「常规留档」的节拍中按名额随机抽查。
厚纸（260g）权重加倍，抽不全时厚纸更容易抽中，但每条常规节拍都有机会。
按每条节拍的实际抽中概率（霍维茨-汤普森逆概率加权）估算整班常规节拍的漏判比例。
抽查与例行复测混在同一张派单上，单上不写来源或模型判断；结论收齐才出估算。
"""
from datetime import timezone
from random import Random

from src.constants.workflow import Outcome

from .bench import ROUTINE

PENDING = "待补测"
COMPLETE = "已收齐"
STOCK_WEIGHT = {"120g": 1.0, "260g": 2.0}
DISPATCH_KEYS = ("sample_id", "press", "stock", "interval_s")


def build_plan(rows, quota, seed):
    """按名额从常规节拍中系统 PPS 抽样，返回派单字段；抽中概率逐条记录。"""
    routine = [row for row in rows if row["decision"] == ROUTINE]
    if not routine:
        raise ValueError("这次计算没有判为常规的节拍，无法安排抽查。")
    if not 1 <= quota <= len(routine):
        raise ValueError(f"抽查名额应在 1 至 {len(routine)} 之间（本班常规节拍数）。")
    weights = [STOCK_WEIGHT.get(row["stock"], 1.0) for row in routine]
    total = sum(weights)
    probabilities = [quota * weight / total for weight in weights]
    if max(probabilities) > 1.0:
        raise ValueError("名额过多：厚纸加权后单条抽中概率超过 1，请减少名额。")
    rng = Random(seed)
    shuffled = list(range(len(routine)))
    rng.shuffle(shuffled)
    step = total / quota
    points = [rng.random() * step + k * step for k in range(quota)]
    chosen, cumulative, cursor = [], 0.0, 0
    for index in shuffled:
        cumulative += weights[index]
        while cursor < quota and points[cursor] <= cumulative:
            chosen.append(index)
            cursor += 1
    if len(chosen) < quota:  # 浮点误差兜底，从洗牌序列末尾补足名额
        picked = set(chosen)
        for index in reversed(shuffled):
            if len(chosen) == quota:
                break
            if index not in picked:
                chosen.append(index)
                picked.add(index)
    samples = [
        {
            "sample_id": routine[index]["sample_id"],
            "press": routine[index]["press"],
            "stock": routine[index]["stock"],
            "interval_s": routine[index]["interval_s"],
            "weight": weights[index],
            "probability": probabilities[index],
            "outcome": None,
        }
        for index in sorted(chosen, key=lambda i: routine[i]["sample_id"])
    ]
    flagged = [row for row in rows if row["decision"] != ROUTINE]
    mixed = [{key: row[key] for key in DISPATCH_KEYS} for row in flagged]
    mixed += [{key: sample[key] for key in DISPATCH_KEYS} for sample in samples]
    Random(f"{seed}:mixed").shuffle(mixed)
    return {"seed": seed, "routine_count": len(routine), "samples": samples, "dispatch": mixed}


def estimate(samples, routine_count):
    """结论收齐后按实际抽中概率做霍维茨-汤普森估算；有缺测返回 None。"""
    if any(sample["outcome"] is None for sample in samples):
        return None
    observed = [sample["outcome"] == Outcome.ABNORMAL.value for sample in samples]
    missed_total = sum(1.0 / sample["probability"] for hit, sample in zip(observed, samples) if hit)
    return {
        "sampled": len(samples),
        "observed_anomalies": sum(observed),
        "routine_count": routine_count,
        "missed_total": round(missed_total, 4),
        "missed_share": round(missed_total / routine_count, 4),
        "method": "霍维茨-汤普森逆概率加权：异常结论 × 1/实际抽中概率 求和，再除以整班常规节拍数。",
    }


def summarize(plan):
    """派单视图：缺测标待补测并列出编号，收齐才给出估算结果。"""
    missing = [sample["sample_id"] for sample in plan.samples if sample["outcome"] is None]
    return {
        "run_id": plan.run_id,
        "quota": plan.quota,
        "routine_count": plan.routine_count,
        "status": PENDING if missing else COMPLETE,
        "pending": missing,
        "samples": [
            {
                "sample_id": sample["sample_id"],
                "press": sample["press"],
                "stock": sample["stock"],
                "interval_s": sample["interval_s"],
                "weight": sample["weight"],
                "probability": round(sample["probability"], 6),
                "outcome": sample["outcome"],
            }
            for sample in plan.samples
        ],
        "estimate": estimate(plan.samples, plan.routine_count),
        "created_by": plan.created_by,
        "created_at": plan.created_at.replace(tzinfo=timezone.utc).isoformat(),
    }
