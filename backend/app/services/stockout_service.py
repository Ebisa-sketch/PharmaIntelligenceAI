import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from app.models.inventory import Inventory
from app.models.medicine import Medicine
from app.models.facility import Facility
from app.models.prediction import Prediction
from app.models.system_setting import SystemConfiguration
from app.schemas.forecasting import StockoutRiskResponse
from app.ml.stockout_classifier import StockoutRiskClassifier
from app.ml.explainability import ExplainabilityEngine
from app.core.exceptions import EntityNotFoundException


class StockoutService:
    def __init__(self, db: Session):
        self.db = db
        self.classifier = StockoutRiskClassifier()

    def evaluate_facility_stockouts(
        self, facility_id: int, persist: bool = True
    ) -> List[StockoutRiskResponse]:
        """
        Evaluates stockout risks across all medicines at a facility using the ML classifier:
        - Incorporates Days of Stock Remaining (DSR)
        - Computes calibrated probability of stockout within procurement lead time
        - Generates Explainable AI (XAI) feature attributions and clinical guidance
        - Optionally persists predictions into the `predictions` table
        """
        facility = self.db.get(Facility, facility_id)
        if not facility:
            raise EntityNotFoundException(f"Facility ID {facility_id} not found.")

        config = self.db.query(SystemConfiguration).order_by(SystemConfiguration.id.asc()).first()
        critical_dsr_threshold = float(config.stockout_alert_threshold_dsr) if config else 10.0

        inventories = self.db.query(Inventory).filter(Inventory.facility_id == facility_id).all()
        results: List[StockoutRiskResponse] = []
        predictions_to_persist = []

        for inv in inventories:
            medicine = self.db.get(Medicine, inv.medicine_id)
            if not medicine:
                continue

            missing_consumption = inv.average_monthly_consumption is None or inv.average_monthly_consumption <= 0
            missing_lead_time = medicine.lead_time_days is None or medicine.lead_time_days <= 0
            data_insufficient = missing_consumption or missing_lead_time
            data_warning: Optional[str] = None
            if data_insufficient:
                missing_parts = []
                if missing_consumption:
                    missing_parts.append("monthly consumption velocity")
                if missing_lead_time:
                    missing_parts.append("supplier lead-time")
                data_warning = (
                    f"Data Insufficient: missing {' and '.join(missing_parts)}; "
                    "risk estimate is advisory only."
                )

            daily_consumption = (inv.average_monthly_consumption / 30.0) if not missing_consumption else 2.0
            usable_stock = max(0.0, inv.usable_stock)
            lead_time = float(medicine.lead_time_days) if not missing_lead_time else 25.0
            safety_stock = float(medicine.minimum_stock_level)

            # Predict risk using ML classifier
            risk_data = self.classifier.predict_risk(
                facility_id=facility.id,
                facility_name=facility.name,
                medicine_id=medicine.id,
                medicine_name=medicine.name,
                usable_stock=usable_stock,
                daily_consumption=daily_consumption,
                lead_time_days=lead_time,
                safety_stock=safety_stock,
            )

            if data_insufficient and usable_stock > 0:
                resolved_risk_level = "Data Insufficient"
            elif (
                usable_stock <= 0 or risk_data["days_until_stockout"] <= critical_dsr_threshold
            ) and risk_data["risk_level"] != "Critical":
                resolved_risk_level = "Critical"
            else:
                resolved_risk_level = risk_data["risk_level"]

            # Explainability
            xai = ExplainabilityEngine.explain_stockout_risk(
                facility_name=facility.name,
                medicine_name=medicine.name,
                stockout_data=risk_data,
                safety_stock=safety_stock,
                lead_time_days=lead_time,
            )

            response_item = StockoutRiskResponse(
                facility_id=facility.id,
                facility_name=facility.name,
                medicine_id=medicine.id,
                medicine_name=medicine.name,
                current_stock=risk_data["current_stock"],
                projected_daily_consumption=risk_data["projected_daily_consumption"],
                days_until_stockout=risk_data["days_until_stockout"],
                stockout_risk_score=risk_data["stockout_risk_score"],
                risk_level=resolved_risk_level,
                estimated_stockout_date=risk_data["estimated_stockout_date"],
                key_drivers=risk_data["key_drivers"],
                recommended_action=(
                    f"{data_warning} Verify facility dispensing logs."
                    if data_warning
                    else risk_data["recommended_action"]
                ),
                explanation=xai["plain_language_summary"],
                attributions=xai["attributions"],
                data_insufficient=data_insufficient,
                data_warning=data_warning,
            )
            results.append(response_item)

            if persist:
                pred = Prediction(
                    facility_id=facility.id,
                    medicine_id=medicine.id,
                    risk_type="Stockout",
                    risk_score=risk_data["stockout_risk_score"],
                    risk_level=resolved_risk_level,
                    estimated_stockout_date=risk_data["estimated_stockout_date"],
                    explanation=json.dumps({
                        "summary": xai["plain_language_summary"],
                        "attributions": xai["attributions"],
                        "days_remaining": risk_data["days_until_stockout"],
                    }),
                    prediction_date=datetime.now(timezone.utc),
                )
                predictions_to_persist.append(pred)

        if persist and predictions_to_persist:
            self.db.add_all(predictions_to_persist)
            self.db.commit()

        # Sort: Critical first, then by highest risk score
        results.sort(key=lambda r: r.stockout_risk_score, reverse=True)
        return results
