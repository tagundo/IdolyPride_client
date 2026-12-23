# 원본 Android 기준 분석과 실행 검증

2026-11-11 점검. 원본 동작 → 로컬 연결판 비교 → 필요한 구간의 진단 순서로 검증합니다. 현재 자료에는 **우리 환경에서 원본 Android APK가 공식 서버에 정상 로그인한 뒤 메뉴를 사용하는 통신 캡처가 없습니다.** 진단판의 홈 진입을 그 증거로 대체하지 않습니다.

## 확인한 원본 파일

| 항목 | 값 |
| --- | --- |
| 릴리스 자산 | `725772331`, 원본 6.1.1 XAPK |
| 크기·SHA-256 | 167,699,540바이트 · `ab3bd9186ccc2659f91fcf2a48e25b591e94b4209c505f2ca401be8b22e5de36` |
| 패키지·버전 | `game.qualiarts.idolypride` · 6.1.1 / versionCode 414 |
| CPU·Unity | `arm64-v8a` split · Unity 2022.3.57f1 |
| 원본 서명 인증서 SHA-256 | `06cede031cd36c1986928fb5a9339c859253c07e06aff6137503d8385d3291b5` |

base APK와 ARM64 split의 원본 서명이 일치합니다. 기준 실행에서는 이 두 파일을 `adb install-multiple`로 설치하며 합치기·재서명·패키지명 변경을 하지 않습니다. AES 교체, 스토어 초기화 생략, 강제 사용자 생성 여부 변경, UI observer가 들어간 복사본은 원본 기준 실행에 포함하지 않습니다.

## 통신에서 아는 것과 아직 모르는 것

| 항목 | 확인 수준 |
| --- | --- |
| 공식 API `https://api.game-idolypride.jp`, HTTPS·HTTP/2 gRPC 스택 | 원본 바이너리 정적 분석 |
| 359개 descriptor 파일·68서비스·428 RPC, 요청/응답 타입 | 원본 추출·descriptor pool 검증 |
| protobuf와 AES-CBC·선택적 gzip application envelope | 원본 분석·공개 구현 대조·codec 테스트 |
| 공식 `System.Check`·`Master.Get` 등 익명 조회 | 우리 도구의 실제 공식 서버 호출; 원본 APK 실행 캡처와 구분 |
| 공개 튜토리얼·스토리·레슨 참조 응답 | 외부 공개 공식 캡처를 고정 커밋에서 보존 |
| 원본 APK의 현재 공식 로그인·메뉴별 요청 순서·정상 상태 변경 | **직접 관측 자료 없음** |
| 로컬 연결판·진단판의 홈·레슨·라이브 메뉴 | 별도 로컬 실행 자료; 공식 동작 검증과 구분 |

원본의 전송 계층은 다음과 같습니다. 상세 바이트 형식은 [프로토콜 문서](protocol.md)에 있습니다.

```mermaid
flowchart LR
    P[protobuf] --> Z[gzip 옵션]
    Z --> E[AES-CBC application envelope]
    E --> G[gRPC 프레임]
    G --> T[HTTP/2 · TLS]
```

`Auth.Login`에 보내는 Firebase ID token과 응답의 `gameAuthToken`은 다릅니다. 후속 게임 세션 metadata는 `x-auth-token`을 사용합니다. 정적 초기화 호출 순서를 실제 원본의 요청 순서로 확정하지 않습니다. 로컬 HTTP/h2c는 별도 URI 분기와 연결판의 동작이며 원본 공식 HTTPS 통신과 구분합니다.

TLS 패킷을 수집해도 RPC 경로와 본문은 그대로 보이지 않습니다. TLS를 해석한 경우에도 gRPC 프레임을 처리한 뒤 application envelope를 해독해야 protobuf를 읽을 수 있습니다. 원본은 `debuggable=false`이며 manifest의 기본 신뢰는 system CA입니다. 사용자 CA 설치만으로 복호화가 가능하다고 가정하지 않습니다. 네이티브 HTTP handler의 proxy·인증서 처리도 별도 확인 대상입니다.

## 현재 서버 구현 범위

