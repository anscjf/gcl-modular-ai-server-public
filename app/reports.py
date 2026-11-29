import html, json, os
from .store import DATA

def report_html(result,job_id):
    e=lambda x:html.escape(str(x))
    p=result['project'];rows=''
    for c in result['candidates']:
        rows+=f"<tr><th>{e(c['name'])}</th><td>{c['projection']} m</td><td>{c['chord_angle_deg']}°</td><td>{c['summer_shade_pct']}%</td><td>{c['winter_admission_pct']}%</td><td>{c['loads']['cooling_sensible_kw']} kW</td></tr>"
    notes=''.join(f'<li>{e(v)}</li>' for v in result['limitations'])
    issues=''.join(f'<li>{e(v)}</li>' for v in result['site']['issues'])
    return f'''<!doctype html><html lang="ko"><meta charset="utf-8"><title>{e(p['name'])} 검토 결과</title>
    <style>body{{font:15px/1.8 system-ui,sans-serif;max-width:1050px;margin:50px auto;color:#213932;padding:30px}}h1{{font-size:30px}}h2{{font-size:20px;margin-top:38px}}table{{border-collapse:collapse;width:100%}}td,th{{padding:12px;text-align:left;border-bottom:1px solid #d5ded7}}.meta{{color:#627469}}pre{{white-space:pre-wrap;background:#f3f5ef;padding:20px;font-size:12px}}@media print{{button{{display:none}}body{{margin:0;padding:15px}}}}</style>
    <button onclick="window.print()">인쇄 / PDF 저장</button><h1>{e(p['name'])}</h1><p class="meta">모듈러 교실 배치·외피 검토 · {e(job_id)} · {e(result['engine_version'])}</p>
    <p>{'예시 입력으로 실행한 결과입니다.' if p['source']=='example' else '사용자 입력으로 실행한 결과입니다.'} 공공데이터 실측 확인은 포함하지 않았습니다.</p>
    <h2>부지 조건</h2><p>{e(p['location_label'])} · {p['latitude']}, {p['longitude']} · {result['site']['area_m2']} m² · {'2동 단층' if p['layout']=='two' else '4동 + 4동 적층'} · 방위각 {p['azimuth_deg']}°</p><ul>{issues}</ul>
    <h2>외피 대안</h2><table><tr><th>대안</th><th>돌출</th><th>차양 경사</th><th>여름 차폐</th><th>겨울 유입</th><th>냉방 현열</th></tr>{rows}</table>
    <h2>결로 선별 검토</h2><p>입력 조건의 이슬점 {result['condensation']['dewpoint_c']}℃ · 평면 벽체 추정 표면온도 {result['condensation']['wall_surface_estimate_c']}℃</p><p>{e(result['condensation']['method'])}</p>
    <h2>계산 범위</h2><ul>{notes}</ul><p>{e(result['search_method'])}</p>
    <h2>입력 기록</h2><pre>{e(json.dumps(p,ensure_ascii=False,indent=2))}</pre></html>'''

class Artifacts:
    def __init__(self):
        self.mode=os.getenv('ARTIFACT_BACKEND','local')
        if self.mode=='s3':
            import boto3
            self.bucket=os.environ['S3_BUCKET'];self.s3=boto3.client('s3',endpoint_url=os.getenv('S3_ENDPOINT_URL'))
        else:self.root=DATA/'artifacts';self.root.mkdir(parents=True,exist_ok=True)
    def put(self,job_id,content):
        key=f'{job_id}.html'
        if self.mode=='s3':self.s3.put_object(Bucket=self.bucket,Key=key,Body=content.encode('utf-8'),ContentType='text/html; charset=utf-8')
        else:
            tmp=self.root/(key+'.tmp');tmp.write_text(content,encoding='utf-8');tmp.replace(self.root/key)
        return key
    def get(self,key):
        if not key or '/' in key or '\\' in key or not key.endswith('.html'):raise ValueError('Invalid artifact key')
        if self.mode=='s3':return self.s3.get_object(Bucket=self.bucket,Key=key)['Body'].read().decode('utf-8')
        return (self.root/key).read_text(encoding='utf-8')
