from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


class SystemSettingsBase(BaseModel):
    auto_reorder_enabled: bool = True
    donor_safety_stock_buffer_days: int = Field(25, ge=5, le=180)
    max_transfer_radius_km: int = Field(350, ge=10, le=2000)
    stockout_alert_threshold_dsr: int = Field(10, ge=1, le=90)
    expiry_warning_threshold_days: int = Field(90, ge=7, le=365)
    fefo_strict_mode: bool = True
    sms_alert_notifications: bool = True
    email_digest_frequency: Literal["Daily", "Weekly", "Realtime"] = "Daily"


class SystemSettingsUpdate(BaseModel):
    auto_reorder_enabled: Optional[bool] = None
    donor_safety_stock_buffer_days: Optional[int] = Field(None, ge=5, le=180)
    max_transfer_radius_km: Optional[int] = Field(None, ge=10, le=2000)
    stockout_alert_threshold_dsr: Optional[int] = Field(None, ge=1, le=90)
    expiry_warning_threshold_days: Optional[int] = Field(None, ge=7, le=365)
    fefo_strict_mode: Optional[bool] = None
    sms_alert_notifications: Optional[bool] = None
    email_digest_frequency: Optional[Literal["Daily", "Weekly", "Realtime"]] = None


class SystemSettingsResponse(SystemSettingsBase):
    model_config = ConfigDict(from_attributes=True)
