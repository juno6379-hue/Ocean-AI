# Ocean-AI 현행 문서 안내

**12/10 해양 예측 모델 UI 개편:** [51번 구현·검증·미연결 기능](51_FORECASTING_RESEARCH_HUB_UI.md)에서 참조 이미지 7개의 디자인과 6개 세부 메뉴, Data Lake 원천 탐색 분리를 확인한다. 기본 진입은 `/forecasting?view=overview`이며 완료 기준 실험과 전수 진행·실측/예측/잔차를 연결한다. 20년은 연구 목표이고 학습기간 sweep·새 미래 추론·공간 보간은 별도 후속이다. [최종 검증 JSON](51_FORECASTING_RESEARCH_HUB_VERIFICATION.json)에 전체 프런트엔드 323시험·실제 API/브라우저 검증과 소스/증빙 해시를 기록했다.

**12/10 후속 전수 확대:** [50번 전수 실행·검증](50_ALL_OBSERVATION_FUSION_EXPANSION.md)에서 **218항목·2,127채널·138개 현대 원천 코드 / 325개 등록·과거 코드 / 합집합358개**를 보존하고 4,674개 비교 과제를 추적한다. 화면은 `/forecasting?workspace=fusion-expansion`이다. 준비·실제 적합·Validation 선정·TEST·운영 승인을 구분한다. 49번의 3코드·5데이터셋 결과를 전체 완료로 확대 해석하지 않는다. [전수 진행](50_FUSION_EXPANSION_PROGRESS.json)과 [저장 모델 독립 재생](50_FUSION_EXPANSION_REPLAY.json), [검증된 Validation 지표](50_FUSION_EXPANSION_VALIDATION_METRICS.csv)를 확인한다.

기준일: **2026-12-10**. 이 폴더의 01~51 문서는 QC·AI·Fusion·승인 gate, 7월 현황·월간보고서 대조, 개발용 학습·시험 배포, 관측현황·실측 그래프·운영 진단과 샘플 품질 시험을 반영한다. 참조 화면·공식 사진은 [42](42_REFERENCE_UI_EXECUTION.md), 새 다중 모델 실험실은 [43](43_MULTIMODEL_PREDICTION_LAB.md), 최초48개 후보의 평가·선정은 [44](44_PREDICTION_MODEL_EVALUATION.md), 추가4종·27후보는 [45](45_PREDICTION_EXTENSION_IMPLEMENTATION.md)에 기록한다. 구현 검증, 개발 실험, 제한된 운영 정책, 실제 원천·QC·학습 승인을 구분한다. 기계 판독 결과는 [current_status.json](current_status.json)이다.

## 현재 확인 결과

12/10 **다변량·통합·방향·벡터·지점 그래프 비교**의 실제5데이터셋·3코드에서 **10계열·660설정 학습/평가·1,260개 저장 모델 재로드**를 완료했다. 같은 TRAIN/VAL/TEST origin에서3seed·LOCAL/POOLED·단/다변량·Graph/NoGraph를 비교하고 관측소·월·예측시간 지표,3/7/14일 블록 신뢰구간과 사전등록16직접대조를 제공한다. 별도15관측소제외fold·90Ridge도 검증했다. **염분 일부 선정 모델의 TEST 악화와 수온1h 차이 불명확**을 그대로 보고하며 TEST 재선정을 하지 않았다. 325코드 입력조건을 재대조하고10년 조위단독입력8코드를 복구했지만 복구8코드의 새모델 학습과 전체 항목 최적화·운영 승인은 별도다. [49 최종 결과·선정/검증·한계](49_FUSION_TYPED_SPATIAL_MODEL_COMPARISON.md) · [검증된 현재집계/CSV manifest](49_FUSION_MODEL_PROGRESS.json) · [Validation 선정15결과](49_FUSION_VALIDATION_SELECTED_RESULTS.json). 화면은 `/forecasting?workspace=fusion`에서 실제 실측·예측·잔차와 신뢰도를 조회한다.

