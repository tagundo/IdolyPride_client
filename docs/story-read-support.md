# 스토리 읽기 지원 범위

일반 계정은 세 범위의 스토리를 읽을 수 있습니다. 모두 고정된 마스터에서 확인한 범위이고, 서로 겹치지 않습니다.

| 범위 | Story 수 | 읽을 수 있는 조건 | 첫 읽기 |
| --- | ---: | --- | --- |
| 공개 기본 목록의 이벤트·특별 스토리 | 425 | 아래의 목록·계정별 잠금 | 282개는 무료 스톤 30개, 143개는 보상 없음 |
| 메인·호시미·유닛 스토리 | 481 | 모두 공개 | 무료 스톤 30개 |
| 카드 스토리 | 1,155 | 카드 보유와 레벨 | 무료 스톤 30개 |

그 밖의 1,239개(기본 목록에 없는 특별·이벤트 스토리, 컴퍼니 교류, 모시코이, `st-shelf`)는 `UNIMPLEMENTED`로 거부합니다. 메인·유닛 범위와 카드 범위는 마스터 `6b77e0d8…`에서 센 481개와 1,155개로 고정했습니다. 개수가 다른 마스터에서는 읽기를 거부합니다.

## 메인·호시미·유닛 스토리

`StoryPart` 10개의 에피소드 481개입니다(도쿄·BIG4·별하늘 201개, 호시미 122개, 유닛 158개). 원본 마스터에서 모두 `isReleased=true`이고, 조건은 `st-part-group-03`의 지난 날짜 하나뿐입니다. 클라이언트도 이 값만 보고 열려 있다고 판단합니다. 따라서 새 계정도 처음부터 읽을 수 있습니다. 보상은 481개 모두 `rd_auto;stone;;30`입니다. 공식 응답 `2026-09-14_a12r/raw/00092`가 바로 이 범위의 `st-original-cmn-01-01-01`이며, 이 서버의 응답과 구조와 증가량이 같습니다.

`Story.ReleaseEpisode`는 실제로 있는 부·장·루트·에피소드만 받습니다. 이미 공개된 에피소드이므로 스토리 포인트를 쓰거나 상태를 바꾸지 않고 성공을 돌려줍니다. 공개되지 않은 에피소드는 원본 마스터에 없으며, 그런 요청은 거부합니다.

## 카드 스토리

카드 385장에 3개씩 있습니다. 카드를 보유하고, `stories`에 열린 행이 있거나 카드의 기본 레벨이 조건(1화 Lv1, 2화 Lv35, 3화 Lv45)에 도달해야 합니다. `isInvalid`로 잠긴 행은 거부합니다. 스토리가 없는 카드(초기 3성 등 119장)는 해당 없습니다.

3화를 읽으면 [홈 대화](home-talk-support.md) 291개의 조건이 채워집니다. 원본에서는 메시지 308개도 카드 스토리 열람을 조건으로 쓰지만, 이 서버는 아직 새 메시지를 보내지 않습니다. 읽음 기록은 남으므로 나중에 지원할 때 그대로 쓸 수 있습니다.

## 공개 기본 목록

`Story.ReadEvent`와 `Story.ReadExtra`는 `fresh-official-2026-10-25` 공개 기본 목록에 포함된 **425개 Story ID**만 지원하고, `Story.Read`도 이 ID에 같은 잠금을 적용합니다. 정확한 ID는 [story_read_rules.py](../src/idoly_local/story_read_rules.py)에 고정되어 있습니다. 이벤트 에피소드 272개와 특별 스토리 에피소드 154개가 425개 고유 Story를 참조합니다.

대상 스키마는 6.1.1이며 정규화된 descriptor SHA-256은 `0fcf90596261dcd9bbed165bd93859dc30127e2a494e6529bafbd8885675edf3`, 마스터 버전은 `961e456499039e31248a818a911c8d95f92461f86aff4674ba07e29c32afcf60`입니다. 다른 버전에 이 규칙을 자동 적용하지 않습니다.

