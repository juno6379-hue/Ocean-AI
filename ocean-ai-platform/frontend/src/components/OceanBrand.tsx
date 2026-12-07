import {useId} from 'react';

export default function OceanBrand({className=''}:{className?:string}) {
  const gradient=useId();
  return <svg className={className} viewBox="0 0 64 48" fill="none" aria-hidden="true">
    <defs><linearGradient id={gradient} x1="5" y1="6" x2="56" y2="39" gradientUnits="userSpaceOnUse"><stop stopColor="#0079ff"/><stop offset=".55" stopColor="#16c3ff"/><stop offset="1" stopColor="#1392e4"/></linearGradient></defs>
    <path d="M3 20C13 1 22 14 31 15C41 16 45-3 61 9C49 5 46 23 33 24C20 25 16 12 3 20Z" fill={'url(#'+gradient+')'}/>
    <path d="M3 33C14 16 22 27 31 28C42 29 46 12 61 23C49 20 46 37 33 38C20 39 16 27 3 33Z" fill={'url(#'+gradient+')'} opacity=".9"/>
  </svg>;
}