12/9 **전체 관측 항목 모델 탐색**을 추가했다. 218개 항목·2,127채널을 원천/관측소/수심별로 보존하고 18계열·20설정을 공통 1·6·24h로 비교한다. 첫 수온·염분·유속 3채널의 **실제 60설정 학습·2026년 1~6월 TEST·120회 저장 모델 재로드**를 독립 검증했다. 전체 큐는 계속 실행 중이며 차단·검토 대기를 완료와 구분한다. 실측·예측·잔차와 실제 학습 조건은 `/forecasting?workspace=all-observations`에서 확인한다. [48 실행·선정 근거](48_ALL_OBSERVATION_MODEL_SEARCH.md) · [시점별 진행 JSON](48_ALL_OBSERVATION_MODEL_PROGRESS.json) · [지평별 지표](48_ALL_OBSERVATION_MODEL_METRICS.csv) · [월별 지표](48_ALL_OBSERVATION_MONTHLY_METRICS.csv) · [전체 항목 목록](48_ALL_OBSERVATION_ITEM_INVENTORY.csv). 원문 숫자 기반 개발 비교이며 물리 승인·운영 배포와 전체 항목 최적화는 아직 완료되지 않았다.

후속 12/9 체크포인트는 **9채널·180설정·360회 fresh reload**, 공개 지평별 540행·월별 3,240행이다. 지속 검증·게시 도구의 최종 관련 회귀 68건을 통과했다. 이후 검증분은 진행 JSON의 CSV manifest로 추가한다.

아래 47번 이하의 수치·상태는 각 문서의 날짜 있는 체크포인트이며 새 전체 항목 트랙과 합산하지 않는다.

12/9 전체 원천의 **10년 이상 장기 예측**을 준비했고 325개 메타데이터 entity 중 17개 원천 코드가 조건을 통과했다. 인천 대표 조건에서는 실제 13년 TRAIN과 같은 247개 Validation origin으로 요청한 **12계열·14설정의 7·14·30일 실측/예측/잔차**를 검증했다. 전체 **4,803개 작업은 계속 실행 중**이며 독립 TEST와 최종 선정은 아직 열지 않았다. LSTM 대표 조건은 300epoch 상한으로 수렴 미확인이다. [47 실행·검증 문서](47_ALL_STATION_LONG_TERM_FORECAST.md)·[현재 진행 집계](47_ALL_STATION_LONG_TERM_PROGRESS.json)·[Validation 지표](47_LONG_TERM_REPRESENTATIVE_VALIDATION.csv). `/forecasting?workspace=long-term`에서 실제 진행과 완료 모델 곡선을 확인한다.

12/9 최신 **관측소·사계절 예측 비교**(`/forecasting?workspace=seasonal`)는 2025년 인천·울릉도·통영의 1·4·7·10월 실제 원천 530,146행으로 12개 시간순 분할 실험·84설정을 검증했다. LSTM/iTransformer에는 최소 15·최대 300epoch와 Validation 조기 종료를 적용했다. 24회 중 22회는 patience 도달, 2회는 MAX300 미수렴이다. 전체 TRAIN/VAL과 지평별 local 선정을 고정한 후 TEST 6,297origin×10지평을 평가했다. backend 1379passed/1skipped, frontend 220passed/build PASS, 독립 381,108개 검사와 재시작 후 API 120셀·629,700값 대조 PASS. [46 보고서](46_SEASONAL_FORECAST_STUDY.md)·[관측소/지평별 CSV](46_SEASONAL_FORECAST_COHORT_METRICS.csv)·[Macro/Micro CSV](46_SEASONAL_FORECAST_MACRO_METRICS.csv). 원천 물리 사실·운영 승인은 별도이며, 월별 재학습 결과를 미관측 관측소 일반화나 모든 NN 수렴으로 해석하지 않는다.

12/9 추가 지시의 **ARIMA/SARIMAX·TFT·iTransformer 4종**을 실제 구현하여 가용 예측 계열을 **18종**으로 확장했다. 동일 시간순 분할과 lookback24로 3업무·27설정 학습/평가를 실행했다. 신규4종 각각의 실제 HTTP 배포·재추론·미래 예측·Rollback, 재시작 유지와 1,359,420개 독립 수치 검사를 통과했다. frontend211건·build PASS. backend 전체1281건 통과/1건 실패/1건 제외 후 Windows 폴더 교체 오류가 났던 배포 모듈20건을 소스 변경 없이 재실행해 통과했다. 최초 실패와 화면 캡처 제한도 보존한다. 수온 ARIMA의 TEST 기준선 미달·SARIMAX의 큰 오차를 숨기지 않으며 운영 승인은 별도다. 최신 근거는 [45](45_PREDICTION_EXTENSION_IMPLEMENTATION.md)를 따른다.

