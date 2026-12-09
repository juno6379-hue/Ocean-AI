# 48. 전체 관측 항목 AI 모델 탐색과 지속 검증

기준일: 2026-12-09. 사용자는 조위·수온·염분·해수유동 등을 포함한 전체 관측 데이터에서 목적별 우수 모델을 찾고, 변경과 결과를 지속적으로 문서화하여 Ocean-AI GitHub에 반영하도록 지시했다. 이 문서는 전체 모델 선정 완료 보고서가 아니며 실제 실행 범위와 미완료를 구분한다.

## 범위와 선정의 의미

하나의 모델을 모든 관측 항목의 최적 모델로 선언하지 않는다. 목적·항목·원천·관측소·수심·자료형·예측시간·입력과 비교 후보 범위별로 성능과 제한을 기록한다. 예측은 Persistence를 공통 기준으로 같은 기준·목표시각과 공통 실제 정답에서 비교한다. Validation에서 선정한 모델과 사전 고정한 비교 후보를 독립 TEST에서 평가하며 TEST로 재선정하지 않는다.

이상탐지에는 독립 사건/정상 정답과 오경보 평가가, 품질검증에는 QC 의미·판본·담당 라벨과 false-good 평가가 필요하다. 비지도 score 계산, Rule QC 결과, 센서 고장 원인 확정과 모델의 정확도를 구분한다.

## 역할과 구현 경계

| 담당 | 역할 |
|---|---|
| 자료 준비 에이전트 | 전체 source/item/station/depth 목록, 의미·자료형별 적합성, 다중 월 실제 입력·시간 집계·계보·가용성 |
| 모델 실행 에이전트 | 공통 Adapter, 고정 시간 분할, 실제 학습·저장·재개·Validation 선정·독립 TEST·비교 결과 |
| 독립 검증 에이전트 | 자료형·시계·라벨·누출·공통 모집단 검토, 실제 원문·재로드 예측·지표·연동 대조 |
| 총괄 | 전체 항목 UI/API, 실행 연결·회귀·문서·검증된 코드의 GitHub 반영 |

실행 중인 [47번 조위 장기 비교](47_ALL_STATION_LONG_TERM_FORECAST.md)의 동결 데이터·수치 kernel·모델 설정을 변경하지 않는다. 새로운 전체 항목 실험은 별도 버전과 출력 경로를 사용한다. GitHub 코드 반영과 실제 운영 승인·serving 배포를 구분한다.

## 실제 목록 감사

동결한 inventory는 **218개 항목 코드·2,127개 정확한 채널·5개 source·138개 관측소 literal**을 보존한다. source assets는 6,479개, Parquet은 5,846,681,887 bytes다. 보유 행 합계는 1,926,379,042, 숫자 행 합계는 1,925,782,950이다. 이 수치는 중복 제거한 물리 관측 수·QC 승인 수·모델 학습 창 수가 아니다.

현대 4개 source의 196개 항목·2,105개 채널과 별도 과거 정산 source의 22개 항목·22개 채널을 구분한다. `78`과 `DT_0001`, 과거 `WTP`와 현대 `WATER_TEMP`를 임의로 같은 식별자로 합치지 않는다. inventory SHA는 `26b699753a4baf5a9e5940c732f89b7e0570bea4ecc6cb0275b6090ee63849ae`다.

범위는 `MANIFEST_RECONCILED_PARQUET_CATALOG`다. 기존 raw historical wide SQL export 전체가 이 목록으로 정산된 것은 아니다. 70개 과거 조위 코드/17개 준비 entity와 연결한 [47번 연구](47_ALL_STATION_LONG_TERM_FORECAST.md)를 별도 유지하며, legacy 다변량 snapshot 미물질화·원천/센서 bridge 미승인 사유를 추가 source scope로 기록했다. 원천 목록은 2000-01~2026-09를 포함하므로 공식 실험 기간과 구분한다.

의미 감사는 전체 218개 코드를 남기고 scalar 개발 후보 107개, 그 외 방향·장비·자세·GNSS·적산·운량/운고·미확정 코드 111개를 분류했다. scalar 후보 채널은 1,579개다. 이는 원문 수치와 기간·공통 창 검증을 통과한 학습 완료 수가 아니다. 실제 실행 계획은 전체 2,127채널을 보존하며 **비scalar 548 + TRAIN 월 부족 263 + Validation 월 부족 56 + TEST 월 부족 29 = 896개 사전 차단**, **1,231개 실제 입력 검증 대기**로 동결했다. 잠재 학습 후보는 1,231×20=24,620개다.

