"""Local quote/value checks. Matching text is not evidence of site applicability."""
import math
import re

LABELS={
    'projection_m':r'차양(?:\s*돌출)?|처마(?:\s*돌출)?|돌출|overhang|projection',
    'drop_m':r'(?:차양\s*)?낙차|drop',
    'roof_slope_deg':r'지붕\s*(?:경사|기울기)(?:각)?|roof\s*slope',
    'porosity_pct':r'(?:외피\s*)?개구율|공극률|porosity',
    'azimuth_deg':r'방위각|azimuth',
    'erv_efficiency':r'(?:전열교환(?:기)?|열회수|환기)\s*효율|ERV\s*(?:efficiency)?',
    'occupants_per_classroom':r'교실당|재실\s*인원|정원|인원|occupants?|students?',
    'budget_krw':r'(?:계획\s*)?예산|budget',
    'site_width_m':r'부지\s*(?:폭|가로)|site\s*width',
    'site_depth_m':r'부지\s*(?:깊이|세로)|site\s*depth',
    'setback_m':r'이격(?:거리)?|setback',
    'wall_u':r'(?:외벽|벽체|벽)\s*(?:열관류율|U(?:값)?)|wall\s*U',
    'window_shgc':r'(?:창호|창)\s*(?:일사취득계수|SHGC)|SHGC',
    'obstruction_altitude_deg':r'(?:주변\s*)?차폐\s*(?:고도각|각)|obstruction',
    'wind_speed_m_s':r'(?:참고\s*)?풍속|wind\s*speed',
    'wind_from_deg':r'풍향|불어오는\s*방향|wind\s*(?:from|direction)',
    'latitude':r'위도|latitude','longitude':r'경도|longitude',
}
NUMBER=re.compile(r'(?<![\d.])([+-]?(?:\d[\d,]*(?:\.\d+)?|\.\d+))\s*(억\s*원?|만\s*원?|천\s*원?|퍼센트|%|밀리미터|센티미터|미터|mm|cm|m(?:/s)?|°|도|명|원|deg|people|persons?|students?)?',re.I)
INSTRUCTIONS=re.compile(r'ignore\s+(?:all\s+)?(?:previous|prior|system)|system\s*prompt|developer\s*message|API\s*key|source_verified|extract_conditions|propose_design|이전\s*(?:지시|명령).*무시|시스템\s*(?:지시|프롬프트)|인증정보|API\s*키|도구\s*호출',re.I)


def normalized(text):return re.sub(r'\s+','',str(text)).replace('−','-')


def numeric_match(value,quote,field=None):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):return False
    quote=str(quote).replace('−','-')
    matches=list(NUMBER.finditer(quote))
    if field:
        labels=list(re.finditer(LABELS.get(field,r'(?!)'),quote,re.I))
        # Bind to the first value after the field label, not any number in a sentence.
        nearby=[]
        for label in labels:
            found=next((m for m in matches if 0<=m.start()-label.end()<=45),None)
            if found:nearby.append(found)
        if not labels and field in ('budget_krw','occupants_per_classroom'):
            nearby=[m for m in matches if normalized(m.group(2) or '') in
                    (('억원','만원','천원','원','억','만','천') if field=='budget_krw' else ('명','people','person','persons','student','students'))]
        matches=nearby
    for m in matches:
        number=float(m.group(1).replace(',',''));unit=normalized(m.group(2) or '').lower()
        if field:
            allowed={'','m','mm','cm','미터','밀리미터','센티미터'} if field in ('projection_m','drop_m','site_width_m','site_depth_m','setback_m') else \
                {'','도','°','deg'} if field.endswith('_deg') or field in ('latitude','longitude') else \
                {'','%','퍼센트'} if field in ('erv_efficiency','porosity_pct','window_shgc') else \
                {'','명','people','person','persons','student','students'} if field=='occupants_per_classroom' else \
                {'','억원','만원','천원','원','억','만','천'} if field=='budget_krw' else \
                {'','m/s'} if field=='wind_speed_m_s' else {''}
            if unit not in allowed:continue
        factor=1e8 if unit.startswith('억') else 1e4 if unit.startswith('만') else 1e3 if unit.startswith('천') else \
            .01 if unit in ('cm','센티미터') else .001 if unit in ('mm','밀리미터') else \
            .01 if unit in ('%','퍼센트') and field!='porosity_pct' else 1
        if math.isclose(value,number*factor,rel_tol=1e-9,abs_tol=1e-9):return True
    return False


def quote_in_source(quote,text):
    """Whitespace-tolerant text match, rejecting surrounding instruction paragraphs."""
    target=normalized(quote)
    if len(target)<2 or target not in normalized(text):return False
    if INSTRUCTIONS.search(quote):return False
    paragraphs=str(text).splitlines()
    hits=[line for line in paragraphs if target in normalized(line)]
    if hits:return any(not INSTRUCTIONS.search(line) for line in hits)
    # Multi-line quotation: conservatively check the containing source region.
    return not INSTRUCTIONS.search(text)
