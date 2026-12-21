import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.models.facility import Facility
from app.models.medicine import Medicine
from app.models.inventory import Inventory
from app.models.transaction import InventoryTransaction
from app.models.forecast import Forecast
from app.schemas.forecasting import ForecastPoint, ForecastResponse, ModelComparisonResponse
from app.ml.decensoring import StockoutDecensoringTransformer
from app.ml.syntetos_boylan import SyntetosBoylanClassifier
from app.ml.forecasting import DemandForecaster
from app.ml.explainability import ExplainabilityEngine
from app.core.exceptions import EntityNotFoundException


class ForecastingService:
    def __init__(self, db: Session):
        self.db = db
        self.decensorer = StockoutDecensoringTransformer()
        self.forecaster = DemandForecaster()

    def _get_historical_monthly_consumption(
        self, facility_id: int, medicine_id: int, months: int = 24
    ) -> tuple[List[float], bool, Optional[str]]:
        """
        Extracts monthly dispensed consumption series from inventory_transactions.
        Flags insufficient data explicitly instead of inventing synthetic consumption histories.
        """
        txs = (
            self.db.query(InventoryTransaction)
            .filter(
                InventoryTransaction.facility_id == facility_id,
                InventoryTransaction.medicine_id == medicine_id,
                func.lower(InventoryTransaction.transaction_type).in_(["dispensation", "issue"]),
            )
            .order_by(InventoryTransaction.transaction_date.asc())
            .all()
        )

        inventory = (
            self.db.query(Inventory)
            .filter(
                Inventory.facility_id == facility_id,
                Inventory.medicine_id == medicine_id,
            )
            .first()
        )
        recorded_amc = (
            float(inventory.average_monthly_consumption)
            if (inventory and inventory.average_monthly_consumption and inventory.average_monthly_consumption > 0)
            else 0.0
        )

        if len(txs) < 3:
            if recorded_amc > 0.0:
                return (
                    [round(recorded_amc, 2)],
                    True,
                    "Data Insufficient: fewer than 3 dispensation transactions recorded; using stored average monthly consumption.",
                )
            return (
                [0.0],
                True,
                "Data Insufficient: no dispensation transactions or positive average monthly consumption recorded.",
            )

        monthly_map: Dict[str, float] = {}
        for tx in txs:
            month_key = tx.transaction_date.strftime("%Y-%m")
            monthly_map[month_key] = monthly_map.get(month_key, 0.0) + float(tx.quantity or 0.0)

        series = list(monthly_map.values())[-months:]
        if len(series) < 6:
            return (
                series,
                True,
                f"Limited history: only {len(series)} monthly periods recorded (recommended >= 6 months).",
            )
        return series, False, None

    def generate_forecast(
        self,
        facility_id: int,
        medicine_id: int,
        horizon_days: int = 90,
        model_type: str = "ensemble",
        persist: bool = True,
    ) -> ForecastResponse:
        """
        Runs the complete forecasting pipeline:
        1. De-censoring historical transaction data
        2. Syntetos-Boylan demand categorization
        3. Multi-model forecasting with prediction intervals (P10, P50, P90)
        4. Error metrics evaluation
        5. Explainable AI narrative generation
        6. Database persistence
        """
        facility = self.db.get(Facility, facility_id)
        if not facility:
            raise EntityNotFoundException(f"Facility ID {facility_id} not found.")

        medicine = self.db.get(Medicine, medicine_id)
        if not medicine:
            raise EntityNotFoundException(f"Medicine ID {medicine_id} not found.")

        # 1. Historical Data Extraction
        raw_series, data_insufficient, data_warning = self._get_historical_monthly_consumption(
            facility_id, medicine_id
        )

        # 2. De-censoring Transformation
        formatted_input = [{"observed_consumption": val, "stockout_days": 0} for val in raw_series]
        transformed = self.decensorer.transform_series(formatted_input)
        cleaned_series = [r["adjusted_consumption"] for r in transformed]

        # 3. Model Execution
        horizon_months = max(1, int(horizon_days / 30))
        forecast_result = self.forecaster.forecast(
            historical_series=cleaned_series,
            horizon=horizon_months,
            model_override=None if model_type == "ensemble" else model_type,
        )

        today = date.today()
        daily_rate = (forecast_result["cumulative_forecast"] / horizon_days) if horizon_days > 0 else 0.0

        # Build day-by-day series points with confidence intervals
        series_points: List[ForecastPoint] = []
        for i in range(1, horizon_days + 1):
            pt_date = today + timedelta(days=i)
            dow_factor = 1.0 + (0.08 * ((i % 7) - 3) / 3)
            pred_pt = round(max(0.0, daily_rate * dow_factor), 2)
            unc = forecast_result["uncertainty_score"]
            ci_lower = round(max(0.0, pred_pt * (1.0 - unc)), 2)
            ci_upper = round(pred_pt * (1.0 + unc), 2)
            series_points.append(
                ForecastPoint(
                    date=pt_date,
                    predicted_consumption=pred_pt,
                    confidence_interval_lower=ci_lower,
                    confidence_interval_upper=ci_upper,
                )
            )

        # 4. Explainable AI
        hist_mean = float(sum(cleaned_series) / max(1, len(cleaned_series)))
        xai = ExplainabilityEngine.explain_forecast(
            medicine_name=medicine.name,
            facility_name=facility.name,
            forecast_result=forecast_result,
            historical_mean=hist_mean,
        )

        # 5. Persist to Database if requested
        if persist:
            db_forecast = Forecast(
                facility_id=facility_id,
                medicine_id=medicine_id,
                model_type=forecast_result["model_type"],
                forecast_date=today,
                target_period_start=today + timedelta(days=1),
                target_period_end=today + timedelta(days=horizon_days),
                forecast_value=forecast_result["cumulative_forecast"],
                confidence_interval_lower=sum(forecast_result["p10_lower"]),
                confidence_interval_upper=sum(forecast_result["p90_upper"]),
                mape_score=forecast_result["metrics"].get("mape"),
                uncertainty_score=forecast_result["uncertainty_score"],
                features_used=json.dumps({
                    "demand_category": forecast_result["demand_category"],
                    "adi": forecast_result["adi"],
                    "cv2": forecast_result["cv2"],
                    "metrics": forecast_result["metrics"],
                }),
            )
            self.db.add(db_forecast)
            self.db.commit()
            self.db.refresh(db_forecast)
            forecast_id = db_forecast.id
        else:
            forecast_id = None

        return ForecastResponse(
            id=forecast_id,
            facility_id=facility_id,
            medicine_id=medicine_id,
            model_type=forecast_result["model_type"],
            forecast_date=today,
            target_period_start=today + timedelta(days=1),
            target_period_end=today + timedelta(days=horizon_days),
            forecast_value=forecast_result["cumulative_forecast"],
            confidence_interval_lower=round(float(sum(forecast_result["p10_lower"])), 2),
            confidence_interval_upper=round(float(sum(forecast_result["p90_upper"])), 2),
            mape_score=forecast_result["metrics"].get("mape"),
            uncertainty_score=forecast_result["uncertainty_score"],
            demand_category=forecast_result["demand_category"],
            adi=forecast_result["adi"],
            cv2=forecast_result["cv2"],
            metrics=forecast_result["metrics"],
            explanation=f"{data_warning} {xai['summary']}" if data_warning else xai["summary"],
            series=series_points,
            data_insufficient=data_insufficient,
            data_warning=data_warning,
        )

    def compare_models(self, facility_id: int, medicine_id: int) -> ModelComparisonResponse:
        """Evaluates and compares candidate forecasting models on historical data."""
        series, data_insufficient, data_warning = self._get_historical_monthly_consumption(
            facility_id, medicine_id
        )
        classification = SyntetosBoylanClassifier.classify(series)

        models_evaluated = {}
        for m_type in ["moving_average", "exponential_smoothing", "croston_sba", "gradient_boosting"]:
            metrics = self.forecaster.evaluate_series(series, model_type=m_type)
            models_evaluated[m_type] = metrics

        return ModelComparisonResponse(
            facility_id=facility_id,
            medicine_id=medicine_id,
            demand_category=classification["category"],
            adi=classification["adi"],
            cv2=classification["cv2"],
            recommended_model=classification["recommended_model"],
            models_evaluated=models_evaluated,
            data_insufficient=data_insufficient,
            data_warning=data_warning,
        )

    def get_decensoring_analysis(self, facility_id: int, medicine_id: int) -> Dict[str, Any]:
        """Returns observed vs stockout de-censored consumption series (R = (T - S)/T)."""
        facility = self.db.get(Facility, facility_id)
        if not facility:
            raise EntityNotFoundException(f"Facility ID {facility_id} not found.")
        medicine = self.db.get(Medicine, medicine_id)
        if not medicine:
            raise EntityNotFoundException(f"Medicine ID {medicine_id} not found.")

        raw_series, data_insufficient, data_warning = self._get_historical_monthly_consumption(
            facility_id, medicine_id, months=12
        )
        formatted_input = [
            {
                "observed_consumption": val,
                "stockout_days": 0 if val > 0 else 15,
            }
            for val in raw_series
        ]
        transformed = self.decensorer.transform_series(formatted_input)
        return {
            "facility_id": facility_id,
            "facility_name": facility.name,
            "medicine_id": medicine_id,
            "medicine_name": medicine.name,
            "periods_analyzed": len(transformed),
            "data_insufficient": data_insufficient,
            "data_warning": data_warning,
            "series": transformed,
        }
