"""No external raw observations are required by these schema tests."""
import math
import pytest
from app.services.ie_legacy_schema import schema_for,csv_columns,hourly_sample_policy,archive_metadata


def test_ie_mappings_keep_actual_channels_widths_and_qc_positions():
    one=schema_for('IE_0060',verify_sql=False)
    assert one['expected_columns']==186
    assert [one['fields'][key]['value_column'] for key in ['tide','pressure','speed','direction']]==[2,134,104,107]
    assert one['fields']['tide']['native_item_code']=='IOSLM.TD'
    two=schema_for('IE_0061',verify_sql=False)
    assert two['expected_columns']==87 and two['fields']['tide']['value_column']==62
    assert two['fields']['tide']['native_item_code']=='GOWHM_Hlat1'
    three=schema_for('IE_0062',verify_sql=False)
    assert three['expected_columns']==273 and three['fields']['tide']['value_column']==119
    assert three['fields']['tide']['qc_column']==120 and three['receive_column']==272
    assert three['fields']['speed']['native_item_code']=='SWWDM_WS1'
    assert one['receive_semantics']=='MIN_ACROSS_ITEMS_NOT_SELECTED_CHANNEL_RECEIPT_PROOF'
    assert one['qc_interpreted'] is False
    assert len(csv_columns('IE_0062'))==273


def test_sql_digest_check_fails_closed_and_schemas_are_returned_as_copies(tmp_path):
    (tmp_path/'00_sql').mkdir();(tmp_path/'00_sql'/'IE_0060.sql').write_text('different SQL',encoding='utf-8')
    with pytest.raises(ValueError,match='DIGEST_MISMATCH'):schema_for('IE_0060',root=tmp_path)
    a=schema_for('IE_0060',verify_sql=False);a['fields']['tide']['value_column']=999
    assert schema_for('IE_0060',verify_sql=False)['fields']['tide']['value_column']==2
    with pytest.raises(ValueError,match='NOT_REGISTERED'):schema_for('IE_9999',verify_sql=False)


def test_half_native_expected_sample_rule_distinguishes_one_and_ten_minute_sources():
    assert hourly_sample_policy(60)['minimum_unique_finite_clocks']==30
    assert hourly_sample_policy(600)['minimum_unique_finite_clocks']==3
    assert hourly_sample_policy(300)['minimum_unique_finite_clocks']==6
    assert hourly_sample_policy(600)['official_qc_threshold'] is False
    for invalid in [None,0,-60,float('nan'),True,7200]:
        with pytest.raises(ValueError):hourly_sample_policy(invalid)


def test_empty_annual_files_do_not_count_as_actual_training_years(tmp_path):
    folder=tmp_path/'01_raw'/'해양과학기지';folder.mkdir(parents=True)
    for year in range(2000,2022):
        p=folder/f'{year}0101-{year}1231-IE_0061-전체.txt'
        p.write_bytes(b'' if year<2016 else b'synthetic metadata fixture')
    station=next(s for s in archive_metadata(root=tmp_path) if s['station_code']=='IE_0061')
    assert station['annual_files']==22 and station['nonempty_years']==list(range(2016,2022))
    assert station['archive_calendar_span_years']==6 and station['ten_year_actual_training_verified'] is False
    assert station['status']=='ARCHIVE_PERIOD_LT_TEN_YEARS'
