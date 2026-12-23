# 019 v1 입출력 상세

[검사 코드](src/secondary/contracts.py)를 같이 읽는다. 아래 형식은 격리 프로세스 간 계약이다. 공개 네트워크에서 인증 없이 사용하지 않는다.

## T013 · 제어와 보고

입력은 한 줄당 LF 포함 최대 65536바이트다. 중복 키, 실수, 알 수 없는 필드, 잘못된 ID는 거부한다. 시각은 UTC 마이크로초 Z, 양의 BIGINT 식별자는 문자열이다. 원문 내 블록 번호와 범위는 0부터 가능한 정수다. 모든 지문은 소문자 SHA-256이다.

| 방향 | schema | 주요 필드와 동작 |
|---|---|---|
| 출력 | secondary-control-v1 | worker_id, stage=SECONDARY, message_type은 REGISTER 또는 HEARTBEAT 또는 CONTROL_REJECTED. 기본 15초 간격은 설정할 수 있다 |
| 입력 | secondary-assignment-v1 | stage, worker_id, task_id, attempt_id, lease_epoch, corp_code, receipt_no, version_id, input_result_id, input_validity_version, release_id, policy_version, input_manifest_ref, input_hash, accept_by, lease_until, run_until, resume |
| 출력 | secondary-report-v1 | worker_id, task_id, attempt_id, lease_epoch, message_id, message_type, body, payload_hash |
| 입력 | secondary-ack-v1 | worker_id, message_id, payload_hash, decision. ACK 대상의 저장된 봉투로 작업과 실행을 복원한다 |
| 입력 | secondary-renew-v1 | worker_id, task_id, attempt_id, lease_epoch, lease_until. 실행 중 만료 전에만 연장하고 run_until을 넘기지 않는다 |
| 입력 | secondary-revoke-v1 | worker_id, task_id, attempt_id, lease_epoch. 추가 보고와 같은 임대 재전송을 중단한다 |

배정 직후 ACCEPT의 body는 빈 객체다. ACCEPTED를 받은 뒤에만 연산한다. PROGRESS는 substep, progress_seq, processed, total을 포함하고 같은 단계의 완료량이 증가해야 한다. CHECKPOINT와 SUBMIT은 point, ordinal, substep, input_hash, artifact_ref, artifact_hash, format_version을 보낸다. 각각 CP2/1/CANDIDATES_READY, CP3/0/SUBMIT_CANDIDATE를 사용한다. ERROR는 substep, code, last_checkpoint_id만 보낸다. 마지막 ID는 마스터가 배정에 명시한 재개 ID 또는 null이다. 원문, 프롬프트와 외부 예외는 오류 메시지에서 제외한다.

영속 저널에 보고를 기록한 뒤 보낸다. 응답이 없으면 다음 생존 신호 때 미확인 보고를 같은 UUID·지문으로 재전송한다. STALE·REJECTED 또는 종료 보고 ACK는 해당 임대의 출력을 닫는다. 종료 보고 대기 중인 경우 앞선 보고 ACK로 종료 보고를 없애지 않는다. 재시작하면 미확인 봉투만 재전송하고 같은 임대로 연산을 재개하지 않는다. 최종 기한과 재시도는 마스터가 결정한다. 권한 회수 시 계산 중인 호출은 반환까지 남을 수 있으나 결과 보고는 차단한다.

## CP0 입력 투영

input_hash는 secondary-input-v1 매니페스트 정규 JSON의 지문이다. artifact_hash는 원본 JSONL 전체 바이트 지문이다. 대상 외 행은 해석하지 않는다. 경로 참조는 ROOT 기준 상대 경로다.

- 매니페스트는 schema, input_stage=PRIMARY, 배정과 같은 corp_code, receipt_no, version_id, input_result_id, input_validity_version, release_id, policy_version, artifact_ref, artifact_hash, scope, profile, route, allow_external을 가진다. scope는 JSONL의 0 기반 행 위치를 오름차순으로 한 번씩 지정한다.
- profile에는 encoder, memory, generator, synthesizer, prompts, rules 지문을 고정한다. route는 GEMMA 또는 SOL이다. 바뀐 설정은 새 입력 지문과 새 작업으로 구별한다.
- 선택 행에는 id, corp_code, rcept_no, version_id, corp_name, period, section, text, text_hash, locator가 필요하다. text_hash는 UTF-8 본문 지문이다. locator는 path와 unit, start, end로 구성한다. UTF8_BYTE 또는 CODEPOINT 단위의 반열린 구간이다. 원본 바이트와 발췌의 독립 대조는 마스터가 맡는다.

## CP2와 CP3

resume은 null 또는 checkpoint_id, point, substep, producer_lease_epoch, artifact_ref, artifact_hash, format_version을 가진다. 마스터가 REUSABLE을 확인한 같은 작업의 과거 임대 CP2만 허용한다. 새로 생성한 CP2는 secondary-candidates-v1이며 공시와 실행 계보, terms와 목차 출처, ranks, groups, aliases, rows, trace를 담는다. 재개 시 입력과 CP2를 다시 검증하고 종합부터 수행한다. 손상 시 ERROR를 보내며 마스터가 안전한 입력을 재선택한다.

CP3는 secondary-result-v1이다. 동일한 계보, checkpoint_hash, semantic_review=REQUIRED, status, claims, trace를 가진다. FOUND는 1~5개 주장이다. 각 주장은 text, source, input_result_id, block_id, locator, quote, quote_hash를 포함한다. block_id는 접수번호와 원문 번호를 콜론으로 이은 문자열이다. NO_EVIDENCE는 전 목차나 전 그룹 또는 종합에서 명시적으로 없음이 확인된 경우다. 잘림·공백·잘못된 인용은 오류다. trace는 생성 단계, 입력과 응답의 지문, 텍스트·소프트 토큰과 출력 토큰, 경과 밀리초를 보존한다. 모델 버전은 input_hash가 고정한 profile에서 확인한다. 재개한 결과에는 이전 CP2의 생성 기록도 들어 있다.

## 004 네트워크 ERROR 확장

내부 오류의 `code`와 `substep`을 외부 SECONDARY 프레임의 `errorDetail`, `errorStep`으로 함께 전달한다. 기존 `errorCode` 단독 프레임도 수신할 수 있다. 두 추가 필드를 모두 포함한 표준 직렬화 결과로 payloadHash를 계산한다. 범주와 세부 코드의 일치 여부는 [wire004.py](src/secondary/wire004.py)의 ERROR_CLASSES로 검증한다. 허용 단계는 ERROR_STEPS와 1부터 시작하는 `EXTRACT_<그룹 번호>`다. 알 수 없는 내부 단계는 UNKNOWN으로 보낸다. PROGRESS 단계와 CP2·CP3 형식은 유지한다.

모델 응답 형식 오류는 MODEL_UNAVAILABLE로 보고한다. 예를 들어 `errorStep=EXTRACT_6`, `errorDetail=BAD_CITATION`은 6번째 그룹에서 잘못된 원문 번호나 인용 형식을 발견한 경우다. 결과 채택은 항상 마스터의 CP4 검증을 거친다.