| 대상 | 고유 Story 수 | 첫 읽기 또는 건너뛰기 |
| --- | ---: | --- |
| 보상이 없는 특별 스토리 | 143 | 해당 `UserStory.statusType`을 `Read(2)`로 저장 |
| `rewardId = rd_auto;stone;;30` | 282 | `Read(2)` 저장과 무료 스톤 30개 증가를 한 트랜잭션으로 처리 |

일반 재생 완료는 `isLast=true`, 건너뛰기·다른 스토리로 이동하며 이전 스토리를 마무리하는 호출은 `false`입니다. 두 값 모두 읽음 처리 경로입니다. 클라이언트가 이미 읽음으로 판단하면 RPC를 생략합니다. 원본 6.1.1 ARM64의 `Player.ReadOrSkipStoryAsync`와 `ReadStoryAsync` 호출 흐름으로 확인했으며, 중간 ADV 파트가 끝날 때마다 읽기 요청을 보내는 구조가 아닙니다.

계정별 목록 fixture의 잠금·빈 목록이 공개 기본 목록보다 우선합니다. 특별 스토리는 계정의 `Story.ListExtra`, 계정의 `Home.Enter.extraStoryPartInfos`, 공개 기본 목록 순서로 권한을 정합니다. 직접 Story ID로 호출해도 같은 부모·에피소드 권한을 확인합니다. 요청별로 가져온 응답도 함께 검사합니다. 여러 응답의 잠금 정보가 서로 다르면 최신 상태를 추측하지 않고 `FAILED_PRECONDITION`으로 거부하며, 응답 순서나 관련 없는 계정 갱신 필드의 차이는 권한 차이로 취급하지 않습니다. 일반 조건 해석으로 새로운 에피소드를 해금하지 않습니다.

## 저장과 재요청

`Read(2)` 행이 일회성 수령 기록입니다. 읽음 저장과 재화 증가는 `FeatureContext.mutate`의 동일한 SQLite 트랜잭션에서 일어나며, 재요청은 보상을 다시 주지 않습니다. 보상 응답의 `RewardResult`는 현 프로필의 무료 스톤 잔액으로 `beforeAmount`, `afterAmount`, `amountI64=30`, `resourceType=15`를 구성합니다. 재요청에서도 현재 잔액을 `CommonResponse.updatedData.balance`로 전달합니다. 유료 스톤은 변경하지 않습니다. `Setting.freeStoneLimit` 또는 protobuf int32 한도를 넘으면 읽음 저장까지 함께 거부하며, 선물함 전송·상한 초과 보상 소멸을 추측하지 않습니다.

기존 `UserStory`의 세 플래그와 알 수 없는 protobuf 필드를 보존합니다. `isInvalid` 또는 지원하지 않는 상태 행은 거부합니다. 다른 스토리, 설정, 세션, 레슨 시계와 다른 프로필은 변경하지 않습니다. 본 기능은 스토리 재생 파일이나 보이스를 만들어 주지 않으며, 클라이언트의 기존 에셋 다운로드 경로를 사용합니다.

## 근거와 출처

