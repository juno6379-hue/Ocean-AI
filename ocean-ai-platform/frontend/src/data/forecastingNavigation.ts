/** Six model-research views share a single explicit observation context. */
export const forecastHubViews = [
  {id:'overview',label:'종합 현황',description:'자료와 실제 연구 진행 상태를 확인합니다.'},
  {id:'characteristics',label:'관측 특성 분석',description:'같은 시각에 연결된 관측값과 특성을 살펴봅니다.'},
  {id:'comparison',label:'모델 비교·평가',description:'같은 항목·평가 조건의 모델 성능을 비교합니다.'},
  {id:'training-period',label:'학습기간 분석',description:'실제 학습·검증·시험 기간과 표본을 확인합니다.'},
  {id:'selection',label:'최적 모델 선정',description:'Validation에서 동결한 조건별 선정 근거를 확인합니다.'},
  {id:'simulation',label:'예측 시뮬레이션',description:'저장 모델의 같은 목표시각 실측·예측·오차를 비교합니다.'},
] as const;
export type ForecastHubView = typeof forecastHubViews[number]['id'];
export const isForecastHubView=(value:unknown):value is ForecastHubView=>typeof value==='string'&&forecastHubViews.some(view=>view.id===value);
const contextKeys=['origin_mode','item','station','source','grain','grainKey','expansion','case','campaign','stage','node','horizon','split','models','component','as_of_day','as_of_time','from','to','date_from','date_to'] as const;
export function forecastHubHref(view:ForecastHubView,search:URLSearchParams=new URLSearchParams()){
  const next=new URLSearchParams();
  for(const key of contextKeys){const value=search.get(key);if(value!==null)next.set(key,value);}
  next.set('view',view);
  return '/forecasting?'+next.toString();
}
export function sourceExplorerHref(search:URLSearchParams=new URLSearchParams()){
  const next=new URLSearchParams();
  for(const key of ['item','station','source','as_of_day','as_of_time','from','to']){const value=search.get(key);if(value!==null)next.set(key,value);}
  next.set('view','source-explorer');
  return '/data-lake?'+next.toString();
}
