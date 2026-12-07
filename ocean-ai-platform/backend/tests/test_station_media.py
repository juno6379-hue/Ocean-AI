import base64
import hashlib
import pytest
from fastapi import HTTPException
from app.services.station_media import parse_photo,photograph
from app.services import station_media

def page(station='DT_0028',payload=b'GIF89a' + b'\0'*16):
    # The provider labels a GIF as PNG; the client must use the actual signature.
    return '<input id="data" data-obsPostId="'+station+'" data-obsPostName="진도"><img alt="관측소 이미지" src="data:image/png;base64,'+base64.b64encode(payload).decode()+'">'

def test_photo_binds_exact_station_and_detects_real_mime_without_claiming_historical_date():
    result=parse_photo(page(),'DT_0028')
    assert result['image_url'].startswith('data:image/gif;base64,')
    assert result['captured_at'] is None and result['historical_photo_asserted'] is False
    assert result['image_sha256']==hashlib.sha256(b'GIF89a' + b'\0'*16).hexdigest()
    with pytest.raises(HTTPException):parse_photo(page('DT_0001'),'DT_0028')
    with pytest.raises(HTTPException):parse_photo(page(payload=b'<script>'),'DT_0028')

def test_missing_photo_is_not_a_generic_station_picture_or_network_request():
    result=parse_photo('<input id="data" data-obsPostId="DT_0028">','DT_0028')
    assert result['image_url'] is None and result['image_sha256'] is None
    assert result['captured_at'] is None and result['historical_photo_asserted'] is False
    assert result['source_url'].endswith('obs_post_id=DT_0028')
    with pytest.raises(HTTPException) as error:photograph('../evil','2026-10-09')
    assert error.value.status_code==422


def test_conflicting_identity_cannot_be_overwritten_by_a_matching_later_input():
    html='<input id="data" data-obsPostId="DT_0001">'+page()
    with pytest.raises(HTTPException) as error:parse_photo(html,'DT_0028')
    assert error.value.status_code==502


def test_wrapped_base64_is_decoded_to_identical_bytes():
    content=b'GIF89a' + b'\0'*16
    payload=base64.b64encode(content).decode()
    html=page().replace(payload,payload[:12]+'\n'+payload[12:])
    result=parse_photo(html,'DT_0028')
    assert base64.b64decode(result['image_url'].split(',')[1])==content
    assert result['image_sha256']==hashlib.sha256(content).hexdigest()


def test_provider_image_endpoint_is_bound_to_the_verified_station_before_fetch():
    content=b'\xff\xd8\xff'+b'isolated jpeg bytes'
    seen=[]
    html='<input id="data" data-obsPostId="DT_0001"><img alt="관측소 이미지" src="/oceandata/oceaninfo/detail/station-image.do?obsPostId=DT_0001">'
    result=parse_photo(html,'DT_0001',load_image=lambda url:seen.append(url) or content)
    assert seen==['https://www.khoa.go.kr/oceandata/oceaninfo/detail/station-image.do?obsPostId=DT_0001']
    assert result['image_sha256']==hashlib.sha256(content).hexdigest()
    assert result['image_url'].startswith('data:image/jpeg;base64,')
    assert result['captured_at'] is None and result['historical_photo_asserted'] is False
    for source in ('https://example.com/photo.jpg','http://127.0.0.1/photo','/oceandata/oceaninfo/detail/station-image.do?obsPostId=DT_0028','/oceandata/oceaninfo/detail/station-image.do?obsPostId=DT_0001&extra=1'):
        with pytest.raises(HTTPException):parse_photo(html.replace('/oceandata/oceaninfo/detail/station-image.do?obsPostId=DT_0001',source),'DT_0001',load_image=lambda _:pytest.fail('Foreign images must not be fetched'))


def test_disk_photo_cache_revalidates_image_bytes_and_preserves_station_identity(tmp_path,monkeypatch):
    monkeypatch.setattr(station_media,'CACHE_ROOT',tmp_path)
    result=parse_photo(page(),'DT_0028')
    station_media._save_cached(result)
    assert station_media._cached('DT_0028')==result
    assert station_media._cached('DT_0001') is None
    (tmp_path/(result['image_sha256']+'.image')).write_bytes(b'tampered')
    assert station_media._cached('DT_0028') is None


def test_missing_verified_provider_image_is_an_explicit_empty_result():
    html='<input id="data" data-obsPostId="DT_0001"><img alt="관측소 이미지" src="/oceandata/oceaninfo/detail/station-image.do?obsPostId=DT_0001">'
    result=parse_photo(html,'DT_0001',load_image=lambda _:None)
    assert result['status']=='NO_PUBLIC_PHOTO'
    assert result['image_url'] is result['image_sha256'] is None


def test_shared_provider_image_is_not_displayed_as_one_exact_station_photo(tmp_path,monkeypatch):
    monkeypatch.setattr(station_media,'CACHE_ROOT',tmp_path)
    first=parse_photo(page('DT_0001'),'DT_0001')
    second=parse_photo(page('DT_0028'),'DT_0028')
    station_media._save_cached(first)
    assert station_media.for_display(first)['status']=='AVAILABLE'
    station_media._save_cached(second)
    result=station_media.for_display(first)
    assert result['status']=='NO_PUBLIC_PHOTO' and result['photo_availability_reason']=='PROVIDER_SHARED_IMAGE'
    assert result['image_url'] is result['image_sha256'] is None
    assert result['source_image_sha256']==first['image_sha256'] and result['shared_with_station_codes']==['DT_0028']