목록 출처와 고정 해시는 [공개 스토리 기본 목록](story-catalog-data.md)에 있습니다. 원본 공개 자료는 [Project-Hoshimi/sumire-sr-data의 고정 커밋](https://github.com/Project-Hoshimi/sumire-sr-data/tree/c40ea107b9cc8e53ae1705f82a5c39cc9fe3be02)입니다.

추가 보상 응답 근거는 같은 커밋의 [`captures/2026-09-14_a12r/raw/00092.resp-plain.Story:Read.bin`](https://github.com/Project-Hoshimi/sumire-sr-data/blob/c40ea107b9cc8e53ae1705f82a5c39cc9fe3be02/captures/2026-09-14_a12r/raw/00092.resp-plain.Story%3ARead.bin)입니다. 56바이트 원본의 SHA-256은 `48d4024347eab630aebc3bb88f6efb926f0ddfd6b5f68de7048cf7d518ad26ae`, Git blob은 `a7d476fc696fb1b0e440e7e16b07d41c371a24c4`입니다. 이 응답은 무료 스톤 30개 `RewardResult`, `Read(2)` 행과 무료 잔액 갱신만 포함합니다. 참조 계정의 절대 잔액·계정 기록을 런타임 자료로 복사하지 않았습니다.

고정 마스터의 `Condition` 30,786행과 `Message` 1,853행·`Telephone` 549행의 해금 조건을 재귀적으로 조사했습니다. `ReadStory` 조건이 참조하는 307개 Story 중 위 425개는 없었으며, 조건 참조 누락·순환도 없었습니다. 따라서 이 범위에서 메시지·전화의 읽기 연동 스케줄을 임의로 생성하지 않습니다. 이 결과는 모든 종류의 향후 스토리 부작용을 구현했다는 뜻이 아닙니다. 메인·호시미·유닛 스토리 481개도 `Message`와 `Telephone`의 조건에 없습니다. 칭호 6개(`emb-108`, `emb-109`, `emb-182`, `emb-318`–`emb-320`)는 이 범위의 마지막 화를 조건으로 씁니다. 포토 스토리, 다른 보상과 내러티브 예약은 계속 별도 구현 범위입니다.

[solis-server](https://github.com/vertesan/solis-server)의 원자적 읽음·보상 처리 구조도 참고했습니다. 해당 서버는 AGPL-3.0이며, 여기의 코드는 해당 구현을 복사하지 않고 복구한 스키마·원본 클라이언트·고정 공개 마스터와 응답을 근거로 작성했습니다. 데이터 원출처와 고정 커밋은 위 링크에 유지합니다.

## 별도 전체 해금 감상 프로필

개발 소스의 `MediaStories`는 별도로 선택한 로컬 감상 프로필을 위한 처리기입니다. 기본 프로필의 위 규칙과 계정별 잠금 판단은 유지합니다. 감상 프로필 초기화용 `unlock_media_stories(snapshot, master_dir)`는 같은 버전의 실제 `Story` 마스터에 있는 행을 `Unread(1)`로 준비합니다. 이미 읽은 `Read(2)`, 사진 관련 플래그와 알 수 없는 protobuf 필드는 보존합니다. 원래 계정의 클리어·재화·소지품을 복사하거나 수정하지 않습니다.

감상 모드의 `ListEvent`·`ListExtra`와 홈의 `extraStoryPartInfos`는 마스터의 실제 부모·에피소드 연결을 검증해 동일한 전체 해금 목록을 제공합니다. 현재 고정 마스터에는 Story 3,277개, EventStory 59개·291개 에피소드, ExtraStoryPart 17개와 ExtraStory 69개·590개 에피소드가 있습니다. 이벤트·특별 목록이 참조하는 857개는 전체 Story 개수와 다릅니다. 일반 메인·카드·캐릭터·유닛 스토리는 별도 목록 RPC 대신 마스터와 `UserStory`를 사용하는 구조입니다. `StoryPart` JSON은 메인 `ReleaseEpisode`의 장·루트·에피소드 참조 확인에 추가로 필요합니다.

감상 모드의 `Read`·`ReadEvent`·`ReadExtra`는 재생 완료와 건너뛰기 모두 해당 스토리를 읽음으로 저장하며 **보상과 잔액 변경은 없습니다**. `ReleaseEpisode`는 실제 장·루트·에피소드만 무료로 읽기 가능한 상태로 만들고, 이미 읽은 행을 미독으로 되돌리지 않습니다. 같은 요청의 반복은 추가 상태 변경 없이 현재 행을 반환합니다. 읽음 저장과 프로필 snapshot 변경은 기존 `State.mutate_snapshot` 트랜잭션을 사용합니다.

이 확장은 일반 획득 조건을 복원한 것이 아니라 사용자가 선택한 감상 모드의 명시적인 해금입니다. 원본 6.1.1 enum의 `StoryStatusType_Unread=1`, `Read=2`와 실제 Story RPC 필드를 사용하며, 재생에는 원본 `Story.advPlayTypes`·`advAssetIds`·`branchChoices`와 기존 SDK 리소스 경로를 그대로 사용합니다. ADV 스크립트·보이스·영상 파일을 생성하지 않습니다. v0.3.7은 `ReadCharacterCompanyEnjoyStory`의 실제 캐릭터·번호 연결을 확인해 보상 없이 읽음 처리합니다. 기념일 `ReadAnniversaryStory`는 계속 미지원입니다. 실제 게임에서의 전체 목록 선택·재생 완료 검증은 별도입니다.
