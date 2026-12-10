# 50. 전체 관측소·218개 항목 학습·평가 확대

기준일: 2026-12-10 KST. 사용자가 49번의 3개 코드·5개 데이터셋에 한정하지 않고 전체 관측소와 218개 원문 항목으로 확대하도록 지시했다. 이 문서는 전수 범위, 입력 보완, 실제 실행·평가, UI와 독립 검증을 추적한다. 계획·자료 준비·학습·TEST 평가·운영 승인을 구분하며 완료 영수증이 없는 상태를 성공으로 표시하지 않는다.

## 범위와 완료 기준

동결된 현대 원천 inventory는 **218개 항목·2,127개 source/station/item/grain 채널·138개 exact 관측소 코드·5개 source**다. 6,479개 Parquet asset, 66,421개 channel-month 기록, 5,846,681,887 bytes를 포함한다. 보유행 합계 1,926,379,042와 숫자행 1,925,782,950은 source 행의 합이며 중복을 제거한 물리 관측건수가 아니다. 등록·과거 메타데이터 325개 코드도 별도로 연결 상태를 남긴다. exact-code 합집합은 358개이며 추가 33개 코드를 삭제하거나 추정 별칭으로 병합하지 않는다.

| 대상 | 추적·실행 원칙 |
|---|---|
| 218개 원문 항목 전체 | 실제 자료형·의미·기간·원천·차단 사유와 필요한 보완을 보존 |
| 2,127개 현대 채널 전체 | source·관측소·항목·수심/센서 grain을 구별하고 사례에 연결 |
| scalar 1,579채널·107항목 | 후보 등록과 실제 숫자 입력 검사를 구분 |
| 방향 268채널·19항목 | 수치 각도 계약·sin/cos·순환 오차·미확정 참조계를 명시 |
| 나머지 280채널 | orientation/좌표/보조값/unknown/ordinal/누적값을 삭제하지 않고 필요한 별도 계약을 기록 |
| 속도·방향 파생 벡터 | 같은 exact source/station/grain/native 시각의 실제 쌍만 결합 |
| 과거 메타데이터 325코드 | 현대 138코드와 분모를 구별하고 실제 원천·기간·17개 장기 실행·8개 복구 입력의 연결을 추적 |

최종 동결 카탈로그는 **4,674개** 사례다: 단일 항목1,971·같은 grain 다변량1,944·원문 grain의 명시적 기상 보조입력29·동기 공간469·ragged 전체 통합261개다. 카탈로그 SHA는 `3d7e2dfeefe8aa5a319c0c0824d1f8cf39d4e746673040a18e6d9300930c0e2a`다. **4,674개 계획은 학습 완료 수가 아니다.** 지원 계약이 없거나 실제 기간·숫자 창이 부족하면 해당 코드와 필요한 조치를 남긴다. 물리 의미·단위·센서 유효기간·QC 판본을 만들어내지 않는다.

## 역할과 상호 검토

| 담당 | 소유·목표 | 총괄 검증 |
|---|---|---|
| 자료 에이전트 A | 전수 catalog, 기간별 준비조건, source-month 공유 hour cache, N1/동기/ragged 패킷 | 원본 inventory 전수 일치·시각/수심/방향 결합·원문 재집계·파일/행 계보 |
| 실행 에이전트 B | 전수 queue, stream 모델, 단계별 학습/선정/TEST, 재개와 자원 보호 | TRAIN-only moment/scaler·별도 oracle·저장 모델 fresh replay·전체 node별 동일 TEST |
| UI 에이전트 C | 전체 항목·관측소·source·수심 검색, 준비/학습 상태, 실제 예측·잔차·다운로드 | HTTP 계약·필터/페이지 동기화·typed 값/곡선·CAS·자원 반환·hidden polling |
| 총괄 | API 격리·기간 정책·독립 수치 검증·게시·회귀·GitHub | 전체 분모와 실제 완료의 일치, stage/모집단·SHA·원격 Git 확인 |

기존 47/48/49의 수치 소스와 저장 모델은 동결한다. 새 source·출력·환경·계획은 v2 namespace를 사용한다. 기존 모델을 새 다변량·통합 학습 실적으로 합산하지 않는다. 정확한 TRAIN/VAL 모집단·feature·설정·환경이 일치할 때만 재사용을 허용하고 새 적합과 재사용을 별도 집계한다.