최초 12/9 실험에서는 **해양 예측 모델**(`/forecasting`)과 MLOps의 **학습·예측 비교**(`/mlops?workspace=prediction`)를 같은 실험실로 연결했다. 실제 조위·수온·고정 관측소 유동에14종 예측 모델·16개 설정을 각각 실행해 총48개 후보를 비교했다. 실제 분/시간 지평(최대72시간), Validation 선정·독립 TEST·시험 배포·실측/잔차 비교·미래 예측·Challenger/Rollback·서버 보존 이력을 검증했다. 전체 backend1204 passed/1 skipped, 최종 이력 묶음17 passed(중복 포함), frontend207 passed, build PASS다. 원천 물리 사실은 미승인이며 개발 결과는 운영 Registry와 분리한다. 수온Persistence 선정·72시간 유동 성능 미달·Harmonic 불안정과 미구현 모델은 [44](44_PREDICTION_MODEL_EVALUATION.md)를 확인한다.

12/7에는 A/B/C 에이전트의 화면 구현과 상호 검토 후 총괄이 전체 frontend **195건**, 관련 backend **63건**, TypeScript/Vite build와 실제 API 검증을 완료했다. 시설 유형별 기호·색상을 통일하고 관측소 코드와 이미지 바이트를 확인한 실제 공식 사진을 연결했다. 사진 확보 수와 미공개·공유·응답 실패는 [42](42_REFERENCE_UI_EXECUTION.md)를 따른다. 브라우저 자동조작은 현재 URL 검증 안전장치에서 중단되어 최종 화면 캡처·픽셀 대조는 미완료다. 이 작업에서 운영 DB 관측·승인·모델 자료는 변경하지 않았다.

10/13 실제 PostgreSQL에 **시스템 운영 정책 계약·판정 각 3건, 관측 Binding 745,445행, 시스템 승인 이력 6건**을 생성했다. 적재 범위는 7월 9일 15:41:20 KST까지 최근 24시간이며 source 3종과 매핑 가능한 코드만 포함한다. 기존 모든 source/승인/binding 0건 기록은 10/8~10/9 당시의 감사 결과다. 이번 자동 receipt는 운영 표준화만 허용하며 **dataset·학습 이력·model registry 및 최종 QC 승인은 여전히 0건**이다. 실제 사람 계정은 사용자 지시로 업무 수행 시점에 설정한다(DEFERRED_BY_USER). `mdc_sensor_catalog` 운영 테이블은 아직 적용되지 않았다. 최신 실행·검증은 [41](41_OPERATIONAL_AUTO_MAPPING.md)을 따른다.

10/9 재확인에서 canonical 작업본의 학습 worker 설정은 true이나 실행 검증은 false(`STALE_OR_CHANGED`)였고 큐는 비어 있었다. 그 PID·실행 기록을 오늘의 학습 완료로 재사용하지 않는다. 현재 검증 backend8010은 worker·serving을 꺼둔 LIVE 조회 및 샘플 환경이다.

`/api/mlops/readiness`는 `BLOCKED`, 수용 기준 상태는 `NOT_DEFINED`, `/api/mlops/serving/health`는 `409 NO_ACTIVE_LOCAL_MODEL`이다. 프로세스 실행과 자료형 기준선 구현을 업무별 모델의 운영 완료로 해석하지 않는다. 72개 업무 키는 `REPRESENTATION_BASELINE_SCOPE_PARTIAL`이며, 구현 범위는 6종 자료형과 3종 업무 알고리즘의 기준선이다.

