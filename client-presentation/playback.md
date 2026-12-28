# MV 재생 설정: 화면 회전 대기와 관객 소리

재생 설정은 기존 그래픽 설정과 별도입니다. `/client/presentation`의 열 개 필드는 바꾸지 않습니다. 새 클라이언트는 `/client/playback`을 독립적으로 읽으며, 휴대폰과 Mac 모두 회전 대기 사용이 기본값입니다. 유효한 설정을 받기 전에는 이 기본값을 유지하며, 사용자가 명시적으로 저장한 해제 설정은 그대로 사용합니다.

`GET http://127.0.0.1:8080/client/playback`은 다음 세 필드만 반환합니다.

```json
{"schema":1,"revision":0,"wait_for_orientation":true}
```

`schema`는 정수 `1`, `revision`은 `0`부터 `9223372036854775807`까지의 정수, `wait_for_orientation`은 불리언입니다. 추가 필드·중복 필드·잘못된 타입은 거부합니다. 통합 APK는 예전에 빌드해 고정한 Java 클라이언트를 담고 있어 이 세 필드를 늘릴 수 없습니다. 필드가 하나라도 더 오면 그 클라이언트는 설정 전체를 거부하고, 회전 대기 설정도 듣지 않게 됩니다. 메시지는 UTF-8 기준 8192바이트 이하입니다. 이전 리비전과 같은 리비전의 다른 값도 네이티브 브리지가 거부합니다. GET 실패·404·잘못된 응답은 기본값이나 마지막으로 받은 유효한 설정을 변경하지 않습니다.

클라이언트는 네이티브 설정 수신 결과만 `POST /client/playback/status`로 보냅니다. 응답 기록의 필드는 정확히 다음 여섯 개입니다.

```json
{"schema":1,"bridge_version":1,"revision":0,"wait_for_orientation":true,"supported":true,"applied":true}
```

`supported`는 검증된 회전 후크의 준비 여부이고, `applied`는 지원되는 브리지가 해당 설정을 수신했다는 뜻입니다. 실제 회전이나 MV 시작·종료가 완료됐다는 뜻이 아닙니다. 진행 중인 전환은 시작할 때 선택한 동작을 유지하며, 변경한 설정은 다음 MV 진입·종료 전환부터 사용합니다. POST 실패는 이미 수신한 설정을 되돌리지 않습니다.

Android JNI는 `NativePresentation.configurePlayback(int, long, boolean)`과 `playbackStatus()`를 사용합니다. iOS 폴러는 같은 검증·리비전 규칙으로 `accept_playback_configuration()`과 `playback_status_json()`을 호출합니다. 두 플랫폼 모두 게임의 Unity 스레드에서 원본 회전 기능을 처리하며, HTTP 폴러가 Unity 함수를 직접 호출하지 않습니다.

## MV를 볼 때 관객 소리 끄기

켠 경우에만 저장 파일 `client-playback.json`에 `"mute_audience":true`가 들어갑니다. 켜지 않은 파일은 예전 앱도 그대로 읽습니다. 켠 채로 2026.12.27.5 이하로 되돌리면 그 앱은 파일을 읽지 못해 회전 대기를 기본값으로 쓰고, 설정을 바꾸면 새로 저장합니다.

게임에는 별도 주소로 알립니다. 새로 빌드되는 네이티브 라이브러리가 Android와 iOS 모두에서 2초마다 `GET /client/mv-audience`를 읽고, 답이 정확히 `{"muted":true}`나 `{"muted":false}`일 때만 따릅니다. 답이 없거나 다르면 마지막 선택을 유지합니다.

켜져 있으면 게임 루프에서 열린 3D MV(감상하기, 사진 촬영의 라이브, 360° LIVE)의 타임라인을 살펴, 모든 클립이 `sud_se_live_cheers`로 시작하는 오디오 트랙의 `AudioSource`만 원본의 `AudioSource.mute`로 끕니다. 노래도 함께 나오는 장치는 건드리지 않습니다. 트랙에 장치나 클립이 아직 연결되지 않았으면 연결될 때까지 다시 살핍니다. 설정을 끄거나 MV를 닫거나 다른 MV로 바꾸면 되돌립니다. 엔진은 이 값을 장면마다 다시 읽으므로 보고 있는 MV에도 적용됩니다.

MP4 내보내기가 여는 장면에는 적용하지 않습니다. 파일에 관객 소리를 넣을지는 [내보내기의 설정](../docs/mp4-export-preview.md)으로 따로 고릅니다. 일반 라이브(배틀)와 영상 MV는 대상이 아닙니다. 영상 MV의 소리는 한 줄로 합쳐져 있어 나눌 수 없습니다.
