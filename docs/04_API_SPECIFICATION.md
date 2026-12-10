# 04. API 명세

## 2026-12-10 전수 융합 확대

`/forecasting?workspace=fusion-expansion`은 전체 원천 카탈로그와 실제 준비·학습·평가를 연결한다. 기존 API와 관측 범위가 포함된 단일 실험실 URL은 유지한다. 새 경로는 개발 환경·loopback·허용 Origin만 받으며, 운영 Authorization/cookie와 임의 query를 거부하고 `no-store`로 응답한다. 조회만으로 학습이나 세션을 만들지 않는다.

| 경로 (`/api/prediction-lab` 아래) | Method | 계약 |
|---|---|---|
| `/fusion-expansion/context` | GET | 218항목·2,127 exact채널·4,674개 선언 과제, 코드 분모·보완 사유. 학습 완료 아님 |
| `/fusion-expansion/expansions` | GET | 전수 실행 목록·요약. 무거운 전체 모델 이력 제외 |
| `/fusion-expansion/expansions/{fexp}` | GET | 전역 stage 분모와 최대50개 case. 선택 query는 `case_ids`만 허용(중복 없는 fcase ID 최대50개) |
| `/fusion-expansion/campaigns/{fusion}` | GET | 실제 준비된 단계의 데이터셋·기간·입력·모델·적합/Val/TEST 상태·hash |
| `/fusion-expansion/campaigns/{fusion}/reliability` | GET | TEST 평가 뒤 동일 report/stage SHA의 typed·calendar 신뢰도. 평가 전409 |
| `/sessions/{plab}/fusion-expansion/{fusion}/compare` | POST | 별도 capability, stage, report/Validation snapshot SHA와 **선택 node 모집단 SHA**의 CAS. 실제 실측·예측·잔차용 값과 전체 고정 모집단 지표 |

비교 입력은 `expected_report_sha256`, `expected_pair_population_sha256`, `stage`, `model_ids`, `node_index`, `horizon_hours`, `split`, `limit`, `offset`이다. stage는 CLASSICAL/DEEP, split은 VALIDATION/TEST, 지평은 실제 선언1/6/24h, 모델 최대30개, 응답 페이지 최대2,000행이다. 선택 불일치409·없는 준비404·범위/중복/추가필드422·capability401을 구별한다. 전역/선택 node pair SHA를 함께 반환한다. 실제 source 시계를 UTC로 추정하지 않는다. 상세는 [50번](50_ALL_OBSERVATION_FUSION_EXPANSION.md)을 따른다.

2026-12-09 전체 관측 항목 비교 추가: `/forecasting?workspace=all-observations`에서 원천별 실제 학습 상태·선정 모델·실측/예측/잔차를 조회한다. [48번 실행·검증](48_ALL_OBSERVATION_MODEL_SEARCH.md)을 따른다.

| 경로 | Method | 주요 입력·결과 |
|---|---|---|
| `/api/prediction-lab/all-observations/context` | GET | `all-observation-model-context-1`. 218개 항목·2,127채널 전체, 월 목록·자료형·의미 근거·Adapter·목적별 정답 요구사항. 중복 coverage/채널 SQL 근거를 생략한 projection을 명시 |
| `/api/prediction-lab/all-observations/campaigns` | GET | 고정 계획의 실제 캠페인 목록 |
| `/api/prediction-lab/all-observations/campaigns/{campaign_id}` | GET | `all-observation-benchmark-1`. 처리/차단/실패·분할 창·실제 학습 설정/시간·Epoch·Validation 선정·TEST 공개 상태 |
| `/api/prediction-lab/sessions/{lab_id}/all-observations/{campaign_id}/channels/{job_id}/compare` | POST | 전용 세션 header. `expected_report_sha256`, `model_ids` 1~30개, `horizon_hours` 정수 1/6/24, `split` VALIDATION/TEST, `limit` 최대 2,000, `offset` 0 이상. 전체 split 지표와 같은 origin/target의 실측·예측·잔차 |

비교 SHA는 TEST에서 immutable report SHA, VALIDATION에서 pretest snapshot SHA다. TEST 미공개·해시/문맥 불일치는 오류로 반환하며 0점으로 대체하지 않는다. metadata GET은 학습·원문 조회·운영 쓰기를 하지 않는다. 명시 활성화한 loopback 개발 환경과 기존 `X-Prediction-Lab-Token`을 사용하고 Authorization/Cookie·URL token·알 수 없는 query를 거부한다. 운영 승인·Registry·Final QC를 기록하지 않는다. 상세 schema는 [router](../ocean-ai-platform/backend/app/api/routes_prediction_lab.py), 빠른 읽기는 [query helper](../ocean-ai-platform/backend/app/services/all_observation_query.py)를 따른다.

2026-12-09 장기 비교 추가: `/forecasting?workspace=long-term`은 아래 API를 사용한다. 실제 기간·분할·공통 모집단과 미완료 범위는 [47번 실행 문서](47_ALL_STATION_LONG_TERM_FORECAST.md)를 따른다.

| 경로 | Method | 주요 입력·결과 |
|---|---|---|
| `/api/prediction-lab/long-term-studies` | GET | 등록된 장기 비교의 실제 상태 목록 |
| `/api/prediction-lab/long-term-studies/{study_id}` | GET | 전체 원천 준비, 실제 작업 진행, 공개 가능한 비교 view와 설정 메타데이터 |
| `/api/prediction-lab/sessions/{lab_id}/long-term-studies/{study_id}/compare` | POST | 세션 전용 header, view·index·파일 SHA, 최대 12개 설정·2,000개 표본. 같은 시각의 실측·예측·전체 모집단 지표 |
| `/api/prediction-lab/long-term-studies/{study_id}/metrics` | GET | 보고서 SHA, scope/features/lookback/목표 방식/지평, STATION·MACRO·MICRO, 관측소·목표 월. TEST 게시 전 409. 게시 후 해시 검증 Parquet의 파생 통계만 반환 |

운영 Authorization/Cookie는 빈 값·중복 header를 포함해 거부한다. URL token·중복 query도 거부하며 정상 응답과 TEST 준비 상태 오류 응답은 `no-store`다. 학습 실행·전역 선정·TEST 발행은 로컬 CLI가 담당하고 이 조회 API로 운영 승인이나 학습 큐를 생성하지 않는다.

