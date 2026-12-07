/** Header search promises only the search supported by the destination page. */
export function platformSearch(path:string) {
  const modes:Record<string,{path:string;label:string;placeholder:string}>={
    '/equipment':{path:'/equipment',label:'장비·시설 검색',placeholder:'관측소, 시설 유형, 장비 기록을 검색하세요…'},
    '/service-monitoring':{path:'/service-monitoring',label:'서비스·로그 검색',placeholder:'서비스명, 이벤트, 로그를 검색하세요…'},
    '/reports':{path:'/reports',label:'문서 검색',placeholder:'문서명, 키워드, 보고서 내용을 검색하세요…'},
    '/mlops':{path:'/mlops',label:'모델 검색',placeholder:'모델명, 대상, 버전을 검색하세요…'},
    '/data-lake':{path:'/data-lake',label:'원천 코드 검색',placeholder:'원천 코드 카탈로그를 검색하세요…'},
    '/operations-support':{path:'/operations-support',label:'운영 기능 검색',placeholder:'조위, 알림, 시스템 기능을 검색하세요…'},
  };
  return modes[path]||{path:'/observations',label:'관측소 검색',placeholder:'관측소명 또는 관측소 코드를 검색하세요…'};
}
