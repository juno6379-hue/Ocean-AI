import {useMemo} from 'react';
import {evidenceNumber,evidenceHistogram,finiteSummary,nativeMillis} from './ForecastingEvidenceValues';

export type EvidenceSeries={key:string;label:string;color:string;value:(row:any)=>number|null|undefined;dashed?:boolean};
export function EvidenceLinePlot({rows,series,label,unit,zero=false,timeKey='target_time'}:{rows:any[];series:EvidenceSeries[];label:string;unit?:string;zero?:boolean;timeKey?:string}){
 const chart=useMemo(()=>{
  const width=760,height=235,left=58,right=16,top=18,bottom=42;
  const values=rows.flatMap(r=>series.map(s=>s.value(r))).filter((v):v is number=>typeof v==='number'&&Number.isFinite(v));
  const times=rows.map(r=>nativeMillis(r[timeKey]));if(!values.length||times.some(t=>!Number.isFinite(t)))return null;
  let lo=Math.min(...values,zero?0:Infinity),hi=Math.max(...values,zero?0:-Infinity);const pad=(hi-lo||Math.abs(hi)*.1||1)*.12;lo-=pad;hi+=pad;
  const t0=Math.min(...times),t1=Math.max(...times),x=(t:number)=>left+(t-t0)/(t1-t0||1)*(width-left-right),y=(v:number)=>top+(hi-v)/(hi-lo)*(height-top-bottom);
  const paths=series.map(s=>{let previous:number|null=null,connected=false;const path=rows.map((r,i)=>{const v=s.value(r);if(v===null||v===undefined||!Number.isFinite(v)){connected=false;return '';}const join=connected&&previous!==null&&(timeKey!=='target_time'||times[i]-previous<=6*3600000);previous=times[i];connected=true;return `${join?'L':'M'}${x(times[i]).toFixed(2)},${y(v).toFixed(2)}`;}).join(' ');return {...s,path};});
  return {width,height,left,right,top,bottom,lo,hi,x,y,times,paths};
 },[rows,series,zero,timeKey]);
 if(!chart)return <div className="fh-chart-empty">선택한 조건의 실제 비교 자료를 조회하면 곡선을 표시합니다.</div>;
 const ticks=Array.from({length:5},(_,i)=>chart.lo+(chart.hi-chart.lo)*i/4);
 const indices=[...new Set([0,Math.floor((rows.length-1)/2),rows.length-1])];
 return <div className="fh-plot"><svg viewBox={`0 0 ${chart.width} ${chart.height}`} role="img" aria-label={label}>
  <title>{label}</title><desc>{unit||'원천 수치'}. 실제 저장된 {rows.length}개 표시 표본이며 6시간을 넘는 목표시각 공백은 선을 끊습니다. 신뢰구간 음영은 생성하지 않습니다.</desc>
  {ticks.map(v=><g key={v}><line x1={chart.left} x2={chart.width-chart.right} y1={chart.y(v)} y2={chart.y(v)} stroke="#e5eefb"/><text x={chart.left-8} y={chart.y(v)+4} textAnchor="end" fill="#55779e" fontSize="10">{evidenceNumber(v,2)}</text></g>)}
  {zero&&<line data-reference="zero" x1={chart.left} x2={chart.width-chart.right} y1={chart.y(0)} y2={chart.y(0)} stroke="#7b91b1" strokeDasharray="4 4"/>}
  {chart.paths.map(s=><path key={s.key} data-series={s.key} d={s.path} fill="none" stroke={s.color} strokeWidth={s.key==='actual'?2:1.7} strokeDasharray={s.dashed?'5 3':undefined}/>)}
  {indices.map(i=><text key={i} x={chart.x(chart.times[i])} y={chart.height-17} textAnchor={i===0?'start':i===rows.length-1?'end':'middle'} fill="#55779e" fontSize="10">{String(rows[i][timeKey]).replace('T',' ').slice(0,16)}</text>)}
 </svg><div className="fh-plot-legend">{series.map(s=><span key={s.key}><i style={{background:s.color}}/>{s.label}</span>)}{zero&&<span>점선: 오차 0 기준선</span>}</div></div>;
}

