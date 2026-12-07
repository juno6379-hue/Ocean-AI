import {facilityType} from '../data/facilityPresentation';

// Exact station_metadata.network_type values; symbols are a UI key, not inferred taxonomy.
export function FacilitySymbol({ type, className = 'w-4 h-4' }: { type: string | null; className?: string }) {
  const facility=facilityType(type);
  return <svg aria-hidden="true" data-facility-type={facility.value} viewBox="0 0 24 24" className={className} style={{color:facility.color}} fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={facility.path}/></svg>;
}
