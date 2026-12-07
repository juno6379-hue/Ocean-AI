// 파일 역할: 시스템 설정과 운영 상태를 표시합니다.
import { API_BASE_URL } from '../api/client';
import SourceConnections from '../components/SourceConnections';
import DevelopmentStageReview from '../components/DevelopmentStageReview';
import React, { useState, useEffect } from 'react';
import { apiClient as axios } from '../api/client';
import { isAxiosError } from 'axios';
import {Link,useSearchParams} from 'react-router-dom';
import {OceanPageHeader,OceanStatCard,OceanPanel} from '../components/OceanWorkspace';
import '../styles/mlopsLakeSupport.css';
import { Monitor, Play, CheckCircle, XCircle, Clock, Database, AlertTriangle } from 'lucide-react';

interface TestResult {
  test_id: string;
  workflow_name: string;
  test_scenario: string;
  test_status: string;
  expected_action: string;
  actual_action: string;
  execution_time_ms: number;
  created_at: string;
  error_message: string;
}

const System: React.FC = () => {
  const [search,setSearch]=useSearchParams();
  const [results, setResults] = useState<TestResult[]>([]);
  const [running, setRunning] = useState(false);
  const [loadError,setLoadError] = useState('');
  const [loaded,setLoaded] = useState(false);
  const [demoMode, setDemoMode] = useState<boolean | null>(null);
  const [runtimeError, setRuntimeError] = useState('');
  const [runError, setRunError] = useState('');

  useEffect(() => {
    fetchResults();
    axios.get(`${API_BASE_URL}/runtime`)
      .then(res => setDemoMode(res.data.is_demo === true))
      .catch(() => setRuntimeError('실행 환경 조회 실패 · 자동 시험은 실행할 수 없습니다.'));
  }, []);

  const fetchResults = async () => {
    setLoaded(false); setResults([]); setLoadError('');
    try {
      const res = await axios.get(`${API_BASE_URL}/test-auto/results`);
      setResults(res.data.results); setLoaded(true); setLoadError('');
    } catch {
      setLoadError('테스트 이력 조회 실패 · 실행 결과 미확인'); setLoaded(false);
    }
  };

  const runAllScenarios = async () => {
    if (demoMode !== true || running) return;
    setRunning(true);
    setRunError('');
    try {
      await axios.post(`${API_BASE_URL}/test-auto/run`, { test_type: "E2E" });
      await fetchResults();
    } catch (err) {
      const detail = isAxiosError(err) ? err.response?.data?.detail : null;
      setRunError(typeof detail === 'string' ? detail : '테스트 실행 실패 · 새 실행 결과가 확인되지 않았습니다.');
    } finally {
      setRunning(false);
    }
  };

  const successCount = results.filter(r => r.test_status === 'PASSED').length;
  const failCount = results.filter(r => r.test_status === 'FAILED').length;

  const query=(search.get('q')||'').toLowerCase().trim();
  const visibleResults=results.filter(row=>!query||`${row.workflow_name} ${row.test_scenario} ${row.test_status} ${row.actual_action}`.toLowerCase().includes(query));
  const openConnections=()=>{const panel=document.getElementById('system-source-connections') as HTMLDetailsElement|null;if(panel){panel.open=true;panel.scrollIntoView({behavior:'smooth',block:'start'});}};
  return (
    <div className="ocean-page system-reference-page">
      {loadError && <p role="alert" className="text-red-700">{loadError}</p>}
      {runtimeError && <p role="alert" className="text-red-700">{runtimeError}</p>}
      {runError && <p role="alert" className="text-red-700">{runError}</p>}
      <OceanPageHeader eyebrow="SYSTEM & OPERATIONS" title="시스템 관리" description="실행 환경·관리자 연결과 검증 이력을 함께 확인합니다."
        assistant={{title:'안전한 운영을 위한 근거 확인',text:'데모 합성 시험과 실제 연결 시험을 구분하고, 권한에 맞는 기능만 실행합니다.',href:'/operations-support'}}
        actions={<><label>실행 기록 검색<input aria-label="시스템 실행 기록 검색" placeholder="시나리오·상태·내용…" value={search.get('q')||''} onChange={event=>setSearch(previous=>{const next=new URLSearchParams(previous);if(event.target.value)next.set('q',event.target.value);else next.delete('q');return next;},{replace:true})}/></label><button className="system-run-button" onClick={runAllScenarios} disabled={running||demoMode!==true} title={demoMode===true?'데모 환경 합성 시험':'실자료 환경에서는 합성 E2E 시험을 실행하지 않습니다.'}>{running?<Clock size={13}/>:<Play size={13}/>} {demoMode===true?'데모 E2E 실행':demoMode===false?'LIVE · 합성 시험 비활성':'실행 환경 확인 중'}</button></>}/>
      <p className="mb-6 text-sm text-slate-600">자동 E2E 시나리오는 모의 자료와 예시 보고서를 사용하는 데모 전용 시험입니다. 실자료 환경에서는 기존 이력 조회만 제공하며, 실제 연결 검증은 위의 데이터 소스 연결 시험에서 확인합니다.</p>

      <div className="ocean-kpi-grid system-kpis">
        <OceanStatCard label="표시 시험 기록" value={loaded?results.length:null} unit="건" icon={<Database/>} note="최근 50건 등록부"/>
        <OceanStatCard label="성공 기록" value={loaded?successCount:null} unit="건" icon={<CheckCircle/>} tone="emerald" note="PASSED 상태 기준"/>
        <OceanStatCard label="실패 기록" value={loaded?failCount:null} unit="건" icon={<XCircle/>} tone="rose" note="FAILED 상태 기준"/>
        <OceanStatCard label="기록 내 성공률" value={loaded&&results.length?`${Math.round(successCount/results.length*100)}%`:loaded?'평가대상 없음':null} icon={<Monitor/>} note="기간 가동률과 별도"/>
      </div>
      <div className="system-reference-grid">
        <OceanPanel title="사용자·권한과 연동 관리" icon={<Monitor/>} action={<button onClick={openConnections}>관리자 연결 시험</button>}><p className="support-note">실제 담당자 인증은 화면 하단의 담당자 연결에서 확인합니다. 사용자 수·권한별 전체 인원을 조회하는 API가 없는 상태에서 예시 인원을 표시하지 않습니다.</p><div className="support-links"><button className="support-inline-button" onClick={openConnections}>데이터 소스 연결 확인</button><Link to="/service-monitoring">서비스 상태</Link><Link to="/alerts">검토·승인 대기함</Link></div></OceanPanel>
        <OceanPanel title="현재 실행 환경" icon={<Database/>}><dl className="forecast-result-meta"><dt>자료 환경</dt><dd>{demoMode===true?'DEMO · 합성 시험 가능':demoMode===false?'LIVE · 저장자료 조회':'미확인'}</dd><dt>합성 E2E</dt><dd>{demoMode===true?'사용자 명시 실행':'비활성'}</dd><dt>실제 연결 검증</dt><dd>관리자 권한으로 읽기 연결 시험</dd><dt>승인·운영</dt><dd>실행·등록 사실과 별도 근거 확인</dd></dl></OceanPanel>
      </div>
      <div className="system-history bg-white rounded-2xl shadow-sm border border-slate-100 overflow-hidden">
        <div className="p-4 border-b border-slate-100 bg-slate-50">
          <h3 className="text-lg font-bold text-slate-800 flex items-center gap-2">
            <Database className="w-5 h-5 text-indigo-500" />
            테스트 실행 결과 (최근 50건)
          </h3>
        </div>
        <div className="p-0 overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-100 text-slate-600 text-sm">
                <th className="p-4 font-semibold">시나리오 명</th>
                <th className="p-4 font-semibold text-center">상태</th>
                <th className="p-4 font-semibold">기대 결과</th>
                <th className="p-4 font-semibold">실제 결과</th>
                <th className="p-4 font-semibold text-center">실행시간</th>
                <th className="p-4 font-semibold">실행일시</th>
              </tr>
            </thead>
            <tbody>
              {visibleResults.length === 0 ? (
                <tr>
                  <td colSpan={6} className="p-8 text-center text-slate-400">{loadError ? '테스트 이력을 조회하지 못했습니다.' : !loaded ? '테스트 이력을 조회하는 중…' : '등록된 테스트 이력이 없습니다.'}</td>
                </tr>
              ) : (
                visibleResults.map((res) => (
                  <tr key={res.test_id} className="border-b border-slate-50 hover:bg-slate-50/50">
                    <td className="p-4 font-medium text-slate-700">{res.test_scenario}</td>
                    <td className="p-4 text-center">
                      {res.test_status === 'PASSED' ? (
                        <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-bold bg-emerald-100 text-emerald-700"><CheckCircle className="w-3 h-3" /> PASSED</span>
                      ) : (
                        <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-bold bg-red-100 text-red-700"><XCircle className="w-3 h-3" /> FAILED</span>
                      )}
                    </td>
                    <td className="p-4 text-sm text-slate-600">{res.expected_action}</td>
                    <td className="p-4 text-sm text-slate-600">
                      {res.actual_action}
                      {res.error_message && (
                        <div className="mt-1 text-xs text-red-500 flex items-start gap-1">
                          <AlertTriangle className="w-3 h-3 mt-0.5 flex-shrink-0" />
                          {res.error_message}
                        </div>
                      )}
                    </td>
                    <td className="p-4 text-center text-sm font-mono text-slate-500">{res.execution_time_ms}ms</td>
                    <td className="p-4 text-sm text-slate-500">{new Date(res.created_at).toLocaleString('ko-KR')}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
      <details id="system-source-connections" className="support-evidence"><summary>관리자 · 데이터 소스 연결 시험</summary><SourceConnections/></details>
      <details className="support-evidence"><summary>개발 단계·원천·승인·운영 근거 검토</summary><DevelopmentStageReview/></details>
      <p className="support-note">위 표는 시험 실행 이력입니다. 사용자 작업 감사 로그의 조회·집계는 별도 인터페이스와 근거가 필요합니다.</p>
    </div>
  );
};

export default System;
