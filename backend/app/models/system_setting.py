from sqlalchemy import Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from app.database.base import Base, TimestampMixin


class SystemConfiguration(Base, TimestampMixin):
    __tablename__ = "system_configurations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    auto_reorder_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    donor_safety_stock_buffer_days: Mapped[int] = mapped_column(Integer, default=25, nullable=False)
    max_transfer_radius_km: Mapped[int] = mapped_column(Integer, default=350, nullable=False)
    stockout_alert_threshold_dsr: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    expiry_warning_threshold_days: Mapped[int] = mapped_column(Integer, default=90, nullable=False)
    fefo_strict_mode: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sms_alert_notifications: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    email_digest_frequency: Mapped[str] = mapped_column(String(32), default="Daily", nullable=False)