문서 수집 상태는 2026-10-08 조회에서 eligible 4,958개 중 성공 1,603개·중복 1,513개·대기 1,697개·실패 145개이고 최근 실행은 `PARTIAL`이다. 원문 수집 전체 완료나 모든 chunk의 vector 검색 품질 검증을 뜻하지 않는다. 분모와 상태별 해석은 [15](15_DOCUMENT_INDEX_INGESTION.md)를 확인한다.

10/9 월 재산정 단계의 backend 776 passed / 1 skipped와 frontend 29 passed는 [관측현황 UX·재산정](31_OBSERVATION_METRIC_RECALCULATION.md)에 보존한다. 동일 시각의 실제 5항목×240행 그래프·사진 검증은 [32](32_OBSERVATION_WORKSPACE_ASOF.md)에 보존한다. [운영 진단·가상 품질 시험](33_OPERATION_DIAGNOSTICS_AND_SYNTHETIC_QC.md)의 계산·fixture 기록과 [운영 QC 대시보드](36_QC_OPERATIONAL_DASHBOARD_EXECUTION.md)의 원문 대조 기록도 해당 단계에 보존한다. 이전 별도 QC 샘플은 [37](37_QC_SAMPLE_VALIDATION_MODE.md)에 보존하고, QC 샘플·AI 인사이트의 합성 학습/평가·검토/보고서는 [38](38_QC_AI_SAMPLE_WORKFLOW.md)에 보존한다. 최신 표준 메뉴의 샘플 데이터 실행·운영 선택 유지와 전체 frontend 검증은 [39](39_SAMPLE_DATA_WORKSPACE_ENTRY.md)을 따른다. 실제 수신 수집률·장비 건강·QC 승인은 별도 근거가 필요하며, 날짜별 PostgreSQL gate는 [10/8 감사](10_IMPLEMENTATION_AUDIT.md)를 따른다. 구현 검증을 운영 성능 수용으로 해석하지 않는다.

## 문서 목록