2026-12-09 추가: `/api/prediction-lab` 개발 전용 namespace의 실제 원천 선택·다중 후보 학습·고정 분할/지평·시험 배포·TEST 비교·미래 예측·Challenger/Rollback·비지도 이상 점수를 [43번 API 표](43_MULTIMODEL_PREDICTION_LAB.md#api와-실행-순서)에 정리했다. `GET /context`, `GET /history`, `POST /sessions`, `/sessions/{lab}/runs` GET/POST, `/runs/{run}` GET, 하위 `deploy/compare/predict/rollback/anomaly` POST를 제공한다. 기능은 명시 활성화한 로컬 개발 환경에서만 열리고 자체 세션 capability는 `X-Prediction-Lab-Token`으로 전달한다. 운영 Authorization/Cookie·URL token을 거부하며 운영 Registry·승인 쓰기 권한을 제공하지 않는다. 실제 스키마·상한은 `/openapi.json`과 [router](../ocean-ai-platform/backend/app/api/routes_prediction_lab.py)를 따른다. [48개 실제 후보 평가](44_PREDICTION_MODEL_EVALUATION.md).

2026-10-13 추가: `GET /api/source-contracts/auto-mapping/status`는 시스템 운영 정책의 활성 설정, 매핑 판본, 자동 APPROVED 계약 수, 등록 Binding 수, 실제 운영 관측 UTC 범위와 변수별 행 수를 반환한다. 등록 Binding은 보존 원장 건수이며 모든 계약이 현재 활성이라는 보장은 아니다. 계약 목록은 `approval_mode=SYSTEM_POLICY`, `approval_scope=OPERATIONAL_STANDARDIZATION_ONLY`를 사람의 전체 원천 검토와 구분한다. 상세·receipt GET은 시스템 receipt를 재검증하며, reviewer/admin만 같은 packet SHA를 지정해 REVOKED 처리할 수 있다. 철회는 적재 batch와 같은 PostgreSQL advisory lock을 사용한다. 자동 정책의 HTTP 승인·적재 endpoint는 없고 명시 활성화한 CLI가 실행한다. [운영 적재 기록](41_OPERATIONAL_AUTO_MAPPING.md), [공통 Schema 검토](40_COMMON_OBSERVATION_SCHEMA_REVIEW.md)를 따른다.

7월 현황 확장: `/api/lake/summary`, `/monitoring`, `/daily-reports`, `/equipment-evidence`, `/stations/{station}`의 기본 월은2026-07이다. `/api/lake/publication-comparison`은 기준월과 원천별 동결 검증 결과·명시적 예외를 제공한다. `/api/stations`와 `/api/stations/catalog/classifications`의 선택 `as_of_month=2026-07`은 승인과 별개인 읽기 전용 문서 참조다. [검증범위·checksum·STALE응답](27_JULY_REPORT_PARQUET_MATCH.md)을 확인한다.

현행화: 2026-12-07. 10/8 읽기 전용 `/openapi.json`의 **154 경로·163 HTTP operation**을 게시된 router/prefix AST와 대조했고, 10/9에는 공식 사진 경로를 추가했다. 이 개수는 당시 기록이며 현재 총 경로 수를 재집계한 값은 아니다. 12/7에는 아래 사진·문서 미리보기·모델 유형·조위 기준선 계약을 보완했다. 코드 기준은 [main.py](../ocean-ai-platform/backend/app/main.py)와 각 행의 router 링크다. 서버가 제공하는 `/docs`와 `/openapi.json`에서 세부 query 타입·enum·response schema를 확인한다. 최신 검증 API 주소는 `http://127.0.0.1:8010`이며 기존 canonical8000을 유지한다.

### 12/7 UI 연동 계약 보완

- `GET /api/stations/{station_id}/photograph`: 정확한 공식 관측소 코드와 상세페이지의 반환 코드를 대조한다. 기존 inline 사진 외에 공식 `station-image.do?obsPostId=동일코드`만 허용하고 redirect·다른 코드·다른 호스트를 거부한다. 최대 8 MB raster 바이트의 SHA-256을 검증하고 24시간 파일 캐시를 사용한다. `AVAILABLE`, `NO_PUBLIC_PHOTO`, 조회 오류를 구분한다. 여러 코드에 같은 사진이 확인되면 `NO_PUBLIC_PHOTO`와 `photo_availability_reason=PROVIDER_SHARED_IMAGE`를 반환한다. 촬영일은 미상이며 과거 관측일의 사진으로 간주하지 않는다. [검증 현황](42_REFERENCE_UI_EXECUTION.md).
- `GET /api/rag/chunks/{document_id}`: `limit` 기본 100·최대 200, `offset` 기본 0·최소 0. 기존 `chunks`와 함께 `total`, `limit`, `offset`을 반환한다. 원본 문서 다운로드가 아니라 저장된 색인 텍스트의 페이지 조회다.
- `GET /api/mlops/summary`: 각 모델에 실제 ORM `model_type`을 추가한다. 등록되지 않은 유형을 설명 문자열에서 추정하지 않는다.
- `POST /api/forecasting/baseline`: `as_of_utc`는 선택 항목이며 명시적 offset이 필수다. 실제 Raw와 station/sensor/variable/UTC가 연결된 TIDE만 선택하며 SIMULATED·DEMO·SAMPLE·빈 출처를 제외한다. 범위 내 실제 자료가 없으면 404다. `source_observation`에 원천 코드·단위·실제 UTC·`clock_basis=MATCHED_RAW_UTC`를, 예측 행에 offset을 가진 `predicted_at_utc`를 반환한다. `method=PERSISTENCE_BASELINE`, `trained_model=false`, `simulated_included=false`이며 학습된 운영 모델이나 승인된 최종 QC를 뜻하지 않는다. native 관측 cutoff를 UTC로 추정 변환하지 않는다.

등록 QC의 일시 시간창에서 월별 파일 분석으로 이동할 때 프런트엔드는 `origin_source=REGISTERED`와 실제 QC 시작·종료시각을 보존한다. 명시적인 파일 원천 선택 전 월별 파일 API 조회를 차단하며 월 단위 분석을 동일 일시 cutoff 계산으로 표시하지 않는다.

10/9 관측현황은 `/api/lake/summary`, `/metric-completion`, `/stations/{station}`, `/series`에 선택 query `as_of_day=2026-07-09&as_of_time=15:41:20`을 전달한다. 정확한 원문 관측시각까지 포함하며, 기준일 없이 시각만 전달하거나 offset 시각·기준일 이후 종료월을 요청하면 422다. 기존 월 조회는 두 query를 생략한다. 불변 월 packet을 수정하지 않고 별도 일시 집계를 hash와 source membership으로 검증한다. `/api/stations/{station_id}/photograph`는 실제 공식 사진의 코드·byte SHA·출처와 촬영일 미상을 반환한다. [동일 기준시각·실제 값·사진 검증](32_OBSERVATION_WORKSPACE_ASOF.md)을 따른다.

`GET /api/lake/metric-completion`의 원천·월·관측소·항목·시설·해역 진단과 `GET /api/service-monitoring/overview`의 현재 프로세스 HTTP 집계는 [지표28](28_METRIC_COMPLETION.md)을 따른다. 월별 원천 재산정과 원문 수신·관측 시계차는 [31](31_OBSERVATION_METRIC_RECALCULATION.md)에 기록한다. `calculation_coverage`에 원천 재검사 완료/미완료 월을 제공하고, 부분 계산은 `PARTIAL_CATALOG_COUNTS`, 빈 범위는 `EMPTY_SCOPE`로 구분한다. 지표 checksum·월·원천 변경은409, 손상503이며 선택 기간 밖 값은 사용하지 않는다.

## 인증·오류·운영 경계

[security.py](../ocean-ai-platform/backend/app/core/security.py)는 일반 쓰기 요청에 bearer Actor의 operator/reviewer/admin 권한을 요구한다. 승인·검토·발행 등 reviewer dependency가 있는 경로는 reviewer/admin만 허용한다. 요청 body의 `user_id`는 서버 인증 Actor를 대신하지 않는다. GET은 대체로 공개 조회이나 `/api/session`은 인증을 요구한다. `GET /api/integrations`와 `POST /api/integrations/{source_id}/test`는 별도의 administrator dependency로 admin만 허용한다. SourceContract GET은 공개 조회이며 serving은 loopback을 요구한다.

분석 POST인 `/api/rag/chat`, `/api/rag/hybrid-search`, `/api/qc/copilot/analyze`, `/api/forecasting/baseline`, `/api/qc/rules/evaluate`, `/api/agents/evidence/analyze`, loopback `/api/anomaly-analysis/fit`·`analyze`는 일반 쓰기 인증 예외다. 실제 계정 설정은 업무 수행 시점으로 유예한다. `/api/agents/workflow`도 분석 예외지만 demo 전용이다. `/api/qc/run-copilot`, `/api/qc/ai-insights-summary`, `/api/test-auto/run`, `/api/agents/workflow`는 live에서 409로 막힌다. 이 경로를 실제 승인·학습 자동화로 사용하지 않는다.

| 응답 | 의미 |
|---|---|
| 401 / 403 | token 부재·불일치 또는 역할 부족 |
| 404 | 해당 대상·근거·dataset 없음 |
| 409 | 상태·hash·원천/승인 무결성·demo 경계 등 충돌. route별 `detail`을 확인한다. |
| 422 | 필수 입력/형식 또는 dependency/protocol 검증 실패 |
| 503 | 인증 Actor 미설정, DB readiness 실패 또는 packet 무결성 실패 등 |
| 500 | 처리 실패. 빈 목록·mock 성공으로 취급하지 않는다. |

2026-10-08 13:09 KST의 운영 `API_IDENTITIES`는 비어 있어 쓰기·승인은 아직 사용할 수 없다. Source/approval/dataset/model/event 계보 table은 0이다. `/api/mlops/readiness`는 BLOCKED, worker는 빈 큐 대기, `/api/mlops/serving/health`는 활성 모델이 없어 409다. `mdc_sensor_catalog` table은 미생성이므로 관련 API 정의가 운영 적재 완료를 뜻하지 않는다.

## 주요 요청과 상태 전이

문서 검색은 `question`이 아닌 **query**를 보낸다. Hybrid search에는 station/sensor/variable·기간·문서/사건 필터와 `top_k`를 추가할 수 있다. Keyword/vector 결합 상태와 실제 evidence locator를 함께 확인한다. 검색 결과나 similarity가 인간 승인 또는 확정 원인이라는 뜻은 아니다.

```json
{"query":"기압 자료의 점검 근거","top_k":5}
```

위 payload는 `/api/rag/hybrid-search` 예시다. `/api/rag/chat`의 최소 body는 `{"query":"기압 자료의 점검 근거"}`다. 검색·chat은 [RAG route](../ocean-ai-platform/backend/app/api/routes_rag.py), 문서 기반 필터는 [hybrid retrieval](16_HYBRID_RETRIEVAL.md)를 기준으로 한다.

| 경로 / 입력 | 검증 또는 결과 |
|---|---|
| `/api/qc/copilot/analyze`: station_id와 선택 sensor_id/variable_code/timestamp/query/top_k | 근거 분석·후보를 반환한다. 원문 QC·원인·label 최종 승인은 수행하지 않는다. |
| `/api/source-contracts/request`: `{"packet":{...}}` | source_contract_v2 미확정 packet도 PENDING 검토 요청으로 보존한다. packet은 파일 SHA/locator, source literal, 물리 identity/period, 단위·clock/QC·availableAt 근거를 포함해야 한다. |
| `/{contract_id}/decision`: expected_packet_sha256, decision, comment | reviewer가 정확 packet SHA와 현재 원장을 확인해 APPROVED/REJECTED/REVOKED 결정. 누락 근거로 APPROVED 불가. |
| `/{contract_id}/receipt` | 승인 export의 정확 canonical JSON bytes. X-Content-SHA256과 현재 ledger·source를 재검증한다. |
| `/api/datasets/source-candidates`: parquet_path, manifest_path/sha256, source_group, scopes, limit | draft 파일 후보. DatasetRegistry/membership에 승인 레코드를 우회 등록하지 않는다. |
| `/api/datasets/source-ingest`: receipt_path/sha256, register_metadata | 승인 원문과 receipt를 재검증한 뒤 exact binding을 적재한다. register_metadata는 검증된 물리 identity의 명시 등록이다. |
| `/api/datasets`: DatasetRegistry schema | 새 대상은 DRAFT/unbuilt이며 기간·scope·분할·counts를 검증한다. Legacy 등록은 strict leakage 정책을 유지한다. |
| `/api/datasets/register-reviewed`: dataset, split_protocol | 실제 승인 split protocol로 station_holdout/temporal_with_purge/sensor_transition_holdout 전략을 검증한다. |
| `/{dataset_id}/build`: 선택 dependencies[]의 role/path/sha256 | SOURCE_CONTRACT 및 SPLIT_PROTOCOL/EVALUATION_PROTOCOL/ACCEPTANCE_POLICY를 불변 복사하고 실제 membership을 snapshot v2에 동결한다. |
| `/{dataset_id}/validate`, `/approve`, `/lineage` | 현재 원장·파일·membership·as-of·분할을 재검증한다. v1은 운영 입력으로 자동 승격되지 않는다. |
| `/api/mlops/protocols/draft`: body 객체 | 버전별 split/evaluation/acceptance 정책 초안. 임의 필드·threshold를 승인 정책으로 꾸미지 않는다. |
| `/api/mlops/protocols/{sha256}/decision`: decision | MODEL_PROTOCOL 원장에 정확 SHA를 reviewer가 결정한다. |
| `/api/mlops/training/enqueue`: manifest_path | 승인 snapshot·고정 split/protocol과 worker flag를 preflight 후 durable queue에 넣는다. |
| `/api/mlops/candidates/review` 또는 `/register`: receipt_path, model_version | 독립 replay/검토와 후보 등록은 별도 단계다. 등록이 운영 배포 승인은 아니다. |
| `/api/mlops/models/{model_version}/decision`: decision, 선택 rollback query | 현재 candidate/deployment identity에 배포 또는 rollback 검토를 묶는다. |
| `/api/mlops/serving/predict`: scope_key, features[], 선택 typed_payload | loopback, serving flag, 활성 배포 승인·artifact 무결성을 요구한다. |
| `/api/reports/generate`: report_type, period_start/end **query** | 현재 API는 DRAFT 초기 레코드를 만든다. 완성된 분석 보고서를 자동 생성했다고 해석하지 않는다. |
| `/api/reports/{report_id}/review → approve/reject → publish` | 상태 전이와 reviewer를 검증한다. 일부 호환 body의 user_id는 인증 권한이 아니다. |

Source 계약 세부 schema는 [authority](../ocean-ai-platform/backend/app/services/source_contract_authority.py), dataset payload는 [routes_datasets](../ocean-ai-platform/backend/app/api/routes_datasets.py), 모델 요청은 [routes_mlops_execution](../ocean-ai-platform/backend/app/api/routes_mlops_execution.py)와 [구현 기록 82](../ocean-ai-platform/docs/82_SOURCE_CONTRACT_AND_MODEL_EXECUTION_RELEASE.md)를 참조한다. Worker enqueue가 차단된 상태에서 legacy `/api/mlops/retrain`을 우회 실행 경로로 사용하지 않는다.

## 10/8 분석·영속 승인 흐름

`POST /api/agents/evidence/analyze`는 `{scope:{station_id,sensor_id,variable_code,unit,period_start,period_end,as_of},query,declared_evidence,rule_report,ai_report,file_dependencies}`를 읽기 분석한다. 기간은 timezone offset을 포함한다. Fusion 객체를 직접 반환하며 recommendation_score·coverage_weight·missing_categories·conflicts와 input_sha256을 포함한다. 원본 Rule/AI report checksum·scope·가용시각을 검증한다.

`POST /api/agents/workflows`는 같은 입력에 request_key를 추가하고 operator Actor로 PENDING을 저장한다. 후속 result는 null이다. `GET /workflows`는 선택 scope 필터, `GET /workflows/{id}`는 immutable snapshot을 조회한다. reviewer 결정은 `{request_key,expected_recommendation_sha256,expected_revision,decision:"APPROVED"|"REJECTED",comment}`이며 resume/cancel은 decision을 제외한 동일 검증 값을 요구한다. approve만으로 실행되지 않는다. 별도 resume은 입력/원장/파일 재검증 후 보고서 DRAFT·MLOps 추천만 생성한다. 학습·registry·배포는 수행하지 않는다.

QC 평가·anomaly fit/analyze 상세 payload는 [QC](12_QC_RULE_RESULT_LAYER.md), [anomaly](25_ANOMALY_AI.md)를 따른다. JSON artifact만 다루며 실제 DB/모델 승인 원장에 저장하지 않는다. 업무 DB schema 추가는 [설치](02_SETUP_AND_INSTALLATION.md)를 따른다.

## 전체 경로 목록

표의 body는 OpenAPI request schema 이름이다. `*`는 필수 body, `—`는 body 없는 요청이다. 표에 없는 선택 query·enum·response 필드는 실행 서버의 OpenAPI를 따른다. Path parameter는 경로의 `{...}` 이름을 사용한다. 필수 query는 마지막 열에 표시한다.

### stations

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/stations](../ocean-ai-platform/backend/app/api/routes_stations.py) | GET | — | — |
| [/api/stations/catalog/classifications](../ocean-ai-platform/backend/app/api/routes_stations.py) | GET | — | — |
| [/api/stations/{station_id}](../ocean-ai-platform/backend/app/api/routes_stations.py) | GET | — | — |
| [/api/stations/{station_id}/profile](../ocean-ai-platform/backend/app/api/routes_stations.py) | GET | — | — |
| [/api/stations/{station_id}/photograph](../ocean-ai-platform/backend/app/api/routes_stations.py) | GET | — | — |

