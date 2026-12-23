# 아이프라 로컬 서버 for macOS

Apple Silicon과 macOS 13 이상용 서버 앱입니다. 네이티브 창에서 **서버 시작**, **중지**, **PlayCover에서 열기**를 사용할 수 있습니다. 사용자에게 Python·Homebrew·터미널 설치가 필요하지 않습니다.

서버는 이 Mac의 `127.0.0.1:50051`, 리소스는 `127.0.0.1:8080`에서 실행됩니다. 연결용 IPA를 PlayCover에 설치한 뒤 서버를 시작하고 게임을 열어 주세요. 앱을 종료하면 자신이 실행한 서버 엔진도 종료합니다.

첫 실행 시 앱에 포함된 공개 서버 데이터를 `~/Library/Application Support/IdolyPrideLocal`에 준비합니다. 기존 데이터베이스·프로필·파일을 덮어쓰지 않으므로 앱 업데이트와 이동 후에도 보존됩니다. 계정 수집·온라인 인증은 자동 실행하지 않습니다. 현재 게임 기능 지원 범위는 저장소 README를 따릅니다.

배포 빌드는 ad-hoc 서명이므로 Apple 공증은 포함되지 않습니다. 다운로드한 앱은 macOS의 개인정보 보호 및 보안에서 실행 허용이 필요할 수 있습니다.

## 0.3.15 종료 처리와 회전 대기 옵션

종료 요청 중에도 일반 이벤트 루프가 계속 동작하도록 고쳤습니다. 엔진 입력 파이프가 가득 차도 앱을 막지 않으며, 앱이 실행한 엔진의 종료를 확인한 뒤 앱을 닫습니다. 응답하지 않는 엔진에는 8초 뒤 TERM, 10초 뒤 KILL을 한 번씩 보내고 종료 확인도 제한된 시간만 기다립니다.

**MV 진입·종료 시 화면 회전 대기**는 그래픽 설정과 독립된 옵션이며 기본값은 켜짐입니다. 켜면 원래 회전 안내·대기를 사용합니다. 꺼두면 실제 기기 회전을 요구하지 않고 원래 방향 전환 작업을 진행합니다. 변경은 다음 진입·종료부터 사용하고, 진행 중인 전환의 방식을 중간에 바꾸지 않습니다. 옵션을 사용하려면 함께 배포하는 새 IPA도 업데이트합니다.

## 0.3.14 PlayCover 실행·감상 화면 수정

서버의 게임 실행 버튼은 실행 중인 로컬 게임을 활성화하거나 PlayCover를 엽니다. 게임이 종료된 상태라면 PlayCover 목록에서 **아이프라 로컬**을 두 번 클릭해 실행합니다. PlayCover의 설정 동기화·서명 등 실행 준비를 거치도록 하며, 직접 앱을 열다가 발생하던 -10670 경로를 사용하지 않습니다. PlayCover 3.1에는 게임을 외부에서 바로 실행하는 공식 API가 없어 선택 단계는 남아 있습니다.

함께 배포하는 새 IPA는 MV의 진입·종료 회전 대기, Mac 360 LIVE의 확장 영역 재생성, 버튼의 가장자리 배치와 일반 촬영·라이브 촬영·MV·360 LIVE의 기본 UI 숨김을 수정합니다. 서버와 IPA를 각각 업데이트합니다. 실제 Mac 장면 재생은 클라우드에서 확인할 수 없으므로 원본 코드·바이너리와 호스트 회귀 검사를 근거로 합니다.

## 0.3.13 리소스 HTTPS 수정

독립 Mac 앱 안에 공식 certifi 공개 CA 묶음을 포함합니다. 외부 Python 설치의 인증서 경로에 의존하지 않고 게임 리소스의 HTTPS 인증서를 검증합니다. 기존 기본 신뢰 설정과 `SSL_CERT_FILE`·`SSL_CERT_DIR`은 유지하고 TLS 검증을 끄지 않습니다. 소스 서버와 Android의 별도 다운로드 연결은 기존 경로를 유지합니다.