## 시간 분할과 자료형

성능 확인·실제 학습 전에 아래 원문 시계의 반개구간을 동결했다.

| 구간 | 시간창 | 실제 추가 조건 |
|---|---|---|
| TRAIN | `[2023-01-01,2025-01-01)` | 실제 유효월 최소 12개. source 2024 시작이면 실제 12개월이며 2년으로 표시하지 않음 |
| Validation | `[2025-01-01,2026-01-01)` | 12개 유효월, 후보·설정 선정에만 사용 |
| TEST | `[2026-01-01,2026-07-01)` | 6개 완전월, 동결 선정 후 평가 |
| 별도 진단 범위 | `[2026-07-01,2026-07-10)` | 이전 raw lab의 학습·검증·TEST 노출 가능성이 있어 이번 공식 선정·TEST 점수에서 제외 |

최초 초안의 7월 9일 종료 창은 새 학습 0건 시점에 위 공식 TEST로 수정하고 이력을 보존했다. 이전 실험을 포함한 완전한 미사용 이력을 증명한 것은 아니므로 `RETROSPECTIVE_REVALIDATION_NO_UNSEEN_DATA_CLAIM`을 기록한다. 이번 TEST는 1~6월의 6개월이며 연중 12개월 또는 태풍·극한사건 일반화를 검증했다고 표시하지 않는다.

단기 트랙은 조위 10년 연구와 별도다. **24시간 Lookback, 1·6·24시간 endpoint, 6시간 간격 origin**을 고정한다. 분할마다 모든 지평의 실제 목표시각과 24개 과거 시간 빈을 확보한 같은 origin만 모든 모델에 사용한다. TRAIN 목표가 Validation으로 넘어가지 않도록 purge하고, Validation·TEST도 origin과 모든 target이 해당 시간창 안에 있어야 한다. 미래 실측값을 중간 입력으로 사용하지 않는다.

원문 초 오프셋을 반올림하지 않는다. 같은 `[h,h+1h)`의 완료 시간 평균을 `h+1h` 라벨로 사용한다. TRAIN 원문 시계에서만 최빈 관측 간격을 산출하고 한 시간의 예상 수 대비 50% 이상의 고유 유한값을 요구한다. 이는 공학적 준비 기준이며 공식 QC/수집률 기준이 아니다. 동일 clock의 같은 유한값은 중복 제거하고 서로 다른 값이 충돌하면 그 시간 빈 전체를 제외한다. 결측을 보간·전방 채움하지 않는다. 원문 QC literal·NULL·빈 문자열과 알 수 없는 유한 sentinel을 보존한다.

월별 유효 coverage는 hour-end 라벨의 원래 빈 시작월에 정산한다. 모델의 시간 인과성에는 완료 시각을 사용한다. 결측 때문에 시간 빈을 압축해 24시간 입력을 48시간으로 바꾸지 않는다. 한 달의 유효 시간 비율 0.5와 구간별 최소 origin 수를 고정하며 부족 사유를 기록한다. selector 동결 전에 TEST 정답·성능을 학습기에 전달하지 않는다.

원천·항목·수심·시계를 보존한다. 방향은 원주 특성, 유속 벡터는 성분·각도/좌표 기준, 수층 자료는 수심 대응, HF 공간장은 격자·geometry가 필요하다. 위치/장비 보조값이나 미확정 코드는 목록과 사유를 유지하고 해양 scalar 관측으로 임의 변환하지 않는다. 이 자료 조건으로 충분히 학습할 수 없는 항목은 구체적인 차단 사유를 기록한다.

수심이 있는 scalar 채널은 정확한 depth tuple별로 비교하며 전체 수직 프로파일 예측과 구분한다. `CURRENT_V_SPEED`를 이름만으로 V 성분으로 해석하거나 유속·유향을 승인 없이 물리 U/V로 변환하지 않는다. `ELECT_CONDUCT`는 SQL 참조에서 DT/TW/HB의 `ms/cm`와 KG의 `ms/m` 표기가 달랐다. source를 섞어 단위를 환산하거나 같은 물리 단위의 pooling으로 처리하지 않는다.