### observations

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/observations](../ocean-ai-platform/backend/app/api/routes_observations.py) | GET | — | — |
| [/api/observations/standard](../ocean-ai-platform/backend/app/api/routes_observations.py) | GET | — | — |
| [/api/observations/summary](../ocean-ai-platform/backend/app/api/routes_observations.py) | GET | — | — |

### qc

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/qc/rule-definitions](../ocean-ai-platform/backend/app/api/routes_qc.py) | GET, POST | POST: QCRuleDefinitionCreate* | — |
| [/api/qc/rules/execute](../ocean-ai-platform/backend/app/api/routes_qc.py) | POST | POST: ExecuteRulesRequest* | — |
| [/api/qc/rule-results](../ocean-ai-platform/backend/app/api/routes_qc.py) | GET, POST | POST: QCRuleResultCreate* | — |
| [/api/qc/ai-labels](../ocean-ai-platform/backend/app/api/routes_qc.py) | GET, POST | POST: AILabelCreate* | — |
| [/api/qc/review-candidates](../ocean-ai-platform/backend/app/api/routes_qc.py) | POST | POST: ReviewCandidateRequest* | — |
| [/api/qc/copilot/analyze](../ocean-ai-platform/backend/app/api/routes_qc.py) | POST | POST: CopilotAnalyzeRequest* | — |
| [/api/qc/run-copilot](../ocean-ai-platform/backend/app/api/routes_qc.py) | POST | POST: RunCopilotRequest* | — |
| [/api/qc/generate-report](../ocean-ai-platform/backend/app/api/routes_qc.py) | POST | POST: ReportGenerateRequest* | — |
| [/api/qc/alerts](../ocean-ai-platform/backend/app/api/routes_qc.py) | GET | — | — |
| [/api/qc/summary](../ocean-ai-platform/backend/app/api/routes_qc.py) | GET | — | — |
| [/api/qc/ai-insights-summary](../ocean-ai-platform/backend/app/api/routes_qc.py) | GET | — | — |

