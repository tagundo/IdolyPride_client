# 일반 라이브 로컬 계산 기반

일반 라이브 계산은 **`live-v5` 로컬 규칙**입니다. 공개 마스터의 실제 차트와 현재 소유 카드의 수치·스킬을 사용하며 고정 승리나 공식 계정 응답을 복사하지 않습니다. 공식 점수·확률·팬 증가와 동일하다는 검증은 없습니다. 크리티컬 확률, 난수 순서와 비트 점수 정규화에는 원본 참고 서버의 추정 규칙이 포함됩니다.

공개된 공식 라이브 세 건과 비교하면 크리티컬 확률과 비트 부스트의 추정 규칙은 공식과 다릅니다. 이 차이는 아직 고치지 않았습니다. 반대로 출연 능력치, 관객 수, B·C·D 표시 기준은 세 건 모두 일치했습니다.

사용 조건과 정산은 [메인 라이브 안내](first-live-support.md)를 참고합니다.

## 모듈

| 모듈 | 역할 |
| --- | --- |
| [main_live_rules.py](../src/idoly_local/main_live_rules.py) | 퀘스트 규칙, 진입 조건, 진행 검사, 성공 정산, 기능 튜토리얼 |
| [live_prepare.py](../src/idoly_local/live_prepare.py) | 저장한 유닛의 엔진 입력, `Quest.ListAsset`의 중복 아이돌 대체 |
| [main_live.py](../src/idoly_local/main_live.py) | `Quest.Start` 요청·결과 검사와 트랜잭션 |
| [live_engine.py](../src/idoly_local/live_engine.py) | C ABI 호출 |
| [quest.py](../src/idoly_local/quest.py) | 퀘스트 목록. 플레이 가능 여부는 `main_live_rules.access`를 사용 |

`live_input.py`·`live_accessories.py`·`live_assets.py`는 서버 데이터 핀이 해시를 고정한 이전 구현입니다. 실행 경로는 `live_input`의 마스터 변환과 `live_assets`의 외형 규칙만 사용합니다. 이 세 파일은 고치지 않습니다. `live_input.prepare_main_live`에는 보컬과 댄스 번호가 뒤바뀐 오류가 남아 있습니다. 이전 엔진 결과를 재현하는 검사에만 쓰고 플레이에는 쓰지 않습니다.

## 입력 준비

```python
live = main_live_rules.resolve(context, quest_id)
unit = live_prepare.prepare(context, snapshot, live, deck_number, seed)
result_bytes = engine.simulate(unit.prepared)
```

`context`는 [공용 기반](feature-foundation.md)의 `FeatureContext`, `snapshot`은 열린 트랜잭션의 `User.Get`입니다. 입력 준비는 아무것도 바꾸지 않습니다. 스키마 6.1.1과 현재 서버 데이터의 해시를 확인하고, 다르면 거절합니다.

- 카드는 저장된 경험치·레어리티·랭크로 다시 계산한 값과 비교합니다. 다르면 라이브를 거절합니다. 희귀도 경험치가 없는 예전 로컬 스타터만 사본에서 보완합니다.
- 스킬은 습득한 것만, 카드 레벨이 요구 레벨에 닿는 훈련 레벨로 넣습니다.
- 카드 속성은 원본 `AttributeType`(댄스 1, 보컬 2, 비주얼 3)입니다. `Card.GetMainParameterType`(0x4df0f40)처럼 보컬이 나머지 둘보다 크면 보컬, 아니면 댄스가 비주얼보다 크면 댄스, 그 밖에는 비주얼입니다. "보컬 타입 아이돌"처럼 속성을 고르는 스킬이 이 값을 씁니다.
- 기준 차트는 같은 곡의 `chart-<곡>-001`입니다. 다른 곡의 차트로 대신하지 않습니다.
- 외형은 저장한 의상과 원본 기본값을 따릅니다. 계산에 쓰는 아이돌과 팬 수는 언제나 원래 카드의 아이돌입니다.

## 출연 능력치

```text
출연 능력치 = floor(카드 능력치 × (1000 + 퍼밀 합) / 1000) + 고정값 합
```

원본 `DeckCard.UpdateParameter`(0x51f08b0)가 더하는 항목과 같습니다.

| 항목 | 적용 대상 |
| --- | --- |
| 액세서리 두 칸의 고정값·퍼밀 | 장착한 카드 |
| 모든 **보유** 카드의 습득한 라이브 어빌리티 | 유닛의 모든 카드 |
| 스태프 레벨의 고정값 | 유닛의 모든 카드 |
| 사무소 교류로 얻은 퍼밀(`companyBonusParameterInfos`) | 그 아이돌의 카드 |
| 액세서리 강화 어빌리티(종류 25) | 액세서리 값에 먼저 곱하고 버림 |

공식 라이브 세 건의 카드 15장, 능력치 90개를 이 식으로 다시 계산해 모두 일치했습니다(포토 값은 검사에서만 더했습니다). 훈련한 스태프, 교류 퍼밀, 액세서리 강화는 그 기록에 없어 확인하지 못했습니다.

비트·액티브·스페셜 점수와 크리티컬 점수 어빌리티(종류 17~23)는 능력치가 아니라 점수를 바꿉니다. 카드별 `bonuses`로 엔진에 전달합니다. 모르는 어빌리티 종류가 있으면 무시하지 않고 거절합니다. 포토도 같은 이유로 거절합니다.

## 네이티브 경계

입력 버전은 두 가지입니다.

| `input_version` | 사용 |
| --- | --- |
| 1 | 점수 어빌리티가 없는 유닛. 이전 라이브러리도 계산 |
| 2 | `cards[].bonuses`가 있는 유닛. `{"18": 20}`처럼 어빌리티 종류 번호와 퍼밀·점수 |

규칙 이름은 `live-v5`, ABI는 1로 같습니다. 버전 1 입력의 결과는 버전 2를 추가하기 전 라이브러리와 바이트까지 같습니다.

마스터는 로컬 JSON과 [내장 표](restored-master-data.json)만 읽습니다. 입력 JSON의 proto 배열은 이 스키마로 직렬화한 protobuf의 base64이고, 이 라이브가 읽는 행만 넣습니다. 스킬의 효과·조건·대상 참조가 없거나 수치 구간이 겹치면 실패합니다.

네이티브 구현과 라이선스는 [native-live-engine](../native-live-engine/README.md)에 있습니다. 정규화한 라이브러리 경로별 로드를 프로세스 전체에서 공유합니다. 성공·실패 버퍼는 길이를 확인해 복사한 뒤 항상 네이티브 free 함수로 해제하며 `dlclose`하지 않습니다. JSON·결과·오류의 한도는 각각 16MiB입니다.

네이티브 상태 1/2/3/4는 각각 `INVALID_ARGUMENT` / `UNIMPLEMENTED` / `DEADLINE_EXCEEDED` / `INTERNAL`로 매핑합니다. 라이브러리 누락·ABI 불일치는 `FAILED_PRECONDITION`입니다. 이 경계는 gRPC를 직접 import하지 않습니다.

## 결과 검사와 비용

결과는 유닛의 카드 다섯 장, 로컬 사용자, 점수 합계, 목표 점수와 맞을 때만 정산합니다. 하나라도 다르면 `INTERNAL`로 거절하고 아무것도 저장하지 않습니다.

Linux x86_64에서 입력 준비와 계산은 보통 0.05~0.1초, 최대 0.3초였습니다. 카드 504장을 모두 보유한 계정의 어빌리티 합산은 그중 약 0.04초입니다. 휴대전화에서는 측정하지 않았습니다.