현재 원문 시각은 관측 clock이다. 수신/수정 이력의 available-at, 실제 센서 연속성·단위/배율·기준면·QC 정답은 별도 근거가 필요하다. 결과는 원문 숫자의 사후 개발 비교이며 실시간 운영 backtest·QC 정상성·물리 원천 승인으로 승격하지 않는다.

## 모델과 실행·저장

기존 공통 `PredictionAdapter` 18계열을 재사용한다: Persistence, Seasonal Naive, Moving Average, Harmonic, Ridge, Random Forest, HistGradientBoosting, XGBoost, LightGBM, LSTM, GRU, TCN, PatchTST, CNN-LSTM, ARIMA, SARIMAX, TFT, iTransformer. Ridge alpha 0.1·1·10을 펼쳐 채널당 20설정이다. 하나의 seed와 사전 고정한 설정 범위의 비교이며 모든 가능한 구조·하이퍼파라미터를 탐색한 전역 최적 결과로 해석하지 않는다.

구현의 출처·이식 편차는 [45번](45_PREDICTION_EXTENSION_IMPLEMENTATION.md)을 따른다. TFT는 원저자 근거의 PyTorch point/sparse-horizon adaptation이다. iTransformer는 원저자 핵심 구현을 보존했지만 이 트랙의 D=1 입력에서는 변수 token도 하나여서 다변량·공간 관계 분석 효과를 검증하지 않는다.

신경망은 `SEASONAL_STUDY_V1`, CPU 학습 1스레드, 최소 15·최대 300 Epoch, Validation patience 10을 사용한다. 기존 100 Epoch 초안은 실제 fit·plan 0건 시점에 300으로 바꾸고 superseded 영수증을 보존했다. MAX_EPOCHS는 충분 수렴으로 표시하지 않는다. 모델별 실제 설정·Epoch·best loss·정지 원인·라이브러리/라이선스·시간·원천/분할·artifact SHA를 기록한다. 이 트랙은 **정확한 한 채널의 단변량**이며 다변량·다중 관측소 통합 학습 완료로 표시하지 않는다.

실제 환경은 Python 3.14.2, NumPy 2.4.6, scikit-learn 1.8.0, PyTorch 2.12.0, XGBoost 3.4.1, LightGBM 4.7.0, statsmodels 0.15.0, DuckDB 1.5.6이다. [공개 환경·라이선스·원 구현 참조·수치 소스 SHA](48_ALL_OBSERVATION_ENVIRONMENT.json)는 실제 동결 `environment.json`에서 필요한 필드만 추출했다. 가용 Adapter 목록과 채널별 학습 성공을 구분한다. 재생 시 과학 라이브러리와 원천/프로토콜/모델 파일을 함께 일치시켜야 하며 임의의 새 환경에서 bitwise 재현을 보장하지 않는다.

모든 후보가 성공 또는 명시적 실패/차단 상태로 닫힌 후 Validation MAE로 전체 지평과 지평별 후보를 선정하고 immutable selector를 저장한다. 이후에만 TEST 값을 로드하고 같은 모델과 같은 TEST population으로 평가한다. 실패 후보를 숨기거나 TEST로 모델을 다시 선정하지 않는다. 실제 파일과 모델 재로드 예측을 검증한 체크포인트를 재사용하며 완료한 채널과 미완료·입력 차단을 구분한다.

초기 대표는 사전 가용성 기준의 수온·염분 `GD_OBS_ST_MONTHLY/DT_0001`과 유속 `GD_OBS_BU/TW_0075`다. `TW_0062`는 TRAIN 최빈 60초 정책에서 중간 관측 간격 변화로 유효월이 부족해 제외 사유를 보존했다. 5분 원천 TW_0075 선택은 모델 성능 0건 시점의 변경이며, TW_0062는 전체 큐에 계속 남는다. 기간·임계값을 모델 성능에 맞추어 완화하지 않았다.

입력 계보는 원문 파일 SHA, exact source/station/item/grain/native 시간 빈과 row locator 조건, sampling 정책·dataset SHA를 압축 JSON manifest로 보존한다. source별 첫 관측/변경 때 전체 파일 SHA를 확인하고 동일 path/mtime/size/expectedSHA의 process-local cache만 재사용한다. 5천 개 이상의 파일을 순회할 때 cache thrash를 피하도록 한 I/O 최적화는 실제 수온·염분 52,485개 시간평균 수치를 바꾸지 않았다. 원래 조위 연구의 동결된 6개 kernel도 변경하지 않았다.