### dashboard

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/dashboard/summary](../ocean-ai-platform/backend/app/api/routes_dashboard.py) | GET | — | — |
| [/api/dashboard/performance](../ocean-ai-platform/backend/app/api/routes_dashboard.py) | GET | — | — |

### rag

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/rag/ingest](../ocean-ai-platform/backend/app/api/routes_rag.py) | POST | POST: IngestRequest* | — |
| [/api/rag/reindex](../ocean-ai-platform/backend/app/api/routes_rag.py) | POST | POST: IngestRequest* | — |
| [/api/rag/documents](../ocean-ai-platform/backend/app/api/routes_rag.py) | GET | — | — |
| [/api/rag/chunks/{document_id}](../ocean-ai-platform/backend/app/api/routes_rag.py) | GET | — | — |
| [/api/rag/documents/{document_id}](../ocean-ai-platform/backend/app/api/routes_rag.py) | DELETE | — | — |
| [/api/rag/hybrid-search](../ocean-ai-platform/backend/app/api/routes_rag.py) | POST | POST: HybridSearchRequest* | — |
| [/api/rag/chat](../ocean-ai-platform/backend/app/api/routes_rag.py) | POST | POST: ChatRequest* | — |
| [/api/rag/ingestion/status](../ocean-ai-platform/backend/app/api/routes_rag.py) | GET | — | — |
| [/api/rag/ingestion/files](../ocean-ai-platform/backend/app/api/routes_rag.py) | GET | — | — |

### mlops

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/mlops/summary](../ocean-ai-platform/backend/app/api/routes_mlops.py) | GET | — | — |
| [/api/mlops/readiness](../ocean-ai-platform/backend/app/api/routes_mlops.py) | GET | — | — |
| [/api/mlops/retrain-history](../ocean-ai-platform/backend/app/api/routes_mlops.py) | GET | — | — |
| [/api/mlops/models](../ocean-ai-platform/backend/app/api/routes_mlops.py) | POST | POST: ModelRegistrationRequest* | — |
| [/api/mlops/models/{model_version}/deploy](../ocean-ai-platform/backend/app/api/routes_mlops.py) | POST | POST: DeployRequest* | — |
| [/api/mlops/models/{model_version}/rollback](../ocean-ai-platform/backend/app/api/routes_mlops.py) | POST | — | — |
| [/api/mlops/champion-challenger](../ocean-ai-platform/backend/app/api/routes_mlops.py) | GET | — | GET: champion_version<br>GET: challenger_version |
| [/api/mlops/retrain](../ocean-ai-platform/backend/app/api/routes_mlops.py) | POST | POST: RetrainRequest* | — |
| [/api/mlops/adapters](../ocean-ai-platform/backend/app/api/routes_mlops_execution.py) | GET | — | — |
| [/api/mlops/protocols/draft](../ocean-ai-platform/backend/app/api/routes_mlops_execution.py) | POST | POST: ProtocolDraft* | — |
| [/api/mlops/protocols/{sha256}/decision](../ocean-ai-platform/backend/app/api/routes_mlops_execution.py) | POST | POST: Decision* | — |
| [/api/mlops/training/enqueue](../ocean-ai-platform/backend/app/api/routes_mlops_execution.py) | POST | POST: ManifestRequest* | — |
| [/api/mlops/training/jobs](../ocean-ai-platform/backend/app/api/routes_mlops_execution.py) | GET | — | — |
| [/api/mlops/candidates/review](../ocean-ai-platform/backend/app/api/routes_mlops_execution.py) | POST | POST: CandidateRequest* | — |
| [/api/mlops/candidates/register](../ocean-ai-platform/backend/app/api/routes_mlops_execution.py) | POST | POST: CandidateRequest* | — |
| [/api/mlops/models/{model_version}/decision](../ocean-ai-platform/backend/app/api/routes_mlops_execution.py) | POST | POST: Decision* | — |
| [/api/mlops/serving/health](../ocean-ai-platform/backend/app/api/routes_mlops_execution.py) | GET | — | — |
| [/api/mlops/serving/predict](../ocean-ai-platform/backend/app/api/routes_mlops_execution.py) | POST | POST: PredictionRequest* | — |

### reports

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/reports](../ocean-ai-platform/backend/app/api/routes_reports.py) | GET | — | — |
| [/api/reports/generate](../ocean-ai-platform/backend/app/api/routes_reports.py) | POST | — | POST: report_type<br>POST: period_start<br>POST: period_end |
| [/api/reports/{report_id}/review](../ocean-ai-platform/backend/app/api/routes_reports.py) | POST | — | — |
| [/api/reports/{report_id}/approve](../ocean-ai-platform/backend/app/api/routes_reports.py) | POST | POST: ReportUpdateStatusRequest* | — |
| [/api/reports/{report_id}/reject](../ocean-ai-platform/backend/app/api/routes_reports.py) | POST | POST: ReportUpdateStatusRequest* | — |
| [/api/reports/{report_id}/publish](../ocean-ai-platform/backend/app/api/routes_reports.py) | POST | — | — |
| [/api/reports/list](../ocean-ai-platform/backend/app/api/routes_reports.py) | GET | — | — |
| [/api/reports/stats](../ocean-ai-platform/backend/app/api/routes_reports.py) | GET | — | — |
| [/api/reports/{report_id}](../ocean-ai-platform/backend/app/api/routes_reports.py) | GET | — | — |

### equipment

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/equipment/status](../ocean-ai-platform/backend/app/api/routes_equipment.py) | GET | — | — |

### test-auto

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/test-auto/run](../ocean-ai-platform/backend/app/api/routes_test_auto.py) | POST | POST: TestRunRequest* | — |
| [/api/test-auto/results](../ocean-ai-platform/backend/app/api/routes_test_auto.py) | GET | — | — |
| [/api/test-auto/results/{test_id}](../ocean-ai-platform/backend/app/api/routes_test_auto.py) | GET | — | — |

