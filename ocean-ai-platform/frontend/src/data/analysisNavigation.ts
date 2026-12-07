import {workspaceDataMode} from './workspaceMode';

/** Related analysis links keep the user's grain; global menu links need not. */
export function relatedAnalysisHref(path:'/qc'|'/ai-insights',search:URLSearchParams) {
  if(workspaceDataMode(search)==='SAMPLE')return path+'?source=SAMPLE';
  const next=new URLSearchParams({data_mode:'LIVE'});
  for(const key of ['source','origin_source','from','to','network','sea','as_of_day','as_of_time','date_from','date_to']){
    const value=search.get(key);
    if(value)next.set(key,value);
  }
  // A registered QC ledger has no implied equivalent in the monthly file lake.
  // Keep its origin and exact clock so the destination can require a source choice.
  if(path==='/ai-insights'&&next.get('source')==='REGISTERED'){
    next.delete('source');next.set('origin_source','REGISTERED');
  }
  if(path==='/qc'&&!next.has('source')&&next.get('origin_source')==='REGISTERED')next.set('source','REGISTERED');
  if(next.get('source')==='REGISTERED'&&next.has('date_from')&&next.has('date_to'))next.set('preset','custom');
  const station=search.get('station')||search.get('station_id'),item=search.get('item')||search.get('variable_code');
  if(station)next.set('station',station);
  if(item)next.set('item',item);
  return path+'?'+next;
}