## 화면과 API

`/forecasting?workspace=all-observations&campaign=abench-cfd91632443e8f568bea44c9`에서 전체 항목·원천·관측소 필터, 자료형·기간·차단 사유, 실제 학습/TEST 완료 수, 모델별 실측·예측·잔차와 성능표를 제공한다. 기본 그래프는 학습 완료한 계열마다 하나씩 선택하고 Ridge alpha=1을 표시한다. 20설정 중 추가 설정도 최대 30개까지 선택할 수 있다. 기본 표시를 실제 선정으로 혼동하지 않는다.

모델별 실제 학습 조건·시간·Epoch·정지 이유, 학습 중 최근 Validation loss, 실제 train/val/test 창 수와 기간을 확인한다. 그래프의 지표는 표시 페이지가 아닌 동결된 전체 split 모집단에서 계산한다. CSV/JSON은 source·station·item·grain·기간·지평과 protocol/snapshot/report/comparison SHA를 보존한다. 다른 관측소·목표시각·분할 기간·선정 모델이 섞인 응답은 거부하며 미실행 곡선·0점 대체를 만들지 않는다.

| 메서드·경로 (`/api/prediction-lab` prefix) | 동작 |
|---|---|
| `GET /all-observations/context` | 사전 생성 inventory와 목적별 필요 근거·실제 Adapter 상태. 원문 조회/학습/쓰기 없음 |
| `GET /all-observations/campaigns` | 실제 비교 실행 목록 |
| `GET /all-observations/campaigns/{campaign_id}` | 전체 채널 처리 상태·실제 후보·분할·선정 근거 |
| `POST /sessions/{lab_id}/all-observations/{campaign_id}/channels/{job_id}/compare` | 전용 세션 header, 보고서/Validation snapshot SHA, 설정 키 최대 30개, 1/6/24h와 VAL/TEST, 최대 2,000행 |

실험은 명시 활성화한 loopback 개발 환경으로 한정한다. 운영 Authorization/Cookie와 URL token을 거부하고 자체 capability는 메모리에서만 사용한다. API는 원문 경로·모델 가중치·인증정보를 공개하지 않고 조회로 새 모델을 학습시키거나 운영 승인·Registry·Final QC를 쓰지 않는다. inventory HTTP는 모든 채널·월 목록·항목 의미 근거를 제공하며 중복 월별 row-count/채널별 SQL 근거만 생략한 명시적 projection이다. 전체 원본 inventory는 그대로 보존한다.

## 벡터 평가 보완

기존 `typed_adapters`의 벡터 `bias`는 평균 error norm의 legacy 수치였다. 이번 호환 보완은 이 값을 유지하면서 `bias_definition`·의미 판본·legacy 필드를 명시하고 **signed u_bias/v_bias, mean_vector_error_norm, vector_bias_norm**를 구분했다. 예를 들어 상쇄되는 U 오차 +1/-1의 synthetic fixture는 성분 편향 0과 평균 norm 1을 구분한다. 기존 MAE/RMSE·모델 선정·저장 결과를 소급 변경하지 않았다. 이 보완을 실제 U/V 원천 모델 학습 완료로 해석하지 않는다.

## 문서와 GitHub 반영 원칙

[AGENTS.md](../AGENTS.md)에 전체 관측 목록·공정 비교·독립 검증·현행 문서·검증된 변경의 커밋/push 원칙을 기록했다. 실제 장시간 실험은 로컬 영수증과 화면 상태로 계속 보존하고, 검증된 변경 단위에서 실행 문서·기계 판독 집계·현행 안내를 함께 반영한다. 원문 행·모델 가중치·capability·인증정보를 Git에 포함하지 않는다.

## 실행 결과와 남은 작업

