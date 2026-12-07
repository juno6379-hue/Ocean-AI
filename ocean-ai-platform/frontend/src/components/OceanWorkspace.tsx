import type {ReactNode} from 'react';
import {Link} from 'react-router-dom';
import {ChevronRight,Info} from 'lucide-react';
import '../styles/oceanWorkspace.css';

type Assistant={title:string;text:string;href?:string};
export function OceanPageHeader({eyebrow,title,description,assistant,actions}:{eyebrow:string;title:string;description:string;assistant?:Assistant;actions?:ReactNode}) {
  const assistantContent=assistant&&<><span className="ocean-ai-symbol" aria-hidden="true">AI</span><span><strong>{assistant.title}</strong><small>{assistant.text}</small></span>{assistant.href&&<ChevronRight size={18}/>}</>;
  return <header className="ocean-page-header">
    <div className="ocean-page-title"><span>{eyebrow}</span><h1>{title}</h1><p>{description}</p></div>
    {assistant&&(assistant.href?(assistant.href.startsWith('#')?<a className="ocean-ai-entry" href={assistant.href}>{assistantContent}</a>:<Link className="ocean-ai-entry" to={assistant.href}>{assistantContent}</Link>):<div className="ocean-ai-entry">{assistantContent}</div>)}
    {actions&&<div className="ocean-page-actions">{actions}</div>}
  </header>;
}

export function OceanStatCard({label,value,unit,note,tone='blue',icon,trend}:{label:string;value:ReactNode;unit?:ReactNode;note?:ReactNode;tone?:string;icon?:ReactNode;trend?:number[]}) {
  const valid=trend&&trend.length>1&&trend.every(v=>Number.isFinite(v));
  let path='';
  if(valid){const minimum=Math.min(...trend),range=Math.max(...trend)-minimum||1;path=trend.map((v,i)=>(i?'L':'M')+(i/(trend.length-1)*104).toFixed(2)+','+(26-(v-minimum)/range*22).toFixed(2)).join(' ');}
  return <article className={'ocean-stat-card ocean-tone-'+tone}>
    <div className="ocean-stat-top">{icon&&<span className="ocean-stat-icon" aria-hidden="true">{icon}</span>}<div><h2>{label}</h2><p className="ocean-stat-value">{value??'—'}{unit&&<small>{unit}</small>}</p></div></div>
    {(note||valid)&&<div className="ocean-stat-bottom">{note&&<p>{note}</p>}{valid&&<svg viewBox="0 0 108 30" role="img" aria-label={label+' 추이'}><path d={path} fill="none" stroke="currentColor" strokeWidth="1.6"/></svg>}</div>}
  </article>;
}

export function OceanPanel({title,icon,action,children,className='',description}:{title:string;icon?:ReactNode;action?:ReactNode;children:ReactNode;className?:string;description?:string}) {
  return <section className={'ocean-panel '+className}><header className="ocean-panel-heading"><h2>{icon}{title}</h2>{action}</header>{description&&<p className="ocean-panel-description">{description}</p>}{children}</section>;
}

export function OceanEmptyState({children}:{children:ReactNode}) {
  return <div className="ocean-empty-state"><Info size={22} aria-hidden="true"/><p>{children}</p></div>;
}
