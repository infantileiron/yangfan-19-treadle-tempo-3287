from datetime import datetime

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow


class SpotPlan(Base):
    __tablename__ = "spot_plans"
    __table_args__ = (UniqueConstraint("run_id", name="one_spot_plan_per_run"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    quota: Mapped[int]
    seed: Mapped[str] = mapped_column(String(36))
    routine_count: Mapped[int]
    samples: Mapped[list] = mapped_column(JSON)
    dispatch: Mapped[list] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