공통 자료층·실행기·UI/API를 구현했고 전체 2,127채널 요청을 등록했다. source 준비에서 수온 26,263·염분 26,222·유속 17,455개 TRAIN/Validation 시간평균을 확보했다. 독립 검증은 69,940개 행의 시각·row/source/grain·threshold·정책/packet/asset SHA를 전수 확인하고 원문 17파일 fresh SHA·24시간/930원문 행의 평균을 다시 계산해 **514,980개 검사**를 통과했다. 검사 수와 데이터 건수를 합산하지 않는다. 이 단계에서 TEST 값을 열지 않았다.

### 첫 3채널의 실제 학습·TEST 검증 체크포인트

아래는 2026-12-09에 독립 재현까지 마친 **3채널·18계열·채널당 20설정, 총 60개 저장 모델**의 결과다. TRAIN/Validation/TEST 창 수는 수온 2,875/1,444/720, 염분 2,861/1,432/720, 유속 1,404/1,428/695다. 실제 TRAIN 유효월은 수온·염분 24개월, 유속 12개월이다. 요청 TRAIN 시작창이 같아도 유속이 실제 2년 학습한 것은 아니다.

모델은 Validation MAE로 선정했으며 아래 지표는 선정을 고정한 **2026년 1~6월 TEST**다. 물리 단위·배율 승인이 아직 없으므로 모두 원문 숫자 척도이며 °C·psu·m/s로 단정하지 않는다. 다른 항목의 RMSE를 같은 척도로 합쳐 순위를 만들지 않는다.

| 항목·원천/관측소 | 지평 | Validation 선정 모델 | TEST MAE | TEST RMSE | Bias | R² | Persistence 대비 RMSE Skill |
|---|---:|---|---:|---:|---:|---:|---:|
| 수온 · GD_OBS_ST_MONTHLY/DT_0001 | 1h | PatchTST | 0.054985 | 0.070043 | -0.008780 | 0.999903 | 9.99% |
| 수온 · 같은 채널 | 6h | iTransformer | 0.106992 | 0.137110 | -0.031518 | 0.999630 | 24.40% |
| 수온 · 같은 채널 | 24h | iTransformer | 0.156688 | 0.195568 | -0.056348 | 0.999257 | 15.04% |
| 염분 · GD_OBS_ST_MONTHLY/DT_0001 | 1h | Persistence | 0.049012 | 0.081628 | 0.010186 | 0.970736 | 0.00% |
| 염분 · 같은 채널 | 6h | iTransformer | 0.107341 | 0.283300 | -0.016817 | 0.623070 | 11.35% |
| 염분 · 같은 채널 | 24h | GRU | 0.131182 | 0.436871 | -0.015190 | 0.117364 | 1.51% |
| 유속 · GD_OBS_BU/TW_0075 | 1h | CNN-LSTM | 3.891354 | 6.723688 | -0.624889 | 0.613125 | 29.68% |
| 유속 · 같은 채널 | 6h | Ridge alpha=1 | 5.581274 | 8.863574 | -0.202592 | 0.360978 | 30.29% |
| 유속 · 같은 채널 | 24h | LSTM | 5.633552 | 9.061631 | -0.619744 | 0.355626 | 25.14% |

염분 24h는 개선 1.51%·R² 0.117로, 실용 성능 충족으로 판단하지 않는다. 수온 LSTM·GRU·TCN·CNN-LSTM은 300 Epoch 상한으로 수렴 미확인이다. 다른 NN의 patience 종료도 한 seed·현재 설정의 정지 조건 충족이며 전역 최적화 증명이 아니다. 같은 TEST의 다른 후보가 더 좋아도 모델을 다시 고르지 않는다.

모든 후보·정밀 지표는 [지평별 180행 CSV](48_ALL_OBSERVATION_MODEL_METRICS.csv), [월별 1,080행 CSV](48_ALL_OBSERVATION_MONTHLY_METRICS.csv), [218개 항목 목록](48_ALL_OBSERVATION_ITEM_INVENTORY.csv), [진행·근거 SHA JSON](48_ALL_OBSERVATION_MODEL_PROGRESS.json)에 남긴다. 월은 **목표시각의 달**이며 같은 채널·지평·월의 공통 표본을 사용하고 월별 TEST 재선정은 하지 않는다. 이후 검증 완료 채널이 추가되면 CSV와 JSON은 증가하며 이 표는 최초 3채널의 날짜 있는 체크포인트로 유지한다.

### 독립 검증과 회귀

