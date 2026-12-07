# 파일 역할: 조위 예측 관련 요청을 검증하고 API 응답을 제공합니다.
import datetime, uuid
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_,func
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.models.domain import ObservationRaw, ObservationStandard, ModelRegistry
from app.services.observation_provenance import source_issue

router=APIRouter(prefix="/api/forecasting", tags=["Forecasting"])
class ForecastRequest(BaseModel):
    station_id: str
    horizon_hours: int=Field(72, ge=1, le=168)
    model_version: str="TIDE-FCST-BASELINE-1.0"
    as_of_utc: Optional[datetime.datetime]=None

    @field_validator('as_of_utc')
    @classmethod
    def explicit_utc_cutoff(cls, value):
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError('as_of_utc requires an explicit UTC offset')
            return value.astimezone(datetime.timezone.utc)
        return value

@router.post("/baseline")
def baseline(req: ForecastRequest, db: Session=Depends(get_db)):
    query=db.query(ObservationStandard).filter(ObservationStandard.station_id==req.station_id,ObservationStandard.variable_code=="TIDE",ObservationStandard.timestamp_utc.isnot(None))
    matching_raw=and_(ObservationRaw.station_id==ObservationStandard.station_id,
        ObservationRaw.sensor_id==ObservationStandard.sensor_id,ObservationRaw.variable_code==ObservationStandard.variable_code,
        ObservationRaw.timestamp_utc==ObservationStandard.timestamp_utc)
    source=func.upper(func.trim(ObservationRaw.source_system))
    query=query.join(ObservationRaw,matching_raw).filter(ObservationRaw.source_system.isnot(None),source!='',
        ~source.contains('SIMULATED'),~source.contains('DEMO'),~source.contains('SAMPLE'))
    if req.as_of_utc is not None:
        # A cutoff uses the existing raw UTC clock; never reinterpret a native
        # source literal or a legacy local timestamp as a UTC instant here.
        query=query.filter(ObservationRaw.timestamp_utc<=req.as_of_utc.replace(tzinfo=None))
    row=query.order_by(ObservationStandard.timestamp_utc.desc(),ObservationStandard.observation_id).first()
    if not row or row.value_standard is None: raise HTTPException(404,"No non-simulated raw-linked TIDE observation in the requested scope")
    predictions=[{"timestamp_utc":(row.timestamp_utc+datetime.timedelta(hours=i)).isoformat(),"predicted_value":row.value_standard,"horizon_hour":i} for i in range(1,min(req.horizon_hours,168)+1)]
    raw=db.query(ObservationRaw).filter(ObservationRaw.station_id==row.station_id,ObservationRaw.sensor_id==row.sensor_id,
        ObservationRaw.variable_code==row.variable_code,ObservationRaw.timestamp_utc==row.timestamp_utc).first()
    if source_issue(raw) is not None:raise HTTPException(409,'Source provenance changed; repeat the baseline request')
    for point in predictions:
        point['predicted_at_utc']=(raw.timestamp_utc.replace(tzinfo=datetime.timezone.utc)+datetime.timedelta(hours=point['horizon_hour'])).isoformat() if raw and raw.timestamp_utc else None
    source_observation={"observation_id":row.observation_id,"value_standard":row.value_standard,"standard_unit":row.standard_unit,
        "observed_at_utc":raw.timestamp_utc.replace(tzinfo=datetime.timezone.utc).isoformat() if raw and raw.timestamp_utc else None,
        "stored_standard_timestamp":row.timestamp_utc.isoformat(),"clock_basis":"MATCHED_RAW_UTC" if raw and raw.timestamp_utc else "STANDARD_CLOCK_UNVERIFIED",
        "source_item_code":row.source_item_code,"source_system":raw.source_system if raw else None,"final_qc_approved":False}
    return {"station_id":req.station_id,"model_version":req.model_version,"predictions":predictions,"method":"PERSISTENCE_BASELINE","trained_model":False,"status":"BASELINE","approval_required":True,"is_demo":False,
        "as_of_utc":req.as_of_utc.isoformat() if req.as_of_utc else None,"source_observation":source_observation,"data_mode":"ACTUAL","simulated_included":False}

@router.get("/models")
def models(db: Session=Depends(get_db)):
    rows=db.query(ModelRegistry).filter(ModelRegistry.target_variable.in_(["TIDE","tide"])).order_by(ModelRegistry.created_at.desc()).all()
    return {"models":rows,"is_demo":False}