| 번호 | 문서 | 확인할 내용 |
|---|---|---|
| 01 | [시스템 아키텍처](01_SYSTEM_ARCHITECTURE.md) | 원천 계약부터 dataset·모델·serving까지의 실제 경계 |
| 02 | [설치 및 실행](02_SETUP_AND_INSTALLATION.md) | 환경변수, PostgreSQL, 문서 contract, 실행·검증 명령 |
| 03 | [에이전트 워크플로우](03_AGENT_WORKFLOW.md) | 초안·분석 agent와 승인 모델 실행의 구분 |
| 04 | [API 명세](04_API_SPECIFICATION.md) | 실제 경로, payload, 인증·차단 응답 |
| 05 | [MDC → PostgreSQL 이관](05_MDC_DB_POSTGRESQL_MIGRATION.md) | 명시적 스키마·원천 적재와 자동 동기화 조건 |
| 06 | [MDC 조회 매핑](06_MDC_QUERY_MAPPING.md) | 원천 항목·변수·의미 대응 |
| 07 | [중복 제거](07_MDC_DEDUPLICATION_MIGRATION.md) | unique key, 멱등성, 원천 해시 보존 |
| 08 | [관측소 코드 매핑](08_MDC_STATION_CODE_MAPPING.md) | 별칭과 물리 센서 유효기간의 차이 |
| 09 | [해역 매핑](09_MDC_SEA_AREA_MAPPING.md) | 분류용 해역과 승인 원천 scope |
| 10 | [구현 감사](10_IMPLEMENTATION_AUDIT.md) | 구현·시험·운영 상태별 검증 근거 |
| 11 | [표준 관측 계층](11_OBSERVATION_STANDARD_LAYER.md) | 원천 lineage, 단위·시간·QC·센서 계약 |
| 12 | [QC 규칙·결과](12_QC_RULE_RESULT_LAYER.md) | 원문 QC와 판본·시행기간별 계산 결과 |
| 13 | [AI 라벨 분리](13_AI_LABEL_SEPARATION.md) | 후보 라벨과 검토 승인 snapshot |
| 14 | [Feature 계층](14_FEATURE_STORE.md) | 원천 가용 시각과 as-of 누출 차단 |
| 15 | [문서 수집·색인](15_DOCUMENT_INDEX_INGESTION.md) | 문서 contract, 파싱·vector 성공·실패 상태 |
| 16 | [하이브리드 검색](16_HYBRID_RETRIEVAL.md) | 키워드·vector 결과 및 근거 점수의 의미 |
| 17 | [사람의 검토·승인](17_HUMAN_IN_THE_LOOP.md) | actor 권한, 판정 원장과 불변 영수증 |
| 18 | [Dataset registry](18_DATASET_REGISTRY.md) | v2 원천 의존성 동결과 고정 분할 |
| 19 | [모델 버전·평가](19_MLOPS_VERSION_AND_EVALUATION.md) | worker, 독립 재현, 선정·등록·배포·rollback |
| 20 | [AI Insights](20_AI_INSIGHTS.md) | 휴리스틱 분석의 구현 범위와 운영 모델의 차이 |
| 21 | [Multi-agent 실행](21_MULTI_AGENT_WORKFLOW.md) | Evidence Fusion·영속 stop/resume gate와 실행 경계 |
| 22 | [프런트엔드 운영 감사](22_FRONTEND_OPERATIONS_AUDIT.md) | 실 API, 인증, 미확정·오류·빈 상태 표시 |
| 23 | [업무 절차 대응](23_PROCESS_ALIGNMENT.md) | 원천 담당·사건 담당·업무 담당의 결정과 실행 순서 |
| 24 | [현재 단계와 다음 작업](24_P0_END_TO_END_PROGRESS.md) | 미확정 원천·승인·업무별 모델 운영의 완료 조건 |
| 25 | [이상탐지 AI](25_ANOMALY_AI.md) | fixed fit/calibration·6모드·actual source 미평가 |
| 26 | [원천 사실 재확인](26_SOURCE_FACT_RESOLUTION.md) | 확인된 근거와 historical 미확정 항목 |
| 27 | [7월 월간보고서·Parquet 대조](27_JULY_REPORT_PARQUET_MATCH.md) | 7월 기본 화면,146개 파일 검증,시설·항목 대응과 통계 차이 |
| 28 | [미산정 지표 보완](28_METRIC_COMPLETION.md) | 전수 시간격자·결측 표현·QC 코드·보고서 참조값·실제 요청 오류율과 산정 근거 |
| 29 | [단계별 실행·최종 검증](29_DEVELOPMENT_STAGE_EXECUTION.md) | 13단계·세 에이전트·부모 검증·실원천 실험과 미완료 조건 |
| 30 | [실제 원시 학습·시험 배포](30_EXPERIMENTAL_TRAIN_DEPLOYMENT.md) | 7월 인천 133,876행·동결 분할·후보 비교와 별도 개발용 예측 서버 |
| 31 | [관측현황 UX·원천 지표 재산정](31_OBSERVATION_METRIC_RECALCULATION.md) | 큰 지도·해역/관측소 선택·최근 값·월별 자료 유무·142개 원천 월 재계산 |
| 32 | [관측현황·동일 시각·실측 그래프](32_OBSERVATION_WORKSPACE_ASOF.md) | 7월 9일 동일 기준시각·실제 5항목 시계열·사진 코드 매칭·다중 에이전트 교차검증 |
| 33 | [운영 진단·가상 품질 시험](33_OPERATION_DIAGNOSTICS_AND_SYNTHETIC_QC.md) | 최근 24시간 정상·주의·이상·날짜별 점검/QC·15종 샘플과 실제 엔진·승인 gate 시험 |
| 34 | [목적별 데이터셋·모델 준비도 검토](34_PURPOSE_DATASET_MODEL_READINESS_REVIEW.md) | 4개 목적의 실제 구현·개발 모델 3개·운영 모델 0개·학습/평가 입력과 한계 |
| 35 | [QC 운영 대시보드 요구사항](35_QC_OPERATIONAL_DASHBOARD_REQUIREMENTS.md) | 사용자의 오늘 중심 QC·상세검토·성능·검증 요구 19개 영역 |
| 36 | [QC 운영 대시보드 실행·진행 상태](36_QC_OPERATIONAL_DASHBOARD_EXECUTION.md) | 3개 에이전트 역할·소유 파일·요구사항별 구현 상태·루트 최종 검증 |
| 37 | [QC 샘플 검증 모드](37_QC_SAMPLE_VALIDATION_MODE.md) | 정상·지연·결측·Spike의 별도 웹 세션·기존 엔진 계산·샘플 검토와 중지/재개·운영 격리 |
| 38 | [QC·AI 인사이트 샘플 실행](38_QC_AI_SAMPLE_WORKFLOW.md) | 첨부 AI 화면·4합성 시나리오·예측/이상/Drift 학습·평가·검토 중지/재개·보고서·독립 검증 |
| 39 | [샘플 데이터 기반 QC·AI 메뉴 실행](39_SAMPLE_DATA_WORKSPACE_ENTRY.md) | 기본 메뉴 샘플·명시 운영 전환/재조회·기존 조회 문맥 유지·독립/실화면 검증 |
| 40 | [공통 관측 Schema 구조 검토](40_COMMON_OBSERVATION_SCHEMA_REVIEW.md) | 실제 DuckDB 공통 뷰·원천별 파일 차이·Metadata Contract·API/QC/학습 전환 범위 |
| 41 | [운영 자동 매핑·실제 Binding](41_OPERATIONAL_AUTO_MAPPING.md) | 공유 표준 코드·시스템 정책 승인·최근 24시간 실제 적재·멱등 재개·원문 전수 대조 |
| 42 | [참조 이미지 UI·시설 기호·공식 사진](42_REFERENCE_UI_EXECUTION.md) | 10개 화면 역할·교차 검토·시설 기호 통일·공식 사진 식별/해시·연동 검증과 시각 검증 한계 |
| 43 | [다중 모델 예측 실험실](43_MULTIMODEL_PREDICTION_LAB.md) | 실제 원천·14종 Adapter·고정 분할/지평·API·MLOps·시험 배포·독립 검증과 단계별 미완료 |
| 44 | [실제 모델 평가·선정](44_PREDICTION_MODEL_EVALUATION.md) | 조위·수온·유동48개 후보의 실제 지표·선정·지평별 그래프/CSV·부진 결과·추가 개발 |
| 45 | [통계·Transformer 확장](45_PREDICTION_EXTENSION_IMPLEMENTATION.md) | ARIMA/SARIMAX·TFT·iTransformer 실제 구현·평가·시험 배포 |
| 46 | [관측소·사계절 비교](46_SEASONAL_FORECAST_STUDY.md) | 2025년 3관측소·4개 월의 84설정·학습 충분성·고정 TEST 비교 |
| 47 | [전체 관측소 장기 예측](47_ALL_STATION_LONG_TERM_FORECAST.md) | 실제 10년 조건·12계열·독립/통합·다변량·Lookback·실측/예측 UI·진행 상태 |
| 48 | [전체 관측 항목 모델 탐색](48_ALL_OBSERVATION_MODEL_SEARCH.md) | 218항목·2,127채널·18계열·실제 학습/6개월 TEST·모델 재로드·실측/예측/잔차·지속 게시 |
| 49 | [다변량·통합·방향·벡터·공간 비교](49_FUSION_TYPED_SPATIAL_MODEL_COMPARISON.md) | 같은 원천·시각의 LOCAL/POOLED·단/다변량·3seed·그래프 대조·독립 TEST·paired block 신뢰구간·입력 보완 |
| 50 | [전수 융합 비교 실행](50_ALL_OBSERVATION_FUSION_EXPANSION.md) | 218항목·2,127채널·4,674과제, 고전/심화·VAL/TEST 분모와 독립 재생 |
| 51 | [해양 예측 모델 연구 허브 UI](51_FORECASTING_RESEARCH_HUB_UI.md) | 참조 7화면·6하위 메뉴·원천 탐색 분리·실제 모델 비교/선정/재현·최종 검증과 미연결 기능 |
| 85 | [운영·문서 복구](85_OPERATIONS_RECOVERY_REVIEW.md) | backup·resume·dry-run 승격·보호된 rollback |