60개 artifact를 VAL·TEST에서 총 **120회 fresh reload**하고 저장 예측과 차이 0.0을 확인했다. 채널별 333,756/332,036/233,960개 수치 검사, NN 21개의 실제 best Validation objective 재생, TEST 원문 27시간·1,188행 복원을 통과했다. `independent-final-three-channel-verification.json` 등 영수증의 정확한 SHA는 진행 JSON에 보존한다.

실제 HTTP/React DOM에서 3채널×3지평×18계열, 두 SVG의 모든 좌표·결측 분리·전체 지표·Validation 선정 표시·CSV/JSON 18개와 SHA를 대조했다. 채널별 웹 검사 357,560/357,559/345,178개를 통과했다. **DOM·수치 검증이며 픽셀/스크린샷 비교는 수행하지 못했다.** 목록 218항목·2,127채널과 다운로드 계보도 대조했다.

조회 시 압축 NPZ를 각 행마다 다시 푸는 문제는 별도 읽기 helper에서 배열을 한 번 로드하도록 보완했다. 기존 실제 3지평 응답 bytes/SHA가 일치했고 순수 조회는 약 0.37~0.45초였다. 수치 실행기·가중치·분할·선정·기존 조위 kernel의 해시는 유지했다.

전체 backend 회귀는 **1,650 passed/1 skipped**, frontend는 **239 passed**, build PASS, lint 오류 0·기존 경고 2였다. Windows symlink 권한 1건은 skip이다. 이후 추가한 조회·게시 모듈은 관련 회귀로 검사하며 최종 실행 로그 SHA를 검증 집계에 기록한다. 합성 단위시험과 실제 학습 검증을 구분한다.

추가 관련 backend 회귀 **100건**도 통과했다. 별도 출판 검증자는 NumPy의 집계 구현을 그대로 재사용하지 않고 Python `math.fsum`으로 전체 180행과 월별 1,080행을 전수 복원했다. 712,689개 검사·최대 절대차 1.819e-12로 통과했고 목표 월의 공통 모집단·월별→전체 재합성·Validation 선정 표시·실제 TRAIN 경계·공개 원문/가중치/경로/token 부재를 확인했다. 영수증은 `independent-publication-math-verification.json`이다. 관련 100건은 위 전체 회귀와 겹치는 항목이 있으므로 두 수를 합산하지 않는다.

### 전체 큐의 지속 실행과 미완료

`abench-cfd91632443e8f568bea44c9`의 무제한 worker는 완료 모델을 보존하며 전체 2,127채널을 순회한다. 신규 기압 채널의 실제 학습·TEST 완료도 확인했다. 계획 당시 차단 896개 이후 실제 입력 검증에서 추가 차단이 발생할 수 있다. 최신 완료·차단·검토 대기 수는 진행 JSON의 시점을 따른다. **TEST 계산 완료와 독립 검증 완료는 별도이며 검토 대기의 점수는 공개 CSV에 넣지 않는다.**

게시 CLI는 immutable 보고서·선정본·분할 snapshot·artifact와 cached 상태/지표의 일치를 확인하고 독립 영수증이 있는 파생 지표만 게시한다. 영수증 불일치는 오류, 누락은 검토 대기다. 원문 행·가중치·세션 token은 GitHub에 올리지 않는다.

전체 큐의 월별 CSV는 추정 203 MiB로 커질 수 있어 파일당 **최대 10,000행**으로 분할한다. 진행 JSON의 `metrics_files`·`monthly_metrics_files`가 현재 파일명·행 수·정확한 SHA 목록이다. 한 파일이면 위 기본 CSV를 사용하고, 여러 파일이면 `_0001.csv` 같은 번호를 붙이며 `metrics_csv`/`monthly_metrics_csv` 단일 링크는 null이다. 목록에 없는 이전 파일은 과거 체크포인트로만 보존하고 현재 모집단에 합치지 않는다. CSV는 LF로 기록해 Git의 줄바꿈 정규화 후에도 게시 SHA가 유지된다. GitHub 파일 크기 제한 안에서 모든 모델의 집계 지표를 보존한다.

전체 채널 학습 완료, 방향/벡터/공간장/프로파일의 승인 입력, 과거 wide SQL snapshot, 다변량/통합 비교, 이상탐지·QC 독립 정답, 연중·극한사건 검증, 운영 수용·배포가 남아 있다. 조위 10년 이상/7·14·30일 비교도 [47](47_ALL_STATION_LONG_TERM_FORECAST.md)의 별도 동결 실행으로 계속 관리한다. 이 단기 트랙의 대표 3채널을 전체 최적 운영 모델 완료로 해석하지 않는다.

