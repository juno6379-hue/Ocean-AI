import {facilityType} from './facilityPresentation';

type StationReference={station_id:string;network_type?:string|null};
/** A category is shared only when every exact linked station has the same reference category. */
export function facilityForStationCodes(codes:string[],references:StationReference[]):string {
 const categories=new Set(codes.map(code=>{
  const exact=references.filter(row=>row.station_id===code);
  return facilityType(exact.length===1?exact[0].network_type:null).value;
 }));
 return categories.size===1?[...categories][0]:facilityType(null).value;
}