관측현황의 기본 관측기간은 **2026년7월 단일 월**이다. QC 운영 대시보드는 backend 오늘 기준을 기본으로 구현·검증했고 명시된 과거 native cutoff도 유지한다. [36](36_QC_OPERATIONAL_DASHBOARD_EXECUTION.md)에 역할·19개 요구사항·11개 시험·실제 입력과 성능 한계를 기록했다. 보고서 국가망140개(공개120·제한20),선택 원천 보유코드,과거 누적 보유를 구분한다. 7월Parquet146개 전체hash·행정산은 통과했으나 월말 원천 부족,HF자료 미확인,2차QC통계 차이가 남았다. 판정은 [27](27_JULY_REPORT_PARQUET_MATCH.md)을 따른다.

## 10/8 확장과 실행 웹

12종 Rule QC, fitted 통계 이상탐지6모드,5종 Evidence Fusion과 PostgreSQL PENDING stop/resume을 구현했다. 실제 조건이 없으면 NOT_EVALUATED이며 score는 운영 확률이 아니다. 최신 개발 웹은 `http://127.0.0.1:5174`, backend는8010이다. 기존 canonical5173/8000은 유지하며 worker의 현재 실행 판정은 [34](34_PURPOSE_DATASET_MODEL_READINESS_REVIEW.md)를 따른다. 현재 분석/조회는 가능하고 실제 계정 승인·물리 source fit·등록/운영 모델은0이다. 별도 원시 숫자 적합3개는 [29](29_DEVELOPMENT_STAGE_EXECUTION.md)에 기록했다.