### alerts

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/alerts](../ocean-ai-platform/backend/app/api/routes_alerts.py) | GET | — | — |
| [/api/alerts/{issue_id}/resolve](../ocean-ai-platform/backend/app/api/routes_alerts.py) | POST | — | — |
| [/api/alerts/events](../ocean-ai-platform/backend/app/api/routes_alerts.py) | GET | — | — |

### tide

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/tide/tide-residual/analyze](../ocean-ai-platform/backend/app/api/routes_tide_analysis.py) | POST | POST: WeeklyTideRequest* | — |
| [/api/tide/spring-tide/analyze](../ocean-ai-platform/backend/app/api/routes_tide_analysis.py) | POST | POST: SpringTideRequest* | — |

### service-monitoring

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/service-monitoring/overview](../ocean-ai-platform/backend/app/api/routes_service_monitoring.py) | GET | — | — |
| [/api/service-monitoring/check](../ocean-ai-platform/backend/app/api/routes_service_monitoring.py) | POST | POST: ServiceCheckRequest* | — |
| [/api/service-monitoring/logs](../ocean-ai-platform/backend/app/api/routes_service_monitoring.py) | GET | — | — |

### features

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/features/definitions](../ocean-ai-platform/backend/app/api/routes_features.py) | GET, POST | POST: FeatureDefinition* | — |
| [/api/features/values](../ocean-ai-platform/backend/app/api/routes_features.py) | GET, POST | POST: FeatureValue* | — |

### approvals

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/approvals/pending](../ocean-ai-platform/backend/app/api/routes_approvals.py) | GET | — | — |
| [/api/approvals/approve](../ocean-ai-platform/backend/app/api/routes_approvals.py) | POST | POST: ApprovalRequest* | — |
| [/api/approvals/reject](../ocean-ai-platform/backend/app/api/routes_approvals.py) | POST | POST: ApprovalRequest* | — |
| [/api/approvals/modify](../ocean-ai-platform/backend/app/api/routes_approvals.py) | POST | POST: ApprovalRequest* | — |
| [/api/approvals/comment](../ocean-ai-platform/backend/app/api/routes_approvals.py) | POST | POST: CommentRequest* | — |
| [/api/approvals/history](../ocean-ai-platform/backend/app/api/routes_approvals.py) | GET | — | — |

### datasets

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/datasets/register-reviewed](../ocean-ai-platform/backend/app/api/routes_datasets.py) | POST | POST: ReviewedDatasetRegistration* | — |
| [/api/datasets/source-ingest](../ocean-ai-platform/backend/app/api/routes_datasets.py) | POST | POST: SourceIngestRequest* | — |
| [/api/datasets/source-candidates](../ocean-ai-platform/backend/app/api/routes_datasets.py) | POST | POST: SourceCandidateRequest* | — |
| [/api/datasets](../ocean-ai-platform/backend/app/api/routes_datasets.py) | GET, POST | POST: DatasetRegistry* | — |
| [/api/datasets/{dataset_id}](../ocean-ai-platform/backend/app/api/routes_datasets.py) | GET | — | — |
| [/api/datasets/{dataset_id}/build](../ocean-ai-platform/backend/app/api/routes_datasets.py) | POST | POST: DatasetBuildRequest / null | — |
| [/api/datasets/{dataset_id}/validate](../ocean-ai-platform/backend/app/api/routes_datasets.py) | POST | — | — |
| [/api/datasets/{dataset_id}/approve](../ocean-ai-platform/backend/app/api/routes_datasets.py) | POST | — | — |
| [/api/datasets/{dataset_id}/lineage](../ocean-ai-platform/backend/app/api/routes_datasets.py) | GET | — | — |

### ai-insights

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/ai-insights/long-term](../ocean-ai-platform/backend/app/api/routes_ai_insights.py) | GET | — | — |
| [/api/ai-insights/summary](../ocean-ai-platform/backend/app/api/routes_ai_insights.py) | GET | — | — |

### agents

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/agents/workflow](../ocean-ai-platform/backend/app/api/routes_agents.py) | POST | POST: WorkflowRequest* | — |
| [/api/agents/workflow/stages](../ocean-ai-platform/backend/app/api/routes_agents.py) | GET | — | — |

### events

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/events](../ocean-ai-platform/backend/app/api/routes_events.py) | GET, POST | POST: EventCreate* | — |
| [/api/events/{event_id}/status](../ocean-ai-platform/backend/app/api/routes_events.py) | PATCH | — | PATCH: status |
| [/api/events/sensor-aliases](../ocean-ai-platform/backend/app/api/routes_events.py) | POST | POST: AliasCreate* | — |
| [/api/events/resolve-sensor](../ocean-ai-platform/backend/app/api/routes_events.py) | POST | POST: SensorResolve* | — |
| [/api/events/reference-catalog](../ocean-ai-platform/backend/app/api/routes_events.py) | GET | — | — |
| [/api/events/mdc-sensor-catalog](../ocean-ai-platform/backend/app/api/routes_events.py) | GET | — | — |
| [/api/events/from-document](../ocean-ai-platform/backend/app/api/routes_events.py) | POST | POST: DocumentEventCreate* | — |
| [/api/events/{event_id}/evidence](../ocean-ai-platform/backend/app/api/routes_events.py) | POST | POST: EvidenceCreate* | — |
| [/api/events/{event_id}/link-observations](../ocean-ai-platform/backend/app/api/routes_events.py) | POST | — | — |
| [/api/events/{event_id}/lineage](../ocean-ai-platform/backend/app/api/routes_events.py) | GET | — | — |
| [/api/events/evidence/{kind}/{target_id}](../ocean-ai-platform/backend/app/api/routes_events.py) | GET | — | — |
| [/api/events/{event_id}/label-candidates](../ocean-ai-platform/backend/app/api/routes_events.py) | POST | POST: CandidateCreate* | — |
| [/api/events/{event_id}/features](../ocean-ai-platform/backend/app/api/routes_events.py) | POST | — | — |
| [/api/events/feature-lineage/{observation_id}/{feature_id}/{feature_version}](../ocean-ai-platform/backend/app/api/routes_events.py) | GET | — | — |
| [/api/events/{event_id}/close](../ocean-ai-platform/backend/app/api/routes_events.py) | POST | POST: EventClose* | — |

### data-lake

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/data-lake/stats](../ocean-ai-platform/backend/app/api/routes_datalake.py) | GET | — | — |
| [/api/data-lake/summary](../ocean-ai-platform/backend/app/api/routes_datalake.py) | GET | — | — |
| [/api/data-lake/foundation/workflow](../ocean-ai-platform/backend/app/api/routes_foundation.py) | GET | — | — |
| [/api/data-lake/foundation/summary](../ocean-ai-platform/backend/app/api/routes_foundation.py) | GET | — | — |
| [/api/data-lake/foundation/channels](../ocean-ai-platform/backend/app/api/routes_foundation.py) | GET | — | — |
| [/api/data-lake/foundation/observations](../ocean-ai-platform/backend/app/api/routes_foundation.py) | GET | — | GET: source<br>GET: month<br>GET: station<br>GET: item |
| [/api/data-lake/foundation/review-receipt](../ocean-ai-platform/backend/app/api/routes_technical_review.py) | GET | — | — |

### source-contracts

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/source-contracts](../ocean-ai-platform/backend/app/api/routes_source_contracts.py) | GET | — | — |
| [/api/source-contracts/auto-mapping/status](../ocean-ai-platform/backend/app/api/routes_source_contracts.py) | GET | — | system mapping policy, registered binding counts, UTC span |
| [/api/source-contracts/request](../ocean-ai-platform/backend/app/api/routes_source_contracts.py) | POST | POST: ReviewRequest* | — |
| [/api/source-contracts/{contract_id}](../ocean-ai-platform/backend/app/api/routes_source_contracts.py) | GET | — | — |
| [/api/source-contracts/{contract_id}/decision](../ocean-ai-platform/backend/app/api/routes_source_contracts.py) | POST | POST: ReviewDecision* | — |
| [/api/source-contracts/{contract_id}/receipt](../ocean-ai-platform/backend/app/api/routes_source_contracts.py) | GET | — | — |

