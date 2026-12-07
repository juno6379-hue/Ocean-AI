import {useEffect,useState} from 'react';
import {useLocation,useNavigate} from 'react-router-dom';
import {Menu,Search,ShieldCheck,Waves} from 'lucide-react';
import {workspaceMenuQuery} from '../data/workspaceMode';
import {platformSearch} from '../data/platformSearch';

export default function PlatformMasthead({onMenu,onAccess}:{onMenu:()=>void;onAccess:()=>void}) {
  const [query,setQuery]=useState('');
  const location=useLocation(),navigate=useNavigate();
  const target=platformSearch(location.pathname);
  useEffect(()=>setQuery(new URLSearchParams(location.search).get('q')||''),[location.pathname,location.search]);
  return <header className="platform-masthead">
    <button className="platform-mobile-menu" type="button" aria-label="메뉴 열기" onClick={onMenu}><Menu size={21}/></button>
    <form role="search" onSubmit={event=>{
      event.preventDefault();
      const next=new URLSearchParams(workspaceMenuQuery(location.pathname,new URLSearchParams(location.search),target.path));
      if(query.trim())next.set('q',query.trim());else next.delete('q');
      next.delete('station');next.delete('station_id');next.delete('item');next.delete('variable_code');
      navigate(target.path+(next.size?'?'+next.toString():''));
    }}>
      <Search size={17} aria-hidden="true"/>
      <input aria-label={target.label} placeholder={target.placeholder} value={query} onChange={event=>setQuery(event.target.value)}/>
      <button type="submit">검색</button>
    </form>
    <svg className="platform-seascape" viewBox="0 0 550 80" preserveAspectRatio="none" aria-hidden="true">
      <defs><linearGradient id="platform-sea" x2="0" y2="1"><stop stopColor="#e0f2ff"/><stop offset="1" stopColor="#91c6e8"/></linearGradient></defs>
      <path fill="#d8ebf8" d="M0 70 50 56 90 59 135 39 155 46 194 15 214 35 234 25 265 49 300 29 345 54 400 47 440 62 490 54 550 64V80H0Z"/>
      <path fill="#aacfe5" d="m90 72 52-17 35 3 27-23 15 9 20-10 25 25 37-10 34 21 34-8 36 10 55-7 30 10V80H90Z"/>
      <path fill="url(#platform-sea)" d="M0 71q85-10 150 0t140 0 140 0 120 0v9H0Z"/>
    </svg>
    <p className="platform-motto">데이터로 만드는<br/><strong>안전한 바다, 지속 가능한 미래</strong></p>
    <button type="button" className="platform-access-button" onClick={onAccess}><ShieldCheck size={18}/><span>조회 모드<small>실행 환경 · 담당자 연결</small></span></button>
    <Waves className="platform-masthead-symbol" size={27} aria-hidden="true"/>
  </header>;
}
