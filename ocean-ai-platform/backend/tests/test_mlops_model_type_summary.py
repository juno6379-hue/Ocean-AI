from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.api import routes_mlops as routes
from app.models.domain import ModelRegistry,RetrainingHistory,AIPredictionResult

def test_summary_exposes_exact_registered_type_without_inferring_missing_values(monkeypatch):
    engine=create_engine('sqlite://')
    for model in (ModelRegistry,RetrainingHistory,AIPredictionResult):model.__table__.create(engine)
    with Session(engine) as db:
        db.add_all([ModelRegistry(model_name='Known',model_version='fixture-1',model_type='IsolationForest',target_variable='WATER_TEMP',status='VALIDATING'),
                    ModelRegistry(model_name='Description is not authority',model_version='fixture-2',model_type=None,target_variable='SALINITY',status='ARCHIVED')]);db.commit()
        monkeypatch.setattr(routes,'get_mlops_readiness',lambda _db:{'models':[{'model_version':'fixture-1'},{'model_version':'fixture-2'}]})
        packet=routes.get_mlops_summary(db)
        types={row['version']:row['model_type'] for row in packet['models']}
        assert types=={'fixture-1':'IsolationForest','fixture-2':None}
        assert packet['total']==2 and db.query(ModelRegistry).count()==2