### integrations

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/integrations](../ocean-ai-platform/backend/app/api/routes_integrations.py) | GET | — | — |
| [/api/integrations/{source_id}/test](../ocean-ai-platform/backend/app/api/routes_integrations.py) | POST | — | — |

### imputation

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/imputation/long-gap/detect](../ocean-ai-platform/backend/app/api/routes_imputation.py) | GET | — | GET: station_id<br>GET: sensor_id |
| [/api/imputation/run](../ocean-ai-platform/backend/app/api/routes_imputation.py) | POST | POST: ImputeRequest* | — |
| [/api/imputation](../ocean-ai-platform/backend/app/api/routes_imputation.py) | GET | — | — |
| [/api/imputation/long-gap/plan](../ocean-ai-platform/backend/app/api/routes_imputation.py) | POST | — | — |

### forecasting

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/forecasting/baseline](../ocean-ai-platform/backend/app/api/routes_forecasting.py) | POST | POST: ForecastRequest* | — |
| [/api/forecasting/models](../ocean-ai-platform/backend/app/api/routes_forecasting.py) | GET | — | — |

### 서비스·세션

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/health](../ocean-ai-platform/backend/app/main.py) | GET | — | — |
| [/readiness](../ocean-ai-platform/backend/app/main.py) | GET | — | — |
| [/](../ocean-ai-platform/backend/app/main.py) | GET | — | — |
| [/api/session](../ocean-ai-platform/backend/app/main.py) | GET | — | — |
| [/api/runtime](../ocean-ai-platform/backend/app/main.py) | GET | — | — |

### lake

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/api/lake/monitoring](../ocean-ai-platform/backend/app/api/routes_lake_browser.py) | GET | — | — |
| [/api/lake/daily-reports](../ocean-ai-platform/backend/app/api/routes_lake_browser.py) | GET | — | — |
| [/api/lake/equipment-evidence](../ocean-ai-platform/backend/app/api/routes_lake_browser.py) | GET | — | — |
| [/api/lake/summary](../ocean-ai-platform/backend/app/api/routes_lake_browser.py) | GET | — | — |
| [/api/lake/publication-comparison](../ocean-ai-platform/backend/app/api/routes_lake_browser.py) | GET | — | — |
| [/api/lake/metric-completion](../ocean-ai-platform/backend/app/api/routes_lake_browser.py) | GET | — | — |
| [/api/lake/stations/{station}](../ocean-ai-platform/backend/app/api/routes_lake_browser.py) | GET | — | — |
| [/api/lake/series](../ocean-ai-platform/backend/app/api/routes_lake_browser.py) | GET | — | GET: source<br>GET: month<br>GET: station<br>GET: item<br>GET: depth_step/depth_from/depth_to<br>GET: limit/offset<br>GET: tail=true (최근 원문 관측시각 순, 기본 false) |

## 검증 범위

위 154개 경로·163개 operation은 2026-10-08 최신 backend 읽기 전용 OpenAPI와 등록 라우터를 대조했다. 이는 API 등록·입력 계약 확인이다. 실원천 승인, 전체 endpoint 쓰기 성공, 모델 학습·배포 완료를 뜻하지 않는다. 상태를 변경하는 endpoint는 실제 검토 자료와 권한·현재 승인 원장이 준비된 뒤 사용한다.

### 10/8 추가 경로

| 경로 / 구현 | Method | Request body | 필수 query |
|---|---|---|---|
| [/](../ocean-ai-platform/backend/app/main.py) | GET | — | — |
| [/api/agents/evidence/analyze](../ocean-ai-platform/backend/app/api/routes_agents.py) | POST | POST: AnalysisRequest* | — |
| [/api/agents/workflows](../ocean-ai-platform/backend/app/api/routes_agents.py) | GET, POST | POST: StartRequest* | — |
| [/api/agents/workflows/{workflow_id}](../ocean-ai-platform/backend/app/api/routes_agents.py) | GET | — | — |
| [/api/agents/workflows/{workflow_id}/cancel](../ocean-ai-platform/backend/app/api/routes_agents.py) | POST | POST: TransitionRequest* | — |
| [/api/agents/workflows/{workflow_id}/decision](../ocean-ai-platform/backend/app/api/routes_agents.py) | POST | POST: DecisionRequest* | — |
| [/api/agents/workflows/{workflow_id}/resume](../ocean-ai-platform/backend/app/api/routes_agents.py) | POST | POST: TransitionRequest* | — |
| [/api/anomaly-analysis/analyze](../ocean-ai-platform/backend/app/api/routes_anomaly_analysis.py) | POST | POST: AnalyzeRequest* | — |
| [/api/anomaly-analysis/fit](../ocean-ai-platform/backend/app/api/routes_anomaly_analysis.py) | POST | POST: FitRequest* | — |
| [/api/qc/rule-catalog](../ocean-ai-platform/backend/app/api/routes_qc.py) | GET | — | — |
| [/api/qc/rules/evaluate](../ocean-ai-platform/backend/app/api/routes_qc.py) | POST | POST: EvaluateRulesRequest* | — |
## 10/8 단계별 보완 결과

| 경로 | Method | 입력·권한 |
|---|---|---|
| `/api/development-stages/review` | GET | 고정 artifact root·SHA·13축 검토, 운영 승인 아님 |
| `/api/model-development/task-readiness` | GET | 72 source keys·현재 승인 입력 준비; 실제 serving 원장 별도 |
| `/api/model-development/training-manifests` | GET, POST | 조회 / operator·reviewer·admin의 승인 TRAIN/VALIDATION/TEST dataset IDs |
| `/api/model-development/training-preflight` | GET | 허용 manifest_path·expected_sha256·현재 승인 검증 |
| `/api/model-development/policy-bundle` | GET | selection_json 정책 초안 검토; 잘못된 shape409 |
| `/api/model-development/datasets/{dataset_id}/migration-review` | GET | new_dataset_id·new_version·dependencies_json, 읽기 전용 |
| `/api/model-development/datasets/{dataset_id}/migrate-v2` | POST | MigrationRequest·actor·expected legacy/review SHA, 새 BUILT v2만 생성 |

enqueue/retrain은 선택한 manifest expected SHA를 받는다. preflight 실패는 큐 생성 이전에 차단하며 큐가 다시 현재 입력을 검증한다. 실제 계정 미설정503, 범위 밖 경로·malformed nested 입력409를 실검증했다. [29](29_DEVELOPMENT_STAGE_EXECUTION.md).

별도 개발용8011 서버의 `/health`, `/readiness`, `/release`, `/predict`는 운영 backend OpenAPI와 구분한다. 3개 원시 수치 시험 모델을 exact release/artifact/입력에 연결하고 운영 Registry를 쓰지 않는다. `/predict`는3개의 유한 값과 expected release/artifact SHA를 받는다. 오래된 선택409·잘못된 입력422·본문크기413·원격Origin/Host403·MIME415를 검증했다. 웹은 운영 token 없이 `/experimental-api`로 연결한다. [30 실행·API](30_EXPERIMENTAL_TRAIN_DEPLOYMENT.md).

## 10/9 운영 진단·가상 품질 시험

이 단계에서 등록 OpenAPI는 157개 경로·166개 operation이었다. 같은 기준시각의 lake summary/station 응답에 최근 24시간 채널 운영 진단과 날짜별 근거를 추가했다. 이후 QC 대시보드의 추가 경로는 아래 별도 표를 따른다.

| 경로 | Method | 입력·범위 |
|---|---|---|
| `/api/operation-simulation/scenarios` | GET | loopback, 고정 15종 가상 시나리오 |
| `/api/operation-simulation/run` | POST | loopback, 2 KiB, `{scenario_id, as_of_day, as_of_time}`만 허용; 격리 메모리 DB 시험 |

