"""Public KHOA station photographs, bound to the returned station identity."""
import base64
import hashlib
from datetime import datetime,timezone
from functools import lru_cache
from html.parser import HTMLParser
import re
import json
import os
from pathlib import Path
from urllib.parse import urljoin,urlsplit,parse_qsl
from uuid import uuid4
import httpx
from fastapi import HTTPException

DETAIL_URL='https://www.khoa.go.kr/oceandata/oceaninfo/detail.do'
CACHE_ROOT=Path(os.environ.get('OCEAN_APP_DATA_DIR',str(Path(__file__).resolve().parents[1]/'data')))/'station_photographs'
MAX_IMAGE_BYTES=8_000_000

class StationPhotoParser(HTMLParser):
    def __init__(self):
        super().__init__();self.identities=[];self.name=None;self.photos=[]
    def handle_starttag(self,tag,attrs):
        fields=dict(attrs)
        if tag=='input' and fields.get('id')=='data':
            self.identities.append(fields.get('data-obspostid'));self.name=fields.get('data-obspostname')
        if tag=='img' and fields.get('alt')=='관측소 이미지':self.photos.append(fields.get('src',''))

def official_image_url(source,station):
    target=urljoin(DETAIL_URL,source)
    parts=urlsplit(target)
    if (parts.scheme!='https' or parts.netloc!='www.khoa.go.kr'
        or parts.path!='/oceandata/oceaninfo/detail/station-image.do'
        or parts.fragment or parse_qsl(parts.query,keep_blank_values=True)!=[('obsPostId',station)]):
        raise HTTPException(502,'공식 사진 URL의 출처 또는 관측소 코드가 일치하지 않습니다.')
    return target


def raster_mime(content):
    mime='image/gif' if content.startswith((b'GIF87a',b'GIF89a')) else 'image/png' if content.startswith(b'\x89PNG\r\n\x1a\n') else 'image/jpeg' if content.startswith(b'\xff\xd8\xff') else None
    if mime is None or len(content)>MAX_IMAGE_BYTES:raise HTTPException(502,'지원하지 않는 공식 사진 형식입니다.')
    return mime


def parse_photo(html,station,*,load_image=None):
    parser=StationPhotoParser();parser.feed(html)
    if not parser.identities or any(identity!=station for identity in parser.identities):
        raise HTTPException(502,'공식 사진 응답의 관측소 코드가 일치하지 않습니다.')
    metadata=dict(station=station,station_name=parser.name,
        source_url=DETAIL_URL+'?obs_post_id='+station,credit='국립해양조사원 바다누리 해양정보',
        captured_at=None,retrieved_at=datetime.now(timezone.utc).isoformat(),historical_photo_asserted=False)
    if not parser.photos:return dict(**metadata,status='NO_PUBLIC_PHOTO',image_url=None,image_sha256=None)
    source=parser.photos[0]
    match=re.fullmatch(r'data:image/[a-zA-Z]+;base64,([A-Za-z0-9+/=\s]+)',source)
    image_source_url=None
    if match:
        try:content=base64.b64decode(re.sub(r'\s+','',match[1]),validate=True)
        except ValueError:raise HTTPException(502,'공식 사진의 base64 형식이 올바르지 않습니다.')
    else:
        image_source_url=official_image_url(source,station)
        if load_image is None:raise HTTPException(502,'공식 사진 원문을 조회해야 합니다.')
        content=load_image(image_source_url)
        if content is None:return dict(**metadata,status='NO_PUBLIC_PHOTO',image_url=None,image_sha256=None,image_source_url=image_source_url)
    mime=raster_mime(content)
    return dict(**metadata,status='AVAILABLE',image_url='data:'+mime+';base64,'+base64.b64encode(content).decode(),
        image_sha256=hashlib.sha256(content).hexdigest(),image_source_url=image_source_url)


