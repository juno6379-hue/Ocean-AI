# 49. 다변량·통합·방향·벡터·관측소 그래프 비교

요청·설계 기준일: 2026-12-09. 다변량과 다중 관측소 통합 학습, 방향·벡터·공간 모델을 실제 원천으로 비교하고 입력 차단을 보완하며, 총괄이 최종 검증·문서화·GitHub 반영을 수행한다. 이 문서는 설계·구현·실제 실행·운영 승인을 각각 구분하고 실행 증빙이 확보될 때 결과를 추가한다.

## 역할과 기존 실행 보존

| 담당 | 소유 범위 | 검증 목표 |
|---|---|---|
| 자료 에이전트 A | `fusion_dataset.py`, 준비 CLI·자료 시험 | 정확한 원천/코드/수심의 공통 시각, 방향·속도 결합, 좌표 근거, 준비조건 전수 분류와 실제 패킷 |
| 실행 에이전트 B | `fusion_benchmark.py`, 실행 CLI·실행 시험 | LOCAL/POOLED·단/다변량·여러 seed, TRAIN-only 적합, Validation 선정 동결 후 TEST, 모델·예측·해시·재개 |
| 모델·검증 에이전트 C | `app/ml/fusion/`·모델 시험·교차 검토 | 순환각·벡터 평가, 실제 좌표 그래프와 GNN/STGCN·NoGraph 대조, 저장/재로드·gradient·누출 검증 |
| 총괄 | 불확실성 분석, API/UI, 통합 검증·문서·Git | 실제 입력·예측/지표/신뢰구간 재현, 운영 격리·회귀, 검증된 산출물만 공개 |

[47번 장기 조위](47_ALL_STATION_LONG_TERM_FORECAST.md)와 [48번 전체 항목 단변량](48_ALL_OBSERVATION_MODEL_SEARCH.md)의 학습 worker·동결 수치 코드를 보존한다. 신규 모델은 기존 `app/ml/*.py`를 변경하지 않고 별도 하위 package에 구현한다. 개발 중 자동 Git writer의 충돌을 방지하기 위해 게시 observer만 인계했으며 학습 프로세스는 계속 실행한다. 인계·재개는 repo 밖 실행 영수증으로 추적한다.

## 입력과 공정 비교

새 단기 트랙의 요청 TRAIN은 `[2023-01-01,2025-01-01)`, Validation은 2025년, TEST는 `[2026-01-01,2026-07-01)`이다. 실제 TRAIN 유효월 최소 12개, Validation 12개월·TEST 6개월을 요구하고 실제 확보 기간·공통 창 수를 따로 기록한다. 이는 47번의 10년 이상·7/14/30일 트랙과 별도다. 짧은 원천을 10년 학습으로 표시하지 않는다.

입력은 완료된 native 시간 빈으로 집계하고 초기 비교는 24시간 Lookback, 정확한 1/6/24h 목표, 6시간 origin 간격을 사용한다. 결측 보간 없이 TRAIN 원문 cadence와 고정 coverage 정책을 적용한다. 최대 공변량 집합에 대한 공통 mask를 고정하여 LOCAL/POOLED, UNIVARIATE/MULTIVARIATE와 그래프 유무가 같은 origin/target/정답에서 비교되게 한다. 미래 이웃 관측값을 입력으로 사용하지 않는다.

패킷은 `x[origin,node,lookback,feature]`, `y[origin,node,horizon,target_component]`와 원문 origin/target, pair ID, source·station·grain·단위/clock 근거·파일/행 계보·좌표 근거를 보존한다. TEST 성능을 보기 전에 원천 SHA·공통 mask 알고리즘·분할·지평을 동결한다. TRAIN/VAL만 먼저 물질화하고 모든 후보 종료·Validation selector SHA 확인 후 TEST를 처음 조회하여 같은 고정 알고리즘으로 membership을 한 번 만든다. TEST 가용성 확인과 TEST 값/성능 사용은 구분한다.

## 자료형과 모델의 의미

