# 일반 라이브 계산 라이브러리 기반

`live-v6` 계산 엔진과 C ABI 어댑터의 최소 소스입니다. **명시적인 로컬 규칙이며 공식 서버와 점수가 같다는 검증은 없습니다.** 앱은 이 라이브러리를 선택적으로 포함하고, 기본값이 꺼진 실험 기능으로 메인 영역 1~125, 데일리·하이스코어 라이브, VENUS 타워, VENUS 배틀, 매니저 연수, 이미지 트레이닝에 연결합니다. 지원 조건·정산·재시도 저장은 [메인 라이브 안내](../docs/first-live-support.md)를 참고합니다.

원본은 [vertesan/solis-server](https://github.com/vertesan/solis-server/tree/9b67c06939403d7035e1795745f791340a775868) 커밋 `9b67c06939403d7035e1795745f791340a775868`입니다. Go 엔진 12개·embed YAML 3개·생성 protobuf 4개를 가져왔고, 그중 Go 엔진 5개를 고쳤습니다. [source-manifest.json](source-manifest.json)은 이 19개 파일과 원본 LICENSE의 해시, 별도 작성한 어댑터와 iOS용 `ios/process_guard.c`의 해시를 기록합니다. `papi_grpc.pb.go`, DB·HTTP·gRPC 서버·인증 코드는 포함하지 않습니다.

고친 파일은 첫 줄에 수정 사실과 날짜를 적고, manifest에 원본 해시와 바꾼 내용을 남깁니다.

| 파일 | 바꾼 내용 |
| --- | --- |
| `scoring.go` | 크리티컬 확률의 기울기와 상한, 비트 부스트의 스태미나 비용 |
| `status.go` | 비트 부스트의 효과값과 표시값 |
| `engine.go` | 비트마다 비트 부스트 비용을 냄 |
| `compile.go` | 원본의 새 커밋 `0810dda26734d3f331c4765e7a14fbe01a1a877f`의 스킬 해석을 사용. 숫자 뒤에 점이 남은 식별자 하나도 읽음 |
| `input.go` | 규칙 이름 |

`live-v6`는 이 저장소가 붙인 이름입니다. 결과가 달라지는 변경에는 새 이름이 필요합니다. 이름은 manifest가 정하고 `input.go`와 `live_engine.py`가 같은 값을 씁니다. 규칙과 근거는 [로컬 계산 규칙](../docs/live-local-rules.md)에 있습니다.

원본 AGPLv3 [LICENSE](LICENSE)·[NOTICE](NOTICE)와 [외부 의존성 고지](third-party-licenses/)를 유지합니다. 어댑터와 `ios/process_guard.c`는 AGPL-3.0-or-later입니다. NOTICE는 앱을 받은 사람이 어댑터·보호 코드·빌드 파일까지 찾을 수 있도록 이 저장소의 위치를 알려 줍니다. 외부 Go 모듈은 `google.golang.org/protobuf v1.36.12`, `go.yaml.in/yaml/v3 v3.0.5`뿐입니다.

## 확인한 범위

- Linux amd64 공유 라이브러리를 `ctypes`와 C 프로그램에서 실제 호출했습니다.
- 공개 마스터로 준비한 첫 퀘스트 입력은 4,807점·성공, 능력치를 0으로 바꾸면 0점·실패였습니다. 차트 183개·beat 855개와 누적 점수 보존을 확인했습니다.
- 동일 seed·입력의 결과가 반복·병렬 호출에서 일치했습니다. 잘못된 입력, 미지원 정의, 오류·결과 버퍼 해제도 검사했습니다.
- 마스터의 스킬 레벨 13,053개와 포토 어빌리티 375개를 모두 해석했습니다. 메인 퀘스트 939개와 데일리 퀘스트 86개도 포토를 장착한 유닛으로 모두 계산했습니다.
- 규칙 숫자를 `live-v5`로 되돌린 빌드는 설명 문구를 빼면 이전 라이브러리와 108개 라이브의 결과가 같았습니다. 새 스킬 해석과 어댑터가 이전 계산을 바꾸지 않는다는 뜻입니다.
- NDK 26.3.11579264/API 26으로 Android arm64 교차 빌드와 16KB ELF LOAD 정렬을 확인했습니다. Android 기기·Chaquopy 로딩은 아직 검증하지 않았습니다. 아래 Mac·iOS 기록은 `live-v5` 라이브러리의 것이며 `live-v6`는 CI가 같은 소스로 다시 빌드합니다. Apple Silicon macOS13 이상용 빌드·서명과 실제 `ctypes`·공개 C 헤더 호출은 [네이티브 CI](https://github.com/tagundo/IdolyPride_client/actions/runs/42790638305)에서 통과했습니다. Mac에서 전체 스타터 시뮬레이션이나 앱 연결을 검증한 것은 아닙니다.
- iOS arm64(기기)·arm64 Simulator용 프레임워크를 만드는 대상을 추가했습니다. CI는 두 대상을 실제 Xcode로 빌드·서명·검사하고, Simulator용은 새로 부팅한 Simulator 안에서 C와 iOS CPython `ctypes`로 호출합니다. **iPhone·iPad 실기기와 PlayCover에서는 실행을 확인하지 않았습니다.**
- `live-v5` 원본의 순수 테스트는 최상위 23개·하위 90개를 통과했습니다. 이는 로컬 규칙 검증이며 공식 점수·계정 정산 검증이 아닙니다.

소스 동일성과 기존 실행 증거의 요약은 [docs/proof.json](docs/proof.json)에 있습니다. 바이너리·SDK·입력 마스터·계정 자료는 이 폴더에 커밋하지 않습니다.

## 빌드

Python 표준 라이브러리만으로 소스 해시를 확인할 수 있습니다.

```sh
python3 native-live-engine/scripts/build.py --verify-only
```

실제 Go 1.27.3 컴파일러와 C 컴파일러가 필요합니다. `--go` 또는 `IDOLY_GO_BINARY`로 위치를 선택합니다. 일부 환경의 `/usr/bin/go`는 바둑 프로그램이므로 `go version`을 확인해야 합니다. 이 스크립트는 다른 프로그램을 선택하면 오류로 종료합니다. Go 의존성은 첫 빌드 시 내려받을 수 있으며 SDK나 Go 자체를 설치하지 않습니다.

```sh
python3 native-live-engine/scripts/build.py --target linux \
  --go /path/to/go1.27.3/bin/go \
  --output /tmp/idoly-live/linux --cache /tmp/idoly-live/cache

python3 native-live-engine/scripts/build.py --target android \
  --go /path/to/go1.27.3/bin/go \
  --ndk /path/to/android-ndk/26.3.11579264 \
  --output /tmp/idoly-live/android-arm64 --cache /tmp/idoly-live/cache

# x86_64 Android 서버 APK 검사용
python3 native-live-engine/scripts/build.py --target android-x86_64 \
  --go /path/to/go1.27.3/bin/go \
  --ndk /path/to/android-ndk/26.3.11579264 \
  --output /tmp/idoly-live/android-x86_64 --cache /tmp/idoly-live/cache

# 실제 Apple Silicon Mac에서 실행
python3 native-live-engine/scripts/build.py --target macos \
  --go /path/to/go1.27.3/bin/go \
  --output /tmp/idoly-live/macos --cache /tmp/idoly-live/cache

# iOS SDK가 있는 Mac에서 실행. Simulator는 --target ios-simulator
python3 native-live-engine/scripts/build.py --target ios \
  --go /path/to/go1.27.3/bin/go \
  --output /tmp/idoly-live/ios --cache /tmp/idoly-live/cache
```

Android 교차 빌드는 Linux x86_64 호스트와 해당 NDK를 대상으로 합니다. `libidoly_live.so`, 생성 헤더, `build-report.json`을 출력합니다. 기본 출력은 이 폴더의 무시되는 `build/` 아래이며, 예시는 저장소 밖에 출력합니다. `-mod=readonly`, `-buildvcs=false`, `-trimpath`를 사용하고 서버·DB 의존성이 생기면 거부합니다. Android에는 `-Wl,-z,max-page-size=16384`를 적용합니다. Mac은 `MACOSX_DEPLOYMENT_TARGET=13.0`과 `@rpath/libidoly_live.dylib`를 검증하고 ad-hoc 서명 후 최종 해시를 기록합니다. [독립 호스트 CI](../.github/workflows/verify-live-engine.yml)는 Linux와 Mac의 실제 라이브러리 로딩·ABI 오류/버퍼 해제·C 헤더 링크를 검사하며, 전체 시뮬레이션 성공으로 표시하지 않습니다.

### iOS 프레임워크

Go는 iOS에서 `c-shared`를 지원하지 않습니다. `c-archive`로 만든 뒤 Xcode의 clang으로 감싸 `IdolyLive.framework/IdolyLive` 동적 라이브러리를 만듭니다. 낱개 dylib 대신 Info.plist가 있는 프레임워크를 쓰는 이유는 다음과 같습니다.

- 통합 앱의 패키지 검사는 새 낱개 `.dylib`를 거부하고, 모든 네이티브 모듈에 `@rpath/이름.framework/이름`과 자체 Info.plist를 요구합니다. CPython 확장 모듈도 같은 구조입니다.
- 개인 서명 도구가 앱의 중첩 프레임워크를 다시 서명합니다. iOS는 서명이 앱과 맞지 않는 라이브러리를 불러오지 않습니다.
- `ctypes.CDLL`은 절대 경로를 그대로 `dlopen`에 넘기므로 프레임워크 안의 실행 파일도 같은 어댑터로 불러옵니다.

| 항목 | 값 |
| --- | --- |
| 최소 iOS | 기기 13.0(통합 앱과 동일), Simulator 14.0(arm64 Simulator의 하한) |
| 내보내는 심볼 | C ABI 세 개만 |
| 의존성 | `libSystem`, `CoreFoundation` |
| 서명 | ad-hoc. 배포 IPA는 사용자가 다시 서명 |

`build.py`는 결과 파일의 플랫폼·아키텍처·최소 버전·install name·내보내는 심볼·의존성·서명을 Mach-O에서 직접 읽어 검사하고, 하나라도 다르면 실패합니다. 기본 앱 안의 위치와 고지 파일은 [통합 앱 패키지 안내](../ios-unified/PACKAGING.md)를 참고합니다.

### iOS 프로세스 안전

iOS에서는 Go 런타임이 Unity·CPython과 **같은 프로세스**에서 시작합니다. Go 1.27.3 소스에서 확인한 동작과 선택한 설정은 다음과 같습니다. 경로는 `$GOROOT/src` 기준입니다.

| Go가 하는 일 | 근거 | 이 프레임워크의 처리 |
| --- | --- | --- |
| 라이브러리 생성자에서 SIGSEGV·SIGBUS·SIGFPE·SIGPIPE·SIGURG 처리기를 설치 | `runtime/signal_unix.go` `initsig`, `sigInstallGoHandler` | 앞의 세 개만 허용. SIGPIPE·SIGURG는 앱의 설정을 유지 |
| 다른 신호에 이미 설치된 처리기의 플래그에 `SA_ONSTACK`을 추가 | `initsig` → `runtime/os_darwin.go` `setsigstack` | 차단. 앱의 처리기를 바꾸지 않음 |
| Go 코드 밖에서 난 SIGSEGV 등을 이전 처리기로 전달 | `signal_unix.go` `sigfwdgo`, `sigfwd` | 그대로 사용. 앱의 오류 수집기가 계속 받음 |
| 고루틴을 멈추려고 실행 중인 스레드에 SIGURG를 보냄 | `signal_unix.go` `preemptM`, `os_darwin.go` `signalM` | `asyncpreemptoff=1`로 끔 |
| 작업 폴더를 앱 번들로 변경 | `runtime/os_workdir_ios_arm64.go` `initWorkingDir` | 차단 |
| 열 수 있는 파일 수의 soft limit을 올림 | `syscall/rlimit.go` `init` | 차단 |

**SIGPIPE.** 앱은 서버를 시작하기 전에 SIGPIPE를 무시하도록 설정하고, 서버를 다시 시작할 때마다 `sigaction`으로 `SIG_IGN`인지 확인합니다. Go의 처리기도 SIGPIPE를 무시하지만 설정값이 `SIG_IGN`이 아니게 되므로, 그대로 두면 이후 서버 재시작이 거부됩니다.

**SIGURG.** iOS용 Go는 별도 신호 스택을 쓰지 않아(`os_darwin.go` `minit`, `sys_darwin_arm64.s` `sigtramp`) 신호가 오면 커널이 실행 중인 고루틴의 작은 스택에 프레임을 만듭니다. 엔진 계산은 수~수십 ms이고 함수 호출마다 협조적으로 멈출 수 있어 이 신호가 필요하지 않습니다. iOS 앱에는 `GODEBUG`를 전달할 환경 변수가 없으므로 링크할 때 `runtime.godebugDefault`로 넣습니다. Linux에서 같은 플래그로 네 스레드에서 600회 계산했을 때 SIGURG 전달은 10회에서 0회로 바뀌었습니다.

**적용 방법.** [ios/process_guard.c](ios/process_guard.c)가 `sigaction`·`chdir`·`setrlimit`을 이 이미지 안에서만 정의합니다. Go 오브젝트의 미해결 심볼이 정적 링크에서 이 비공개 정의에 연결되므로 프레임워크 밖의 코드는 영향을 받지 않습니다. 빌드 검사는 완성된 파일이 이 세 함수를 시스템에서 가져오지 않는지 확인합니다. 런타임이 이미 치명적 오류로 종료하는 중에 SIGABRT를 기본값으로 되돌리는 호출은 허용합니다.

**늦은 로딩.** 서버와 앱을 시작할 때는 불러오지 않습니다. 첫 라이브를 시작하거나 서버 메뉴에서 **계산 엔진 확인**을 누를 때 한 번 불러옵니다. 라이브를 쓰지 않는 사용자의 프로세스에는 Go가 생기지 않으며, 보통은 게임의 오류 수집기가 먼저 설치되므로 Go 안의 nil 접근을 Go가 먼저 받아 상태 코드 4로 돌려줄 수 있습니다. 한 번 불러온 런타임은 프로세스 종료까지 유지합니다.

**스레드·메모리.** 호출한 스레드의 스택 크기를 그대로 쓰고 Go 코드는 힙에 할당한 고루틴 스택에서 실행합니다. Linux x86_64에서 스타터 입력으로 측정한 증가는 로딩 뒤 RSS 약 13MB, 네 스레드 동시 계산 뒤 약 35MB, 늘어난 스레드 5~8개였습니다. iOS 기기에서는 측정하지 않았습니다. Go는 iOS arm64에서 40비트 주소 공간과 4MB 단위 힙을 사용합니다(`runtime/malloc.go` `heapAddrBits`).

**남는 위험.** Go 런타임의 치명적 오류(동시 맵 쓰기, 힙 손상 등)는 복구할 수 없으며 앱 전체가 종료됩니다. Android 서버 앱이나 Mac 서버와 달리 게임도 함께 종료됩니다.

## C ABI와 검증

공개 인터페이스는 [include/idoly_live.h](include/idoly_live.h), 구현은 [cmd/livebridge/bridge.go](cmd/livebridge/bridge.go)입니다.

```c
uint32_t IdolyLiveABIVersion(void);
int IdolyLiveSimulate(const void *json, size_t json_len,
                     void **result, size_t *result_len,
                     void **error, size_t *error_len);
void IdolyLiveFree(void *buffer);
```

ABI 버전은 1입니다. 성공은 압축·봉투 없는 `api.LiveResult` protobuf, 실패는 길이가 지정된 UTF-8 오류를 반환합니다. 상태 코드는 성공 0·잘못된 입력 1·미지원 정의 2·계산 시간 초과 3·내부 오류 4입니다. 입력은 복사하며 호출자가 소유합니다. 네 출력 인수는 유효하고 서로 다른 슬롯이어야 합니다. 반환 버퍼에는 NUL 종료를 가정하지 말고 각각 `IdolyLiveFree`로 한 번 해제합니다. Go 포인터는 외부로 반환하지 않습니다. 라이브러리는 프로세스 수명 동안 유지하고 서버를 멈출 때 `dlclose`하지 않습니다.

입력 JSON은 `input_version`, `seed`, `music_id`, 준비된 `cards`와 `proto` 배열을 받습니다. 버전마다 카드에 넣을 수 있는 항목이 다르고, 같은 유닛의 결과는 버전과 관계없이 같습니다.

| `input_version` | 카드에 추가되는 항목 |
| --- | --- |
| 1 | 없음 |
| 2 | `bonuses`: 키는 원본 `PhotoAbilityType` 17–23(비트·액티브·스페셜·크리티컬 점수), 값은 0–1,000,000,000 |
| 3 | `bonuses`의 키 31–33(스킬 1–3의 쿨타임 단축)과 `modifiers`: `{"type": 27~30, "status": 강화 효과 번호, "amount": 1~1000}`의 배열, 최대 64개 |

능력치 보너스는 준비된 `LiveDeckCard`에 이미 반영되어야 하므로 다른 번호는 거부합니다. 버전이 모르는 항목도 무시하지 않고 거부합니다. `modifiers`의 종류는 27·28이 받는 효과의 단계·비트, 29·30이 주는 효과의 단계·비트입니다. `status`는 `Setting`의 강화 효과 목록에 있어야 합니다.

결과에는 엔진이 만든 설명 문구를 넣지 않습니다. 공개된 공식 결과에도 없고, 응답의 3분의 1을 차지했습니다.

`proto` 값은 JSON 마스터가 아니라 **직렬화한 protobuf의 base64 배열**입니다. 필요한 키는 Quest·Setting·Chart·ReferenceChart·UserInfo·QuestPressure·QuestAudienceAdvantage·ComboAdvantage·QuestStaminaConsumption·Skill·SkillEfficacy·SkillTrigger·SkillTarget입니다. Chart는 `master.MusicChartPattern`, UserInfo는 준비된 `api.LiveUserInfo`입니다. 입력·출력은 최대 16MiB이며, 계산 루프의 제한 시간은 기본 10초입니다. 소유권·진행 조건·스키마 및 마스터 버전 검사는 최종 서버 어댑터가 담당해야 합니다.

[scripts/verify.py](scripts/verify.py)는 기존 공개 마스터 기반 스타터 입력을 받아 실제 C ABI를 검사합니다. 이 저장소에는 생성 입력 fixture를 포함하지 않으므로 해당 JSON과 6.1.1 descriptor를 별도로 준비해야 합니다. 일반 임의 덱 검증 도구가 아닌, 위에 기록한 고정 스타터 smoke입니다.

```sh
.venv/bin/python native-live-engine/scripts/verify.py \
  --library /tmp/idoly-live/linux/libidoly_live.so \
  --stock-input /path/to/prepared-stock-main-input.json \
  --project . --output /tmp/idoly-live/verification
```

iOS Simulator에서는 [scripts/check_ios_simulator.py](scripts/check_ios_simulator.py)가 새 Simulator를 만들어 부팅하고, 작은 C 실행 파일과 (선택) 통합 앱과 같은 iOS CPython으로 프레임워크를 호출한 뒤 Simulator를 삭제합니다. 잘못된 입력·동시 호출·버퍼 해제와 함께 신호 처리기·SIGPIPE·작업 폴더·파일 수 제한이 그대로인지, Go 밖의 오류가 앱의 처리기로 전달되는지 확인합니다. 라이브 계산이나 기기 실행 검사는 아닙니다.

```sh
python3 native-live-engine/scripts/check_ios_simulator.py \
  --framework /tmp/idoly-live/ios-simulator/IdolyLive.framework \
  --work /tmp/idoly-live/check --report /tmp/idoly-live/simulator-report.json
```

`--expected-quest-start /path/to/prior-stock-quest-start.pb`가 있으면 기존 전체 타임라인과도 비교합니다. 없을 때 해당 비교를 했다고 기록하지 않습니다. C 헤더 검사 예제는 [tests/c_api_smoke.c](tests/c_api_smoke.c)입니다. 실행 산출물은 커밋하지 않습니다.

## 서버·앱 연결

`live_prepare.py`는 현재 소유 덱·능력치·스킬·포토·외형과 퀘스트의 라이브 보너스로 입력을 준비하고, `live_engine.py`는 이 C ABI를 호출합니다. 상위 `main_live.py`와 `main_live_rules.py`가 결과를 검사하고 보상·진행 변경을 한 트랜잭션에 저장합니다. `Quest.Start`가 재생 결과와 정산을 모두 반환하며 `Quest.Finish`는 없습니다. `x-app-request-id`와 동일 본문을 확인하고 seed·시각·응답·snapshot을 함께 보존하여 재시도와 새 도전을 구별합니다.

Android는 Gradle `-PliveEngineDir`로 선택한 ABI의 라이브러리를, macOS는 `--live-engine-library`로 실제 ARM64 dylib를, iOS 통합 앱은 `--live-engine`으로 `IdolyLive.framework`를 포함합니다. 라이브러리와 원본 라이선스·고지는 함께 배포합니다. 이 옵션을 생략한 빌드는 네이티브 엔진을 넣지 않으며, 실험 기능이 꺼진 상태에서는 라이브러리를 로드하지 않습니다. Android·macOS는 기능을 켜고 서버를 시작할 때 라이브러리를 불러오며 실패하면 시작을 중단합니다. iOS는 첫 라이브 때 불러오며, 엔진이 없거나 불러오지 못해도 서버는 계속 실행하고 라이브 시작만 이유와 함께 거절합니다. 상세 명령은 [Android 앱](../android-server/README.md), [macOS 앱](../macos-server/README.md#메인-라이브-실험-기능), [iOS 통합 앱](../ios-unified/PACKAGING.md)에 있습니다. 실제 기기의 일반 라이브 화면 검증은 엔진/API 검사와 별도입니다.
