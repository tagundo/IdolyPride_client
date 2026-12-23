# 로컬 게임 상태 구현 범위

이 문서는 **개발 소스**의 현재 동작을 설명합니다. 공개판 2026.11.17.2에는 1–3차 복원이 모두 없고, 시험판 2026.12.22.1에는 1차 복원(카드 성장, 메인 라이브 영역 1–6, 미션·로그인 보너스, 레슨·스토리·홈 대화, 선물함·티켓 가챠, 일기·감상 수집품, 전화·메시지 다시 보기)까지만 있습니다. 2차 복원은 모든 메인 라이브와 데일리 라이브, 레벨 어시스트·계약 갱신·액세서리, 상점·마켓·교환소, 비기너·메모리얼 가챠, 급여와 VENUS 랭크, 새 메시지, 사진 저장이며 시험판 2026.12.22.2부터 있습니다. 3차 복원은 하이스코어 라이브와 VENUS 타워, 매니저 연수, VENUS 배틀, 이미지 트레이닝, 스케줄, 유니온·스태프·사무소, 포토 판매와 강화, 스토리 촬영, 외출, 포토 레포트, 굿즈 케이스입니다. 쓰는 방법과 업데이트 주의점은 [3차 복원 안내](restoration-round-3.md), [2차 복원 안내](restoration-round-2.md), [1차 복원 안내](restoration-round-1.md), 경로별 상태는 [RPC 분류 CSV](rpc-coverage-6.1.1.csv)에 있습니다. 버전 번호가 붙은 문단은 그 버전 당시의 기록입니다.