이 절은 **개발 소스** 기준입니다. 공개판 2026.11.17.2에는 카드 성장·미션·선물함·가챠·일기 등 [1차 복원](restoration-round-1.md)과 [전화·메시지 다시 보기](restoration-round-1.md#전화와-메시지)가 아직 들어 있지 않습니다. 시험판 2026.12.22.1에는 1차 복원까지만 있습니다. 모든 메인 영역과 데일리 라이브, 레벨 어시스트·계약 갱신·액세서리 합성, 상점·마켓·교환소, 비기너·메모리얼 가챠, 급여와 VENUS 랭크, 새 메시지, 사진 저장은 시험판 2026.12.22.2에 처음 들어간 [2차 복원](restoration-round-2.md)입니다. VENUS 타워, 하이스코어 라이브, 매니저 연수, VENUS 배틀, 이미지 트레이닝, 스케줄, 유니온, 스태프, 사무소, 포토 편집, 굿즈 케이스, 외출, 포토 레포트는 그 뒤에 더한 [3차 복원](restoration-round-3.md)입니다. 정규화 스키마 지문은 `0fcf90596261dcd9bbed165bd93859dc30127e2a494e6529bafbd8885675edf3`입니다.

428개 경로(unary 427개, streaming 1개)를 [RPC 분류 CSV](rpc-coverage-6.1.1.csv)에 나눕니다. `default_status`는 설정과 개인 자료가 없는 일반 계정의 상태이고, `module`은 일반 계정, `media_module`은 감상 계정에서 응답하는 모듈입니다. `scope_limit`에는 지원하는 범위와 빠진 것을 적습니다.

| `default_status` | 경로 수 | 의미 |
| --- | ---: | --- |
| `unsupported_by_default` | 182 | 처리기가 없음. 가져온 응답도 없으면 `UNIMPLEMENTED` |
| `restricted_local_handler` | 202 | 제한된 범위를 로컬에서 처리 |
| `needs_enabled_event` | 17 | 모시코이. 서버 설정에서 이벤트를 하나 이상 켜야 응답 |
| `media_account_only` | 0 | 감상 계정에서만 응답하는 경로. 외출이 일반 계정에도 열린 뒤로는 없음 |
| `needs_private_capture` | 0 | 본인 계정에서 보존한 자료가 있어야만 응답하는 경로. 지금은 없음. 이미지 트레이닝과 VENUS 배틀의 조회는 라이브 스위치를 끈 경우에만 보존 자료를 사용 |
| `fixture_only` | 2 | 보존한 공개 약관·도움말만 |
| `default_off_experiment` | 23 | [라이브 실험 기능](first-live-support.md)을 켠 경우에만. `Quest.Start`와 데일리 일괄 플레이, 타워와 하이스코어의 랭킹, [매니저 연수](manager-training.md)와 `Notice.Get`, [VENUS 배틀](venus-support.md), [이미지 트레이닝](image-training.md) |
| `recognized_but_unavailable` | 1 | 확인만 하고 항상 거절하는 경로. 지금은 게임이 부르지 않는 `FishHeaven.ClearMiniGameTutorial` 하나 |
| `unsupported_streaming` | 1 | `Health.Watch` |

응답하는 경로의 수는 공식 기능을 그만큼 완전히 재현했다는 뜻이 아닙니다. 등록만 된 경로는 구현으로 세지 않습니다. 미지원 경로도 인증 상황에 따라 먼저 `UNAUTHENTICATED`로 멈출 수 있으므로 오류 이름만으로 기능 존재를 판단하지 않습니다.

CSV는 손으로 맞추지 않습니다. 다음 명령이 경로마다 빈 요청을 실제 `Application`에 보내 상태와 모듈을 다시 씁니다. `scope_limit`만 직접 적으며, 비어 있으면 실패합니다. `tests/test_rpc_coverage.py`가 표와 위의 개수를 검사합니다.

```sh
uv run python tools/rpc_coverage.py --master-dir /path/to/master-json          # 다시 쓰기
uv run python tools/rpc_coverage.py --master-dir /path/to/master-json --check  # 비교만
```

기능별 규칙은 [게임 상태 문서](gameplay-status.md)에 있습니다. 자동 편성 저장(v0.3.1)과 첫 메인 라이브 SKIP(v0.3.2)의 원본 대조·검사 기록도 그 문서에 남아 있습니다. 어느 경로도 실제 게임 화면 검증을 뜻하지 않습니다.

우선 대조할 미구현 범위는 다음과 같습니다. 코드·스키마 기반 목록이며 원본에서 실제 호출되는 순서라는 뜻은 아닙니다.

| 범위 | 대표 경로 | 현재 공백 |
| --- | --- | --- |
| 신규 계정 초기화 | `Auth.Create` | 현재 로컬 인증은 `Login`만 처리. bootstrap의 사용자 생성 여부 우회가 원본 흐름의 공백을 숨길 수 있음 |
| 라이브 | `Quest.Start` | 대여 버디, 다른 매니저의 랭킹과 순위 보상, 매니저 연수 16~24, VENUS 레이스. 공식 점수·NPC의 세기·팬 증가량과 같다는 근거(지금은 [로컬 규칙](live-local-rules.md)) |
| 미션 | `Mission.Event` | 비기너와 이미지 트레이닝 외의 이벤트 미션 묶음. 유니온 라이브와 유닛 파워 미션 |
| 활동 | `Activity.FinishPromotion` | [스케줄](jobs.md)의 값 대부분이 로컬 규칙. 공식의 직무 레벨 상한, 캠페인 보너스, 그룹 랭킹 |
| 촬영 | `Shelf.CreatePhoto` | 특별 촬영, 포토 오디션, 앨범. 포토 레포트의 그림. [사진 저장](photo-saving.md)은 새 게임 클라이언트가 필요 |
| 가챠 | `Gacha.Draw`, `Gacha.SelectCard` | 티켓 다섯 개·비기너·메모리얼 여섯 개 이외의 배너, 카드 선택과 포인트 교환, 공식 확률 |
| 상점·교환소 | `Shop.PurchaseStone`, `Exchange.List` | 돈이나 유료 다이아를 쓰는 상품은 복원하지 않음. 끝난 이벤트의 교환소와 기념 포토 교환 |
| 메시지·전화 | `Message.Receive`, `Telephone.Receive` | 해제 조건이 없는 대화 868편, 스스로 울리는 전화. 조건이 있는 [새 대화는 도착함](messages-and-calls.md) |
| 다른 플레이어 | `League.Top`, `Gvg.Start`, `Showcase.Like` | VENUS 리그, 유니온 라이브, 굿즈 케이스 갤러리. VENUS 배틀은 [연습 유닛](venus-support.md)과, 유니온은 [혼자](union-and-office.md) 함. 급여의 유니온 라이브 항목도 0 |

이 목록을 빈 성공 응답으로 채우지 않습니다. 원본의 요청·응답과 전후 상태, 마스터 참조·오류 조건을 확인한 뒤 저장·재시도·보상 중복 방지를 구현합니다.

## 에뮬레이터 선정과 원본 기준 실행 결과

선정 기준은 **Google 공식 Android Emulator·공식 시스템 이미지·실제 가속 확인·원본 게임 구동**입니다. ARM64 호스트에서는 ARM64 이미지를 사용합니다. x86_64 호스트에서는 공식 x86_64 이미지의 Google 제공 ARM64 앱 번역 지원을 확인해야 하며, ARM64 시스템 이미지를 x86에서 가속할 수 있다고 가정하지 않습니다. 임의 native bridge나 AES·Go 런타임 패치를 추가해 기준 실행으로 취급하지 않습니다.

- [Google: CPU·GPU 가속과 지원 아키텍처](https://developer.android.com/studio/run/emulator-acceleration)
- [Google: ARM 앱 번역 지원](https://android-developers.googleblog.com/2020/03/run-arm-apps-on-android-emulator.html)
- [Google: AVD·Google Play 이미지와 root 제한](https://developer.android.com/studio/run/managing-avds)

현재 선택된 클라우드 컨테이너에는 CPU 가상화 플래그·KVM 장치·GPU 장치가 없습니다. 사용자가 소프트웨어 렌더링·가속 없는 실행도 허용했으므로 GPU 호스트 확보를 작업 재개의 전제 조건으로 삼지 않습니다. 별도의 GitHub Linux 실행에서는 KVM 사용 가능 여부를 실제 확인하고 Google 공식 Google Play API 35 x86_64 이미지와 SwiftShader를 사용했습니다. 이미지의 ABI 목록은 `x86_64,arm64-v8a`이며 ARM64 원본은 Google 제공 `libndk_translation.so`로 실행했습니다. 임의 번역 라이브러리를 추가하지 않았습니다.

| 원본 기준 실행 | 확인한 결과 |
| --- | --- |
| [GitHub 실행 `42858431492`](https://github.com/tagundo/IdolyPride_client/actions/runs/42858431492), 소스 `465c14b` | 원본 해시·서명을 보존한 base·ARM64 split 설치 성공; 게임 PID 관측 |
| 화면 | 모든 수집 화면이 Android의 `Viewing full screen` 안내에 가려짐; 게임 타이틀·홈 화면 관측 없음 |
| 프로세스 | 120초 표본까지 생존, 실행 약 160초에 네이티브 `SIGSEGV`, 180초 표본에서 종료 |
| 크래시 기록 | ARM64 guest backtrace에 `libndk_translation.so`와 `libunity.so`가 함께 나타남; 이 기록만으로 근본 원인을 확정하지 않음 |
| 네트워크 | 새 에뮬레이터 전체의 패킷 메타데이터만 수집; 게임 전용 트래픽·RPC 경로·복호화 본문·공식 로그인 성공의 증거 아님 |

후속 [실행 `42861039882`](https://github.com/tagundo/IdolyPride_client/actions/runs/42861039882), 소스 `09e8f9a`에서는 관측한 Android 전체 화면 안내의 일반적인 `Got It` 버튼을 닫았고 안내가 사라진 것을 확인했습니다. 게임 PID `3865`는 180초까지 살아 있었지만, 30–180초 수집 화면에는 회색 게임 화면 위로 `Pixel Launcher isn't responding` 대화상자가 나타났습니다. Unity 초기화 로그·타이틀·홈 화면은 관측하지 못했습니다. 프로세스 생존을 정상 게임 실행이나 이전 크래시 해결의 증거로 취급하지 않습니다. 게임·계정 UI에는 입력하지 않았습니다.

공식 API 36 이미지의 세 번째 [실행 `42862969552`](https://github.com/tagundo/IdolyPride_client/actions/runs/42862969552), 소스 `34ca8d5`도 정상 구동하지 못했습니다. 180초 화면에는 회색 Surface 위로 `System UI isn't responding`과 전체화면 안내가 겹쳤습니다. API 36의 안내 소유자·resource ID가 `com.android.systemui`로 바뀌어 API 35 전용 입력 검사는 입력하지 않았습니다. PID 생존과 빈 crash buffer를 게임 초기화 성공으로 계산하지 않습니다.

일반 연결판의 [실행 `42863334749`](https://github.com/tagundo/IdolyPride_client/actions/runs/42863334749), 소스 `b18f711`에서는 공개된 APK의 해시·서명을 보존하고 현재 서버 코어를 호스트에서 실행했습니다. 서버 시작·종료와 `adb reverse`는 정상이나 게임 RPC 0건·파일 전송 0바이트였습니다. 게임은 약 122초에 `SIGSEGV`로 종료됐습니다. 따라서 이 실행에서 미구현 메뉴 호출을 직접 관측한 것은 아닙니다. 현재까지 원본의 공식 로그인 후 RPC 캡처도 확보하지 못했습니다.

원본의 최종 축소 화면 비교 [실행 `42865818735`](https://github.com/tagundo/IdolyPride_client/actions/runs/42865818735), 소스 `c633fc9`에서는 API 36·SwiftShader·Vulkan 비활성·540×1140 화면을 사용했습니다. 게임 시작 전 launcher 화면에서 이미 `System UI isn't responding`이 나타났고, 안내를 닫은 뒤에도 회색 화면과 ANR이 지속됐습니다. Unity 초기화·타이틀·홈은 관측하지 못했습니다. PID 생존과 빈 crash buffer는 정상 구동이나 크래시 해결의 증거가 아니며, 이 에뮬레이터를 신뢰할 수 있는 게임 검증 환경으로 확인하지 못했습니다.

현재 클라우드에서는 공식 Cuttlefish ARM64 이미지(build 16644040, Android 17)와 공식 nightly 호스트 도구를 rootless Docker·QEMU TCG에서 실행했습니다. KVM·GPU·Android 앱용 native bridge 없이 OS 부팅 완료, 사용자 저장소 잠금 해제, Launcher3 실제 화면과 동작 가능한 UI, 부팅 이후 ANR 없음을 확인했습니다. 원본 APK는 base·ARM64 split의 해시와 서명을 유지해 설치했으며 약 420초 후 일본어 유료 콘텐츠·미성년자 주의 화면을 렌더링했습니다. 공식 로그인·TLS/RPC 성공이나 홈 진입의 증거는 아닙니다.

일반 r2 연결판도 공개 APK의 바이트·서명을 유지한 별도 기준 실행에서 약 616초에 버전 6.1.1 타이틀 배경을 표시했습니다. 기존 AES·스토어·그래픽 코드로 현재 서버 코어(소스 `3d32192`, 새 40개 테이블 페이로드)에 `System.Check`·`Refund.GetTerm`을 보내 두 메서드 모두 `OK`를 받았습니다. 서버는 별도 Python 컨테이너에서 실행하며 표준 `adb reverse`로 연결했습니다. 호스트 준비 검사 `System.Check` 1건은 게임 통신에서 제외했습니다. 게임·계정 입력과 게스트 프록시·CA 변경은 없었습니다. 이 기준 실행은 초기 UI 렌더링과 로컬 통신을 검증했으며 홈·메뉴·일반 라이브는 아직 검증하지 않았습니다.

이후 메뉴 관찰은 같은 일반 연결판에 UI observer만 추가한 별도 QA 복사본으로 진행합니다. 원래 DEX·AES·IL2CPP·스토어는 보존하며 원본/일반 APK 기준 실행과 구분합니다. CPU 에뮬레이션의 첫 실행은 느리므로 짧은 흰 화면 관찰만으로 고장으로 판정하지 않습니다.

이 QA 복사본에서는 같은 게임 프로세스의 Android 화면만 `wm size 360x674`·`wm density 140`으로 축소했습니다. 표본 프레임 간격은 약 12–15초에서 약 3초로 줄었으며, 원본·일반 기준 실행의 720×1348 조건과 구분합니다. Android 화면·접근성 트리를 수집하는 데 약 13초가 걸려 기존 10초 신선도 검사가 입력을 취소했습니다. 느린 수집 뒤 Unity 트리를 다시 읽고 버튼의 동일성·차단 상태·좌표를 재검증하도록 수정했으며 두 트리의 유효 시간 제한은 10초를 유지합니다. 실제 타이틀에는 일반 Android 터치 세 번(버튼 중앙 0ms·150ms, 로딩이 끝난 뒤 보이는 `TAP TO START` 트리의 중심 150ms)을 전달했습니다. 마지막 입력 후 서로 다른 네 프레임에서도 타이틀이 유지됐고 `Auth.Login`은 발생하지 않았습니다. 추가 반복 입력은 중단했으며 입력 전달을 로그인·홈 진입 성공이나 새 `UNIMPLEMENTED` API 관측으로 계산하지 않습니다.

후속 host CPU 렌더링 시험에서는 동일 Android 데이터의 복사본만 사용해 공식 QEMU 10.2.90·gfxstream·SwiftShader 경로를 검사했습니다. 원본 디스크와 설정의 해시를 보존하고 AVB 체인을 검증한 뒤 bootconfig의 렌더링 키 세 개만 바꿨습니다. 짝이 맞는 공식 firmware 파일을 보완한 뒤에도 SurfaceFlinger/ANGLE 초기화 중 host gfxstream decoder가 `VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_BLEND_OPERATION_ADVANCED_FEATURES_EXT`(`1000148000`)를 처리하지 못해 종료됐습니다. 이 시험에서는 정상 OS·게임 화면을 확보하지 못했으며 서버의 미구현 RPC로 분류하지 않습니다. 원래 Debian QEMU 10·guest SwiftShader 환경과 데이터로 되돌립니다. 이 기록만으로 전체 Vulkan 기능 지원이나 근본적인 버전 불일치를 확정하지 않습니다.

루팅·시스템 CA·관측 도구를 추가한 조건은 별도로 기록합니다. Google Play 이미지와 root 가능한 이미지의 차이도 구분합니다. 계정·세션 원문은 비공개 로컬 자료로 유지하며 채팅·공개 저장소에 넣지 않습니다.

기존 소프트웨어 GPU·변형 APK 게임 workflow는 기본 비활성화했습니다. 자료와 합성 네이티브 검사는 보존하지만 원본 게임의 정상 동작이나 새 호스트의 적합성 근거로 사용하지 않습니다.