## 전체 통합과 공간 모델

관측소별 N1 fallback을 두어 모든 관측소가 같은 시각에 완비돼야 한다는 이유로 전체를 탈락시키지 않는다. 전역 POOLED는 같은 source/target/grain/참조 단위/기간/feature 계약의 **전체 호환 관측소**에서 각자의 유효 창을 모은다. `x[M,1,L,F]`, `y[M,1,H,D]`, `row_node_ids[M]`로 stream하며 이 singleton 축을 가상의 물리 관측소로 해석하지 않는다. LOCAL과 POOLED는 각 실제 node의 같은 origin·target·정답에서 비교하고 node별 성능과 동등 가중 Macro를 기록한다.

공간 모델은 동기 노드·좌표 근거와 과거 이웃 값이 필요하다. 최대8개 동기 cohort는 메모리를 제한한 실행 범위이며 전체 관측소의 전역 GNN 완료를 뜻하지 않는다. 전역 동기 complete mask가 성립하지 않거나 검증된 격자가 없으면 정확한 차단 이유를 기록한다. 8개씩 나눈 부분 모델을 전체 관측소 통합 모델로 표시하지 않는다. ConvLSTM을 위해 임의의 격자를 만들지 않는다.

## 기간·누출 방지·단계별 실행

요청한 주 비교는 실제 보유한 2023~2024년 TRAIN, 2025년 Validation, 2026년1~6월 TEST다. 실제 유효 학습월을 따로 기록하고 2023년 자료가 없으면 2023년을 실제 학습기간으로 세지 않는다. 엄격한 2024년 TRAIN 사례와 자료가 짧은 별도 DEV/SMOKE 프로토콜을 구별한다. 부족한 과거를 합성하거나 기간을 늘려 조건을 통과시키지 않는다.

기존 7월9일 화면 기준과 7월 diagnostic 분리를 유지한다. 공식 비교 및 DEV fallback의 끝은 **2026-07-01 exclusive 이하**이며 7월만 보유한 항목은 사유와 추가 과거 원천 필요를 보존한다. 최신 보유월이7월이라는 이유로 8월1일까지 사용하지 않는다. TEST 값이나 성능을 본 뒤 기간·node·feature·모집단을 바꾸지 않는다.

기본 Lookback24h·1/6/24h 목표·6h origin 간격과 실제 split별 최소 창·coverage를 사전 명세한다. 짧은 프로토콜은 해당 규칙과 한계를 별도 표기한다. 10년 조위 장기 예측이나 사계절 검증의 완료로 승격하지 않는다.

1. 전수 카탈로그와 입력 사유를 만들고 실제 원천의 TRAIN/VAL을 준비한다.
2. 전체 가능한 사례의 CLASSICAL 단계를 먼저 순회한다. Persistence·Seasonal Naive24h·Ridge(alpha0.1/1/10)·HistGradientBoosting의 LOCAL/POOLED·단/다변량24설정을 단계 계획에 먼저 동결한다. 단일 node의 POOLED와 추가 입력이 없는 MULTIVARIATE는 실제 차단 사유를 기록한다.
3. 사전 고정한 DEEP 단계는 세 seed와 실제 epoch/loss/정지 이유를 기록하며 이어간다.
4. 각 단계에서 TRAIN만 적합하고 node별/지평별 Validation으로 선정한 뒤 selector SHA를 봉인한다. 원천 준비 전체가 terminal 상태가 될 때까지 TEST 물질화를 닫아 공유 source-month 캐시의 동시 최초 쓰기를 피한다. 그동안 READY 사례의 학습·Validation 선정·실측/예측 비교를 넓게 진행한다. 이후 같은 고정 TEST 모집단을 평가한다. `VALIDATION_CLOSED_WAITING_SOURCE_PREPARATION`은 TEST 완료가 아니다.
5. 후속 DEEP는 CLASSICAL의 TEST 노출을 명시한다. 새 후보·설정·기간을 성능에 따라 추가하거나 같은 TEST로 재선정하지 않는다.

각 stage는 별도 campaign ID·실제 후보 분모·완료·실패·대기·report SHA를 갖는다. 일부 CLASSICAL 완료를 전체 신경망 또는 전체 관측망 최적 모델 완료로 표시하지 않는다. 과거48/49 TEST와의 중복이 있어 프로젝트 전체의 fresh blind TEST라는 주장을 하지 않는다.

