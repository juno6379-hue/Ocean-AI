"""Loopback-only actual-data development experiments, with isolated capability tokens."""
from urllib.parse import urlsplit
from typing import Literal
import re
from fastapi import APIRouter,Depends,HTTPException,Request,Response,Query
from pydantic import BaseModel,ConfigDict,Field,StrictInt,StrictFloat,field_validator
from app.core.config import settings
from app.services import prediction_lab as lab


def enabled(request:Request,response:Response):
    if (not settings.PREDICTION_LAB_ENABLED or settings.ENVIRONMENT.lower() not in {'development','test','local'}
            or not request.client or request.client.host not in {'127.0.0.1','::1','testclient'}):
        raise HTTPException(404,dict(code='PREDICTION_LAB_DISABLED'))
    origin=request.headers.get('origin')
    if origin:
        parsed=urlsplit(origin)
        if origin not in {x.strip() for x in settings.CORS_ORIGINS.split(',')} or parsed.hostname not in {'localhost','127.0.0.1','::1'} or parsed.scheme not in {'http','https'}:
            raise HTTPException(403,dict(code='LOCAL_DEVELOPMENT_ORIGIN_REQUIRED'))
    if request.headers.getlist('authorization') or request.headers.getlist('cookie'):
        raise HTTPException(401,dict(code='OPERATIONAL_IDENTITY_NOT_ACCEPTED',operational_writes=0))
    if request.method!='GET' and request.query_params:
        raise HTTPException(422,dict(code='LAB_WRITE_QUERY_NOT_SUPPORTED'))
    if request.method=='GET':
        allowed={'month'} if request.url.path=='/api/prediction-lab/context' else {
            'expected_report_sha256','scope','features','lookback_hours','target_mode',
            'horizon_days','station_code','period','aggregation','limit','offset'
        } if '/long-term-studies/' in request.url.path and request.url.path.endswith('/metrics') else set()
        if re.fullmatch(r'/api/prediction-lab/fusion-expansion/expansions/fexp-[0-9a-f]{24}',request.url.path):
            allowed={'case_ids'}
        if set(request.query_params)-allowed or any(len(request.query_params.getlist(key))!=1 for key in request.query_params):
            raise HTTPException(422,dict(code='LAB_QUERY_NOT_SUPPORTED'))
    response.headers['Cache-Control']='no-store'
    response.headers['Referrer-Policy']='no-referrer'


router=APIRouter(prefix='/api/prediction-lab',tags=['Actual data development prediction lab'],dependencies=[Depends(enabled)])


def token(request:Request):
    values=request.headers.getlist('x-prediction-lab-token')
    if len(values)!=1 or not values[0].startswith('prediction-lab-') or len(values[0])>200:
        raise HTTPException(401,dict(code='LAB_TOKEN_REQUIRED',operational_writes=0))
    return values[0]


class EmptyBody(BaseModel):
    model_config=ConfigDict(extra='forbid')


class CloseSessionBody(EmptyBody):
    expected_session_revision:StrictInt=Field(ge=1)


class RunBody(EmptyBody):
    request_key:str=Field(min_length=8,max_length=128)
    expected_session_revision:StrictInt=Field(ge=1)
    catalog_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    choice_id:str=Field(min_length=1,max_length=128)
    month:str=Field(default='2026-07',pattern=r'^20\d{2}-(?:0[1-9]|1[0-2])$')
    start:str=Field(max_length=40)
    end:str=Field(max_length=40)
    train_end:str=Field(max_length=40)
    validation_end:str=Field(max_length=40)
    lookback_steps:StrictInt=12
    horizon_minutes:StrictInt=60
    horizons_minutes:list[StrictInt]|None=None
    alphas:list[StrictFloat]=Field(default_factory=lambda:[.1,1.,10.],max_length=4)
    current_encoding:Literal['RAW_SCALAR','RAW_POLAR_NUMERIC_DEGREES_CONDITIONAL']='RAW_SCALAR'
    model_ids:list[str]=Field(default_factory=lambda:['Persistence','Ridge','HistGradientBoosting'],max_length=18)
    device:Literal['CPU','GPU']='CPU'
    epochs:StrictInt=5
    seasonal_period_minutes:StrictInt=1440
    parameters:dict[str,dict]=Field(default_factory=dict)


class DeployBody(EmptyBody):
    expected_artifact_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    expected_run_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    model_id:str|None=Field(default=None,max_length=128)
    expected_release_sha256:str|None=Field(default=None,pattern=r'^[0-9a-f]{64}$')


class CompareBody(EmptyBody):
    expected_release_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    limit:StrictInt=Field(default=2000,ge=1,le=2000)
    offset:StrictInt=Field(default=0,ge=0)
    model_id:str|None=Field(default=None,max_length=128)