인증서 검증 실패·DNS/연결·시간 초과·실제 HTTP 오류를 구분해 기록합니다. 로그에는 인증 정보와 전체 URL을 넣지 않습니다. 기존 IPA와 저장 데이터는 그대로 사용합니다.

## 0.3.12 런타임 수정

0.3.11에서 서버 엔진을 불러올 때 `No module named 'struct'`로 종료되던 패키징 오류를 수정했습니다. 원본 실행 파일의 별도 모듈 영역도 포함하며, 새 프로세스에서 호스트 표준 라이브러리를 제외한 엔진 임포트와 누락 재현 회귀 검사를 수행합니다. 서버 앱만 교체하면 되고 기존 IPA와 저장 데이터는 그대로 사용합니다.

## 0.3.11 감상·그래픽 기능

서버 앱의 ZIP과 연결용 IPA는 각각 따로 받습니다. 서버 앱은 클라이언트 설치 파일을 내려받거나 설치하지 않습니다. IPA는 PlayCover에 가져온 뒤 서버를 실행하고 **PlayCover에서 열기**를 누릅니다.

**감상용 전체 해금**은 일반 프로필과 별도 DB를 사용합니다. 현재 Android 서버와 같은 MV·촬영·360 LIVE·의상·캐릭터·스토리 데이터를 제공합니다. iOS용 리소스 목록과 캐시는 Android와 분리합니다. **없는 게임 리소스 내려받기**는 실제 요청된 파일을 원본 크기·MD5 검사 후 보관합니다.

그래픽 설정에는 품질·FPS·렌더 배율·최대 버퍼·AA·그림자와 독립된 촬영 표시 영역 확장이 있습니다. 설정을 저장한 뒤 게임의 실제 적용 ACK를 표시합니다. 4:3 확장은 기존16:9의 좌우 범위를 유지하면서 위아래를 더 렌더링하며, 물리 카메라의 초점거리 갱신과 실제 투영 범위를 함께 확인합니다.

현재 클라우드에서 만든 배포 후보는 [SDK 없이 만드는 AppKit 경로](cross/README.md)를 사용합니다. ARM64 링크·서명·리소스 봉인·서버 API와 데이터 보존을 검사합니다. 실제 Mac 앱 실행과 PlayCover 장면 재생은 아직 확인하지 않았습니다.

## 빌드

GitHub 표준 `macos-15` 러너는 ARM64입니다. 빌드 시작 시 `uname -m`과 Python의 architecture가 `arm64`인지 확인합니다. SwiftUI 빌더는 Intel 또는 Linux에서 실행하지 않습니다. Linux에서는 위의 별도 AppKit 크로스 빌더를 사용합니다.

아래 명령은 개발/CI용입니다. 최종 사용자는 `.app.zip`을 풀어 앱만 실행합니다.

