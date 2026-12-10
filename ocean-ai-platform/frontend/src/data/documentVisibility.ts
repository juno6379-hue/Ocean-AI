import {useEffect,useState} from 'react';

/** Pauses browser polling; persisted server-side training continues independently. */
export function useDocumentVisible(){
 const [visible,setVisible]=useState(()=>typeof document==='undefined'||document.visibilityState!=='hidden');
 useEffect(()=>{const update=()=>setVisible(document.visibilityState!=='hidden');document.addEventListener('visibilitychange',update);update();return()=>document.removeEventListener('visibilitychange',update);},[]);
 return visible;
}