공유 cache 노출 감사의 232월 cache 체크포인트에서 **86개 선언 case의 TEST 기간이 다른 프로토콜의 TRAIN/VAL 원천 읽기 범위와 겹침**을 확인했다. 해당 case의 TEST release는 아직 없었다. 이 사실은 그 모델이 TEST를 적합·선정에 사용했다는 증거와 다르며, 프로젝트 전체가 TEST 원천값을 읽지 않았다는 주장도 허용하지 않는다. 기간·cache·후보 선정의 계보를 유지하고 `previously_unseen_test_claimed=false`로 기록한다.

Ridge 목적함수와 solver는 설치 버전의 [scikit-learn 1.8 공식 명세](https://scikit-learn.org/1.8/modules/generated/sklearn.linear_model.Ridge.html), streaming data/batch는 [PyTorch 2.12 공식 명세](https://docs.pytorch.org/docs/2.12/data.html), 선형 방정식은 [NumPy 2.4 공식 명세](https://numpy.org/doc/2.4/reference/generated/numpy.linalg.solve.html)를 기준으로 검증한다. 최신 stable 문서의 버전 번호와 현재 실행환경을 혼동하지 않으며 패키지를 임의 업그레이드하지 않는다.

검증 PC는 Windows x64·Python3.14.2·CPU이며 package metadata 기준 NumPy2.4.6·SciPy1.17.1·scikit-learn1.8.0·PyTorch2.12.0·DuckDB1.5.6·joblib1.5.3·psutil7.2.2다. 재현 구성은 [고정 모델 의존성](../ocean-ai-platform/backend/requirements-prediction-lab.txt)과 환경/source SHA를 함께 따른다. GPU 실행으로 표시하지 않는다. 라이선스·원구현·설정은 기존 모델 catalog와 [49번 모델 설명](49_FUSION_TYPED_SPATIAL_MODEL_COMPARISON.md)을 유지하며, 새 streaming 경로는 동일 라이브러리의 실제 solver/신경망으로 검증한다.

## 자원·실행 복구

최초 확인에서 CPU12 logical·RAM32GiB, 가용 RAM 약1.7GiB·D드라이브 여유54.8GiB였다. 확인된 로컬 UI를 새로고침한 뒤 메모리 여유가 회복됐다. 사용자 Chrome이나 기존 장기 학습 프로세스를 종료하지 않았다.

전수 원천과 모든 창을 RAM에 동시에 적재하지 않는다. 월별 공유 hour cache·lazy window·stream 적합을 사용하고 한 worker·CPU1로 시작한다. 저장 전 가용 공간·예상 및 실제 artifact/캐시 bytes를 확인하며 최소10GiB 여유를 보호한다. 자원 대기는 원천 부재나 평가 성공과 다르게 표시한다. 기존 원천·학습 모델을 공간 확보 목적으로 삭제하지 않는다.

기존48 scalar worker는 142채널 평가 후 원천 조회의 DuckDB interrupt로 중단됐고, 게시 observer는 86채널을 독립 검증·게시한 뒤 PermissionError로 중단돼 있었다. 원 실패 로그·중간 게시 파일·142개 report SHA를 별도 보존하고 기존 실행환경 SHA와 완료 보고서 불변을 확인한 뒤 동일 CLI를 재개했다. 기존17개 장기 조위 worker는 유지한다. 숫자 kernel을 고쳐 이전 실험을 계속한 것으로 표시하지 않는다.

기존142채널의 저장 결과를 독립 재검증해 48번 공개 지표8,520행과 월별 활성 manifest를 복구했다. 해당 공개 집계는15개 항목·16개 exact code에 걸친 기존 scalar 실험이며 새 v2 다변량·전체 통합·방향/벡터 학습 실적으로 합산하지 않는다.

## UI·API·게시

화면은 `/forecasting?workspace=fusion-expansion`이다. 전체218개 항목 선택·source/관측소/grain 검색, page50의 채널/사례, 전체 stage 분모, 선택 실험의 학습/Validation/TEST 상태와 실제 실측·예측·잔차를 연결한다. 목록에는 epoch history·전체 예측 배열을 반복 전송하지 않는다. 숨긴 탭은 polling을 멈추고 선택 변경 시 낡은 요청·곡선을 제거한다.

API는 기존 loopback 개발 gate를 유지한다. 운영 Authorization/cookie를 받지 않으며 비교는 별도 memory capability와 `stage`, report SHA, **node별 동일 pair population SHA**를 요구한다. 전역 pair hash도 응답에 함께 남긴다. `case_ids`는 검증한 최대50개를 선택해 읽고 전체 분모와 페이지 반환 수를 구별한다. 비교 전용 빈 세션은 화면 종료 시 인증·revision으로 반환한다.

공개 자료에는 실제 검증된 집계·조건·선정·실패·차단·SHA만 포함한다. 원문 관측행·가중치·개인 경로·capability는 Git에 넣지 않는다. 원격 코드는 `juno6379-hue/Ocean-AI`의 `main`으로 non-force push하고 SHA를 확인한다. 실행 중인 Git observer와 수동 커밋을 동시에 수행하지 않는다.

준비와 적합은 별도 소유 PID/생성시각·동결 source/plan SHA를 확인하는 감시 제어기로 재개한다. 제어기는 기존 worker를 종료하지 않고, 소유 worker가 사라진 뒤에만 같은 명령의 제한된 재시작을 허용한다. 중복 worker·source 변경·반복 실패는 영수증으로 남긴다. Git 게시자는 하나의 `observe_fusion_expansion`으로 통합하며, 기존 게시자 중단·원본 state 백업 SHA와 수동 게시된 HEAD를 명시적으로 인계한다. 실제 진행 변화가 있을 때만 독립 replay→활성 CSV manifest 검사→정확한 문서 경로 커밋→non-force push→원격 SHA 확인을 수행한다. RAM 부족은 기다렸다 재개하며 외부 변경·인증 실패·불변 이력 변경은 학습 worker를 건드리지 않고 게시를 중단한다. 상태만 바뀐 시각으로 반복 커밋하지 않는다.

## 실행·검증 현황

최종 전수 실행은 `fexp-9728645b27f79d271c4db320`이다. 준비·후보·환경은 실제 fit0/TEST0일 때 고정했다. [사전등록 영수증](50_FUSION_EXPANSION_PREREGISTRATION.json)의 plan SHA는 `9728645b27f79d271c4db320f2ea427a2c4bb46174dd22410b76184070bf7799`, 환경 SHA는 `795291e8c5f54d55f1229d2a28989f578c717efc45aca7991d16075e93acd408`이다. 이전 설계 계획은 적합 전 폐기·대체로 보존하며 실제 모델 수에 합산하지 않는다.

첫 실행 체크포인트는 **준비 판정9개 = TRAIN/VAL READY6개 + 실제 입력 부족3개**다. READY6개에서 CLASSICAL 후보144개를 처리했고 실제6개씩 **36회 적합·저장 모델**을 만들었다. 추가 공변량 또는 다중 관측소가 없는 나머지108설정은 명시적으로 BLOCKED다. 실패0·Validation 선정 동결6개·TEST0·DEEP0이다. 이 체크포인트는 **기압/기온 2항목·2개 exact 코드**에 해당하며, 6개 관측소나 218항목 완료가 아니다. 준비 worker는 다음 항목·source를 계속 읽고, 실행 worker는 새 READY를 수용한다. 최신 수치는 [전수 진행](50_FUSION_EXPANSION_PROGRESS.json)을 따른다.

**총괄 게시 체크포인트(2026-12-10 02:15 UTC):** 실제 준비 판정31개 중 READY24·입력 부족7, CLASSICAL **24개 과제·144회 적합·저장 결과**를 독립 fresh replay했다. **619,944검사 PASS·Validation432행·TEST0행**이다. 원천 exact code6개·원문 항목8개와 별도 파생 벡터 target5개·source4종에 걸친 scalar/방향/벡터 실제 결과다. 13개 target을 원문13항목이나 물리13센서로 세지 않는다. 이 체크포인트는 아직 단일 node 단계이며, 전체 ragged 통합·다변량·DEEP의 전수 완료가 아니다. [구현·시험·source SHA 영수증](50_FUSION_EXPANSION_IMPLEMENTATION_VERIFICATION.json)을 확인한다.

기본 218항목 중 **126개 항목에 수치 비교 과제**가 선언됐다. 나머지92개는 unknown·좌표/장비 보조값·별도 자료형·기간 사유를 보존한다. 이들은 누락된 0점 모델이 아니다. 항목별 `metadata_reason_codes`, `required_action`, 실제 `actual_preparation_reason_codes`를 공개 진행 JSON에 기록한다. 시간 겹침 부족·다변량 입력 부족은 짧은 개발 프로토콜, 명시적 atmospheric reported-grain binding29개, ragged 통합으로 보완했다. 수심을 평균하거나 원천에 없는 의미·센서·단위·기간을 합성하지 않는다.

| 검증 | 확인 내용 |
|---|---|
| 전수 메타데이터 독립 대조 | 40,801검사 PASS. 218항목·2,127채널·4,674과제·145개 명시적 feature binding 전수 식별자·기간·수심 대조 |
| 첫 실제 입력 독립 원문 복원 | AIR_PRES/HB_0002의 원문9Parquet·345,523행→5,762시간평균 전수 복원,5,637검사 PASS. TRAIN686/VAL240. 평균 최대차1.48e-12 |
| streaming 수식 검증 | production26시험 및 별도84독립검사 PASS. TRAIN moment·표준화·Ridge SVD/정규화·node macro·방향/벡터·실제 소형NN checkpoint 대조. 합성 fit은 실제 학습 실적으로 세지 않음 |
| 실제 저장 모델 독립 replay | 총괄 최종24과제·144모델·619,944검사 PASS. fresh load 예측, typed node/지평 지표와 Validation 선정·후보 closure 재계산. 공개 Validation432행, TEST0행 |
| 단계·재개 | 준비0을 완료로 표시하지 않음, 첫 case TEST 실패의 후속 case 격리, 후속 READY 채택 시 기존 plan/selector 불변, 실제 fit-call과 후보 처리·재사용 구별 |
| 최종 회귀 | backend 전체2,046 passed/1 skipped,32 warnings. 이후 최신 API/reader·50개 query 경계58 passed. frontend 전체284 passed, TypeScript/Vite build PASS, lint error0(기존 warning2). 중복 시험 수를 합산하지 않음 |
| 실제 서버·화면 연결 | 실제8010 backend와5174 proxy, 기본 전수 화면·기존 관측범위 bookmark, AIR_PRES 한 case의1/6/24h 각240공통 표본×실제6모델·실측/예측/잔차·CSV/JSON·CAS·세션 반환10,229검사 PASS. HTTP/ReactDOM/SVG 검증이며 네이티브 픽셀 캡처는 미완료 |
| 최종 공개·게시 독립 감사 | 24,973검사 PASS. 전체/실행/평가 분모, 공개 CSV·manifest SHA·금지값·단일 Git writer·범위/인계/remote 조건 대조. 공개 메타데이터 감사이며 추가 학습 실적 아님 |

[독립 replay 집계](50_FUSION_EXPANSION_REPLAY.json)의 활성 CSV manifest는 파일별 SHA·행 수·bytes를 제공한다. [Validation 지표](50_FUSION_EXPANSION_VALIDATION_METRICS.csv)는 성능 선정을 위한 구간이며 독립 TEST 결과로 해석하지 않는다. [TEST 지표](50_FUSION_EXPANSION_TEST_METRICS.csv)는 현재 header만 있고 평가값을 만들지 않았다. 새 모델은 운영 Registry·배포 승인으로 승격하지 않았다.

`verify_fusion_expansion`은 source/환경·dataset·artifact·동일 모집단을 검증하고 신뢰한 저장 모델을 fresh load하여 예측·MAE/RMSE/Bias/R²/Skill과 Validation global/node 선정을 재계산한다. TEST는 기존 selector로 실제 개방·평가된 경우에만 읽으며 원천 물질화 함수를 호출하지 않는다. 합성 fixture의 HTTP/DOM 시험, 실제 관측값의 재생, 실제 학습 및 물리/운영 승인을 구별한다.

전체 완료까지 남은 작업은 전수 실제 입력 판정, 준비 가능한 CLASSICAL의 학습·고정 TEST 평가, 이후 DEEP의 동일 모집단 비교와 신뢰도 검증이다. GNSS/장비 보조값·unknown의 의미 계약, 과거8개 장기 입력의 새 TEST bridge, 전체 동기 관측망 graph/격자 ConvLSTM의 실제 공간 입력, 천문조·수치모델·승인 QC 정답은 별도 확보·구현 과제로 남는다. 최신 전체 판정과 실제 완료 수를 숨기지 않는다.
