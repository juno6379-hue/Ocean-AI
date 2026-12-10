export const evidenceColors=['#086cff','#fa8c22','#00b57b','#9661f5','#ea57a8','#02a9be','#bc723d','#5069bc'];
export const evidenceNumber=(v:unknown,digits=4)=>typeof v==='number'&&Number.isFinite(v)?v.toLocaleString('ko-KR',{maximumFractionDigits:digits}):'—';
export const evidenceModelLabel=(m:any)=>m?`${m.family}${m.parameters?.alpha!==undefined?' · α='+m.parameters.alpha:''} · ${m.scope==='POOLED'?'통합':'관측소별'} · ${m.feature_set==='MULTIVARIATE'?'다변량':'단변량'}${m.seed!==undefined?' · seed '+m.seed:''}`:'모델 선택';

/** Page statistics describe the displayed verified rows, never the whole lake. */
export function finiteSummary(values:(number|null|undefined)[]){
 const a=values.filter((v):v is number=>typeof v==='number'&&Number.isFinite(v));
 if(!a.length)return null;
 const mean=a.reduce((sum,v)=>sum+v,0)/a.length,sorted=[...a].sort((x,y)=>x-y);
 const quantile=(p:number)=>{const index=(sorted.length-1)*p,low=Math.floor(index);return sorted[low]+(sorted[Math.ceil(index)]-sorted[low])*(index-low);};
 return {count:a.length,mean,std:Math.sqrt(a.reduce((sum,v)=>sum+(v-mean)**2,0)/a.length),median:quantile(.5),q25:quantile(.25),q75:quantile(.75),minimum:sorted[0],maximum:sorted.at(-1)!};
}

export function evidenceHistogram(values:(number|null|undefined)[],count=16,domain?:[number,number]){
 const summary=finiteSummary(values);if(!summary)return [];
 const low=domain?.[0]??summary.minimum,high=domain?.[1]??summary.maximum,span=high-low||1;
 const bins=Array.from({length:count},(_,i)=>({low:low+i*span/count,high:low+(i+1)*span/count,count:0}));
 for(const value of values)if(typeof value==='number'&&Number.isFinite(value)&&value>=low&&value<=high)bins[Math.min(count-1,Math.floor((value-low)/span*count))].count++;
 return bins;
}

export const nativeMillis=(value:string)=>Date.parse(value.replace(' ','T').replace(/Z$/,'')+'Z');
/** Matches exact source-clock times; a row index is not a temporal lag. */
export function exactLagCorrelation(rows:any[],hours:number){
 const source=new Map(rows.filter(r=>Number.isFinite(r.display_actual)).map(r=>[nativeMillis(r.target_time),r.display_actual as number]));
 const pairs:[number,number][]=[];
 for(const [time,value]of source){const other=source.get(time-hours*3600000);if(other!==undefined)pairs.push([other,value]);}
 if(pairs.length<4)return {pairs:pairs.length,value:null};
 const mx=pairs.reduce((s,p)=>s+p[0],0)/pairs.length,my=pairs.reduce((s,p)=>s+p[1],0)/pairs.length;
 const xx=pairs.reduce((s,p)=>s+(p[0]-mx)**2,0),yy=pairs.reduce((s,p)=>s+(p[1]-my)**2,0);
 return {pairs:pairs.length,value:xx>0&&yy>0?pairs.reduce((s,p)=>s+(p[0]-mx)*(p[1]-my),0)/Math.sqrt(xx*yy):null};
}
