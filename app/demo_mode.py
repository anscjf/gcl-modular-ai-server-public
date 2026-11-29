"""Explicit local demo fixtures and bounded parsing; no network or provider calls."""
import re
from fastapi import HTTPException

PROVIDER = '로컬 데모'
MODEL = '데모 · 규칙 해석'
EXAMPLES = ['차양 돌출 1.1m', '방위각 180도, 차양 낙차 0.1m', '지붕 경사 12도, 개구율 45%', '전열교환 효율 75%', '자료 조건 반영']
FIXTURE_ID = 'demo_fixture:classroom-brief-v1'
FIXTURE_TEXT = '시연용 가상 교실. 교실당 30명. 계획 예산 2억원. 실제 발주 문서나 현장 조사 결과 아님.'


def mode(value):
    selected = str(value).strip().lower()
    if selected not in ('demo', 'live'):
        raise HTTPException(422, '실행 모드 오류. demo 또는 live 필요')
    return selected


def compile_local(request, evidence):
    """Only explicit, supported numeric commands; no pretended language model."""
    patterns = [
        ('projection_m', r'차양\s*(?:돌출|길이)?|돌출(?:\s*길이)?', '차양 돌출'),
        ('drop_m', r'(?:차양\s*)?낙차', '차양 낙차'),
        ('azimuth_deg', r'방위각', '방위각'),
        ('roof_slope_deg', r'지붕\s*경사(?:각)?', '지붕 경사'),
        ('porosity_pct', r'(?:외피\s*)?개구율', '외피 개구율'),
        ('erv_efficiency', r'(?:전열교환(?:기)?|환기)\s*효율', '전열교환 효율'),
        ('occupants_per_classroom', r'교실당|재실\s*인원|인원', '교실당 인원'),
        ('budget_krw', r'(?:계획\s*)?예산', '예산'),
        ('site_width_m', r'부지\s*폭', '부지 폭'),
        ('site_depth_m', r'부지\s*깊이', '부지 깊이'),
        ('setback_m', r'이격거리', '이격거리'),
        ('wall_u', r'외벽\s*열관류율', '외벽 열관류율'),
        ('window_shgc', r'창호\s*일사취득계수', '창호 일사취득계수'),
    ]
    changes = []
    for field, label_pattern, label in patterns:
        pattern = r'(?:'+label_pattern+r')\s*(?:은|는|을|를|:|=)?\s*(-?\d[\d,]*(?:\.\d+)?)\s*(억원|억|만원|만|천원|천|%|퍼센트|mm|cm|m|도|명|원)?'
        for found in re.finditer(pattern, request, re.I):
            value = float(found.group(1).replace(',', ''))
            unit = (found.group(2) or '').lower()
            factor = 1e8 if unit.startswith('억') else 1e4 if unit.startswith('만') else 1e3 if unit.startswith('천') else .01 if unit in ('%', '퍼센트', 'cm') else .001 if unit == 'mm' else 1
            if field == 'porosity_pct' and unit in ('%', '퍼센트'):
                factor = 1
            changes.append({'field': field, 'value': value*factor, 'origin': 'user_explicit',
                            'source_id': '', 'quote': found.group(0).strip(), 'reason': label+' 요청값 반영'})
    if re.search(r'(자료|샘플)\s*조건\s*반영', request):
        present = {c['field'] for c in changes}
        for item in evidence:
            if item['field'] not in present:
                changes.append({'field': item['field'], 'value': item['value'], 'origin': 'source',
                                'source_id': item['source_id'], 'quote': item['quote'], 'reason': '선택 자료 조건 반영'})
                present.add(item['field'])
    unresolved = ['데모 범위: 명시 수치 변경과 자료 조건 반영만 지원. 자유 서술·외부 검색·설계 추론 미실행']
    if not changes:
        unresolved.insert(0, '해석 가능한 수정 조건 없음. 지원 예시: 차양 돌출 1.1m / 방위각 180도 / 전열교환 효율 75%')
    return {'title': '데모 설계 수정', 'changes': changes[:12], 'unresolved': unresolved}


def research_fixture(p):
    conditions = [
        {'field': 'occupants_per_classroom', 'value': 30, 'quote': '교실당 30명', 'reason': '가상 교실 인원'},
        {'field': 'budget_krw', 'value': 200000000, 'quote': '계획 예산 2억원', 'reason': '가상 계획 예산'},
    ]
    proposals = [{**c, 'source_id': FIXTURE_ID, 'source_verified': False,
                  'demo_fixture': True, 'fixture_quote_verified': c['quote'] in FIXTURE_TEXT, 'applied': False}
                 for c in conditions]
    return {
        'mode': 'demo', 'provider': PROVIDER, 'model': '데모 · 샘플 자료', 'status_label': '데모 · 샘플 자료',
        'blocks': [{'text': '시연용 가상 자료의 인원·예산 조건. 외부 검색과 첨부 문서 해석 미실행. 실제 현장 적용 전 원자료 확인 필요.', 'citations': []}],
        'sources': [{'id': FIXTURE_ID, 'title': '시연용 가상 교실 조건', 'kind': 'demo_fixture',
                     'text': FIXTURE_TEXT, 'real_world_verified': False}],
        'web_results': [], 'proposals': proposals, 'rejected': [], 'search_errors': [],
        'usage': {'provider_calls': 0, 'input_tokens': 0, 'output_tokens': 0},
        'parameters': p.parameters.model_dump(), 'query': p.query, 'document_ids': p.document_ids,
        'search_web': False, 'search_web_requested': p.search_web, 'applied': False,
        'demo': {'network_calls': 0, 'external_search_performed': False, 'documents_analyzed': False,
                 'fixture_id': FIXTURE_ID, 'real_world_evidence': False},
    }