export function EvidenceHistogram({values,label,color='#1689ff',angular=false}:{values:(number|null|undefined)[];label:string;color?:string;angular?:boolean}){
 const bins=evidenceHistogram(values,16,angular?[0,360]:undefined),summary=finiteSummary(values);
 if(!summary)return <div className="fh-chart-empty">표시할 실제 유한 관측값이 없습니다.</div>;
 const maximum=Math.max(...bins.map(b=>b.count),1);
 return <div className="fh-histogram"><svg viewBox="0 0 420 170" role="img" aria-label={label}><title>{label}</title><desc>현재 화면 표본 {summary.count}개의 실제 빈도이며 정규분포를 가정하지 않습니다.</desc>
  <line x1="34" x2="407" y1="139" y2="139" stroke="#c8dbef"/>
  {bins.map((b,i)=><g key={i}><title>{evidenceNumber(b.low)} ~ {evidenceNumber(b.high)}: {b.count}개</title><rect data-bin-count={b.count} x={36+i*23} y={139-b.count/maximum*117} width="21" height={b.count/maximum*117} fill={color} opacity=".76"/></g>)}
  <text x="36" y="159" fill="#55779e" fontSize="10">{evidenceNumber(bins[0].low,2)}</text><text x="402" y="159" textAnchor="end" fill="#55779e" fontSize="10">{evidenceNumber(bins.at(-1)!.high,2)}</text><text x="30" y="22" textAnchor="end" fill="#55779e" fontSize="10">{maximum}</text>
 </svg></div>;
}

export function EvidenceStatList({values,label='표시 표본 통계',angular=false}:{values:(number|null|undefined)[];label?:string;angular?:boolean}){
 const s=finiteSummary(values);if(!s)return <p className="fh-context-note">실제 비교값 조회 전입니다. 빈 표본을 0으로 표시하지 않습니다.</p>;
 const raw=values.filter((v):v is number=>typeof v==='number'&&Number.isFinite(v));const sin=raw.reduce((n,v)=>n+Math.sin(v*Math.PI/180),0)/raw.length,cos=raw.reduce((n,v)=>n+Math.cos(v*Math.PI/180),0)/raw.length;
 const circularMean=Math.hypot(sin,cos)>1e-12?(Math.atan2(sin,cos)*180/Math.PI+360)%360:null;
 return <dl className="fh-summary-list" aria-label={label}><div><dt>표시 표본</dt><dd>{s.count.toLocaleString()}개</dd></div>{angular?<><div><dt>순환 평균</dt><dd>{evidenceNumber(circularMean)}°</dd></div><div><dt>방향 일치도</dt><dd>{evidenceNumber(Math.hypot(sin,cos))}</dd></div></>:<><div><dt>평균</dt><dd>{evidenceNumber(s.mean)}</dd></div><div><dt>표준편차</dt><dd>{evidenceNumber(s.std)}</dd></div><div><dt>중앙값</dt><dd>{evidenceNumber(s.median)}</dd></div><div><dt>IQR (25~75%)</dt><dd>{evidenceNumber(s.q25)} ~ {evidenceNumber(s.q75)}</dd></div></>}</dl>;
}

export function EvidenceTrainingPlot({history}:{history:any[]}){
 const rows=history.filter(r=>Number.isInteger(r.epoch)&&r.epoch>0&&Number.isFinite(r.validation_loss)&&Number.isFinite(r.train_loss??r.training_loss));
 if(!rows.length)return <div className="fh-chart-empty">선택 모델의 epoch별 저장 손실 이력이 없습니다. 고전 모델에 가상 Learning Curve를 생성하지 않습니다.</div>;
 const minEpoch=Math.min(...rows.map(r=>r.epoch)),maxEpoch=Math.max(...rows.map(r=>r.epoch)),max=Math.max(...rows.flatMap(r=>[r.validation_loss,r.train_loss??r.training_loss]),1e-12),x=(e:number)=>55+(e-minEpoch)/(maxEpoch-minEpoch||1)*650,y=(v:number)=>181-v/max*150;
 return <div className="fh-plot"><svg viewBox="0 0 760 230" role="img" aria-label="실제 epoch별 학습·Validation 손실"><title>실제 epoch별 학습·Validation 손실</title><desc>저장된 {rows.length}개 checkpoint 이력입니다. 가로축은 학습 데이터 기간이 아닌 실제 epoch입니다.</desc>{[0,.5,1].map(v=><g key={v}><line x1="55" x2="705" y1={y(v*max)} y2={y(v*max)} stroke="#e5eefb"/><text x="47" y={y(v*max)+4} textAnchor="end" fill="#55779e" fontSize="10">{evidenceNumber(v*max,3)}</text></g>)}{[{key:'train',label:'TRAIN 손실',color:'#1689ff',value:(r:any)=>r.train_loss??r.training_loss},{key:'validation',label:'Validation 손실',color:'#9b64ee',value:(r:any)=>r.validation_loss}].map(s=><path key={s.key} data-series={s.key} d={rows.map((r,i)=>`${i?'L':'M'}${x(r.epoch).toFixed(2)},${y(s.value(r)).toFixed(2)}`).join(' ')} fill="none" stroke={s.color} strokeWidth="2"/>)}<text x="55" y="207" fill="#55779e" fontSize="11">epoch {minEpoch}</text><text x="705" y="207" textAnchor="end" fill="#55779e" fontSize="11">epoch {maxEpoch}</text></svg><div className="fh-plot-legend"><span><i style={{background:'#1689ff'}}/>TRAIN 손실</span><span><i style={{background:'#9b64ee'}}/>Validation 손실</span></div></div>;
}