v0.3.1 베타는 자동 편성 뒤 `Deck.Save`의 `ManualAuto(3)`·`QuestAuto(4)` 저장이 `UNIMPLEMENTED`로 실패하던 문제를 수정했습니다. 실제 ARM64 Android 서버 APK에서 이전 오류·업데이트·저장·재시작을 검사했으며 실제 게임의 자동 편성 버튼 동작은 아직 확인하지 않았습니다. 이 수정의 검사 기록은 [v0.3.1 릴리스](https://github.com/tagundo/IdolyPride_client/releases/tag/local-server-v0.3.1)에 있습니다. 저장소 접근 권한과 GitHub 로그인이 필요합니다. 원본 APK와 일반 연결판의 실행 결과 및 전체 미구현 목록은 [원본 기준 분석](original-client-baseline.md)을 따릅니다.

v0.3.2 베타에는 첫 메인 퀘스트 SKIP·하이라이트 시작과 제한된 거절 사유 로그를 추가했습니다. 최신 설치 파일과 플랫폼별 검사 기록은 [v0.3.2 릴리스](https://github.com/tagundo/IdolyPride_client/releases/tag/local-server-v0.3.2)에 있습니다. Android 기존 클리어 계정의 반복 SKIP·업데이트·재시작, Linux 새 계정의 첫 클리어·실패, Mac 일반 모드 실행을 각각 검사했습니다. 실제 게임의 일반 라이브 재생·결과 화면 검증은 남아 있습니다.

v0.3.0 베타는 프로필 조회·이름 변경·소개문과 선호 캐릭터 저장, 카드 레벨 도달 미션 한 개의 진행·조회를 추가했습니다. 이 기능들의 자동 검사와 실제 ARM64 Android 서버 APK의 암호화 API·기존 데이터 보완·업데이트·재시작 검사, Mac 앱 실행 검사 기록은 v0.3.0 범위이며 새 기능의 실제 게임 화면은 아직 확인하지 않았습니다.

상태 핸들러는 6.1.1 스키마와 같은 버전의 마스터를 사용합니다. Android 사용자 기기에서 홈·캐릭터·편성과 초기 튜토리얼 전체 진행을 확인했습니다. v0.2.12의 레슨 보상·초기 카드 강화·새 유닛 생성·메시지 확인 이후 타이틀을 거쳐 홈으로 재접속한 기록도 확인했습니다. 일반 라이브의 실제 게임 재생·결과 화면 검증은 남아 있습니다. 기본값이 꺼진 메인 라이브의 계산·정산은 [메인 라이브 실험 기능](first-live-support.md)에서 별도로 설명합니다.

## 일반 레슨 보상과 실게임 검사

일반 레슨은 메인 지역 125개 모두에서 쌓이고, 하루 한 번 무료인 2시간 단축(`Activity.PromoteLesson`)도 됩니다. v0.2.13은 초기 메인 지역 `area-main-001`만 지원했고, 그 지역을 모두 클리어하면 홈이 열리지 않았습니다. 지역별 비율과 단축 규칙은 [레슨 안내](lesson-area-rates.md)에 있습니다. `Home.Enter`의 기존 필드와 `lessonInfo.lessonProgress`, 실제 수령 응답이 같은 영속 시간 기록을 사용합니다. User snapshot에 없는 시간 기록은 별도 프로필별 테이블에 저장하며 자원 지급과 같은 SQLite 트랜잭션에서 갱신합니다.

공개 공식 홈 응답 네 개에서 확인한 기본 비율은 10초당 골드5·매니저 경험치8·레슨 피스3, 보관 한도는 12시간입니다. 이것은 지역 1의 비율이며, 공식 응답으로 확인한 곳은 지역 1과 10뿐입니다. 나머지 지역의 비율은 **로컬 정책**입니다. 공식 신규 계정의 추가 경험치 배율 조건은 아직 확인되지 않았으며 캠페인 배율·추가 드롭·레벨 어시스트 Pt는 구현하지 않았습니다. 지역 1의 수량·보관 한도와 원본 해시는 `tests/fixtures/official-initial-lesson-rates.v1.json`에 기록했습니다.

Android 설치 앱과 Mac 묶음 엔진 모두 실제 10초 경과 후 기본 수량 수령·즉시 재요청의 추가 지급 방지·재시작 후 시간과 재화 보존을 검사했습니다. 계정 식별자·세션·설정·관련 없는 snapshot 필드도 유지합니다. [앱 검사 기록](https://github.com/tagundo/IdolyPride_client/actions/runs/42758720464)은 실제 게임 메뉴 탐색과 별도의 검증입니다.

튜토리얼 중에는 저장 없는 미리보기만 반환합니다. 완료 후 최초 접근 시 현재부터 누적하며 기존 로그인 시각이나 가져온 계정의 과거 시간을 소급 지급하지 않습니다. 완성된 10초 구간을 지급하고 나머지 시간은 보존합니다. 12시간 초과분은 수령 시 폐기해 반복 수령으로 상한을 우회하지 못하게 합니다. 시계가 뒤로 가면 음수 보상을 만들거나 수령 시각을 뒤로 옮기지 않습니다. 계정 snapshot을 명시적으로 가져오면 해당 계정의 로컬 레슨 시간은 함께 초기화합니다.

이전 진단판 수동 Actions 작업은 현재 기본 비활성화했습니다. 이 작업은 API35 ARM 변환 에뮬레이터와 Lavapipe에서 서버·실제 6.1.1 진단 게임을 함께 실행했습니다. 새 검증은 원본 APK → 일반 연결판 → 필요한 진단 순서이며 [원본 기준 분석](original-client-baseline.md)에 기록합니다. 같은 AVD에서 CPU 명령·GLES uniform 배열 링크·루트 지원을 먼저 확인합니다. 검증 전용 APK에는 소프트웨어 AES·스토어 없는 초기화·GLES3 설정을 사용하며 공개 게임 APK는 바꾸지 않습니다. 초기 튜토리얼 완료 프로필은 알려진 로컬 RPC로만 준비하고, 이 준비 과정과 실제 게임에서 발생한 요청을 구분해 기록합니다. UI 트리·화면·예외·서버 요청을 자료로 남기며 실행 성공을 홈이나 메뉴 성공으로 취급하지 않습니다.

최신 실제 게임 검사 [42810660579](https://github.com/tagundo/IdolyPride_client/actions/runs/42810660579)은 같은 API35·Lavapipe 환경의 축소 화면에서 Android 전체화면 안내·다운로드·공지를 지나, 가리지 않은 홈 배경과 중앙 3D 캐릭터를 확인했습니다. 실제 레슨 입력으로 `Activity.ReceiveLessonReward → OK`, `Home.Enter → OK`가 발생했고 골드60·매니저 경험치96·레슨 피스36 수령과 매니저2→3 안내가 표시됐습니다. 그 안내 아래의 보상 창 닫기는 비활성 상태였으므로 탐색기는 조기에 중단했습니다. 메뉴 결과는 0개이며 나머지 메뉴와 일반 라이브 재생을 확인한 실행은 아닙니다. 게임 PID는 유지됐고 새 관리 예외·`SIGILL`·GLSL 링크 오류도 관측하지 못했습니다. 앞선 공지 뒤에서 발생한 메뉴 입력은 계속 검증에서 제외합니다.

실행과 결과 파일은 [실제 게임 자동 점검](actual-game-qa.md)에 정리했습니다.

튜토리얼 완료 도중 일부 손가락 안내가 뒤로가기 이외의 위치를 가리킨 것 같다는 사용자 보고도 있습니다. 진행 중단은 없었으며 표시 위치 문제의 정확한 재현은 남아 있습니다.

## 제목 화면의 환불 기간 조회

`Refund.GetTerm`은 `System.Check` 다음, `Auth.Login` 전에 호출되는 익명 조회입니다. v0.2.1은 로그인 없이 `startDatetime=endDatetime=4102444800000`(2100-01-01 UTC), `shopInvalidStartDatetime=0`을 반환합니다. 공식 환불 신청·잔액 조회는 실행하지 않습니다.

6.1.1의 `TitleView.StartAnimationAsync` 상태 머신(`0x5173d0c`)은 시작·종료 값 0을 무제한 기간으로 취급하므로 둘 다 0으로 두면 환불 버튼이 나타납니다. 미래 시작·종료를 사용해 환불 화면을 비활성화합니다. `CheckOpenStoneShop`(`0x528d338`)은 `IsBefore(shopInvalidStartDatetime)`을 사용하므로 0은 유료 상점 진입을 닫습니다. `GetPaidStone`과 사용자 데이터에는 기존 인증 검사를 유지합니다.

실제 Android에서 관측한 `System.Check → Refund.GetTerm`을 재현한 뒤 `Auth.Login`으로 이어지는 흐름을 HTTP/2·grpcio와 에뮬레이터 검사에 포함하며, 이 조회가 기존 프로필·세션을 바꾸지 않는지 검증합니다.

## 구현한 RPC

| RPC | 로컬 동작 | 저장되는 내용 |
| --- | --- | --- |
| `Home.Login` | 일본 시각으로 하루 첫 로그인에서 날짜 처리: 로그인 일수, 미션·데일리 횟수 초기화, 로그인 보너스 칸, 급여 기록, 대화 갱신, 로컬 시작 카드 보정. 같은 날 다시 로그인하면 설정만 저장 | `SettingInfo`, `user.lastLoginTime`(그날 첫 로그인), `totalCount.loginCount`, 해당 미션·보너스·카드 |
| `Home.Enter` | 모든 메인 지역에서 열림. 현재 지역·하이어라키 등급·레슨·선물 표시·열린 가챠·비기너 미션·일기 알림·켜 둔 모시코이 이벤트, 상점·교환소 목록, 받을 급여와 VENUS 보상, 촬영 장면, 스케줄과 진행 중인 일, 사무소와 굿즈 케이스의 알림, 외출 버튼, 라이브 스위치를 켠 경우 VENUS 배틀의 남은 횟수·이미지 트레이닝 시즌·새 연수 표시 반환 | 완료 계정의 일반 레슨 시간 최초 생성; 조회로 자원을 지급하지 않음 |
| `Activity.ReceiveLessonReward` | 현재 메인 지역의 기본 레슨 보상 수령. 감상 계정은 거절 | 프로필별 누적 시간·골드·매니저 경험치/레벨·레슨 피스·누적 골드 |
| `Activity.PromoteLesson` | 2시간 분 즉시 수령. 하루 한 번 무료, 이후 무료 스톤 50개씩, 무료를 포함해 하루 5회. 음료 아이템은 5회와 별도 | 위와 같은 보상, 스톤·아이템, 기능 문서 `lessons` |
| `Activity.StartRefresh/LoadRefresh/UseRefreshItem/FinishRefresh` | 코인으로 1~3명의 기력 회복 ([안내](jobs.md#리프레시)) | 기력·코인·아이템, 기능 문서 `activities`, 재시도 응답 |
| `Activity.StartPromotion/LoadPromotion/FetchPromotionSteps/ReceivePromotionReward/UsePromotionItem/FinishPromotion`, `Tutorial.ReceivePromotionReward` | 세 명이 기력을 써서 10초마다 한 걸음. 중간 수령과 조기 종료 ([안내](jobs.md#프로모션)) | 팬·코인·레슨 피스·경험치·아이템, 같은 기능 문서, 재시도 응답 |
| `Activity.StartFanEvent/LoadFanEvent/FetchFanEventSteps/SaveFanEvent/FinishFanEvent/GetFanEventRanking`, `Tutorial.StartFanEvent` | 악수회·촬영회·사인회. 화면을 닫은 동안의 팬은 서버가 계산. 순위에는 자기 자신만 ([안내](jobs.md#팬-이벤트)) | 코어 팬·경험치·아이템·레시피, 같은 기능 문서, 재시도 응답 |
| `Home.ReadTalk` | 보유 아이돌의 홈 대화. 첫 읽기에 신뢰도 +5. 감상 계정은 읽음만 저장 | `homeTalks`, 아이돌 신뢰도·대화 시각 ([안내](home-talk-support.md)) |
| `Home.SetReview` | 리뷰 확인 상태 기록 | `user.isReviewed=true` |
| `Profile.Top` | 홈과 같은 마스터 규칙의 계급 조회; 전역 순위 미계산·빈 로컬 친구 목록 | 없음 |
| `Profile.UpdateName` | UTF-16 1–10단위 이름 저장; 공식 금칙어 제외 | `user.name`만 원자적으로 변경·전체 user delta 반환 |
| `Profile.UpdateMessage` | UTF-16 1–60단위 소개문 저장; 입력·개행은 문서화한 로컬 정책, 공식 금칙어 제외 | `profile.message`만 원자적으로 변경·전체 profile delta 반환 |
| `Profile.UpdateFavoriteCharacters` | 보유·마스터 유효 캐릭터의 순서 있는 선택과 빈 선택 해제; 소유·중복 검증은 로컬 정책, 보상 없음 | `profile.favoriteCharacterIds`만 원자적으로 변경·전체 profile delta 반환 |
| `Mission.List` | 열려 있는 일반·일일·주간 미션 중 이 서버가 진행할 수 있는 것과 이미 저장된 행 | 조회 때 밀린 진행도와 날짜 초기화를 저장할 수 있음 ([안내](missions-login-bonus.md)) |
| `Mission.Receive` | 미션마다 한 단계의 보상 수령. 한도를 넘는 것은 건너뛰고 남김 | 보상·미션 행, 재시도 응답 |
| `Mission.Event` | 비기너 미션 14단계와 [이미지 트레이닝](image-training.md)의 시즌 미션. 다른 묶음은 `UNIMPLEMENTED` | 위와 같음 |
| `LoginBonus.List/Receive` | 20일 주기 보너스와 3일·7일 스타트 대시. 한 번에 한 칸 | 보상, 기능 문서 `login_bonus`, 메뉴 알림 |
| `Home.SetCharacterPosition` | 소유 캐릭터·배치 유형을 검증하고 갱신 | `homePositions` |
| `Dokan.List` | 비어 있는 로컬 팝업 목록 | 없음 |
| `Notice.List` | 비어 있는 로컬 공지 목록 | 없음 |
| `Gift.List/ListHistory` | 선물함(정렬·필터·100개씩)과 최근 수령 100개. 감상 계정은 빈 목록 | 없음 |
| `Gift.Receive` | 선물 수령. 한도를 넘는 선물은 남김. 감상 계정은 미지원 | 보상, 기능 문서 `gifts`, 재시도 응답 ([안내](gift-and-ticket-gacha.md)) |
| `Gacha.List/Draw/History/Probability` | 티켓 가챠 세 개(티켓을 가진 동안), 프로모션과 팬 이벤트의 피스 가챠 두 개(항상), 튜토리얼 뒤 72시간의 신규 매니저 배너, 다시 연 메모리얼 배너 여섯 개. 무료 스톤이나 티켓만 쓰고 확률은 로컬 값. 감상 계정은 미지원 | 카드·아이템·액세서리·개화·메달·스톤·티켓, `UserGachaButton`, 기능 문서 `gacha` ([안내](gift-and-ticket-gacha.md#가챠)) |
| `Shop.List/ListItem/Purchase` | 매일 무료 캐스팅 피스와 월간 부스트 팩, 굿즈 케이스의 [무료 카탈로그](goods-case.md) 995종. 다이아 상점은 닫힘 | 보상·스톤, 횟수는 기능 문서 `shops` ([안내](shops.md)) |
| `Market.ListItem/Purchase/Reset` | 하루 두 번 바뀌는 상품을 코인이나 무료 스톤으로 구매. VENUS 배틀을 할 수 있으면 배틀 패스도 있음. 바꾸기는 그때마다 10번 | 보상·비용, 상품과 횟수는 기능 문서 `market` |
| `Exchange.List/Execute` | 상시 교환소 열 곳. 가격은 출처가 적혀 있지 않은 공개 목록의 값 | 보상·메달, 횟수는 기능 문서 `exchange` |
| `Salary.GetPayslip/Pay` | 매월 마지막 날 12:00부터 그달 급여를 무료 스톤으로 한 번 지급 | 스톤·`user.highestSalary`, 기능 문서 `salary` ([안내](salary-and-venus-rank.md)) |
| `Hierarchy.Top/ListRanking/ReceiveRewards/ReceiveDivisionRewards` | 포인트로 정한 VENUS 랭크와 보상. 그룹에는 자기 자신만 있음 | 스톤·받은 보상 ID |
| `Guild.List/Join/Top` | 영역 12부터. 여덟 유니온 중 하나에 가입하고, 화면을 여는 하루 첫 방문에 유니온 메달 50~100개. 다른 멤버·시즌·유니온 라이브는 없음 | `guildId`, 유니온 메달, 체크인 횟수 ([안내](union-and-office.md)) |
| `Staff.Train/LevelLimitBreak/Reset` | 여섯 능력치를 원본 비용으로 강화, 상한 돌파, 매월 두 번 초기화(두 번째는 무료 스톤 50개). 모든 라이브의 내 유닛에 적용 | 스태프·메달·라이저·코인·스톤, 기능 문서 `staff`, 재시도 응답 |
| `Company.Top/EnjoyCharacterTop/List…Ranking/Receive…/BulkReceive…/UseEnjoyObtainPointItem`, `Story.ReadCharacterCompanyEnjoyStory` | 영역 13부터. 사무소 RANK·실적·교류의 미션과 보상, 프레젠트, 교류 스토리 180편. 순위에는 자기 자신만. 감상 계정은 저장된 화면의 읽기 전용 | 포인트·보상·미션·읽음, 기능 문서 `company`, 재시도 응답 |
| `Friend.List/ListApplying/ListApplied/Search` | 외부 플레이어와 연결되지 않은 로컬 친구·신청·검색 목록 | 없음 |
| `Deck.BuddyList` | 항상 빈 버디 목록. 대여는 미지원 | 없음 |
| `Diary.GetInfos/Read` | 일기 445쪽과 읽음 표시. 두 계정 모두 지원, 보상 없음 | 기능 문서 `diary` ([안내](diary-support.md)) |
| `Story.ListEvent/ListExtra` | 검증된 고정 공개 기본 목록과 Home의 특별 스토리 캐시 제공 | 목록 조회는 UserStory·보상·조건을 변경하지 않음 |
| `Story.Read/ReadEvent/ReadExtra` | 공개 기본 목록 425개, 메인·호시미·유닛 481개, 카드 스토리 1,155개의 완료·스킵·첫 열람 보상 | 계정별 잠금과 카드 보유·레벨 확인, 읽음과 무료 스톤 30개를 한 번만 저장; 나머지 1,239개는 미지원 ([안내](story-read-support.md)) |
| `Story.ReleaseEpisode` | 이미 공개된 메인·유닛 에피소드에 성공 반환 | 없음 |
| `Costume.SetCostume/SetLiveCostume/CheckCostume/CheckBulk`, `Hair.CheckHair` | 보유 의상·헤어 선택·확인 상태 저장 | 같은 캐릭터·착용 호환성·소유 검증, 보상·해금 없음 |
| `Master.GetVersion` | 묶음의 `!version.txt` 반환 | 없음 |
| `Tutorial.Init` | 이름과 최초 GameStart 체크포인트 설정 | `user.name`, GameStart step 최소 10 |
| `Tutorial.Progress` | 알려진 유형·마스터 체크포인트의 진행을 단조 증가 | `tutorials`, GameStart 완료 시각 |
| `Tutorial.Skip` | GameStart 튜토리얼만 완료 처리 | GameStart step 최소 150·완료 시각 |
| `Deck.Save` | 새 번호 할당·기존 덱 편집, 모드 1~4의 클라이언트 선택 배치 저장·보유 참조 검증 | `decks`, `deckPositions`, 생성 시 `user.deckSequence`, 제거된 슬롯의 `deletedData` |
| `Deck.Delete` | 지정한 기존 덱 삭제 | 덱·배치 제거 및 `deletedData` |
| `Quest.Top` | 메인 라이브 그룹·지역·퀘스트와 저장된 진행도, NPC 대결 상대, 데일리 영역과 VENUS 보상 알림 조회. 하이스코어와 타워는 라이브 스위치를 켜면 열리고, 끄면 잠긴 목록 | 읽기 전용 |
| `Quest.ListMain`, `Quest.ListDaily` | 같은 메인 목록과 데일리 목록·남은 무료 횟수 조회 | 읽기 전용 |
| `Quest.ListTower/TowerTop/ListContest`, `Quest.ListTowerRanking/ListContestRanking/GetRankingLiveResult` | VENUS 타워의 지금 층과 EX 타워, 하이스코어 18곡과 최고 점수. 랭킹에는 자기 자신만 있고 라이브 스위치를 켠 경우에만 응답 | 읽기 전용 |
| `Quest.ListAsset` | 저장된 5인 덱 외형과 튜토리얼 시연·추가 출연자 외형을 리소스 준비용으로 반환. 같은 아이돌이 두 명이면 한 자리를 다른 보유 아이돌로 바꿈 | 읽기 전용 |
| `Quest.Start` | **기본 꺼짐.** 메인 라이브 939개(NPC 대결 24개 포함), 데일리 라이브, VENUS 타워와 EX 타워의 지금 층, 하이스코어 18곡을 로컬 규칙으로 계산 ([안내](first-live-support.md)) | 성공 시 보상·경험치·진행·숙련도·팬, 횟수나 패스, 최고 점수, 재시도 응답. 실패는 아무것도 바꾸지 않음 |
| `Quest.StartBulkDaily` | **기본 꺼짐.** 오늘 남은 무료 횟수를 마지막으로 클리어한 유닛으로 한 번에 사용 | 영역마다 보상과 횟수, 재시도 응답 |
| `Exercise.Top/SaveDeck/ListAsset/Start`, `Notice.Get` | **기본 꺼짐.** 영역 3부터 매니저 연수 #1~#15. 빌려 주는 유닛만 쓰고 연수마다 난수를 고정. #16부터는 잠김 ([안내](manager-training.md)) | 첫 클리어 보상과 곡, 기능 문서 `exercise`, 재시도 응답 |
| `Pvp.Top/ListOpponent/ListAsset/ListRanking/Start` | **기본 꺼짐.** 영역 11부터 NPC로 표시되는 연습 유닛 셋과 겨루는 VENUS 배틀. 하루 무료 3번과 패스 3번 ([안내](venus-support.md)) | VENUS 메달 50개, 이기면 숙련도, 기능 문서 `pvp`, 재시도 응답 |
| `Dream.Top/ListMaterialPhoto/ListQuest/GenerateArea/StartQuest/SkipQuest/ResetArea`, `Photo.GetDreamBasePhotoEnhanceLevelInfos` | **기본 꺼짐.** 영역 16부터 포토 두 장으로 스테이지를 만들고 클리어할 때마다 베이스 포토의 옵션을 올림. 초기화하면 소재 포토가 돌아옴 ([안내](image-training.md)) | 포토·매뉴얼·숙련도·미션, 기능 문서 `dream`, 재시도 응답 |
| `Quest.ListLatestClear/GetLatestClearLiveResult/OutputLiveResultDetailLog` | 내 최근 클리어 하나의 목록·리플레이와 상세 분석 | 읽기 전용. 연수·배틀·이미지 트레이닝까지 합쳐 저장한 최근 라이브 32건 안에서만 |
| `Tutorial.StartQuest` | 검증된 short/full 고정 시연 기록을 로컬 사용자 표시로 재생 | 읽기 전용; 보상·클리어·진행도 자동 기록 없음 |
| `Tutorial.ReceiveLessonReward` | GameStart100에서 마스터의 레슨 보상 1회 지급 | 골드·매니저 경험치/레벨·레슨 피스·누적 골드·GameStart110 |
| `Card.Enhance` | 보유 카드를 `min(매니저 레벨의 상한, ★ 상한 + 잠재 랭크 보너스)`까지 레벨업. 스킬·옐·카드 스토리·포토 칸 해금. 레벨 어시스트 중인 카드는 거절 | 카드·레슨 피스·스토리·어시스트 레벨·미션; 이미 도달한 목표는 소비 없음 ([안내](card-growth-support.md)) |
| `Card.LimitBreak`, `Card.RankUp` | 다음 ★(최대 10), 다음 잠재 랭크(최대 15, 매니저 Lv100부터) | 카드·재료·미션; 이미 도달한 목표는 소비 없음 |
| `Card.SkillEnhance`, `Card.LiveAbilityEnhance`, `Card.ActivityAbilityEnhance` | 배운 스킬·옐을 요청마다 한 단계 강화 | 카드·재료, 재시도 응답 |
| `Card.ReleaseSupport/SetSupport/RemoveSupport`, `Card.Reset` | 영역 8부터 레벨 어시스트의 칸 열기·설정·해제(12시간 뒤), 무료 스톤 50개로 계약 갱신 | 칸·카드·재료·스톤, 재시도 응답 ([안내](card-growth-support.md#레벨-어시스트)) |
| `Accessory.Enhance/LimitBreak/Sell` | 액세서리 합성(영역 6), 강화(영역 83), 판매 | 액세서리·재료·코인·장착한 유닛, 재시도 응답 ([안내](accessories.md)) |
| `Item.Sell` | 판매가가 있는 세 재료를 코인으로 교환 | 아이템·코인, 재시도 응답 |
| `Message.ListGroup/Timeline/Receive/Save/Finish` | 초기 사쿠라 메시지와 조건을 채워 도착한 새 대화의 이어 읽기·선택·완료. 끝낸 대화는 모두 다시 열 수 있음 | 도착 시각·선택지·상태·스케줄, 마지막 줄은 기능 문서 `messages`; 완료할 때 원본 신뢰도와 딸린 전화를 추가. 사쿠라 메시지는 신뢰도 없음 |
| `Message.SaveHistory` | 끝낸 대화를 다시 읽으며 고른 답 | 답을 더하기만 하고 지우지 않음 (로컬 정책) |
| `Telephone.CallHistory/Receive/Finishes` | 도착한 전화 다시 듣기. 일반 계정은 끝낸 대화에 딸린 전화, 감상 계정은 549통 전부 | 전화 상태를 들음으로 변경; 신뢰도 보상 없음 ([안내](messages-and-calls.md)) |
| `Photo.ListShooting`, `PhotoPanorama.List` | 일반 계정은 영역 2부터 원본 조건에 맞는 장면, 감상 계정은 전체. 일반 계정에는 사진을 저장할 수 있는 게임 클라이언트가 필요 | 처음 열 때 시작 포즈 |
| `Photo.Check…Shooting`, `Photo.Create…Shootings`, `PhotoPanorama.CheckShooting/CreateShootings`, `Tutorial.CreateShooting` | 라이브·스케줄·포즈·360 LIVE·외출·스토리·카드 스토리 사진을 필름 한 장으로 포토 한 장에 저장. 보유 한도에 이르면 촬영 전에 거절 | 포토·필름·신뢰도·촬영 횟수, 사진 파일 ([안내](photo-saving.md)) |
| `Photo.ActivateStoryEpisodeShooting` | 촬영 해제 티켓 한 장으로 스토리 한 편의 촬영을 해제. 티켓은 하루 첫 로그인에 한 장(로컬 규칙) | 해제한 편, 티켓 |
| `Photo.Delete/ExtendLimit` | 포토를 재활용 필름으로 판매(감상 계정도 가능), 무료 스톤 100개로 한도 50장 확장 | 포토·장착한 유닛·필름·잉크·스톤, 사진 파일 삭제 |
| `Photo.Enhance/Reroll/Retouch/SaleRecipe` | 품질 UP(영역 15), 재설정(영역 10), 포토 리터치(영역 16), 레시피 판매. 비용과 한도는 원본, 추첨 확률은 로컬 값 | 포토·필름·잉크·레시피, 재시도 응답 |
| `Photo.Report` | 전날의 라이브와 스케줄로 만든 포토를 최대 5장 수령. 그림은 비어 있음 ([안내](outings-and-report.md#포토-레포트)) | 포토, 기능 문서 `photo_report` |
| `Excursion.List/Start/Finish`, `Photo.CheckExcursionShooting` | 영역 13부터 기본 아이돌 20명과 네 곳으로 외출. 보상 없음 | 본 반응, 기능 문서 `outings` ([안내](outings-and-report.md)) |
| `Showcase.*` | 영역 12부터 굿즈 케이스 다섯 개와 마이 세트. 갤러리와 검색은 빈 목록, 좋아요는 거절. 사진을 저장할 수 있는 게임 클라이언트가 필요 | 케이스·굿즈·곡·썸네일, 배치는 기능 문서 `showcase` ([안내](goods-case.md)) |
| `Photo.GetImageURL` | 보유한 촬영 포토의 로컬 주소. 모르는 ID는 빼고 답함 | 없음 |

선호 캐릭터 설정은 원본 6.1.1 `ProfileTopScreenPresenter.UpdateFavoriteCharaAsync` 상태 머신의 네트워크 호출(`0x433b1ec`)과 `Profile.UpdateFavoriteCharactersAsync` 요청 생성(`0x474c014`, 반복 ID 복사 `0x474c09c`–`0x474c0bc`)을 대조했습니다. 중복 금지·현재 보유 검증은 로컬 정책입니다. 근거 없는 고정 인원 제한은 적용하지 않으며 선택은 현재 보유한 마스터 유효 캐릭터 수로 한정됩니다. 기존 로컬 starter가 저장하는 5명도 그대로 저장·재정렬할 수 있습니다. 목록 순서는 보존하고 빈 목록은 기존 선택을 해제합니다. 기존 user/profile이 없는 snapshot은 생성하지 않으며, 비어 있지 않은 선택은 `Character` 마스터와 해당 프로필의 보유 목록이 있어야 합니다. 이름·소개문·의상·재화·설정·세션은 바꾸지 않습니다. 정확한 같은 요청의 재시도는 원래 snapshot 바이트를 유지합니다. 일반 계정에서 프로필을 한 번이라도 수정하면 프로필 설정 미션이 다음 저장 동작이나 미션 목록에서 달성됩니다. 자동 검증은 실제 프로필 UI 확인과 구분합니다.

`Deck.Save`는 배치 1~5와 중복 참조·장비 수량·슬롯·캐릭터 제한을 검증합니다. Android의 새 덱은 번호 0을 보내며, 서버는 `deckSequence`와 기존 번호보다 큰 번호를 트랜잭션 안에서 할당하고 `Setting.deckCountMax`를 지킵니다. 번호 0 재요청에는 멱등 키가 없으므로 별도 덱을 생성합니다. `deckEditType`은 `Manual(1)`, `Auto(2)`, `ManualAuto(3)`, `QuestAuto(4)`를 지원하며 클라이언트가 선택해 보낸 배치를 저장합니다. `Unknown(0)`·알 수 없는 모드와 대여 버디 요청은 상태를 바꾸지 않고 `UNIMPLEMENTED`로 거절합니다. 버디 대여·캐릭터 그룹 제한 장비·서버의 자동 편성 계산은 아직 미구현입니다.

## 자동 편성 저장 수정: v0.3.1

이전 서버는 편집 모드 1·2만 받아 자동 편성 결과를 담은 3·4 요청도 `UNIMPLEMENTED`로 거절했습니다. v0.3.1은 같은 소유권·슬롯·장비 검사와 트랜잭션을 네 모드에 적용합니다. 카드 순서·일부 슬롯 비우기·새 덱 생성·기존 덱 변경을 저장하며 서버가 최적 편성을 새로 계산하지는 않습니다. 원본 6.1.1 Android의 `QuestAuto(4)` 요청 생성 경로를 대조했으며 `ManualAuto(3)`의 정확한 UI 호출 위치는 아직 확인하지 않았습니다.

실제 ARM64 Cuttlefish에서 v0.3.0 서버 APK의 모드 3·4 오류를 재현한 뒤, 앱 데이터를 지우지 않고 v0.3.1로 업데이트했습니다. 암호화 RPC로 네 모드의 저장과 모드 3·4의 새 번호 할당, 슬롯 제거를 검사했습니다. 잘못된 참조·버디 요청 거절과 기존 세션·덱 외 상태 보존, 서버 재시작 후 저장값도 확인했습니다. 소스의 전체 검사와 Mac 묶음 엔진·창 표시·서버 시작·종료도 통과했습니다. [v0.3.1의 Android QA 기록](https://github.com/tagundo/IdolyPride_client/releases/download/local-server-v0.3.1/IdolyPride-Local-Server-Android-QA.zip)에 범위와 결과를 담았습니다. 실제 게임의 자동 편성 버튼·저장 후 화면 검증은 남아 있습니다. 데이터 ZIP·40개 테이블·202개 원본 팩·보상 규칙은 v0.3.0과 같습니다.

## 첫 메인 라이브 SKIP: v0.3.2 베타

아래는 v0.3.2 당시의 기록입니다. 지금은 모든 메인 라이브와 데일리·하이스코어 라이브, VENUS 타워, 포토와 액세서리를 지원하며, 범위는 [라이브 안내](first-live-support.md)를 따릅니다.

v0.3.1은 실험 옵션이 켜져 있어도 `isSkip=true`를 거절했습니다. v0.3.2는 원본 첫 퀘스트의 정수 `liveSkipType=2`를 확인한 뒤 SKIP도 일반 1회와 같은 실제 엔진 계산·원자적 정산 경로로 처리합니다. 첫 성공 보상·경험치는 한 번만 지급하고 동일 요청 재시도·재시작은 저장된 응답을 보존합니다. 당시에는 자동 반복·티켓·대여 버디·포토·액세서리와 다른 퀘스트가 미지원이었으며 실험 기능의 기본값은 OFF입니다.

원본 6.1.1의 SKIP는 응답 뒤 하이라이트 시작 표시를 설정합니다. 첫 퀘스트의 타입 2는 완전 생략 타입 4와 달리 라이브 장면을 불러오므로 장면·리소스 로딩 생략을 보장하지 않습니다. 새 서버 로그는 `Quest.Start → UNIMPLEMENTED`에만 고정 코드·한국어 사유와 제한된 모드 정보로 원인을 구분하며 요청 원문·계정 식별자·네이티브 오류 원문은 기록하지 않습니다.

실제 Android 검사에서는 이미 클리어한 계정의 v0.3.1 SKIP 오류를 재현하고 데이터를 지우지 않은 v0.3.2 업데이트 뒤 두 번의 전체 점수·타임라인 계산과 추가 보상·경험치 없음, 재시도·모드 변경 충돌·SQL·세션·설정·재시작 보존을 확인했습니다. Android의 새 계정 첫 보상 검사는 아닙니다. 새 계정의 SKIP 첫 성공 보상 1회·실패·재시도는 실제 Linux 네이티브 검사 두 개로 확인했습니다. Mac의 실제 묶음 엔진·GUI 검사는 일반 모드(`is_skip:false`)이며 SKIP 코드는 플랫폼별 40개 모듈 소스 대조로 확인했습니다. 자세한 점수·검증 범위와 사용 조건은 [첫 일반 라이브 안내](first-live-support.md)를 따릅니다.

## 미션과 로그인 보너스

일반 계정은 원본 조건에 맞는 일반·일일·주간 미션을 보여 주고, 진행도를 실제 동작으로 올리며, 보상을 받습니다. 비기너 미션 14단계와 로그인 보너스 세 개도 됩니다. 규칙과 로컬 정책은 [미션과 로그인 보너스](missions-login-bonus.md)에 있습니다. 이 서버가 진행시킬 수 없는 미션은 숨기고, 이미 저장된 행은 그대로 보여 줍니다.

감상 계정은 v0.3.x의 방식을 그대로 씁니다. `Mission.List`는 저장된 행만 읽기 전용으로 돌려주고, 카드 레벨업은 `ms-normal-card_level_achievement` 한 행만 진행시키며, 수령과 기간 초기화는 없습니다. `Mission`·`Condition`·`EventMission` 표가 없는 이전 서버 자료에서는 일반 계정도 저장된 행의 목록만 봅니다. 새 로컬 계정의 카드 레벨 행은 진행도 1로 준비합니다. 공개 원본 응답의 카드·미션 `1→2`, `41→42`가 같은 값으로 움직인 [근거](../tests/fixtures/official-card-level-mission.v1.json)는 보존합니다.

## 메시지와 전화

감상 계정은 시작할 때 대화 1,854편과 전화 549통을 모두 끝낸 상태로 받습니다. 일반 계정은 끝낸 대화를 다시 열고, 해제 조건을 채우면 새 대화를 받습니다. 새 대화는 60~120분 뒤에 도착하며, 시각과 순서는 로컬 규칙입니다. 전화는 원본 마스터에서 출처가 확인되는 548통만 대화와 함께 추가합니다. 전화 기록과 다시 읽으며 고른 답은 미션·칭호·선물 조건에 쓰이지 않습니다. 끝낸 대화가 조건인 칭호 42개는 보통 다음 로그인 때 선물함으로 옵니다. 규칙과 원본 근거는 [메시지와 전화](messages-and-calls.md), 한국어 자막은 [번역 자료 안내](text-translations.md#phone-call-subtitles)에 있습니다.

## 라이브 이후의 초기 튜토리얼

공개 공식 응답 00030~00057과 6.1.1 네이티브 호출 순서를 대조했습니다. 실제 클라이언트는 `Progress100 → ReceiveLessonReward → Progress120 → Card.Enhance → Progress130 → Deck.Save(number=0, type=2) → 메시지 목록/타임라인/선택 저장 → Progress140 → Message.Finish → Progress150` 순으로 요청합니다. 강화·편성·메시지 동작 전에 다음 체크포인트가 저장되는 점을 반영했습니다. 마지막 단계의 알림 권한 요청은 Android 로컬 동작입니다.

레슨 보상은 `Setting`의 10분 × 분당 수량으로 골드 1,000·매니저 경험치 50·레슨 피스 1,000을 더합니다. 매니저 레벨은 `ManagerLevel` 누적 경험치에서 계산합니다. 보상과 100→110 기록을 같은 트랜잭션에 저장해 병렬 요청·재시도에서 중복 지급하지 않습니다. 이미110 이상이면 현재 상태를 반환하며 다시 지급하지 않습니다. 캡처의 절대 잔액·매니저 정보·미션 상태는 복사하지 않습니다.

강화는 `CardLevel`의 누적 경험치 차이만큼 레슨 피스를 씁니다. 튜토리얼 뒤에도 같은 처리를 원본 상한까지 사용합니다([카드 성장](card-growth-support.md)). 현재 마스터에서 매니저2레벨은 카드12레벨까지입니다. 네이티브의 두 단계 내림 계산을 사용하며 코토노1→2레벨은 피스40개, 능력치132/105/92/937로 공식 응답과 일치합니다. 잠긴 스킬 ID는 비워 둡니다.

메시지는 `Setting.tutorialMessageId`와 실제 `Message`·`MessageGroup`의 대화·선택지를 사용합니다. 130단계 이후 로컬 도착 시각을 한 번 저장하고 해당 프로필에 안정적인 타임라인 번호를 부여합니다. `Save`는 실제 경로의 선택지만 저장하고 `Finish`는 같은 도착 기록을 유지한 채 완료·스케줄 제거를 기록합니다. 이 메시지는 신뢰도 보상이 없습니다. 이미 끝낸 다른 대화와 전화는 [메시지와 전화](messages-and-calls.md)의 규칙으로 다시 열 수 있습니다. 새 대화는 튜토리얼을 마친 뒤부터 같은 문서의 규칙으로 도착합니다. 완료 단계150은 클라이언트가 명시적으로 요청해야 하며 서버가 자동 건너뛰지 않습니다.

출처는 [공개 응답 기록](https://github.com/Project-Hoshimi/sumire-sr-data/tree/c40ea107b9cc8e53ae1705f82a5c39cc9fe3be02/captures/2026-10-25_fresh_official/raw)입니다. 응답 스키마·수량·순서만 구현 근거로 쓰며 사용자 이름·타임라인 번호·시각·절대 계정 상태를 묶음에 넣지 않습니다. Android 설치 앱과 Mac 엔진 검사는 실제 암호화 RPC로100~150단계를 실행하고 재시도·재시작 후 상태와 기존 세션을 검사합니다. 이 검사는 실제 게임 화면의 최종 튜토리얼 완료 확인과 구분합니다.

메인 라이브 목록은 `AreaGroup`·`Area`·`Quest`의 실제 참조와 순서를 검증합니다. 현재 묶음에는 메인 5그룹·125지역·939퀘스트가 있습니다. 지역은 순서대로 열리고 원본 조건(영역 5는 매니저 Lv8, 영역 6은 Lv12, 영역 7은 Lv19)을 실제로 판정합니다. 아직 깨지 않은 퀘스트가 있는 첫 지역부터 플레이 가능으로 표시하며, 지난 지역은 새로 깰 퀘스트가 없을 때 다시 나옵니다. NPC 대결에는 상대 유닛을 함께 보냅니다. 메인 목록은 라이브 스위치의 상태를 모르므로, 꺼져 있으면 플레이 가능으로 보이는 퀘스트도 시작할 때 `UNIMPLEMENTED`로 멈춥니다. 목록 조회가 클리어·점수·재화·티켓·튜토리얼을 변경하지 않습니다. 해석하지 못한 해금 조건은 잠긴 상태로 둡니다. `Quest.Top`이 반드시 읽는 PvP 컨테이너와 유효한 하이어라키 등급은 늘 제공하고, 스위치를 켠 계정이 영역 11을 마치면 [연습 유닛과의 VENUS 배틀](venus-support.md) 시즌을 넣습니다. 다른 매니저와의 경쟁과 시즌 보상은 만들지 않습니다.

v0.2.8은 `Quest.Top`의 `contestArea`도 실제 하이스코어 지역·23개 퀘스트와 저장된 기록으로 제공합니다. 콜백에서 null을 저장할 수 있더라도 이후 `LiveTopScreenPresenter.RequestLiveProgressAsync`(`0x5759ce8`~`0x5759cf4`)가 이를 반드시 읽으므로 필드 부재는 유효한 비활성 응답이 아닙니다. v0.2.7의 사용자 기기에서 `Quest.Top → OK` 직후 발생한 null 참조와 이 분기를 확인했습니다. 당시 하이스코어 지역·퀘스트는 잠긴 상태였습니다. 3차 복원부터는 라이브 스위치를 켜고 영역 4를 마치면 열리며, 순위 보상과 캠페인은 만들지 않습니다.

GameStart가 미완료(기록 없음 또는 완료 단계 150 미만)이면 실제 튜토리얼 그룹 1개·지역 1개·full/short 퀘스트 2개도 목록에 포함합니다. 두 퀘스트는 대체 선택지이며 메인 지역 클리어 순서에 묶지 않습니다. 이때 전체 그룹 목록은 6그룹·126지역·941퀘스트입니다. 완료 계정에는 기본 메인 5그룹만 반환합니다. 이 조회는 튜토리얼을 진행하거나 완료시키지 않습니다.

해당 변경 응답은 `commonResponse.updatedData`에 반영됩니다. 일반 게임 동작은 활성 로컬 세션을 유지하며, snapshot과 설정을 SQLite의 단일 트랜잭션에서 갱신합니다. 동시 요청의 변경 유실, 잘못된 요청의 부분 저장, 스키마가 다른 snapshot 수정은 거부합니다. protobuf의 알 수 없는 필드도 정상 수정 뒤 유지합니다.

`Home.Enter`는 `HierarchyDetailGrade`·`HierarchyGrade`의 실제 참조를 검증합니다. 현재 점수에서 전역 순위가 필요 없는 등급을 선택하며 순위·보상을 생성하지 않습니다. 신규 프로필의 0점 기본 등급은 현재 마스터의 `hie-007-003`입니다. 기존 snapshot의 빈 하이어라키에는 응답에서만 기본 등급을 적용하며 저장된 계정 상태는 변경하지 않습니다. 잘못된 마스터 참조는 명시적으로 거부합니다. Android 6.1.1 `HomeTop.SetHomeEnterData`(`0x566c15c`)는 현재 등급을 무조건 읽고, 조회 실패 시 `0x566c1c8`에서 null 참조로 중단합니다.

`Home.Enter`의 이벤트 칸에는 비기너 미션, 켜 둔 모시코이 이벤트, [생일 이벤트](birthday-event.md), [물고기 미니게임](fish-mini-game.md), 라이브 스위치를 켠 계정의 이미지 트레이닝만, 가챠 칸에는 지금 뽑을 수 있는 가챠만 넣습니다. 급여는 기록한 달의 지급 시각이 지났을 때만 넣습니다. 스케줄 칸에는 열린 리프레시·프로모션·팬 이벤트와 진행 중인 일을 넣습니다. 그 밖의 이벤트는 비어 있습니다. 메인 지역 선택에는 `Area` 마스터가 필요하며 다른 지역 유형을 임의로 메인 지역으로 취급하지 않습니다.

진행 중인 특별 홈 이벤트가 없으면 `homeFishHeavenInfo` 메시지는 보내지 않습니다. Android 6.1.1의 `HomeTop.ShouldHideLoading`(`0x566c9b0`)과 홈 전환(`0x5675ff4`~`0x5676008`)은 이 메시지가 null인지 검사합니다. 빈 메시지도 존재하면 일반 로딩 화면을 숨기지 않으므로, v0.2.6은 이 선택 필드를 응답에서 제외합니다. v0.2.5와 진단판 v0.2.1의 실제 기기 기록에서 배경·캐릭터·홈 표시 전환은 통과하고 `loading_hide`만 누락된 것을 확인했습니다. 이 변경은 응답만 수정하며 저장된 계정·튜토리얼·세션을 변경하지 않습니다.

## 라이브 리소스 준비

v0.2.9의 사용자 기기에서 초기 카드 보완과 5인 편성·시작 버튼 표시를 확인한 뒤, 다음 요청인 `Quest.ListAsset`이 `UNIMPLEMENTED`로 중단됐습니다. v0.2.10은 이 읽기 전용 API를 구현합니다. v0.2.11은 그다음 `Tutorial.StartQuest`의 원본 기록 재생도 제공합니다. 일반 `Quest.Start`는 [메인 라이브 실험 기능](first-live-support.md)에서 따로 다룹니다.

일반 퀘스트의 응답은 저장된 덱의 자리 1~5에 해당하는 `LiveCharacterAssetInfo`의 `characterId`, `costumeId`, `hairId`만 포함합니다. 직접 선택한 외형과 비어 있는 설정의 라이브·기본 외형을 실제 마스터와 보유 관계에 따라 해석합니다. 같은 아이돌의 카드가 두 장이면 두 번째 자리는 `Quest.Start`와 같은 다른 보유 아이돌로 바꿉니다(로컬 정책). 바꿀 아이돌이 없으면 거절합니다. 클라이언트는 이 ID로 모델을 조회하고 무대·음악 등은 퀘스트의 원본 마스터를 통해 준비합니다. 리소스 경로는 기존 Octo 경로를 사용합니다.

원본 호출부는 일반 덱 이름도 `buddyDeckName`에 넣으므로 이 문자열만으로 대여 기능으로 취급하지 않습니다. 실제 버디 배치가 있는 요청은 아직 `UNIMPLEMENTED`입니다. 목록 조회는 snapshot·덱·설정·세션·튜토리얼·재화·라이브 기록을 변경하지 않습니다.

## 원본 튜토리얼 기록 재생

v0.2.10 사용자 기기에서 `Quest.ListAsset → Deck.Save`는 정상 통과하고 `Tutorial.StartQuest`에서 미구현으로 중단되는 것을 확인했습니다. v0.2.11은 [공개된 공식 응답 기록](https://github.com/Project-Hoshimi/sumire-sr-data/tree/c40ea107b9cc8e53ae1705f82a5c39cc9fe3be02/captures/2026-10-25_fresh_official/raw)의 short/full 두 개를 검증해 재생합니다. 임의의 승리나 점수, 일반 전투 계산을 생성하지 않습니다.

기록의 고정 편성은 사쿠라·나기사·코토노·치사·레이의 레벨 1 기본 카드입니다. 추가 출연자는 short의 메이와 full의 시즈쿠입니다. 선택한 덱으로 새 전투를 계산하지 않으며 저장된 덱은 유지합니다. 튜토리얼 리소스 목록은 선택 덱 뒤에 시연 편성과 추가 출연자의 외형을 중복 없이 보탭니다. 기존 기본 덱에서는 short 8개·full 9개 외형, 일반 퀘스트는 기존 5개입니다.

원본 short는 158개 차트·8,813점, full은 156개 차트·10,717점입니다. 현재 6.1.1 스키마의 알려진 필드·enum, 마스터의 차트 순서·카드 능력치·스킬 참조·외형과 점수 합계가 일치하는 것을 확인했습니다. 시연 데이터의 카드·스킬·숫자 인덱스·타임라인·점수·랭크 기준은 유지합니다.

패키징 전에 캡처의 사용자 ID·이름·상세 로그 ID를 제거하고 빈 `CommonResponse`로 새 응답을 만듭니다. 실행할 때 단일 시연 사용자의 ID를 로컬 `UserPublic.publicUserId`로, 표시 이름을 현재 매니저 이름으로 연결합니다. 원본 `CreateUserDeck`(`0x489bbb4`)은 서버 ID가 아닌 public ID를 비교합니다. 상세 로그는 연결하지 않으며 `isDisplayDetailAvailable=false`로 미구현 분석 버튼을 비활성화합니다.

`Tutorial.StartQuest`와 리소스 목록 요청은 계정·카드·덱·재화·세션·설정·튜토리얼·라이브 기록을 변경하지 않습니다. 재생 뒤 클라이언트가 별도로 요청하는 `Tutorial.Progress`는 기존 진행 핸들러에서 처리합니다. 이 튜토리얼 재생 경로는 일반 라이브 결과를 계산하지 않습니다. 출처와 고정 해시·개인정보 제거 범위는 [튜토리얼 재생 데이터](tutorial-replay-data.md)에 기록합니다.

## 신규 프로필의 시작 데이터

`seed_starter_profile(state, schema, profile, master_dir)`는 snapshot이 없는 프로필에서만 사용합니다. 기존 공식 계정 snapshot이나 이미 생성한 로컬 프로필에는 자동 적용하지 않습니다.

시작 캐릭터는 `Character.type=1`이며 `viewConditionId`·`unlockConditionId`가 모두 빈 일반 캐릭터 17명입니다. Android 6.1.1의 `GetSubCharacterCandidate`는 보유 목록을 검사하지 않고 이 마스터 풀에서 홈 배경 인물을 선택합니다. 이어 `CreateActorDescriptor`는 `UserCharacter.FindById` 결과를 무조건 읽으므로 5명만 준비하면 나머지 12명 선택 시 null 참조가 발생할 수 있습니다. 조건이 있는 `char-kan/kor/mhk` 등은 제외합니다. 이 17명은 실제 `initial_user_reward`의 캐릭터 목록과도 일치합니다.

`Setting.tutorialPhotoShootingCharacterIds`의 5명은 기본 즐겨찾기·홈 배치에 사용합니다. 각 캐릭터의 기본·라이브 의상과 헤어 소유 관계·착용 가능성을 실제 마스터로 검증합니다. 활동 레벨 1 체력은 `CharacterActivityLevel`에서 가져오며 최초 메인 지역의 퀘스트 참조도 검증합니다.

현재 신규 데이터에는 레벨 1 매니저, 위 캐릭터·외형, 홈 배치와 GameStart step 0이 포함됩니다. v0.2.9는 원본 `Reward.initial_user_reward`에 정의된 초기 카드 17개·촬영 아이템 1개·레슨 피스 100개를 함께 준비합니다. 초기 지급을 처리한 공식 RPC와 시점은 확인하지 못했으므로 이 부분은 마스터에 근거한 로컬 계정 생성 정책입니다. 계정을 만들 때 프리미엄 재화·클리어 보상·튜토리얼 완료·기능 전체 해금은 적용하지 않습니다. 원본의 신규 매니저 선물 `initial_user_gift`는 첫 저장 동작에서 [선물함](gift-and-ticket-gacha.md#신규-매니저-선물)으로 한 번 보냅니다. 마스터 참조 검증이 실패하면 부분 프로필이나 snapshot을 남기지 않습니다.

초기 카드는 레벨 1·마스터의 초기 레어도와 기본 능력치를 갖습니다. 시작 데이터에 빠진 개화 포인트와 일러스트 자동 표시는 `Home.Login`에서 한 번 채웁니다([근거](card-growth-support.md#로컬-시작-계정-보정)). 수치는 원본 `CalcCardParameter`(`0x46a4b7c`)의 두 번 내림 계산을 따르며, `CardLevelRelease`의 레벨 1 해금만 현재·기본 스킬과 포토 슬롯에 반영합니다. 예를 들어 초기 코토노는 보컬 93·댄스 74·비주얼 64·스태미나 935이며 첫 스킬과 포토 2칸만 해금됩니다. 아직 배우지 않은 스킬은 ID도 비워야 합니다. 클라이언트는 스킬 레벨 0이어도 유효한 ID가 있으면 배운 스킬로 판단합니다.

기본 덱은 `Setting.tutorialPhotoShootingCharacterIds`의 5명에 해당하는 보유 초기 카드와 라이브 의상·헤어로 편성합니다. 이는 로컬 기본 편성이며 공식 튜토리얼의 고정 편성이라고 주장하지 않습니다. Android 원본 `DeckBase.get_IsPlayable`(`0x51f02a0`)은 다섯 자리의 `UserCard`가 모두 있는지 검사하고, 하나라도 없으면 `SetDeck`과 `FabStateModel.Toggle(false)`를 통해 라이브 시작 버튼을 숨깁니다. v0.2.8 사용자 화면에서는 라이브 메뉴는 열렸지만 빈 기본 덱 때문에 안내 손가락이 빈 버튼 위치를 가리켰습니다. 이 편성 보완은 실제 전투 시작·결과 계산 구현과 별개입니다.

`repair_starter_roster`는 출처 표시가 있는 구형 로컬 프로필 또는 이전 서버의 5명·기본 외형·빈 `Local deck`·고정 홈 배치·식별자가 일치하는 구성을 보완합니다. 출처 없는 데이터에 다른 인벤토리·잔액이 있으면 보정하지 않습니다. 가져오기는 출처 0으로 표시하여 제외하며, 로스터 보완은 출처 버전을 2까지 갱신합니다. 누락 캐릭터 추가와 버전 갱신은 한 SQLite 트랜잭션으로 수행합니다. 기존 캐릭터·외형·진행·이름·설정·세션·알 수 없는 protobuf 필드는 유지합니다.

v0.2.7의 기본 배치 보정은 버전 3이며 홈·트레이닝·활동·아이돌 4곳에 서로 다른 보유 캐릭터를 지정합니다. 같은 캐릭터·외형의 로딩 작업은 같은 3D 객체를 캐시에서 공유하므로, 비활성 화면의 늦은 작업이 활성 홈 객체의 위치와 표시 참조를 바꿀 수 있습니다. 원본 코드의 실행으로 이 간섭과 서로 다른 캐릭터를 사용하는 경우의 분리를 확인했고, 업데이트 후 사용자 기기에서 중앙 모델 표시가 복구된 것을 확인했습니다.

`repair_starter_home_positions`는 버전 2의 정확한 구형 기본 구성(4곳 모두 첫 기본 캐릭터·랜덤 배치 없음)만 버전 3으로 보완합니다. 기본 홈 1번의 캐릭터는 유지하고 나머지 3곳의 캐릭터만 분리합니다. 로스터 보완 다음에 실행하므로 구형 5명 프로필도 순서대로 갱신됩니다. 가져온 계정이나 기본 구성으로 인식되지 않는 배치, 직접 바꾼 배치·랜덤 배치는 건드리지 않으며 세션·설정·튜토리얼·기타 protobuf 필드를 보존합니다.

v0.2.9의 `repair_starter_inventory`는 버전 3으로 표시된 로컬 기본 계정 중 레벨 1·빈 `Local deck` 하나·카드/아이템/편성 없음·저장된 GameStart 단계 0 또는 10·라이브 기록 없음인 경우에만 초기 지급과 5인 편성을 한 번 보완하고 버전 4로 갱신합니다. 가져온 계정·사용자 인벤토리나 덱·진행된 계정은 제외합니다. 캐릭터·홈·이름·설정·세션·튜토리얼과 알 수 없는 protobuf 필드를 유지하며, 새 지급과 출처 버전은 같은 SQLite 트랜잭션에서 저장합니다.

사용하는 마스터 파일은 `tools/build_server_payload.py`의 `TABLES`에 명시한 정규 테이블과 `!version.txt`입니다. v0.2.9는 초기 지급 참조 검증을 위해 `Reward`, `Item`, `CardLevelRelease`, `Skill`도 포함합니다. 번들의 정규 JSON은 protobuf 필드 이름과 숫자 enum을 사용합니다.

## 근거·검증

- 실제 6.1.1의 `api/home.proto`, `api/tutorial.proto`, `api/common_response.proto`, `transaction/user.proto`, `transaction/user_tutorial.proto` descriptor로 요청·응답 필드와 변경 목록을 확인했습니다.
- iOS native `UserTutorialCollection.IsFinished`의 `0x1e0d274`에서 GameStart 완료 조건 `step > 149`를 확인했습니다. 마스터에도 마지막 체크포인트 150이 있습니다. 다른 튜토리얼을 함께 완료시키지 않습니다.
- `TimeManager.GetDeviceNowUnixTime`의 `0x1d29230`은 UTC epoch 차이에 `TimeSpan.TotalMilliseconds`를 적용합니다. 따라서 저장 시각은 Unix 밀리초입니다.
- 독립 최소 스키마와 실제 6.1.1 스키마 양쪽에서 상태 보존·설정·JST 날짜 경계·병렬 변경·오류 롤백·알 수 없는 필드 유지·실제 마스터 참조를 테스트했습니다. 외부 스키마·마스터가 없는 fresh clone에서도 최소 스키마 테스트는 실행됩니다.

VENUS 레이스, VENUS 리그, 유니온 라이브, 매니저 연수 #16부터, 특별 촬영·포토 오디션·앨범, 위 열두 개 이외의 가챠, 스스로 울리는 전화, 게시판, 친구 변경은 범위 밖입니다. 준비된 fixture도 없으면 `UNIMPLEMENTED`를 반환합니다. 메인 라이브는 별도 선택 사항이며 실제 게임 재생 검증과 구분합니다. 현재 튜토리얼 완료 표시는 일반 전투 전체의 구현을 뜻하지 않습니다.

## 다음 구현 근거

- 같은 버전의 `Reward.initial_user_reward`를 신규 계정의 초기 카드·아이템 준비에 사용합니다. 공식 지급 RPC와 시점은 아직 확인하지 못했으므로 이는 로컬 생성 정책입니다.
- 서버의 자동 편성 계산·버디 대여·캐릭터 그룹 장비 제한은 추가 계약·마스터 검증이 필요합니다.
- 라이브의 `live-v6` 규칙은 공개된 공식 기록 세 건에 맞췄고 네 번째 기록과도 어긋나지 않습니다. 난이도가 다른 영역의 크리티컬 확률, 수용 인원이 700이 아닌 회장의 팬 증가, NPC의 능력치는 비교할 공식 기록이 없습니다([계산 규칙](live-local-rules.md)).
- [생일 이벤트](birthday-event.md)와 [물고기 미니게임](fish-mini-game.md)은 서버만 알던 값이 남아 있지 않아 기간·문구·난이도를 로컬 규칙으로 정했습니다.
- 모델·음성·영상은 기존 Octo 리소스 경로를 사용합니다. 홈 표시 성공 및 원본 마스터 제공과 별개로, 전체 리소스의 오프라인 보존·주소 연결은 추가 구현과 게임 기기 검증이 필요합니다.

## 공개 스토리 기본 목록

v0.2.14는 공개된 신규 계정 기록의 이벤트55개·272에피소드와 특별3개 분류·41개·154에피소드를 제공합니다. 현재 전체 마스터를 모두 해금하는 규칙이 아니며, 고정 기준은2026-10-25입니다. 네 종류의 마스터와425개 Story 참조를 검사합니다. 기존 계정별 응답과 잠금·빈 목록을 우선하며, 동적으로 만드는 Home도 계정별 ListExtra와 일치시킵니다. 기존 UserStory 읽음·unknown 필드·DB·설정·세션은 유지합니다. v0.2.15는 이 425개 고유 Story의 `Read/ReadEvent/ReadExtra` 완료·스킵과 첫 열람 보상도 처리합니다. 143개는 읽음만 저장하며, 보상이 있는 282개는 무료 스톤 30개와 읽음을 원자적으로 한 번만 반영합니다. 재시작·다른 읽기 경로로 재시도해도 중복 지급하지 않습니다. 메인·호시미·유닛 481개와 카드 스토리 1,155개는 이 목록과 별개로 `Story.Read`에서 지원합니다. 상세 범위·잠금·상한 정책은 [스토리 읽기](story-read-support.md)에 있습니다. 출처·정제 범위·해시는 [스토리 데이터](story-catalog-data.md)에 기록했습니다.

## 의상·헤어 선택과 확인

v0.2.16은 캐릭터의 보유 의상·헤어와 라이브 기본 외형을 저장하고, 개별·일괄 새 항목 확인을 처리합니다. 재시도·재시작 시 선택값을 유지하며 의상 선택이 기존 확인 표시나 덱별 외형을 덮어쓰지 않습니다. 현재 신규 계정은 17명의 기본 외형만 소유합니다. 근거·검증·지원 범위는 [의상·헤어 구현](appearance-support.md)에 정리했습니다.