보호된 실제 승인 API의 인증은 유지한다. 가상 출력은 `source=SIMULATION`, `approved=false`이며 실제 원천·승인·모델 원장을 쓰지 않는다. [33 판정·시험 계약](33_OPERATION_DIAGNOSTICS_AND_SYNTHETIC_QC.md)을 따른다.

## 10/9 일일 QC 운영 대시보드

시험 서버의 등록 OpenAPI는 **162개 경로·171개 operation**이다. [사용자 요구사항](35_QC_OPERATIONAL_DASHBOARD_REQUIREMENTS.md), [개발·최종 검증 상태](36_QC_OPERATIONAL_DASHBOARD_EXECUTION.md)를 따른다. 경로 등록과 운영 데이터 적재 완료는 다른 상태다.

| 경로 / 구현 | Method | 입력·결과 |
|---|---|---|
| [/api/qc/context](../ocean-ai-platform/backend/app/api/routes_qc_workspace.py) | GET | query 없음. 실제 backend local offset 시계·오늘 시작·기본 REGISTERED/today·source/preset·Flag catalog |
| [/api/qc/overview](../ocean-ai-platform/backend/app/api/routes_qc_workspace.py) | GET | source, preset, date_from/date_to, station_id/variable_code, network/sea/flag, queue_limit≤30, queue_offset≤1000. 단일 window의 KPI·Flag·시간/일 추이·Rule·matrix·queue |
| [/api/qc/flag-catalog](../ocean-ai-platform/backend/app/api/routes_qc_candidates.py) | GET | 기존 Rule namespace 1/3/4/9/NOT_EVALUATED·unknown 정책·12종 엔진 catalog. 승인 API의 허용값을 원문 코드북으로 해석하지 않음 |
| [/api/qc/candidates/{candidate_id}](../ocean-ai-platform/backend/app/api/routes_qc_candidates.py) | GET | Overview의 정확 window·SHA·source·snapshot·station/item·half_window_minutes≤120. 실제 주변 시계열·Rule·저장 AI·장비 구간·연결 근거·workflow/history/capabilities |
| [/api/qc/workspace](../ocean-ai-platform/backend/app/api/routes_qc_workspace.py) | GET | 이전 native 월별 원문 QC 재현. source/from_month/to_month/as_of_day/as_of_time·station/item/network/sea·qc_field/literal/NULL 필터를 유지 |

`REGISTERED`는 승인 source receipt·정확 원본·sensor 구간·가용시각을 검증한 관측자료이며 SIMULATED DB 원천을 합산하지 않는다. 기본 오늘은 서버 00:00부터 현재까지, 어제는 전날 전체, 7일/30일은 오늘을 포함한다. custom은 offset 시각과 최대 31일 이내 범위를 받는다. 보존 Parquet source는 명시적 custom native 시각을 받아 시간대를 임의로 붙이지 않는다. 오늘·어제는 hourly, 7일/30일은 daily다.

Overview는 PostgreSQL 읽기 전용 repeatable snapshot에서 500행 keyset으로 source/Rule를 검증하고 집계한다. receipt/definition cache는 request-local이다. 시간 예산·제외로 전수가 확인되지 않으면 `PARTIAL`이며 전체 비율과 queue total은 null이다. archive는 서버 SQL 집계와 최신 15개 원문 표본만 반환하고 원문 QC literal을 승인 Flag로 변환하지 않는다. 실제 미수신 계획 분모가 없으면 received-row QC와 수신 결측률을 구분한다.

신규 승인 ingest의 가용시각은 별도 `bound_at_utc` nullable timestamptz로 확인한다. 기존 naive `created_at`을 UTC로 추정하지 않으며 NULL legacy binding은 미확인이다. 배포 순서와 소급 채움 없는 migration은 [설치 02](02_SETUP_AND_INSTALLATION.md)를 따른다. linked workflow는 실제 observation reference·sensor 구간·추천 hash·revision·가용시각을 대조하며, 완료 건수는 권고 workflow 처리 완료이다. Final QC 승인 건수와 구분한다.

후보 상세 workflow는 최신 100건 절단 대신 bounded keyset으로 전수 대조하며 관측별 미확정/중복 이력을 Overview와 같은 상태로 반환한다. 등록 운영 QC는 SCALAR만 지원하고 typed 관측은 명시 제외·PARTIAL로 표시한다. 후보에 정확히 연결된 Final QC 승인 대상·판본이 없는 상태에서 일반 승인 API를 대체 실행하지 않는다. 최종 회귀·실제 원본 대조·성능 제한은 [36](36_QC_OPERATIONAL_DASHBOARD_EXECUTION.md)을 따른다.

상세는 `qc:{persisted_result_id}` 또는 `archive:{parquet_sha256}:{file_row_number}`를 받는다. `date_from`, `date_to`, `as_of`, `clock_basis`, `offset`, `granularity`, `mode`, `preset`, `window_id`를 Overview 그대로 전달한다. archive에는 snapshot이 추가된다. 변경된 window SHA409·잘못된 query/범위422·없는 후보404·storage 실패503을 빈 성공으로 바꾸지 않는다. 주변 ±2시간 원문 값과 duplicate·gap을 보존하며 prediction을 원문에 덮어쓰지 않는다.

상세 GET은 새 학습·추론·RAG 검색·최종 QC 저장을 실행하지 않는다. 저장 AI가 정확 source/관측/sensor/모델/가용시각에 연결됐을 때만 prediction/residual/score를 반환한다. 현재 serving health를 조회하지 않은 registry 선언 상태를 실제 배포 승인으로 확대하지 않는다. 처리 버튼은 연결된 기존 workflow의 endpoint·추천 SHA·revision과 현재 Actor 역할을 사용한다. source 승인·final QC 변경 권한을 새로 부여하지 않는다.

## 10/9 별도 QC 샘플 검증

샘플 추가 후 시험 서버 8010의 실제 OpenAPI는 **168개 경로·177개 operation**이다. `/qc/sample`은 아래 6개 경로만 사용한다. 기존 `/qc`의 source 선택과 운영 승인 인증은 유지한다. [37 샘플 데이터·처리·검증](37_QC_SAMPLE_VALIDATION_MODE.md)을 따른다.

| 경로 | Method | 입력·결과 |
|---|---|---|
| `/api/qc-sample/context` | GET | query 없음. 고정 합성 시간창·판본과 세션 생성용 독립 bootstrap token |
| `/api/qc-sample/sessions` | POST | `{request_key}`와 `X-QC-Sample-Token` bootstrap. 브라우저별 독립 메모리 세션 |
| `/api/qc-sample/sessions/{session_id}/overview` | GET | 해당 세션 token. 계산된 4사례 KPI·61분 추이·Rule·행렬·검토 상태 |
| `/api/qc-sample/sessions/{session_id}/cases/{case_id}` | GET | 해당 세션 token. 원문 합성 값·NULL·지연·Rule 입력/threshold·가상 계약·검토 이력 |
| `/api/qc-sample/sessions/{session_id}/cases/{case_id}/review` | POST | `{action,comment,expected_revision,recommendation_sha256,request_key}`. COMMENT/APPROVE/HOLD/REJECT/RESUME |
| `/api/qc-sample/sessions/{session_id}/reset` | POST | `{expected_session_revision,request_key}`. 해당 세션의 generation과 사례만 초기화 |

기본 `QC_SAMPLE_ENABLED=false`이며 development/test/local에서 명시 활성화했을 때만 동작한다. 비활성·production/staging은 404다. 샘플은 PostgreSQL·실제 원천을 읽거나 쓰지 않고 AI 학습·추론·Final QC 승인을 실행하지 않는다. 세션 요청의 다른 세션/잘못된·만료 token·중복 header·실제 Bearer 혼용은 401, 이전 revision·추천 SHA·멱등 키 충돌은 409, 추가 body/query·형식 오류는 422, 초기화 전 사례는 404, 용량 초과는 429다.

