# 겹 · GCL 모듈러 설계 스튜디오

모듈러 건축의 초기 설계안을 만들고, 대지·기후 조건과 구조·환경 성능을 비교하는 웹 스튜디오입니다. FastAPI 서버와 브라우저 편집기에서 대안을 검토하고 Blender로 모델·도면·렌더를 생성합니다.

## 주요 기능

| 작업 | 결과 |
| --- | --- |
| 대지 검토 | 주소·좌표·필지, 기상 자료, 설계에 적용할 근거 확인 |
| 설계안 편집 | 모듈과 외피 조건 설정, 대안 비교, 수량·비용 검토 |
| 성능 검토 | 일사량 비교, 구조 해석(FEM), 기류 해석(CFD) |
| 결과 내보내기 | GLB·Blender 모델, DXF·SVG 도면, CSV 수량표, PDF 보고서 |

## 로컬 실행

Python 3.12를 사용합니다. 아래 예시는 Windows의 PowerShell 7 기준입니다. 수치 예측 모델은 `assemble_payload.py`가 저장소의 세 조각을 SHA-256으로 확인한 뒤 복원합니다. 모델 복원 명령은 작업 폴더마다 한 번 실행합니다.

```powershell
git clone https://github.com/anscjf/gcl-modular-ai-server-public.git
cd gcl-modular-ai-server-public
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
.\.venv\Scripts\python.exe assemble_payload.py
$env:API_TOKEN = Read-Host '새 로컬 API 키' -MaskInput
$env:MODULAR_SEED_PUBLIC_MODELS = '1'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

브라우저에서 [스튜디오](http://127.0.0.1:8000/), [기존 편집기](http://127.0.0.1:8000/classic), [API 문서](http://127.0.0.1:8000/docs)를 엽니다. 스튜디오의 API 키 입력에는 실행할 때 설정한 값을 사용합니다. 모델 생성과 렌더 기능을 쓰려면 Blender 5.1.1을 설치하고 `BLENDER_EXECUTABLE`에 실행 파일 경로를 지정합니다.

## 저장소 구성

| 경로 | 역할 |
| --- | --- |
| `app/` | API, 프로젝트·작업 저장, 설계·성능 검토와 보고서 |
| `web/` | 설계 스튜디오, 3D 뷰어와 분석 화면 |
| `blender/` | 모델 생성, 렌더, 도면·수량 내보내기 작업 |
| `resources/` | 기본 모델, 공개 예시, 수치 예측 학습 자료와 보고서 글꼴 |
| `payload_parts/` | 대용량 수치 예측 모델의 분할 파일과 검증 목록 |
| `Dockerfile`, `render.yaml`, `render_start.py` | Docker 이미지와 Render 배포 설정 |

## 배포와 데이터

- `render.yaml`은 Docker 웹 서비스 하나를 Free 플랜으로 구성합니다. `render_start.py`는 Render가 할당한 호스트와 `PORT`를 사용하고, `/health`에서 상태를 확인합니다.
- 배포용 `API_TOKEN`은 Render에서 생성합니다. Claude 기반 문서·설계 지원이 필요한 환경에만 서버 변수 `ANTHROPIC_API_KEY`를 등록합니다.
- 이 배포 설정의 SQLite 프로젝트와 작업 산출물은 임시 디스크에 저장됩니다. 결과 파일은 스튜디오에서 내려받을 수 있습니다. Blender 작업은 요청의 모델 규모와 배포 자원에 따라 소요 시간이 달라집니다.
- Git에는 앱 소스와 패키지된 예시가 들어 있습니다. 작업 데이터, 로그, 로컬 설정과 키는 별도로 관리합니다.

## 라이선스

저장소 루트에는 별도 라이선스가 명시되어 있지 않습니다. 포함된 [Three.js](web/vendor/three/LICENSE)와 [Pretendard 글꼴](web/vendor/fonts/Pretendard-LICENSE.txt), [보고서 글꼴](resources/fonts/OFL.txt)은 각각의 라이선스를 따릅니다.