## 운영 완료까지 필요한 순서

1. 원천 담당이 의미 식별자, 단위/배율/기준면, 시간대, QC 판본·시행기간, 물리 센서 설치/교체/철거 기간을 근거와 함께 확정한다.
2. 사건 담당이 미연결 사건과 기간 충돌, GR/시트/원천 코드의 적용 범위를 판정하고 실제 승인 기록을 남긴다.
3. 실제 reviewer/operator 인증을 설정하고 원천 계약을 판정한다. 승인된 원천 ingest·관측 binding을 만든 뒤 source 의존성을 v2 snapshot에 동결하고 고정 분할·평가·수용 계약을 승인한다.
4. 승인된 snapshot으로 업무별 비교·학습을 실행하고 독립 재현·검토 후 등록한다. 배포 identity 승인과 loopback pilot를 검증한다. 업무 고유 adapter와 전체 공간장/profile/trajectory의 실평가는 별도로 완료한다.

2026-10-07 검토 자료에는 66,190개 원천 단위, 직접 대조한 AIR_PRES 500행, 미확정 18,502개 항목, 미연결 사건 후보 40건, 152개 단위에 영향을 주는 기간 충돌 1건이 기록되어 있다. 이는 검토 준비 결과이며 담당 승인이 아니다. 실제 원문·Parquet·검토 패킷·영수증·DB·모델 산출물과 token은 로컬 보존 대상이다.

## 상세 구현 및 과거 기록

[승인 원천 계약과 모델 실행 연결](../ocean-ai-platform/docs/82_SOURCE_CONTRACT_AND_MODEL_EXECUTION_RELEASE.md)은 구현 세부 사항을 설명한다. [플랫폼 문서 폴더](../ocean-ai-platform/docs/)에는 날짜별 실행 기록과 과거 설계가 함께 보존되어 있다. 그 기록의 과거 완료율·건수·PID·경로를 현재 상태로 재사용하지 않는다. 현재 설치 절차는 이 폴더의 [02](02_SETUP_AND_INSTALLATION.md), API는 [04](04_API_SPECIFICATION.md), 운영 판정은 [24](24_P0_END_TO_END_PROGRESS.md)를 기준으로 확인한다.

- [45. ARIMA/SARIMAX·TFT·iTransformer 실제 구현·27후보 평가](45_PREDICTION_EXTENSION_IMPLEMENTATION.md) · [지평별 CSV](45_PREDICTION_EXTENSION_METRICS.csv) · [정확한 실행 결과 JSON](45_PREDICTION_EXTENSION_RESULTS.json)

- [46. 관측소·사계절 조위 예측 비교](46_SEASONAL_FORECAST_STUDY.md) · [정확한 집계 JSON](46_SEASONAL_FORECAST_RESULTS.json)