예시는 v0.3.0 베타 소스를 기준으로 합니다. 현재 배포 링크는 [저장소 README](../README.md#앱으로-실행하기)를 따릅니다.

```bash
uv sync --locked --python 3.12
uv pip install --python .venv/bin/python -r macos-server/requirements-build.txt
.venv/bin/python -m pytest macos-server/tests -q
.venv/bin/python macos-server/build_app.py \
  --server-data data/clients/IdolyPride-ServerData-v0.3.0.zip \
  --output data/macos-built/IdolyPrideLocalServer.app \
  --archive data/clients/IdolyPride-Local-Server-macOS-arm64.app.zip \
  --evidence data/macos-evidence
```

PyInstaller가 서버용 Python과 패키지를 앱 내부에 넣고, Swift 컴파일러가 네이티브 창을 만듭니다. 빌드에는 이미 준비된 `ServerData.zip`만 사용하며 게임 계정이나 로컬 DB를 넣지 않습니다.

기본 빌드는 포함된 엔진으로 암호화 `System.Check`, 로그인 전의 비활성 `Refund.GetTerm` 기간, 약관·도움말과 리소스 Range 요청을 검사합니다. 로컬 로그인·홈 진입 응답의 등급 ID가 번들 `HierarchyDetailGrade`와 상위 `HierarchyGrade`에 연결되는지, 설정과 프로필이 서버 재시작 후에도 보존되는지도 확인합니다. 이어 공백·한글 경로로 옮긴 실제 앱을 열어 서버 시작/중지와 종료를 확인합니다. 이는 게임 클라이언트의 홈 화면 진입 검증을 뜻하지 않습니다. `--skip-smoke`는 개발용이며 배포 워크플로에서는 사용하지 않습니다.

튜토리얼 라이브는 공개된 공식 고정 기록을 재생합니다. 엔진 검사는 암호화 `Tutorial.StartQuest`의 단축판·전체판 응답을 원본 기록과 비교하고, 로컬 공개 ID·이름·유효한 엠블럼만 바뀌었는지 확인합니다. 차트 158개/156개와 점수 8813/10717, 관련 마스터 참조도 검사합니다.

암호화 `Quest.ListAsset`은 덱 1의 보유 외형 다섯 묶음 뒤에 해당 기록의 여섯 외형을 중복 없이 포함해야 합니다. 기본 덱 기준 단축판은 8개, 전체판은 9개이며 일반 퀘스트는 기존 5개입니다. 실제 대여 슬롯은 미지원으로 거부하며, 성공·거부·재생 요청 전후의 전체 계정 스냅샷과 모든 데이터베이스 테이블이 그대로인지 확인합니다. 이 검사는 게임의 3D 다운로드나 화면 재생 완료를 검증하지 않습니다.

## 메인 라이브 실험 기능

**메인 라이브 실험 기능 사용**은 기본값이 꺼져 있습니다. 서버를 중지한 상태에서 선택한 뒤 시작하면 메인 영역 1–125의 라이브(NPC 대결 포함)와 일반 계정의 데일리 라이브, 하이스코어 라이브, VENUS 타워, 매니저 연수 1–15, 연습 유닛과 겨루는 VENUS 배틀, 이미지 트레이닝을 현재 소유 카드 다섯 장과 저장된 편성으로 계산합니다. 장착한 포토도 반영합니다. 선택은 다음 실행에도 유지됩니다. 점수는 `live-v6` 로컬 규칙이며 공식 서버와 다를 수 있습니다. 지원 조건과 정산은 [메인 라이브 안내](../docs/first-live-support.md)를 참고합니다.

이 기능을 넣으려면 Apple Silicon Mac에서 Go 1.27.3으로 라이브러리를 만들고 앱 빌드에 전달합니다. 현재 서버 데이터가 필요하며, v0.3.0 데이터로 만든 앱은 라이브 시작을 거절합니다.

```sh
python3 native-live-engine/scripts/build.py --target macos \
  --go /path/to/go1.27.3/bin/go \
  --output /tmp/idoly-live/macos --cache /tmp/idoly-live/cache

.venv/bin/python macos-server/build_app.py \
  --server-data /path/to/current/ServerData.zip \
  --live-engine-library /tmp/idoly-live/macos/libidoly_live.dylib \
  --output data/macos-built/IdolyPrideLocalServer.app \
  --archive data/clients/IdolyPride-Local-Server-macOS-arm64.app.zip \
  --evidence data/macos-evidence
```

앱에는 라이브러리와 라이선스·고지를 함께 넣습니다. 빌드 검사는 기본값이 꺼진 상태, 명시적 활성화, 두 요청의 계산·첫 보상 1회 지급, 재시작 뒤 원래 응답·seed·시각 보존을 확인합니다. 실제 SwiftUI 앱의 옵션 전달도 별도로 검사합니다. 이 검사는 PlayCover 게임의 일반 라이브 화면 재생을 확인하는 절차가 아닙니다. `--live-engine-library`를 생략한 빌드는 엔진을 포함하지 않으며, 이 상태에서 실험 기능을 켜면 서버 시작이 오류로 중단합니다.
