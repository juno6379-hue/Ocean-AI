export type StationPhotograph = {
  station: string;
  station_name?: string;
  status: 'AVAILABLE' | 'NO_PUBLIC_PHOTO';
  image_url: string | null;
  image_sha256: string | null;
  source_url: string;
  credit: string;
  captured_at: null;
  retrieved_at: string;
  historical_photo_asserted: false;
  image_source_url?: string | null;
  photo_availability_reason?: 'PROVIDER_SHARED_IMAGE';
};

/** A current public photograph identifies a station; it does not date the observations. */
export function stationPhotograph(value: unknown, station: string): StationPhotograph {
  if (!value || typeof value !== 'object') throw new Error('사진 응답을 확인할 수 없습니다.');
  const record = value as Record<string, unknown>;
  const officialSource = 'https://www.khoa.go.kr/oceandata/oceaninfo/detail.do?obs_post_id=' + station;
  if (record.station !== station || record.source_url !== officialSource ||
      record.historical_photo_asserted !== false || record.captured_at !== null ||
      typeof record.credit !== 'string' || typeof record.retrieved_at !== 'string') {
    throw new Error('사진 관측소와 출처를 확인할 수 없습니다.');
  }
  if(record.image_source_url!=null&&record.image_source_url!=='https://www.khoa.go.kr/oceandata/oceaninfo/detail/station-image.do?obsPostId='+station)throw new Error('사진 원문의 관측소 코드가 다릅니다.');
  if(record.photo_availability_reason!=null&&(record.photo_availability_reason!=='PROVIDER_SHARED_IMAGE'||record.status!=='NO_PUBLIC_PHOTO'))throw new Error('개별 사진 확인 상태가 일치하지 않습니다.');
  if (record.status === 'NO_PUBLIC_PHOTO' && record.image_url === null && record.image_sha256 === null) {
    return record as StationPhotograph;
  }
  if (record.status !== 'AVAILABLE' || typeof record.image_url !== 'string' ||
      !/^data:image\/(?:gif|png|jpeg);base64,[A-Za-z0-9+/]+={0,2}$/.test(record.image_url) ||
      typeof record.image_sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(record.image_sha256)) {
    throw new Error('공식 사진의 형식을 확인할 수 없습니다.');
  }
  return record as StationPhotograph;
}

/** Verify the actual bytes before showing the identity-bound photograph. */
export async function verifiedStationPhotograph(value:unknown,station:string):Promise<StationPhotograph> {
  const record=stationPhotograph(value,station);
  if(record.status==='AVAILABLE'){
    const literal=record.image_url!.split(',')[1];
    if(literal.length>10_666_668)throw new Error('사진 크기가 허용 범위를 초과했습니다.');
    const bytes=Uint8Array.from(atob(literal),char=>char.charCodeAt(0));
    const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))).map(v=>v.toString(16).padStart(2,'0')).join('');
    if(hash!==record.image_sha256)throw new Error('사진 원문 해시가 일치하지 않습니다.');
  }
  return record;
}
