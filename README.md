# Career Fit · DART 2차 정제

[공통 마스터](https://github.com/DeveloperAspiring/career-fit-master)가 채택한 1차 블록을 입력으로 받아 키워드·후보 그룹을 추출하고 원문을 인용하는 종합 결과를 제출한다. DB 배정과 최종 CP4 채택은 마스터가 담당한다.

## 빠른 실행

Windows PowerShell에서 Git과 Python 3.12를 사용한다. 처음 설치할 때 PyPI 연결이 필요하다. 아래 명령은 별도 가상환경에 [패키지](pyproject.toml)와 NumPy, SciPy를 설치한다.

```powershell
git clone https://github.com/DeveloperAspiring/career-fit-second-stage-preprocessing.git
Set-Location career-fit-second-stage-preprocessing
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --disable-pip-version-check .
.\.venv\Scripts\python.exe -B -m secondary --help
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
```

도움말이 출력되고 독립 시험 45건이 통과한다. 46건 중 한 건은 마스터 DDL과의 대조로, 단독 복제에서는 건너뛴다. 마스터의 서브모듈로 실행하면 모두 검사한다. 별도 마스터 복제본이 있다면 그 루트 절대 경로를 `DART_MASTER_ROOT`로 지정해도 된다.

[프로세스 시험](tests/test_pipeline.py)은 임시 폴더와 [모델 대역](tests/stub_backend.py)으로 등록, 잘못된 입력 거부, 배정 수락, CP2와 CP3, 중단 후 재기동을 검증한다. GPU와 DB가 없어도 실행할 수 있다.

## 실제 작업 실행

일반 진입점은 `python -m secondary --worker ID --artifacts ROOT --state PRIVATE --backend MODULE`이다. 신뢰된 부모 프로세스가 인수를 제공하고 표준 입출력으로 통신한다. ROOT와 PRIVATE는 미리 생성한 별도 디렉터리다. MODULE의 `create()`가 설치된 모델과 고정 프로필을 제공해야 한다. 이 저장소에는 가중치가 없다.

- [전송 계약](WIRE.md)과 [메시지 어댑터](src/secondary/interop.py)를 참조한다. `--wire 004`는 마스터와의 호환 모드다.
- [처리 단계](src/secondary/pipeline.py)에서 인코딩, 검색, 그룹별 추출, 종합과 인용 검사를 실행한다. 모델은 [Backend](src/secondary/synthesis.py)로 주입한다.
- Java와의 추가 연동 시험은 마스터 README에서 실행한다. 마스터가 고정한 1차 버전과 합성 예시가 필요하다. 실제 사용 전에는 원문 사용권, 저장소 접근 권한과 의미 검토를 별도로 확인한다.