def _cached(station):
    try:
        record=json.loads((CACHE_ROOT/(station+'.json')).read_text(encoding='utf8'))
        age=(datetime.now(timezone.utc)-datetime.fromisoformat(record['retrieved_at'])).total_seconds()
        if (not 0<=age<=86400 or record['station']!=station
            or record['source_url']!=DETAIL_URL+'?obs_post_id='+station
            or record['historical_photo_asserted'] is not False or record['captured_at'] is not None):return None
        if record.get('image_source_url'):official_image_url(record['image_source_url'],station)
        if record['status']=='NO_PUBLIC_PHOTO' and record['image_url'] is None and record['image_sha256'] is None:return record
        sha=record['image_sha256']
        if record['status']!='AVAILABLE' or not re.fullmatch(r'[a-f0-9]{64}',sha):return None
        path=CACHE_ROOT/(sha+'.image')
        if path.stat().st_size>MAX_IMAGE_BYTES:return None
        content=path.read_bytes()
        if hashlib.sha256(content).hexdigest()!=sha:return None
        return dict(record,image_url='data:'+raster_mime(content)+';base64,'+base64.b64encode(content).decode())
    except (OSError,ValueError,TypeError,KeyError,HTTPException):return None


def _save_cached(record):
    try:
        CACHE_ROOT.mkdir(parents=True,exist_ok=True)
        stored=dict(record)
        if record['status']=='AVAILABLE':
            content=base64.b64decode(record['image_url'].split(',',1)[1],validate=True)
            sha=hashlib.sha256(content).hexdigest()
            if sha!=record['image_sha256']:return
            target=CACHE_ROOT/(sha+'.image')
            temporary=CACHE_ROOT/(sha+'.'+uuid4().hex+'.tmp')
            temporary.write_bytes(content);temporary.replace(target)
            stored['image_url']=None
        target=CACHE_ROOT/(record['station']+'.json')
        temporary=CACHE_ROOT/(record['station']+'.'+uuid4().hex+'.tmp')
        temporary.write_text(json.dumps(stored,ensure_ascii=False),encoding='utf8');temporary.replace(target)
    except (OSError,ValueError):
        # Read-only deployments still return the verified live photograph.
        pass


def for_display(record):
    """A shared provider image is not evidence of one particular facility."""
    if record.get('status')!='AVAILABLE':return record
    shared=[]
    for path in CACHE_ROOT.glob('*.json'):
        try:
            other=json.loads(path.read_text(encoding='utf8'))
            if (other.get('station')!=record['station'] and other.get('status')=='AVAILABLE'
                and other.get('image_sha256')==record['image_sha256']):shared.append(other['station'])
        except (OSError,ValueError,KeyError):continue
    if not shared:return record
    return dict(record,status='NO_PUBLIC_PHOTO',image_url=None,image_sha256=None,
                photo_availability_reason='PROVIDER_SHARED_IMAGE',
                source_image_sha256=record['image_sha256'],shared_with_station_codes=sorted(set(shared)))

@lru_cache(maxsize=256)
def photograph(station,cache_day):
    if not re.fullmatch(r'[A-Z]{2}_[0-9]{4}',station):raise HTTPException(422,'공식 관측소 코드 형식을 선택하세요.')
    saved=_cached(station)
    if saved:return saved
    try:
        with httpx.Client(timeout=15,follow_redirects=False) as client:
            with client.stream('POST',DETAIL_URL,data={'obs_post_id':station}) as response:
                response.raise_for_status();chunks=[];size=0
                for chunk in response.iter_bytes():
                    size+=len(chunk)
                    if size>12_000_000:raise HTTPException(502,'공식 상세페이지가 허용 크기를 초과했습니다.')
                    chunks.append(chunk)
                html=b''.join(chunks).decode('utf-8')
            def image_bytes(url):
                # The only remote image URL accepted is the exact official
                # station-image endpoint for the already verified station ID.
                target=official_image_url(url,station)
                with client.stream('GET',target) as image_response:
                    if image_response.status_code in (404,410):return None
                    image_response.raise_for_status();chunks=[];size=0
                    for chunk in image_response.iter_bytes():
                        size+=len(chunk)
                        if size>MAX_IMAGE_BYTES:raise HTTPException(502,'공식 사진 크기가 허용 범위를 초과했습니다.')
                        chunks.append(chunk)
                    if size==0:return None
                    return b''.join(chunks)
            result=parse_photo(html,station,load_image=image_bytes)
            _save_cached(result)
            return result
    except (httpx.HTTPError,UnicodeDecodeError):raise HTTPException(502,'공식 관측소 사진을 불러오지 못했습니다.')
