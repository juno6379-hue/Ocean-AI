/** Facility category colors never express operational health or a QC decision. */
export const FACILITY_TYPES = [
  {value:'조위관측소',label:'조위관측소',color:'#0085ff',path:'M8 20 10 8h4l2 12M9 8h6M10 4h4v4M5 20h14M4 13l3-1M17 12l3 1'},
  {value:'해양관측소',label:'해양관측소',color:'#0e7490',path:'M4 11l8-7 8 7M7 9v10h10V9M10 19v-5h4v5M3 22h18'},
  {value:'해양관측부이',label:'해양관측부이',color:'#00b894',path:'M12 3v9M12 4h5l-5 4M8 12h8l2 6H6l2-6M3 21l3-1 3 1 3-1 3 1 3-1 3 1'},
  {value:'HF-Radar',label:'해수유동관측소',color:'#ffb000',path:'M12 13v8M7 21h10M12 13l-5-5M5 5a10 10 0 0 0 14 14M8 4a7 7 0 0 1 12 6M9 8a3 3 0 0 1 5 3'},
  {value:'해양과학기지',label:'해양과학기지',color:'#984bff',path:'M3 13h18M6 13v8M18 13v8M8 7h8v6M10 7V3h4v4M4 21h4M16 21h4M17 6h4M19 4v4'},
] as const;
export const UNKNOWN_FACILITY={value:'__UNASSIGNED__',label:'시설 유형 미확인',color:'#64748b',path:'M12 3 21 12 12 21 3 12 12 3M12 8v5M12 16v.1'} as const;
const aliases:Record<string,string>={'해수유동관측소':'HF-Radar','해수유동관측소 (HF-Radar)':'HF-Radar','해수유동관측소 (HF-radar)':'HF-Radar','HF-radar':'HF-Radar'};
export function facilityType(type:string|null|undefined) {
  const code=aliases[type||'']||type;
  return FACILITY_TYPES.find(row=>row.value===code)||UNKNOWN_FACILITY;
}
export function facilityColor(type:string|null|undefined) {return facilityType(type).color;}
