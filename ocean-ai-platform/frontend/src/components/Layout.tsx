// 파일 역할: 업무 메뉴와 화면 공통 배치를 제공합니다.
import React, { useRef, useState } from 'react';
import { Link, Outlet, useLocation } from 'react-router-dom';
import {
  Waves, LayoutDashboard, Activity, CheckCircle,
  Lightbulb, Settings, FileText, Cpu, AlertTriangle, Monitor,
  MenuSquare, Menu, X, Database, LifeBuoy
} from 'lucide-react';
import Chatbot from './Chatbot';
import OperatorSession from './OperatorSession';
import WorkflowStatus from './WorkflowStatus';
import MenuPurpose from './MenuPurpose';
import { menuPurposeFor } from '../data/menuPurposes';
import { workspaceDataMode,workspaceMenuQuery } from '../data/workspaceMode';
import PlatformMasthead from './PlatformMasthead';
import OceanBrand from './OceanBrand';
import {forecastHubHref,forecastHubViews,isForecastHubView,sourceExplorerHref} from '../data/forecastingNavigation';
import '../styles/observations.css';
import '../styles/platform.css';
import '../styles/forecastHub.css';

const Layout: React.FC = () => {
  const location = useLocation();
  const path = location.pathname;
  const search = new URLSearchParams(location.search);
  const workspacePage=['/qc','/copilot','/ai-insights'].includes(path);
  const sampleMode=path==='/qc/sample'||(workspacePage&&workspaceDataMode(search)==='SAMPLE');
  const compactWorkspace=path==='/observations'||path==='/qc'||path==='/qc/sample'||path==='/copilot'||(path==='/ai-insights'&&sampleMode);
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false);
  const accessPanel=useRef<HTMLDetailsElement>(null);
  const showAccess=()=>{if(accessPanel.current){accessPanel.current.open=true;accessPanel.current.scrollIntoView({behavior:'smooth',block:'nearest'});}};

  const navItems = [
    { name: '종합 대시보드', path: '/', icon: LayoutDashboard },
    { name: '관측 현황', path: '/observations', icon: Activity },
    { name: '품질 현황 (QC)', path: '/qc', icon: CheckCircle },
    { name: 'AI 분석 인사이트', path: '/ai-insights', icon: Lightbulb },
    { name: '장비 & 운영 관리', path: '/equipment', icon: Settings },
    { name: '서비스 모니터링', path: '/service-monitoring', icon: Activity },
    { name: '보고서 & 문서', path: '/reports', icon: FileText },
    { name: '모델 관리 (MLOps)', path: '/mlops', icon: Cpu },
    { name: 'Data Lake & AI 계층', path: '/data-lake', icon: Database },
    { name: '해양 예측 모델', path: '/forecasting', icon: Waves },
    { name: '알림 & 이슈', path: '/alerts', icon: AlertTriangle },
    { name: '시스템 관리', path: '/system', icon: Monitor },
    { name: '운영 지원 센터', path: '/operations-support', icon: LifeBuoy },
  ];

  return (
    <div className="flex h-screen bg-slate-50 text-slate-900 font-sans overflow-hidden relative observations-shell ocean-platform-shell">
      {/* Mobile Menu Overlay */}
      {isMobileMenuOpen && (
        <div
          className="fixed inset-0 bg-black/50 z-40 lg:hidden backdrop-blur-sm"
          onClick={() => setIsMobileMenuOpen(false)}
        />
      )}

      {/* Left Sidebar (Dark Theme) */}
      <aside aria-label="업무 메뉴" className={`platform-sidebar fixed lg:static inset-y-0 left-0 z-50 bg-[#0F172A] border-r border-slate-800 flex flex-col shrink-0 transform transition-all duration-300 ease-in-out ${isSidebarCollapsed ? 'w-20 collapsed' : 'w-64'} ${isMobileMenuOpen ? 'translate-x-0' : '-translate-x-full lg:translate-x-0'}`}>
        <div className="p-5 flex flex-col items-center justify-center border-b border-slate-800 relative h-32">
          <OceanBrand className={`platform-brand-mark transition-all ${isSidebarCollapsed ? 'w-8 h-8 mb-0' : 'w-12 h-10 mb-2'}`} />
          {!isSidebarCollapsed && (
            <>
              <h1 className="text-sm font-bold text-slate-100 tracking-wide mt-2 text-center">해양관측 업무혁신 플랫폼</h1>
              <p className="text-[10px] text-slate-400 font-medium tracking-widest mt-1 text-center">OCEAN AI PLATFORM</p>
            </>
          )}
          <button
            aria-label="메뉴 닫기"
            className="absolute top-4 right-4 lg:hidden text-slate-400 hover:text-white"
            onClick={() => setIsMobileMenuOpen(false)}
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <nav className="flex-1 py-6 space-y-1.5 px-3 overflow-y-auto custom-scrollbar-dark overflow-x-hidden">
          {navItems.map((item) => {
            const Icon = item.icon;
            const isActive = path === item.path || (path.startsWith(item.path) && item.path !== '/') || (item.path==='/qc'&&path==='/copilot');
            return (
              <React.Fragment key={item.name}><Link
                to={item.path==='/forecasting'?forecastHubHref('overview',path==='/forecasting'?search:new URLSearchParams(workspaceMenuQuery(path,search,item.path))):item.path + workspaceMenuQuery(path,search,item.path)}
                aria-current={isActive ? 'page' : undefined}
                onClick={() => setIsMobileMenuOpen(false)}
                title={`${item.name} · ${menuPurposeFor(item.path)?.purpose || ''}`}
                className={`flex items-center ${isSidebarCollapsed ? 'justify-center px-0' : 'gap-3 px-4'} py-3 rounded-lg transition-colors text-sm ${
                  isActive ? 'bg-blue-600 text-white font-bold' : 'text-slate-400 hover:bg-[#1E293B] hover:text-slate-200 font-medium'
                }`}
              >
                <Icon className={`w-5 h-5 shrink-0 ${isActive ? 'text-white' : 'text-slate-400'}`} />
                {!isSidebarCollapsed && <span className="truncate whitespace-nowrap">{item.name}</span>}
              </Link>
              {!isSidebarCollapsed&&item.path==='/forecasting'&&path==='/forecasting'&&<div className="platform-forecast-submenu" role="group" aria-label="해양 예측 세부 메뉴">{forecastHubViews.map((view,index)=>{const chosen=isForecastHubView(search.get('view'))?search.get('view'):'overview';return <Link key={view.id} to={forecastHubHref(view.id,search)} aria-current={!search.has('workspace')&&chosen===view.id?'page':undefined} onClick={()=>setIsMobileMenuOpen(false)}><span>{index+1}</span><span>{view.label}</span></Link>;})}</div>}
              {!isSidebarCollapsed&&item.path==='/data-lake'&&path==='/data-lake'&&<div className="platform-forecast-submenu platform-data-submenu" role="group" aria-label="자료 관리 세부 메뉴"><Link to="/data-lake" aria-current={!search.has('view')?'page':undefined} onClick={()=>setIsMobileMenuOpen(false)}>자료 계보·적재 현황</Link><Link to={sourceExplorerHref(search)} aria-current={search.get('view')==='source-explorer'?'page':undefined} onClick={()=>setIsMobileMenuOpen(false)}>원천 탐색</Link></div>}
              </React.Fragment>
            );
          })}
        </nav>

        {!isSidebarCollapsed&&<div className="platform-sidebar-motto" aria-label="플랫폼 비전"><p>AI로 여는<br/>더 안전한 바다,<br/>더 나은 내일</p><small>Smarter Ocean<br/>Safer Tomorrow</small></div>}
        <div className="p-4 border-t border-slate-800 hidden lg:block platform-sidebar-footer">
          <div
            className={`flex items-center ${isSidebarCollapsed ? 'justify-center' : 'gap-2'} text-slate-400 hover:text-slate-200 cursor-pointer text-sm mb-4 transition-all`}
            onClick={() => setIsSidebarCollapsed(!isSidebarCollapsed)}
          >
            <MenuSquare className="w-5 h-5 shrink-0" />
            {!isSidebarCollapsed && <span className="whitespace-nowrap">메뉴 접기</span>}
          </div>
          {!isSidebarCollapsed && (
            <div className="bg-[#1E293B] p-3 rounded-lg flex items-center justify-between cursor-pointer">
              <div className="flex flex-col">
                <span className="text-xs text-slate-300 font-medium">운영 안내</span>
                <span className="text-[10px] text-slate-500 mt-1">설정 및 실행 상태를 확인하세요.</span>
              </div>
            </div>
          )}
        </div>
      </aside>

      {/* Main Content Area (Light Theme) */}
      <main className="flex-1 flex flex-col overflow-hidden bg-[#F8FAFC] w-full">
        {!compactWorkspace&&<PlatformMasthead onMenu={()=>setIsMobileMenuOpen(true)} onAccess={showAccess}/>}
        {/* Mobile Header */}
        {compactWorkspace&&<header className="lg:hidden h-14 bg-white border-b border-slate-200 flex items-center justify-between px-4 shrink-0">
          <div className="flex items-center gap-2">
            <Waves className="w-6 h-6 text-blue-600" />
            <h1 className="font-bold text-slate-800 text-sm">해양관측 플랫폼</h1>
          </div>
          <button aria-label="메뉴 열기" onClick={() => setIsMobileMenuOpen(true)} className="p-2 -mr-2 text-slate-600">
            <Menu className="w-6 h-6" />
          </button>
        </header>}

        <div className="flex-1 overflow-auto platform-content">
          <Outlet />
          {!sampleMode&&<details ref={accessPanel} id="platform-access-details" className="obs-access-panel platform-access-panel"><summary>검토 환경·담당자 연결·업무 단계</summary><OperatorSession/><WorkflowStatus/><MenuPurpose/></details>}
        </div>
      </main>

      {/* AI Chatbot Floating Component */}
      {!sampleMode&&<Chatbot />}
    </div>
  );
};

export default Layout;
