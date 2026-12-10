export const metricNumber=(value:unknown)=>typeof value==='number'&&Number.isFinite(value)?value.toLocaleString('ko-KR',{maximumSignificantDigits:5}):'—';