- SCALAR: 수온·염분·조위 등 정확한 원천 수치와 기압·풍속·풍향 등의 과거 공변량. 수치 단위·배율이 미승인이면 원문 숫자 척도의 개발 비교로 유지한다.
- CIRCULAR: 방향을 `[sin(theta),cos(theta)]`로 표현한다. 각도 hour mean은 순환 평균을 쓰고 오차는 `[-180,180)` wrapped degree로 계산한다. 방향에 일반 선형 R²를 적용하지 않는다.
- VECTOR: 같은 원천 시각의 속도·방향에 명시한 `[speed*sin(theta),speed*cos(theta)]`를 적용한 조건부 숫자 성분이다. 원천의 degrees 참조 근거와 현재 채널에 대한 해석 가정을 함께 기록한다. 진북/자북·from/to·실제 동/북 성분 승인으로 확대하지 않는다. signed 성분 편향, 평균 오차 norm, 편향 벡터 norm을 구분한다.
- GRAPH: 실제 코드와 대응하는 보유 좌표로 고정 kNN/거리 가중 그래프를 만들고 TemporalGNN/STGCN과 동일 temporal 구조의 NoGraph를 대조한다. 지점 네트워크 예측이며 해수의 수로 연결·해저지형 또는 연속 공간장의 물리 모형으로 해석하지 않는다.

실제 격자/geometry가 없는 자료를 임의의 ConvLSTM 격자로 재배열하지 않는다. 그 범위는 구체적인 원천·구현 차단 사유로 남긴다. 관측소 코드의 단순 개수를 물리적으로 독립된 센서 수로 해석하지 않는다.

## 학습·선정·신뢰도

초기 실행은 사전 고정한 3개 seed `20261209/20261210/20261211`을 사용한다. 신경망은 CPU 1스레드, 최소 30·최대 300 Epoch·Validation patience 20으로 비교하고 실제 epoch/best/정지 이유를 저장한다. 상한 도달은 수렴 미확인이다. 전처리·scaler는 TRAIN만 사용한다. 후보 group의 seed 평균 Validation 오차로 선정하며 가장 좋은 TEST seed를 고르지 않는다. 선택을 동결한 뒤 사전에 정한 후보 모두를 TEST에서 평가한다.

`fusion_reliability.py`는 모델과 Persistence를 **같은 origin 블록으로 함께 재표집**하고 블록 안의 모든 관측소와 고정 seed를 유지한다. 주 분석은 7일 native 달력 블록, 민감도 분석은 3/14일, 2,000회·seed 20261209·점별 95% percentile 구간이다. 최소 비어 있지 않은 블록 8개를 요구한다. 공백을 시간순으로 압축하지 않는다. 기본 통계는 동일 관측소 코드 가중 Macro RMSE와 고정 학습 seed의 평균이며, 평균 예측 ensemble의 RMSE와 구분한다. Micro와 관측소별 성능도 함께 제공한다.