class PredictBody(EmptyBody):
    expected_release_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    origin_time:str|None=Field(default=None,max_length=40)


class RollbackBody(EmptyBody):
    expected_release_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    target_release_id:str=Field(pattern=r'^release-[0-9a-f]{24}$')


class AnomalyBody(EmptyBody):
    expected_run_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    model_ids:list[Literal['IsolationForest','OneClassSVM']]=Field(default_factory=lambda:['IsolationForest','OneClassSVM'],min_length=1,max_length=2)


class StudyCompareBody(EmptyBody):
    expected_report_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    cohort_id:str=Field(pattern=r'^DT_[0-9]{4}-20[0-9]{2}-(01|04|07|10)$')
    horizon_minutes:StrictInt=Field(ge=1,le=4320)
    limit:StrictInt=Field(default=600,ge=1,le=2000)


class LongTermCompareBody(EmptyBody):
    view_id:str=Field(pattern=r'^[0-9a-f]{20}$')
    expected_index_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    expected_file_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    experiment_keys:list[str]=Field(min_length=1,max_length=12)
    limit:StrictInt=Field(default=2000,ge=1,le=2000)
    offset:StrictInt=Field(default=0,ge=0)


class AllObservationCompareBody(EmptyBody):
    expected_report_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    model_ids:list[str]=Field(min_length=1,max_length=30)
    horizon_hours:Literal[1,6,24]=1
    split:Literal['VALIDATION','TEST']='TEST'
    limit:StrictInt=Field(default=2000,ge=1,le=2000)
    offset:StrictInt=Field(default=0,ge=0)

    @field_validator('horizon_hours',mode='before')
    @classmethod
    def explicit_hour(cls,value):
        if type(value) is not int or value not in {1,6,24}:raise ValueError('Explicit 1/6/24 integer hours required')
        return value


class FusionCompareBody(EmptyBody):
    expected_report_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    model_ids:list[str]=Field(min_length=1,max_length=30)
    node_index:StrictInt=Field(default=0,ge=0,le=100)
    horizon_hours:StrictInt=Field(default=1,ge=1,le=720)
    split:Literal['VALIDATION','TEST']='TEST'
    limit:StrictInt=Field(default=2000,ge=1,le=2000)
    offset:StrictInt=Field(default=0,ge=0)


class FusionExpansionCompareBody(FusionCompareBody):
    expected_pair_population_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    stage:Literal['CLASSICAL','DEEP']


