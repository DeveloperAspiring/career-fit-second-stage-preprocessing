# Career Fit · DART 2차 정제

1차에서 선택한 공시 문단을 임베딩하고 사업별 근거를 찾아 후보 문장을 생성한다. **단독 실행**은 모델 다운로드부터 CP2 중간 결과와 CP3 후보 생성까지 진행한다. **마스터 연동**은 별도 저장소의 Java 마스터가 작업을 배정하고 MySQL에 CP4를 채택하는 과정까지 검증한다. 1차와 2차는 직접 통신하지 않는다.

## 다른 PC의 마스터에 연결해 상시 대기

[마스터 PC 설정](https://github.com/DeveloperAspiring/career-fit-master#readme)에서 `init`을 먼저 실행한다. 마스터가 발급한 **secondary.json 한 개**를 안전한 경로로 이 PC에 복사한다. 이 파일에는 접속 주소, 서버 인증서, 단계별 인증키가 들어 있다. 채팅이나 Git으로 공유하지 않는다. 마스터와 이 PC의 시간을 동기화한다. DB 계정, 공유 폴더, 외부에서 이 PC로 들어오는 포트는 필요 없다.

아래 1~2절에서 가상환경과 모델을 준비한 뒤, `Get-ChildItem`으로 CP3를 확인했다면 바로 여기부터 실행한다. 이미 모델이 있으면 다시 다운로드할 필요가 없다. 처음 한 번 저장소 루트에서 `New-Item -ItemType Directory -Force .credentials`를 실행하고 받은 파일을 `.credentials\secondary.json`으로 저장한다.

### 매번 실행할 명령

저장소 루트의 PowerShell 창에서 실행한다. 재시작할 때도 같은 명령을 사용한다.

```powershell
.\.venv\Scripts\python.exe -B -u .\network_worker.py --config .\.credentials\secondary.json --models .\models
```

- `ONLINE SECONDARY`와 `WAITING SECONDARY`가 나오면 정상이다. 창을 열어 둔다. `Ctrl+C`로 종료한다.
- 배정되면 `ASSIGN`이 출력된다. `SUBMIT ACCEPTED`는 마스터가 CP3 후보를 받았다는 뜻이다. 최종 채택은 마스터의 `SECONDARY CP4 ADOPTED`로 확인한다. 완료 후 다시 대기한다.
- `RECONNECT`가 반복되면 인증 파일과 단계, 인증서 유효 기간, 마스터 주소와 방화벽을 확인한다. `Test-NetConnection <마스터IP> -Port 9443`의 IP와 포트를 실제 값으로 바꿔 점검한다. 연결이 끊기면 실행 중인 자식 프로세스를 종료하고 자동 재접속한다.
- 모델은 배정 시 로드한다. 확인과 로딩에 몇 분이 걸릴 수 있다. 외부 모델 경로를 사용했다면 `--models`에 실제 경로를 지정한다. 작업 파일은 `runs/secondary/lease-*`에만 임시 보관한다. 권한 있는 계정으로 실행하고 비정상 종료 후 남은 파일은 작업이 끝난 뒤 점검한다.
- 이 프로세스는 종료할 때까지 대기한다. PC 재부팅 후 자동 시작하려면 Windows 작업 스케줄러의 실행 프로그램에 Python 절대 경로, 인수에 위 명령의 `-B`부터 나머지 부분, 시작 위치에 저장소 루트를 넣는다. 동일 계정으로 한 인스턴스만 실행한다.

## 1. 설치

검증 환경은 Windows x64, PowerShell, Git, Python 3.12 x64, RTX 5060 Ti 16GB, NVIDIA 드라이버 610.88이다. CUDA 13.0용 PyTorch와 llama.cpp를 설치한다. CPU 전용, 다른 OS와 더 작은 GPU의 동작은 확인하지 않았다. 임베딩과 생성 모델을 번갈아 GPU에 올리며 CPU 메모리도 사용한다. 시험 PC의 RAM은 32GB였다. 다른 GPU 작업을 종료하고 SSD 여유 공간 45GB 이상을 권장한다. 설치 중에는 임시 폴더에도 여유 공간이 필요하다.

처음에는 GitHub, PyPI, download.pytorch.org, Hugging Face 및 각 다운로드 서버에 연결해야 한다. [고정 모델 목록](src/secondary_ai/models.json)에는 소스 저장소, 리비전, 파일 크기 및 SHA-256이 있다. 가중치는 Git에 포함하지 않는다. 사용 전에 [Qwen](https://huggingface.co/Qwen/Qwen3-Embedding-4B), [Memorilla](https://huggingface.co/DataPhreak/Memorilla-Gemma4-26B-A4B), [Gemma](https://huggingface.co/google/gemma-4-26B-A4B-it), [GGUF](https://huggingface.co/bartowski/google_gemma-4-26B-A4B-it-GGUF)의 이용 조건을 확인한다. [Memorilla 추론 코드 출처와 라이선스](src/secondary_ai/stanford/SOURCE.md)를 함께 제공한다.

빈 작업 폴더에서 아래 명령을 같은 PowerShell 창에 순서대로 실행한다. 긴 경로를 피하도록 짧은 폴더명을 권장한다. 각 줄에서 오류가 나면 해당 단계부터 다시 진행한다.

```powershell
git clone https://github.com/DeveloperAspiring/career-fit-second-stage-preprocessing.git
Set-Location career-fit-second-stage-preprocessing
python --version
nvidia-smi
python -m venv .venv
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
$models = Join-Path $PWD "models"
& $py -m pip install --no-cache-dir "torch==2.13.0+cu130" --index-url https://download.pytorch.org/whl/cu130
& $py -m pip install --no-cache-dir ".[ai]"
& $py -m pip check
& $py -B -m secondary_ai doctor
```

`CUDA OK`와 GPU 이름을 확인한다. 새 PowerShell 창에서 이어갈 때는 2차 저장소 루트에서 `$py`와 `$models`를 다시 설정한다.

## 2. 모델 다운로드와 단독 실행

```powershell
& $py -B -m secondary_ai.download --models $models
& $py -B -m secondary_ai demo --models $models --output runs/preview
Get-ChildItem runs/preview -Recurse -Filter CP3.json | Get-Content -Encoding utf8 -Raw
```

- 16개 파일이 약 23.1GB다. `All model files verified`가 표시되면 준비가 끝난다. 추론은 로컬에서 진행하며 외부 AI 키나 별도 실험실 폴더가 필요 없다.
- 예제는 가상 기업의 폐배터리 사업 문단 3개다. `CP2`와 `CP3` 경로, 후보 수, `semantic_review REQUIRED`를 확인한다. `FOUND`와 `NO_EVIDENCE` 모두 정상 결과다. 인용 정확도와 문장 의미는 사람이 확인한다. 단독 실행은 예시 식별자를 사용하며 서비스 DB를 변경하지 않는다.
- 개인 입력은 접근 권한이 있는 UTF-8 문서를 한 줄에 한 문단씩 작성하고 `& $py -B -m secondary_ai demo --models $models --input .\sample.txt --output runs/my-first`로 실행한다. 결과 폴더에는 원문과 후보가 남는다. 실행마다 새 폴더를 지정한다.
- 다운로드 중단 시 같은 명령을 재실행한다. `.part` 이어받기를 지원한다. 지문이 다르면 해당 파일을 전용 모델 폴더 밖으로 옮긴 뒤 다시 받는다. `& $py -B -m secondary_ai.download --models $models --verify-only`로 오프라인 검사가 가능하다. 실행 시에도 전체 모델 지문을 검사하므로 디스크 속도에 따라 몇 분 걸릴 수 있다.
- `CUDA unavailable`, DLL 오류, 메모리 부족이 발생하면 64비트 Python 버전, 드라이버의 CUDA 13.0 지원, Microsoft Visual C++ x64 런타임, `pip check`, `doctor`, GPU 여유 메모리를 순서대로 확인한다. 실모델을 불러오지 못하면 실행을 중단한다.

## 3. Java 마스터와 MySQL 연동

추가로 JDK 21과 MySQL Server 8.0이 필요하다. `java`, `javac`, `python`이 PATH에 있어야 한다. MySQL의 기본 설치 위치는 `%ProgramFiles%\MySQL\MySQL Server 8.0\bin`이다. 첫 Maven 빌드에는 인터넷 연결이 필요하다. 위 2차 저장소 루트에서 같은 창으로 진행한다.

```powershell
Set-Location ..
git clone --recurse-submodules https://github.com/DeveloperAspiring/career-fit-master.git
Set-Location career-fit-master
.\mvnw.cmd -B -ntp clean verify
& $py -B scripts/check-bundled-ai.py --models $models
Get-ChildItem runs -Directory -Filter "trial-*" | Sort-Object LastWriteTime -Descending | Select-Object -First 1 | ForEach-Object { Get-Content -Raw -Encoding utf8 (Join-Path $_.FullName "secondary-check.json") }
```

이미 받은 마스터는 호환되는 최신 버전으로 갱신하고 `git submodule update --init --recursive`를 실행한다. 마스터는 자신이 고정한 `slave/secondary` 코드와 위 Python 환경 및 모델 폴더를 사용한다. 같은 프로젝트에서 Maven 명령은 한 번에 하나만 실행한다.

**성공 기준**은 `BUILD SUCCESS`, `temporary MySQL stopped`, `SECONDARY CP4 ADOPTED`와 보고서의 `runtime=bundled`, `live=true`, `adopted` 값이다. 합성 공시와 1차 시험 경로에서 시작해 실제 2차 모델을 실행한다. 마스터가 1차 채택본, 2차 배정, CP2, CP3 검증과 CP4 저장을 관리한다. 임시 MySQL은 로컬 임의 포트에서만 실행하고 종료한다. 보고서는 `runs/trial-…`에 남는다. 기존 DB와 수집 API, 1차 실모델은 사용하지 않는다. 이 명령은 일회성 인수 시험이다.

## API와 회귀 시험

- 마스터의 `SecondaryMaster.runBundled`가 [004 메시지](WIRE.md)로 [2차 처리기](src/secondary/pipeline.py)를 감독한다. `& $py -B -m secondary_ai profile`로 코드와 모델의 고정 프로필을 출력한다. 실제 배정에서는 마스터가 승인한 프로필과 일치해야 한다. 2차에는 DB 쓰기 권한이 없다.
- 일반 [표준 입출력 진입점](src/secondary/__main__.py)은 `--wire 004 --backend secondary_ai.runtime`을 지원한다. 직접 호스팅할 때 `SECONDARY_MODELS`, `SECONDARY_RUN`과 `--worker`, `--artifacts`, `--state`가 필요하다. 마스터 시험은 전용 호스트가 경로와 통신을 관리한다.
- GPU 없이 코드만 검사할 때는 별도 가상환경에서 2차 저장소 루트 기준 `python -m pip install .`, `python -B -m unittest discover -s tests`를 실행한다. 배정·재개·검증은 대역으로 시험한다. 마스터 DDL 검사 한 건은 단독 복제에서 생략한다. `DART_MASTER_ROOT`를 마스터 절대 경로로 지정하면 포함된다.

## 모델 응답 오류와 재시도

이번 버전은 마스터와 검증용 서브모듈을 먼저 갱신하고 새 프로필을 승인한 후 연결한다. 기존 인증 파일과 모델 파일은 그대로 사용할 수 있다. 네트워크 실행은 저장소의 `src`를 읽는다. 독립 실행용으로 설치한 패키지도 갱신할 때는 같은 가상환경에서 `& $py -m pip install --no-deps .`를 실행한다.

1. 모델 전환 시 GPU 인코더 가중치 참조를 해제한다. 이후 검색 쿼리를 임베딩할 때 검증된 로컬 인코더를 다시 로드한다.
2. 그룹별 후보는 2개, 최종 문장은 5개까지 허용한다. 유효한 원문 번호는 해당 그룹 또는 최종 후보에서 결정한다. 응답의 형식이나 인용에 문제가 있으면 허용 번호를 안내하고 입력 예산과 임대가 유효한 동안 최대 세 번 생성한다. 마지막 생성에는 허용된 단일 원문 번호를 붙인 한 줄 또는 `없음`만 생성하도록 llama.cpp 문법을 적용하고, 같은 인용 검사를 다시 수행한다. 이 검사는 문장의 의미까지 보증하지 않으므로 채택 후에도 의미 검토가 필요하다. 잘못된 줄을 임의로 잘라 내거나 추측한 번호로 교체하지 않는다.
3. 한도를 소진하면 작업자는 `SECONDARY ERROR`에 작업·실행·임대 번호와 범주·실패 단계·세부 코드를 출력한다. `EXTRACT_6`은 6번째 그룹이다. 원문, 프롬프트, 모델 답변, 인증정보는 전송 오류에 포함하지 않는다.
4. 마스터가 작업을 재배정하면 이전 임대의 검증된 CP2만 재사용할 수 있다. CP2 이전 실패는 새 임대에서 원래 입력부터 다시 처리한다. 보류된 작업은 슬레이브 재시작으로 해제되지 않는다. [마스터의 기록 조회와 복구 절차](https://github.com/DeveloperAspiring/career-fit-master#readme)를 참조한다.