## 지속 검증·문서·GitHub 실행 체크포인트

게시 시점 **2026-12-09T11:52:37.354667+00:00**에 TEST 완료 후 독립 검증을 통과한 채널은 **9개·180설정·360회 fresh reload**다. 공개 지표는 지평별 540행·월별 3,240행이다. 수온·염분·유속에 더해 기압·기온·전기전도도·파고/주기의 후속 채널을 포함한다. 위 첫 3채널 표는 최초 체크포인트이며, 이후 채널별 선정 모델·학습 조건·지표는 현재 CSV manifest와 진행 JSON을 따른다. 이 시점의 전체 처리 현황은 TEST 완료 10개·차단 908개·실제 성공 설정 218개이며 동결 계획 전체는 계속 실행 중이다.

`verify_observation_model_reports.py`는 완료 TEST만 열고 보고서·계획·분할·selector·입력/정답 membership·전체 eligible origin·TRAIN-only scaler·저장 artifact·best Validation checkpoint·VAL/TEST 재추론과 지표를 검증한다. 미완료 TEST는 열지 않고 기존 영수증도 현재 의존 SHA에 다시 결합한다. 새 영수증/실패 진단은 repo 밖에 원자 기록한다. **같은 동결 Adapter loader를 사용하므로 독립 추론 구현 검증은 아니며**, 원문 Parquet 평균을 매번 다시 적산하지 않는다. 최초 3채널의 별도 원문 복원 검증과 후속 채널의 lineage/hash 검증 범위를 구분한다. 재추론은 CPU float32 차이를 기록하며 rtol/atol 1e-6 이내를 요구한다.

`observe_observation_campaign.py`는 지정 worker의 PID·시작시각·명령/계획을 확인하고 새 완료 채널마다 verifier → publisher → 공개 집계 파일만 커밋/push한다. `--push`는 명시 옵션이며 지정 remote `ocean-ai`의 `HEAD:main`에 non-force로 반영하고 원격 SHA를 확인한다. 파일 manifest의 이름·행 수·SHA, commit의 경로·blob·parent까지 검증한다. OS-held lease로 두 observer의 동시 게시를 막는다. 다른 staged/dirty 파일·HEAD/원격 변경·인증/검증 오류가 생기면 게시를 멈추고 원인을 기록하며 학습 worker는 조작하지 않는다.

총괄 최종 관련 회귀 **68 passed**(verifier 17 + observer 33 + publisher 18), 별도 원격 무쓰기 실제 dry-run 9채널/540·3,240행, 동일 HEAD·index·원래 문서·학습 환경/PID 유지까지 확인했다. 동시 새 TEST 완료를 append로 허용하는 최종 제어 보완은 추가 회귀에 포함했다. dry-run의 이전 코드 판본과 최종 코드의 회귀 증거는 구분 보존한다. 후속 5채널×3지평×20모델의 실제 HTTP 값·전체 지표도 4,800개 독립 검사를 통과했다. [검증 집계](48_ALL_OBSERVATION_VERIFICATION.json)를 함께 확인한다.

기본 backend 작업 디렉터리에서 실행하는 CLI는 다음과 같다. 실행 중인 동일 캠페인 worker는 중복 실행하지 않는다.

```powershell
python -m app.scripts.verify_observation_model_reports --campaign abench-cfd91632443e8f568bea44c9 --max-jobs 1
python -m app.scripts.publish_observation_model_reports --campaign-id abench-cfd91632443e8f568bea44c9
```

observer는 이와 별도로 `--campaign-id`, `--worker-pid`, `--worker-create-time`, `--repo`, `--interval-seconds`와 선택 `--push`를 요구한다. 해당 실행의 실제 영수증에서 현재 PID/birth를 확인한다. `--once --dry-run`은 문서·Git 무쓰기 점검이다. 제어 상태는 로컬 캠페인 디렉터리의 `observer/state.json`에 보존한다. PC/worker 중단 또는 게시 오류 후에는 실제 상태·코드/원격 기준을 확인하고 재개하며 완료로 표시하지 않는다.