def call(function,*args,**kwargs):
    try:return function(*args,**kwargs)
    except lab.LabError as error:
        raise HTTPException(error.status,dict(code=error.code,**lab.markers()),
                            headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer'}) from None


@router.get('/context')
def get_context(month:str=Query(default='2026-07',pattern=r'^20\d{2}-(?:0[1-9]|1[0-2])$')):
    return call(lab.context,month)


@router.get('/history')
def get_history():return call(lab.history)


@router.get('/studies')
def get_studies():
    from app.services import forecast_study
    return call(forecast_study.list_studies)


@router.get('/studies/{study_id}')
def get_study(study_id:str):
    from app.services import forecast_study
    return call(forecast_study.get,study_id)


@router.get('/long-term-studies')
def get_long_term_studies():
    from app.services import long_term_forecast_study
    return call(long_term_forecast_study.list_studies)


@router.get('/all-observations/context')
def get_all_observation_context():
    from app.services import all_observation_data
    from app.ml.prediction_adapters import available_models
    def read_context():
        try:result=all_observation_data.public_catalog()
        except FileNotFoundError:raise lab.LabError('ALL_OBSERVATION_INVENTORY_NOT_READY',503) from None
        except all_observation_data.DataError as error:raise lab.LabError(error.code,error.status_code) from None
        channels=[{key:value for key,value in row.items() if key not in {'monthly_coverage','unit_evidence'}} for row in result['channels']]
        return {**{key:value for key,value in result.items() if key!='choices'},'inventory_schema_version':result.get('schema_version'),'schema_version':'all-observation-model-context-1','methods':available_models(),'markers':lab.markers(),
            'channels':channels,'inventory_projection':'ALL_CHANNELS_WITH_MONTH_LISTS_AND_ITEM_SEMANTIC_EVIDENCE',
            'purpose_readiness':[
                dict(purpose='FORECASTING',status='PER_CHANNEL_COMPARISON',metrics=['MAE','RMSE','Bias','R2','Skill vs Persistence'],requirements=['같은 origin/target의 공통 모집단','TRAIN에서만 적합','Validation 선정과 동결 TEST']),
                dict(purpose='ANOMALY_DETECTION',status='INDEPENDENT_LABELS_REQUIRED',metrics=None,requirements=['독립적인 정상·이상 정답','사건 연결·오경보 평가 기준','기준 분포와 임계값']),
                dict(purpose='QUALITY_CONTROL',status='QC_SEMANTICS_AND_LABELS_REQUIRED',metrics=None,requirements=['QC 의미·판본·시행기간','검토 라벨과 false-good 평가','원천·센서·시각 계약'])]}
    return call(read_context)


@router.get('/fusion/context')
def get_fusion_context():
    from app.services import fusion_workspace
    return call(fusion_workspace.context)


@router.get('/fusion/recovery')
def get_fusion_recovery():
    from app.services import fusion_workspace
    return call(fusion_workspace.recovery)


@router.get('/fusion/reconciliation')
def get_fusion_reconciliation():
    from app.services import fusion_workspace
    return call(fusion_workspace.reconciliation)


@router.get('/fusion/campaigns')
def get_fusion_campaigns():
    from app.services import fusion_benchmark
    return call(fusion_benchmark.list_campaigns)


@router.get('/fusion/campaigns/{campaign_id}')
def get_fusion_campaign(campaign_id:str):
    from app.services import fusion_benchmark
    return call(fusion_benchmark.get_campaign,campaign_id)


@router.get('/fusion/campaigns/{campaign_id}/reliability')
def get_fusion_reliability(campaign_id:str):
    from app.services import fusion_workspace
    return call(fusion_workspace.reliability,campaign_id)


@router.get('/fusion/campaigns/{campaign_id}/contrasts')
def get_fusion_contrasts(campaign_id:str):
    from app.services import fusion_workspace
    return call(fusion_workspace.contrasts,campaign_id)


@router.post('/sessions/{lab_id}/fusion/{campaign_id}/compare')
def post_fusion_compare(lab_id:str,campaign_id:str,body:FusionCompareBody,credential:str=Depends(token)):
    from app.services import fusion_benchmark
    def compare():
        lab._session(lab_id,credential)
        return fusion_benchmark.compare(campaign_id,**body.model_dump())
    return call(compare)


@router.get('/fusion-expansion/context')
def get_fusion_expansion_context():
    from app.services import fusion_expansion_workspace
    return call(fusion_expansion_workspace.context)


@router.get('/fusion-expansion/expansions')
def get_fusion_expansion_list():
    from app.services import fusion_expansion_workspace
    return call(fusion_expansion_workspace.list_expansions)


@router.get('/fusion-expansion/expansions/{expansion_id}')
def get_fusion_expansion(expansion_id:str,case_ids:str|None=Query(default=None,max_length=1549,pattern=r'^fcase-[0-9a-f]{24}(?:,fcase-[0-9a-f]{24}){0,49}$')):
    from app.services import fusion_expansion_workspace
    selected=case_ids.split(',') if case_ids is not None else None
    if selected is not None and len(set(selected))!=len(selected):
        raise HTTPException(422,dict(code='FUSION_EXPANSION_DUPLICATE_CASE_SELECTION'))
    return call(fusion_expansion_workspace.get_expansion,expansion_id,case_ids=selected)


@router.get('/fusion-expansion/campaigns/{campaign_id}')
def get_fusion_expansion_campaign(campaign_id:str):
    from app.services import fusion_expansion_workspace
    return call(fusion_expansion_workspace.get_campaign,campaign_id)


@router.get('/fusion-expansion/campaigns/{campaign_id}/reliability')
def get_fusion_expansion_reliability(campaign_id:str):
    from app.services import fusion_expansion_workspace
    return call(fusion_expansion_workspace.get_reliability,campaign_id)


@router.post('/sessions/{lab_id}/fusion-expansion/{campaign_id}/compare')
def post_fusion_expansion_compare(lab_id:str,campaign_id:str,body:FusionExpansionCompareBody,credential:str=Depends(token)):
    from app.services import fusion_expansion_workspace
    def compare():
        lab._session(lab_id,credential)
        return fusion_expansion_workspace.compare(campaign_id,**body.model_dump())
    return call(compare)


@router.get('/all-observations/campaigns')
def get_all_observation_campaigns():
    from app.services import all_observation_benchmark
    return call(all_observation_benchmark.list_campaigns)


@router.get('/all-observations/campaigns/{campaign_id}')
def get_all_observation_campaign(campaign_id:str):
    from app.services import all_observation_benchmark
    return call(all_observation_benchmark.get_campaign,campaign_id)


@router.post('/sessions/{lab_id}/all-observations/{campaign_id}/channels/{job_id}/compare')
def post_all_observation_compare(lab_id:str,campaign_id:str,job_id:str,body:AllObservationCompareBody,credential:str=Depends(token)):
    from app.services import all_observation_query
    def compare():
        lab._session(lab_id,credential)
        return all_observation_query.compare(campaign_id,job_id,**body.model_dump())
    return call(compare)


@router.get('/long-term-studies/{study_id}')
def get_long_term_study(study_id:str):
    from app.services import long_term_forecast_study
    return call(long_term_forecast_study.get,study_id)


@router.get('/long-term-studies/{study_id}/metrics')
def get_long_term_metrics(study_id:str,
        expected_report_sha256:str=Query(pattern=r'^[0-9a-f]{64}$'),
        scope:Literal['LOCAL','POOLED']='LOCAL',
        features:Literal['UNIVARIATE','MULTIVARIATE']='UNIVARIATE',
        lookback_hours:int=Query(default=6,ge=6,le=168),
        target_mode:Literal['DIRECT','HARMONIC_RESIDUAL']='DIRECT',
        horizon_days:int=Query(default=7,ge=7,le=30),
        station_code:str|None=Query(default=None,pattern=r'^[A-Za-z0-9_]{1,40}$'),
        period:str|None=Query(default=None,pattern=r'^20[0-9]{2}-(?:0[1-9]|1[0-2])$'),
        aggregation:Literal['STATION','MACRO','MICRO']='STATION',
        limit:int=Query(default=200,ge=1,le=200),offset:int=Query(default=0,ge=0,le=10000000)):
    from app.services import long_term_forecast_metrics
    return call(long_term_forecast_metrics.metrics,study_id,expected_report_sha256=expected_report_sha256,
        scope=scope,features=features,lookback_hours=lookback_hours,target_mode=target_mode,
        horizon_days=horizon_days,station_code=station_code,period=period,
        aggregation=aggregation,limit=limit,offset=offset)


@router.post('/sessions/{lab_id}/long-term-studies/{study_id}/compare')
def post_long_term_compare(lab_id:str,study_id:str,body:LongTermCompareBody,credential:str=Depends(token)):
    from app.services import long_term_forecast_study
    return call(long_term_forecast_study.compare,lab_id,credential,study_id,**body.model_dump())


@router.post('/sessions/{lab_id}/studies/{study_id}/compare')
def post_study_compare(lab_id:str,study_id:str,body:StudyCompareBody,credential:str=Depends(token)):
    from app.services import forecast_study
    return call(forecast_study.compare,lab_id,credential,study_id,**body.model_dump())


@router.post('/sessions')
def post_session(body:EmptyBody):return call(lab.create_session)


@router.post('/sessions/{lab_id}/close')
def post_close_session(lab_id:str,body:CloseSessionBody,credential:str=Depends(token)):
    from app.services import prediction_lab_lifecycle
    return call(prediction_lab_lifecycle.close_empty_session,lab_id,credential,body.expected_session_revision)


@router.get('/sessions/{lab_id}/runs')
def get_runs(lab_id:str,credential:str=Depends(token)):return call(lab.list_runs,lab_id,credential)


@router.post('/sessions/{lab_id}/runs')
def post_run(lab_id:str,body:RunBody,credential:str=Depends(token)):
    return call(lab.create_run,lab_id,credential,body.model_dump(exclude_none=True))


@router.get('/sessions/{lab_id}/runs/{run_id}')
def get_run(lab_id:str,run_id:str,credential:str=Depends(token)):return call(lab.get_run,lab_id,credential,run_id)


@router.post('/sessions/{lab_id}/runs/{run_id}/deploy')
def post_deploy(lab_id:str,run_id:str,body:DeployBody,credential:str=Depends(token)):
    return call(lab.deploy,lab_id,credential,run_id,**body.model_dump())


@router.post('/sessions/{lab_id}/runs/{run_id}/compare')
def post_compare(lab_id:str,run_id:str,body:CompareBody,credential:str=Depends(token)):
    return call(lab.compare,lab_id,credential,run_id,**body.model_dump())


@router.post('/sessions/{lab_id}/runs/{run_id}/predict')
def post_predict(lab_id:str,run_id:str,body:PredictBody,credential:str=Depends(token)):
    return call(lab.predict,lab_id,credential,run_id,**body.model_dump())


@router.post('/sessions/{lab_id}/runs/{run_id}/rollback')
def post_rollback(lab_id:str,run_id:str,body:RollbackBody,credential:str=Depends(token)):
    return call(lab.rollback,lab_id,credential,run_id,**body.model_dump())


@router.post('/sessions/{lab_id}/runs/{run_id}/anomaly')
def post_anomaly(lab_id:str,run_id:str,body:AnomalyBody,credential:str=Depends(token)):
    from app.services import prediction_lab_anomaly
    return call(prediction_lab_anomaly.run,lab_id,credential,run_id,**body.model_dump())
