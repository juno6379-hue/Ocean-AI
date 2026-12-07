import {useEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {X,ExternalLink} from 'lucide-react';
import {API_BASE_URL,apiFetch} from '../api/client';
import {verifiedStationPhotograph} from '../data/stationPhotograph';
import type {StationPhotograph} from '../data/stationPhotograph';

export default function StationPhoto({station,name}:{station:string;name:string}) {
  const [result,setResult]=useState<StationPhotograph|null>(null),[failedStation,setFailedStation]=useState<string|null>(null),[attempt,setAttempt]=useState(0);
  const [expanded,setExpanded]=useState(false),dialog=useRef<HTMLDialogElement>(null);
  const close=()=>{dialog.current?.close();setExpanded(false);};
  useEffect(()=>{setExpanded(false);},[station]);
  useEffect(()=>{if(expanded&&dialog.current){if(typeof dialog.current.showModal==='function')dialog.current.showModal();else dialog.current.setAttribute('open','');}},[expanded]);
  useEffect(()=>{
    const control=new AbortController();setResult(null);setFailedStation(null);
    apiFetch(API_BASE_URL+'/stations/'+encodeURIComponent(station)+'/photograph',{signal:control.signal})
      .then(async response=>{if(!response.ok)throw new Error('사진 조회 실패');return response.json();})
      .then(value=>verifiedStationPhotograph(value,station))
      .then(verified=>{if(!control.signal.aborted)setResult(verified);})
      .catch(()=>{if(!control.signal.aborted)setFailedStation(station);});
    return()=>control.abort();
  },[station,attempt]);
  const current=result?.station===station?result:null,failed=failedStation===station;
  const loading=!current&&!failed;
  return <figure className="obs-station-photo" aria-label={name+' 관측소 사진'} aria-busy={loading}>{current?.status==='AVAILABLE'&&!failed?<>
    <button type="button" className="station-photo-open" aria-label={name+' 실제 관측소 사진 확대'} onClick={()=>setExpanded(true)} title={current.credit+' · '+station+' · 촬영일 미상'}><img key={station} src={current.image_url!} alt={name+' 실제 관측소 사진'} decoding="async" loading="lazy" onError={()=>setFailedStation(station)}/></button>
    <figcaption title={current.credit+' · '+station+' · 확인 '+current.retrieved_at}>공식 사진 · 촬영일 미상</figcaption>
    {expanded&&createPortal(<dialog ref={dialog} className="station-photo-viewer" aria-label={name+' 실제 관측소 사진'} onCancel={event=>{event.preventDefault();close();}}><header><div><h2>{name} 실제 관측소 사진</h2><p>{station} · {current.credit}</p></div><button type="button" onClick={close} aria-label="관측소 사진 닫기"><X size={20}/></button></header><img src={current.image_url!} alt={name+' 실제 관측소 사진 원본'}/><footer><span>촬영일 미상 · 공식 사진 확인 {new Date(current.retrieved_at).toLocaleDateString('ko-KR',{timeZone:'Asia/Seoul'})}</span><a href={current.source_url} target="_blank" rel="noreferrer">공식 출처 보기 <ExternalLink size={13}/></a></footer></dialog>,document.body)}
  </>:<div role="status">{failed?<><span>사진 조회 불가</span><button type="button" className="obs-photo-retry" onClick={()=>setAttempt(value=>value+1)} aria-label={name+' 관측소 사진 다시 조회'}>재시도</button></>:current?.photo_availability_reason==='PROVIDER_SHARED_IMAGE'?<span title="여러 관측소 코드에 동일한 공식 이미지가 제공되어 개별 시설 사진으로 표시하지 않습니다.">개별 사진 미확인</span>:current?'공식 사진 없음':'사진 조회 중'}</div>}</figure>;
}
