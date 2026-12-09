import {predictionLabRequest,readLabSession,type LabSession} from './predictionLab';

/** Owns only an empty comparison capability, never a training/deployment session. */
export function comparisonSessionOwner(){
 let receipt:LabSession|null=null,pending:Promise<LabSession>|null=null,disposed=false;
 const release=async(value:LabSession)=>{
  await predictionLabRequest(`/sessions/${value.lab_id}/close`,{token:value.lab_token,
   body:{expected_session_revision:value.session_revision},keepalive:true});
 };
 const acquire=async(signal?:AbortSignal):Promise<LabSession>=>{
  if(disposed||signal?.aborted)throw new DOMException('Comparison ended','AbortError');
  if(!pending&&!receipt){
   // Do not abort capability creation: retain its response so late unmounts can release it.
   pending=predictionLabRequest('/sessions',{body:{}}).then(readLabSession).then(async value=>{
    if(disposed){await release(value);throw new DOMException('Comparison ended','AbortError');}
    receipt=value;return value;
   }).finally(()=>{pending=null;});
  }
  const value=receipt||await pending!;
  if(disposed||signal?.aborted)throw new DOMException('Comparison ended','AbortError');
  return value;
 };
 return {acquire,async dispose(){disposed=true;const owned=receipt;receipt=null;if(owned)await release(owned);},
  forgetExpired(){receipt=null;}};
}
