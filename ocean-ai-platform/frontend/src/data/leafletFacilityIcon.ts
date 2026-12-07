import L from 'leaflet';
import {facilityType} from './facilityPresentation';

export function facilityMapIcon(type:string|null,selected=false,options:{name?:string;status?:string}={}) {
  const facility=facilityType(type);
  const escape=(value:string)=>value.replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]!));
  const label=selected&&options.name?'<span class="facility-map-name">'+escape(options.name)+'</span>':'';
  const states:Record<string,string>={NORMAL:'정상',WARNING:'주의',ABNORMAL:'이상',UNVERIFIED:'확인 필요'};
  const status=selected&&options.status&&states[options.status]?'<span class="facility-map-status">'+states[options.status]+'</span>':'';
  return L.divIcon({className:'facility-map-marker',iconSize:[30,30],iconAnchor:[15,15],
    html:`<div data-facility-type="${facility.value}" style="width:30px;height:30px;background:white;color:${facility.color};border:2px solid ${facility.color};border-radius:50%;box-shadow:${selected?'0 0 0 5px #1684ff35,':''}0 1px 5px #0003;display:flex;align-items:center;justify-content:center;position:relative"><svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${facility.path}"/></svg>${label}${status}</div>`});
}