bootstrap은 300초, 세션은 4시간이며 각각 최대 256/64개로 제한한다. 세션별 처리 요청은 최대 512개다. 같은 bootstrap·request key는 동일 세션으로 재시도하고 서로 다른 bootstrap은 같은 key라도 별도 세션을 만든다. 샘플 token은 `X-QC-Sample-Token`만 사용하고 URL·브라우저 storage·cookie·운영 Authorization에는 저장하지 않는다. 승인 후에도 중지 상태이며 RESUME만 합성 후속 초안을 완료한다. `approved=false`와 `definitive_qc=false`는 처리 완료 후에도 유지한다.

## 10/9 AI 인사이트 합성 분석·샘플 보고서

신규 AI sample 등록 후 시험 서버 8010의 실제 OpenAPI는 **175개 경로·184개 operation**이다. `/qc?source=SAMPLE`은 기존 QC sample API를 사용하고 `/ai-insights?source=SAMPLE`은 아래 7개 경로만 사용한다. [38 데이터·후보·검토·최종 검증](38_QC_AI_SAMPLE_WORKFLOW.md)을 따른다.

| 경로 | Method | 입력·결과 |
|---|---|---|
| `/api/ai-insights-sample/context` | GET | query 없음. 고정 합성 시각·분할·판본·독립 bootstrap token |
| `/api/ai-insights-sample/sessions` | POST | `{request_key}`와 `X-AI-Sample-Token` bootstrap. 별도 메모리 session |
| `/api/ai-insights-sample/sessions/{session_id}/overview` | GET | session token. 4사례·가상 좌표·계산 KPI·모델 fit 수·검토 상태 |
| `/api/ai-insights-sample/sessions/{session_id}/scenarios/{scenario_id}` | GET | normal/high-temp-neighbor/spike/salinity-drift. 실제 계산 시계열·후보·VAL/TEST 지표·주입 정답 평가·근거·workflow |
| `/api/ai-insights-sample/sessions/{session_id}/scenarios/{scenario_id}/review` | POST | `{action,comment,expected_revision,recommendation_sha256,request_key}`. COMMENT/APPROVE/HOLD/REJECT/RESUME |
| `/api/ai-insights-sample/sessions/{session_id}/scenarios/{scenario_id}/report` | GET | 해당 사례 승인·명시 재개 완료 뒤의 Markdown·구조화 보고서·SHA. 전송·운영 승인 없음 |
| `/api/ai-insights-sample/sessions/{session_id}/reset` | POST | `{expected_session_revision,request_key}`. 새 generation·추천 hash로 검토 권한 초기화 |

`AI_INSIGHTS_SAMPLE_ENABLED=false` 기본이며 development/test/local에서 명시 활성화한다. Authorization/cookie 혼용, QC token·다른 session·잘못된/만료 token은 401, flag 비활성·production/staging은 404, CAS/hash·승인/재개 gate·멱등 충돌은 409, 추가 query/body·엄격 정수 형식은 422, 본문 8 KiB 초과는 413, 용량 제한은 429다. 응답은 no-store이며 운영 source·SQL·모델 registry·학습 queue·Final QC 쓰기 0을 표시한다.

bootstrap 300초·256개, session 4시간·64개, session 처리 128개 제한이다. QC/AI 예약 token은 실제 운영 Actor의 Bearer로 인정하지 않는다. `result_sha256`와 구조화 artifact/report hash는 canonical JSON SHA256, 다운로드 `markdown_sha256`는 명시된 `markdown_hash_kind=UTF8_BYTES_SHA256`의 파일 UTF-8 byte SHA256이다. 선택 표본의 시각·값·예측·비교 센서와 최신 표본을 구분하고, 16:00 대상 미래 예측을 마지막 실관측 15:00으로 덮어쓰지 않는다. 승인 후에도 APPROVED/blocked 상태이며 RESUME은 메모리 보고서만 READY로 바꾼다.


## 12/9 다변량·통합·순환각·벡터·공간 비교 API

개발 전용 `/api/prediction-lab` 하위 API이며 기존 운영 인증·Source Contract·Dataset Registry·배포 승인 경계를 유지한다. loopback과 명시한 개발 origin만 허용하고 Authorization/cookie 혼용·불필요 query는 거부한다. GET은 조회만 하며 응답은 `no-store`다. 실제 학습은 별도 CLI worker가 수행한다.

| 경로 | Method | 계약 |
|---|---|---|
| `/fusion/context` | GET | 실제 준비 manifest·자료형·공통 관측소·TRAIN/VAL 건수·legacy 복구·325코드 재대조 요약·가용/차단 모델 |
| `/fusion/recovery` | GET | 218항목·2,127채널의 원천/자료형별 입력조건 보완 목록과 SHA |
| `/fusion/reconciliation` | GET | 325 legacy entity와 현대 원천의 exact-code 교차 대조·분류·부족 원인·필요 조치; 동일 코드의 물리 동일성을 승인하지 않음 |
| `/fusion/campaigns` | GET | 실제 학습 실행 목록·진행·완료/실패 설정·TEST 개봉 여부 |
| `/fusion/campaigns/{campaign_id}` | GET | 고정 데이터셋/환경/후보·seed·모델별 실제 Epoch/정지 이유·VAL 선정·TEST 지표 |
| `/fusion/campaigns/{campaign_id}/reliability` | GET | report/selector/comparison SHA에 결합한 paired block 3/7/14일·2,000회·관측소/Macro 점별95% 구간과 월/계절 지표. 미완료409 |
| `/sessions/{lab_id}/fusion/{campaign_id}/compare` | POST | memory capability `X-Prediction-Lab-Token`. `{expected_report_sha256,model_ids,node_index,horizon_hours,split,limit,offset}`. 모델1~30,행1~2000; 정확한 관측소·1/6/24h·VAL 또는 선정 후 TEST |

캠페인 ID는 `fusion-`+24hex다. 비교 결과는 원문 native origin/target·pair ID·실측/모델별 예측의 실제 성분·같은 전체 평가 모집단의 지표와 manifest/report/comparison SHA를 포함한다. 표시 페이지의 지표로 바꾸지 않는다. 방향은 sin/cos·wrapped degree, 벡터는 조건부 숫자 X/Y 성분으로 유지하며 임의의 동/북 승인이나 선형 방향 R²를 만들지 않는다. 자세한 프로토콜·실제 실행 증거와 한계는 [49](49_FUSION_TYPED_SPATIAL_MODEL_COMPARISON.md)를 따른다.


추가 GET `/api/prediction-lab/fusion/campaigns/{campaign_id}/contrasts`는 TEST 전 봉인한16대조·576개 집계행을 반환한다. 같은 report/selector/원예측/자체계획·source·결과SHA를 검증하며 계산/fit/선정 쓰기 없이 조회한다. 결과 준비 전409 `FUSION_CONTRAST_NOT_READY`, 변경된 근거409, 추가 query422·운영 Authorization/cookie401이다. `reference_rmse/candidate_rmse/rmse_improvement/skill_vs_reference`와 점별95% 구간의 기준은 개별 대조군이다.


### 비교 전용 개발 세션 종료와 자원 한도 (2026-12-10)

`POST /api/prediction-lab/sessions/{lab_id}/close`는 memory capability `X-Prediction-Lab-Token`과 body `{expected_session_revision: 1}`을 요구한다. StrictInt·추가 필드 금지·기존 loopback/origin/운영 Authorization·cookie 거부 정책을 유지한다. 동일 인증·현재 revision이고 runs/requests가 비어 있으며 폴더에 session.json만 있을 때 종료 시각·revision2를 기록한다. 기존 세션·실험·모델 파일은 삭제하지 않는다. 모델/배포/미지의 파일이 있는 세션이나 낡은 revision은409, 미인증/교차 capability는401이다.

`PREDICTION_LAB_MAX_ACTIVE_SESSIONS`는 기본64·허용1~128의 제한된 활성 세션 수이며 초과429다. 수명24시간 정책은 유지한다. 비교 화면은 자신의 빈 세션만 메모리에 보유·재사용하고 unmount 시 인증 종료한다. 생성 응답이 늦어도 token을 받아 종료하며 네트워크 실패 시 기존 만료 정책을 유지한다. 출처를 증명하지 못한 기존32세션은 임의 종료하지 않았다.
