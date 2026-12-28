# MV 재생 설정: 화면 회전 대기와 관객 소리

재생 설정은 기존 그래픽 설정과 별도입니다. `/client/presentation`의 열 개 필드는 바꾸지 않습니다. 새 클라이언트는 `/client/playback`을 독립적으로 읽으며, 휴대폰과 Mac 모두 회전 대기 사용이 기본값입니다. 유효한 설정을 받기 전에는 이 기본값을 유지하며, 사용자가 명시적으로 저장한 해제 설정은 그대로 사용합니다.

`GET http://127.0.0.1:8080/client/playback`은 다음 네 필드만 반환합니다.

```json
{"schema":1,"revision":0,"wait_for_orientation":true,"mute_audience":false}
```

`schema`는 정수 `1`, `revision`은 `0`부터 `9223372036854775807`까지의 정수, `wait_for_orientation`과 `mute_audience`는 불리언입니다. 저장된 파일에 `mute_audience`가 없으면(2026.12.27.5 이하에서 저장) 서버와 앱은 꺼짐으로 읽습니다. 추가 필드·중복 필드·잘못된 타입은 거부합니다. 메시지는 UTF-8 기준 8192바이트 이하입니다. 이전 리비전과 같은 리비전의 다른 값도 네이티브 브리지가 거부합니다. GET 실패·404·잘못된 응답은 기본값이나 마지막으로 받은 유효한 설정을 변경하지 않습니다.

클라이언트는 네이티브 설정 수신 결과만 `POST /client/playback/status`로 보냅니다. 응답 기록의 필드는 정확히 다음 일곱 개입니다.

```json
{"schema":1,"bridge_version":1,"revision":0,"wait_for_orientation":true,"mute_audience":false,"supported":true,"applied":true}
```

`supported`는 검증된 회전 후크의 준비 여부이고, `applied`는 지원되는 브리지가 해당 설정을 수신했다는 뜻입니다. 실제 회전이나 MV 시작·종료가 완료됐다는 뜻이 아닙니다. 진행 중인 전환은 시작할 때 선택한 동작을 유지하며, 변경한 설정은 다음 MV 진입·종료 전환부터 사용합니다. POST 실패는 이미 수신한 설정을 되돌리지 않습니다.

Android JNI는 `NativePresentation.configurePlayback(int, long, boolean, boolean)`과 `playbackStatus()`를 사용합니다. iOS 폴러는 같은 검증·리비전 규칙으로 `accept_playback_configuration()`과 `playback_status_json()`을 호출합니다. 두 플랫폼 모두 게임의 Unity 스레드에서 원본 회전 기능을 처리하며, HTTP 폴러가 Unity 함수를 직접 호출하지 않습니다.

## MV를 볼 때 관객 소리 끄기

`mute_audience`가 참이면 게임 루프에서 열린 3D MV(감상하기, 사진 촬영의 라이브, 360° LIVE)의 타임라인을 한 번 살펴, 모든 클립이 `sud_se_live_cheers`로 시작하는 오디오 트랙의 `AudioSource`만 원본의 `AudioSource.mute`로 끕니다. 노래도 함께 나오는 장치는 건드리지 않습니다. 설정을 끄거나 MV를 닫거나 다른 MV로 바꾸면 되돌립니다. 엔진은 이 값을 장면마다 다시 읽으므로 보고 있는 MV에도 바로 적용됩니다.

MP4 내보내기가 여는 장면에는 적용하지 않습니다. 파일에 관객 소리를 넣을지는 [내보내기의 설정](../docs/mp4-export-preview.md)으로 따로 고릅니다. 일반 라이브(배틀)와 영상 MV는 대상이 아닙니다. 영상 MV의 소리는 한 줄로 합쳐져 있어 나눌 수 없습니다.