시간 의존을 고려한 블록 재표집은 [scores 공식 구현 설명](https://scores.readthedocs.io/en/stable/tutorials/Block_Bootstrapping.html)과 [Gilleland의 예보 비교 연구](https://doi.org/10.1175/JTECH-D-20-0069.1)를 참고했다. 3/7/14일 선택은 이 실험의 고정 공학 정책이며 의존 구조 전체를 보장하는 정답값이 아니다. 현재 구간·고정 모델에 조건부인 **점별 신뢰구간**이고 다중 비교 전체의 오류율 통제나 예측의 정답 확률을 주장하지 않는다. 후보 전체의 구간은 탐색적 비교이며 이를 사용해 같은 TEST에서 모델을 재선정하지 않는다.

모델별·관측소별·목표 월/계절별·예측시간별 MAE/RMSE/Bias/Skill과 seed 간 변동을 제공한다. 원형각·벡터의 지표 정의를 분리한다. 세 seed의 표준편차는 관측된 학습 변동이며 전체 seed 모집단의 잘 보정된 불확실성 구간으로 확대하지 않는다. TEST 1~6월이 연중·극한사건·미관측 관측소 성능 전체를 대표한다고 표시하지 않는다.

## 입력 차단 보완 원칙

자료층은 기존 차단을 원천 탐색/연결 미완료, 기간·유효월 부족, 관측항목 의미·변환 근거 부족, 지원 자료형, 공통 origin 부족으로 구분한다. 현대 Parquet이 존재하는데 장기 조위 reader에 연결되지 않은 코드를 전역 자료 부재로 분류하지 않는다. 단변량 10년을 만족하는 코드와 기상 결합까지 만족하는 코드를 분리하고, 별도 프로토콜의 준비 완료를 이전 동결 실험의 완료로 소급 변경하지 않는다. 데이터를 생성하거나 기간을 늘려 부족 조건을 통과시키지 않는다.

## 실제 실행·검증 결과

기계 판독 기준은 [실행 집계](49_FUSION_MODEL_PROGRESS.json)이며 CSV 파일·행 수·SHA는 그 manifest를 따른다. 독립 검증이 끝나지 않은 TEST 점수는 게시하지 않는다. 원문 행·가중치·개인 환경·capability는 Git에 포함하지 않는다.

### 실제 입력과 보완

새 주 비교는 `GD_OBS_BU`의 정확한 코드 `TW_0075/TW_0089/TW_0090`을 사용한다. 수온·염분·유속의 세 SCALAR, 유향 CIRCULAR, 속도×방향 VECTOR의 **5개 실제 데이터셋**이다. 7개 native 항목에서 scalar5·각도 sin/cos4·동시 유속/유향 벡터2를 구성한11개 공통 입력 feature를 사용하며 각 TRAIN **1,267 origin**, Validation **1,314 origin**이다. 요청 TRAIN은 2023~2024년이지만 공동 자료의 실제 유효 TRAIN월은 **2024년 12개월**이다. 2023년을 실제 학습 자료로 세지 않는다. 목표별 입력 순서를 바꾸되 같은 native pair population을 사용한다. 초기3코드 조합은 2024년1월 공동 coverage 실패로 학습 전에 차단했고 이력을 보존했다.

| 입력조건 재대조 범위 | 개수 | 해석 |
|---|---:|---|
| 기존 10년 다변량 입력 준비 | 17 | 이전 동결 장기 실험을 계속하며 새 결과와 혼합하지 않음 |
| 10년 이상 조위 단독 입력 복구 | 8 | 별도 단일 노드 TRAIN/VAL 준비; 새 TEST·모델 학습 전 |
| 현대 수치 조위 보유·10년 기간 증명 미충족 | 32 | 짧은 자료를 10년으로 확대하지 않음 |
| 수치 조위 보유·legacy bridge 검토 필요 | 7 | 코드/센서/단위/기준면 연결 확인 필요 |
| 다른 관측항목만 현대 목록에서 발견 | 44 | 해당 항목의 별도 비교 가능성을 검토; 조위로 대체하지 않음 |
| 현재 정산한 현대 목록과 동일 코드 없음 | 217 | 조사한 manifest 목록 범위의 부재이며 전체 원천 부재 주장이 아님 |

합계325개 entity다. 새217과 이전 `SOURCE_NOT_FOUND`217은 **다른 집합**이다. 이전217 중204개는 현재도 동일 코드가 없고6개는 수치 조위·7개는 타 항목이 발견됐다. 기존 coverage46 중32개는 현대 조위,13개는 현대 목록에 없고1개는 타 항목이다. 원래 gate 상태는 소급 수정하지 않았다. 넓은 후보 설계168그룹(다변량 메타데이터 후보91·단변량만23·3노드 미달54)은 **준비/학습 결과가 아니다**.

복구8코드는 `DT_0006/DT_0010/DT_0019/DT_0025/DT_0027/DT_0034/DT_0035/DT_0067`이다. 실제 학습 정답월129~155개월, TRAIN합계28,303·VAL1,685 origin이며 168h 입력·7/14/30일 목표를 준비했다. 연간112개 cache와 전체 창·정답·membership을 독립 검증했고2017년 경계를 넘는8개 trailing float값을 제외했다. 이는 기존17노드 기상 결합 실험의 통과나 새8모델의 학습 완료가 아니다.

### 실제 모델 구성과 학습·선정 미사용 노드 대조

주 비교는 Persistence·Ridge(alpha0.1/1/10)·HistGradientBoosting·LSTM·GRU·iTransformer·TemporalGRU(NoGraph)·TemporalCNN_NoGraph·TemporalGNN·STGCN의 **10계열,44그룹×3seed=132설정/항목**, 총660설정이다. LOCAL은3개의 독립 artifact, POOLED는1개의 artifact를 적합하여 전체 성공시 총1,260개 저장 모델이다. 그래프 계열의 LOCAL은 적용 대상이 아니며 실패/생략으로 숨기지 않고 `not_applicable`에 남긴다.

새 TemporalGNN/STGCN은 PyTorch로 별도 작성한 공학 변형이다. STGCN은 원저자의 Chebyshev STGCN을 그대로 수치 재현했다는 주장이 아니며 temporal-graph-temporal 두 블록과1차 거리 message mixing을 사용한다. matching NoGraph를 통해 같은 temporal backbone에 GraphMix 블록을 포함한 모델 차이를 대조한다. GraphMix에는 이웃 메시지뿐 아니라 self-linear projection도 있으므로 블록 전체를 제거한 대조군은 총 파라미터 수가 다르다. 순수 spatial-edge만의 인과효과나 완전히 capacity를 맞춘 대조로 해석하지 않는다. [원 논문](https://www.ijcai.org/proceedings/2018/0505.pdf), [원저자 구현과 BSD-2-Clause](https://github.com/VeritasYin/STGCN_IJCAI-18), PyTorch BSD-3-Clause를 출처에 기록했고 원저자 소스를 복사하지 않았다. ConvLSTM은 검증된 정규 격자 입력이 없어 차단 상태다.

POOLED LSTM/GRU/iTransformer는 관측소 sample을 합쳐 적합한다. 이 자체가 관측소 간 공간 attention/message passing은 아니며 실제 노드 축 공간 결합은 TemporalGNN/STGCN이 수행한다. 방향 단변량은 한 원각도의sin/cos2성분이고 iTransformer의 두 feature token을 독립된 두 원관측항목으로 세지 않는다.

실제 재현 환경은 **Python3.14.2 / NumPy2.4.6 / scikit-learn1.8.0 / PyTorch2.12.0 / DuckDB1.5.6**·CPU1스레드/후보다. 환경·25개 소스 파일의 SHA를 fit 전 동결했다. 공통 protocol·개별 alpha·seed·신경망 실제 Epoch/best/정지 이유/시간은 모델 영수증에 저장하며300상한 도달을 수렴 완료로 바꾸지 않는다.

추가 **15 leave-one-station-out fold·90 Ridge 적합**을 주 TEST 개봉 전에 마쳤다. 매 fold에서 한 코드의 TRAIN/VAL은 적합·스케일링·모델 선정에 전달하지 않고 나머지2코드의 TRAIN과VAL만 쓴다. UNI/MULTI×alpha3을 나머지 관측소 VAL로 지평별 선정한다. TEST에서는 제외 관측소의 과거 입력만 받아 예측한다. 이는 Ridge의 unseen-from-fit/selection 성능이며 그래프의 unseen-node 일반화 성능으로 해석하지 않는다. 결정론적 Ridge에 가짜3seed 변동을 만들지 않는다. 15fold는3개 코드의 반복분할이며15개의 독립 관측소가 아니다. 공통 모집단은 전체 노드·공변량의 가용성 mask를 그대로 유지하므로 완전히 알려지지 않은 지리 위치나 새 자료 구축 절차의 외삽 성능으로 확대하지 않는다.

### 통합·독립 검증

- 원천 준비: 5개 TRAIN/VAL의 입력·정답·seasonal·시각·좌표를10,546,155개 검사로 검증했다. 별도 Parquet4파일의 freshSHA·원문756행/표본시간을 다시 집계했다. 모든 원문을 독립 재집계했다는 주장은 아니다.
- 장기 입력 복구: 7,284,673개 검사로112개 연간 cache SHA·실제 전체 창·기간·분할·정답을 확인했다. 과거 전체 약200GB 원문을 다시 해시한 검사는 아니며 기존 receipt+현재 stat와 cache freshSHA 범위다.
- 관측소 holdout pretest: 별도 NumPy centered normal-equation으로90모델 계수·TRAIN scaler·VAL 지표·선정85,212개 검사를 재산출, 최대 계수차3.056e-11이었다.
- 실제 Validation HTTP: 5항목×3노드×3지평45scope에서1,081,257개 검사로 고정 NPZ의 실측/예측·전체 지표를 독립 arithmetic과 대조했다. 염분 LSTM12설정/24artifact의 fresh reload·TRAIN-only scaler·실제 checkpoint objective도152,574개 검사를 통과했다.
- 전체 기존 회귀: backend **1,836passed /1skipped**, frontend **247passed**, build PASS. 후속 신규 verifier/holdout/publication 시험은 별도 최종 집계한다. lint는 신규 경고0·기존 경고2다.

실제 React DOM/SVG Validation QA는5profile·20개 compare POST·586,734검사를 통과했다. 필터/seed 변경·낡은 곡선 제거·2SVG 좌표·방향/벡터 투영·10개 CSV/JSON export와325코드 다운로드를 원 응답과 대조했다. TEST 미개봉 상태에서는 대기 상태를 정확히 표시했다.

실제 TEST 개봉·1,260 artifact fresh replay·신뢰구간·관측소 holdout 최종 평가와 UI 검증 결과는 완료 영수증에 맞춰 아래에 확정한다. 실제 픽셀 screenshot과 React DOM/SVG 수치 검증은 구분한다.


변경 소스·SHA·전체/추가 시험·비공개 증빙의 SHA는 [구현·검증 manifest](49_FUSION_IMPLEMENTATION_MANIFEST.json)에 기록한다. 백엔드 전체1,836건과 신규 fusion138건은 중복 시험이 있어 합산하지 않는다. [관측소별 입력조건 재대조 JSON](49_FUSION_INPUT_READINESS.json)은 원문 관측 행을 포함하지 않는다. Python 선택 모델 계층의 재현 설치는 [기존 고정 의존성](../ocean-ai-platform/backend/requirements-prediction-lab.txt)을 사용하고 개별 실행 환경 SHA와 대조한다.


모델 지표 CSV는 각 **실제 저장 후보·seed·관측소·예측시간**의 전체 TEST 지표다. `candidate_elapsed_seconds`는 적합·저장·fresh load·추론·Validation 평가를 포함한 후보 walltime이며 Epoch 학습시간이 아니다. `fit_call_seconds_sum`은 저장된 노드별 fit 시간의 합, `epoch_training_wall_seconds_sum`은 해당 기록이 모든 노드에 실제로 존재할 때만 합산하고 없으면 비운다. `unit/error_definition/bias_definition/metric_semantics_version`를 함께 읽는다. SCALAR는 미승인 원문 수치, CIRCULAR bias는 wrapped error의 circular mean, VECTOR generic signed bias는null이고`component_bias_json`은 숫자 X/Y 오차 평균이다. 혼합 자료형의 RMSE 숫자 자체로 서로 다른 항목을 순위화하지 않는다.


### 기존 실험과 TEST 자료 중복 감사

[이전 TEST 노출 감사](49_FUSION_PRIOR_TEST_EXPOSURE.json)는 이전48번 실험의 완료 report metadata와 새5manifest를 대조한다. `GD_OBS_BU/TW_0075/CURRENT_SPEED`의 같은 원천·코드·grain·2026년1~6월 기간은 이미 이전 scalar 개발 TEST에 사용됐다. 일부 기압 등 과거 입력 항목도 기존 개별 실험에서 같은 기간을 평가했다. 이 감사는 source/code/item/grain/기간 일치를 확인한 metadata 조사이며 새 TEST 값을 먼저 열거나 동일 eligible pair·집계값을 미리 산출하지 않았다.

각 새 모델의 TRAIN-only 적합, Validation-only 선정과 새 캠페인의 TEST 개봉 gate는 그대로 유지한다. **프로젝트 전체에서 한 번도 보지 않은 blind TEST라는 주장은 하지 않는다.** 같은 기간의 기존 개발 실험 결과가 있어 최종 성능·신뢰구간은 개발 비교의 조건부 증거로 해석한다. 새 시간대의 별도 prospective 평가·연중 검증은 남은 검증 요구다. 이전 worker가 계속 실행하므로 이 metadata 감사 시점 이후의 추가 중복도 최종 시점에 갱신한다. 화면은 `시간 분리 TEST`로 표시한다.


### 사전 고정한 직접 대조

Persistence 대비 개선과 다변량/통합/그래프 모델의 직접 차이를 구분한다. [TEST 전 대조 계획](49_FUSION_DIRECT_CONTRAST_PLAN.json)의 원본 byteSHA는 `7bea504edf53ffc4f2fdc3665288dd6fd99db97e93f65ca2935b17a9e4d729e9`이며5개 캠페인의 TEST·selector 미생성을 확인한 뒤 봉인했다. 각 항목의16대조는 Ridge alpha0.1/1/10의 LOCAL/POOLED 내 MULTI↔UNI6개, UNI/MULTI 내 POOLED↔LOCAL6개, 두 graph↔matching NoGraph의 UNI/MULTI4개다. 기준 그룹·후보 그룹·seed3개·원 캠페인/환경/데이터셋/SHA를 고정했고 TEST 결과로 대조를 골라 바꾸지 않는다.

각 대조에서 동일 origin 블록·전체 노드·고정seed를 함께 재표집해 기준RMSE−후보RMSE 및 `1−후보RMSE/기준RMSE`를 계산한다. 이 Skill의 기준은 해당 대조군이며 Persistence 고정이 아니다. 3노드+Macro×3지평×3블록민감도×16대조=**576행/항목,2,880행/5항목**이다. 7일 주 분석·3/14일 민감도·2,000회 점별95% 정책은 주 신뢰도와 같다. 통계 함수 자체는 동결 `paired_confidence`를 명시적으로 재사용하고, 별도 달력 bin/행렬/quantile oracle 및 direct-origin oracle가 독립 수치를 검증한다. GraphMix 전체 제거에 따른 capacity 차이는 그대로 남긴다.

화면의 `입력·통합·그래프 모델의 직접 비교`에서 목적·노드/Macro·1/6/24h·7/3/14일을 선택하고 기준 모델·후보 모델·RMSE·Skill·차이95% 구간·조건부 해석을 확인한다. 계산 전에는 대기이며0점으로 표시하지 않는다. GET `/api/prediction-lab/fusion/campaigns/{id}/contrasts`는 조회만 수행하고 report/selector/원예측/계획/source/result SHA가 달라지면 거부한다. 최종 직접 대조 CSV는 모델 재생 검증과 별도 CI/직접대조 독립 영수증이 모두 결합된 경우만 게시한다.

### 실행 연결

```mermaid
flowchart LR
  P[Parquet · DuckDB · 원천 계약 근거] --> D[typed 공통 시간·노드·feature 패킷]
  D --> TV[TRAIN·Validation 동결]
  TV --> M[LOCAL·POOLED · 단/다변량 · Graph/NoGraph]
  M --> S[고정3seed 평균 Validation 선정]
  S --> G[selector SHA · TEST release gate]
  G --> T[같은 고정 TEST 평가]
  T --> V[모든 artifact fresh replay · 독립 수치검증]
  T --> C[paired block CI · 사전16대조]
  C --> V
  V --> U[개발 API · 실측/예측/잔차 · CSV/JSON]
  V --> R[검증된 집계만 docs·GitHub 게시]
```

실제 승인·ModelRegistry·Champion/Challenger 운영 배포는 기존 운영 경로에서 별도 처리한다. 이 개발 실험은 운영 등록이나 원천 물리 승인을 쓰지 않는다. 추가 공간 격자/좌표계·물리 sensor 유효기간·원천 승인·새 prospective/연중 TEST, 넓은168개 메타데이터 후보의 실제 준비/학습, 복구8코드의 새모델 학습은 완료 결과에 포함하지 않는다.


직접 대조를 연결한 최종 관련 회귀는 **153passed**, 프런트엔드 전체는 **251passed**, 새 fusion UI는12passed이며 build PASS·신규 lint경고0이다. 최초138/247 시험과 중복이 있으므로 합산하지 않는다. 실제5캠페인의 TEST/selector가 모두 닫힌 상태에서 대조 계획·코드·sourceSHA·노출감사를 GitHub에 사전 등록하고, 학습 모델·기간·선정 기준은 변경하지 않았다.
