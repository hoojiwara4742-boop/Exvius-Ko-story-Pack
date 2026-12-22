# FFBE 글로벌 오프라인 한글판 — 데이터 패치 저장소

Final Fantasy Brave Exvius 글로벌판 오프라인(**Exvius Offline**) 기반
**FFBE 글로벌 오프라인 한글판**의 한국어 데이터 패치 팩 배포 저장소입니다.

- **베이스**: Exvius Offline `v0.2.13` (`Elvlin/exvius-offline`)
- **한국어판 제작**: Hazelnut (헤이즐넛) · **비영리 팬 프로젝트**
- **커뮤니티**: [cafe.naver.com/flatblack1](https://cafe.naver.com/flatblack1)

---

## 최신 데이터 팩

| 항목 | 값 |
|---|---|
| 최신 릴리스 | **`v122.0.0`** — [릴리스 페이지](https://github.com/hoojiwara4742-boop/Exvius-Ko-story-Pack/releases/latest) |
| revision / version | **180** / `2026.12.22.180` |
| 규모 | **346 packs** · **28,954 files** |
| 용량 | 다운로드 약 **34.8 GB** / 압축 해제 후 약 **39.9 GB** (여유 공간 **50 GB 이상** 권장) |
| 최신 매니페스트 | [`latest.json`](https://github.com/hoojiwara4742-boop/Exvius-Ko-story-Pack/releases/latest/download/latest.json) |
| 최신 팩 | `ko-ui-152.zip` — 초기 소환 상세 배너 7장 한글 신규 합성 |

> 최신 매니페스트는 **릴리스 자산의 `latest.json`**입니다. 저장소 루트의 `latest.json`은 초기 스냅샷(rev 56)이므로 사용하지 마세요.

## 한글화 · 리뉴얼 현황

- **공식 한국어 데이터 기반 복원·적용** + 오역·미번역 수정
  - 스토리는 공식 한국어 대사가 있는 구간을 공식 데이터 그대로 복원하고, 없는 구간은 자체 번역으로 보완
  - UI·상점·각성 연출·선택픽업·메뉴·타이틀 등 한글화, **시즌 5 스토리 완결** 반영
- **차원의 틈새 배너 시즌 1~5 100% 완료**
- **소환 배너 전수 리뉴얼 완주** — **941 / 947장 완료**, 6장 보류
  - 보류 사유: 3D 글자/캐릭터 겹침, 연도 표기 등 품질 보호 사유
- **인게임 장비 도감(장비·어빌리티·비전 카드) 영문 항목 전수 한글화**

## 주요 편의 기능

- **원클릭 맞춤 장비 세팅 & 인게임 도감**
  - 12종 효과 중복(AND) 필터 · 즉사방지 15종 · **무재부팅 장착**(재시작 없이 바로 적용)
- **파티별 독립 장비 세팅** (`v0.2.13` 기반 — 파티마다 장비·마테리아·비전 카드 세팅 분리)
- **유닛 EX 레벨 정렬 · 한글 가나다순 정렬**
- **인게임 `플레이 설정`**(풀화면)
- **숨겨진 마을 · 환수 맵 통합 개방 및 되돌리기**(연출 2분 지연 스킵)
- **자동 데이터 패치 업데이트** — 실행 시 최신 `latest.json`을 자동 확인·적용
- **Android 및 PC `LD플레이어 14` 구동 지원**
  - PC 세이브 복구: `campaign.json`을 `/sdcard/Download/Exvius Saves/`에 넣고 런처 `[세이브 백업 · 복구]`에서 복구
- **버그 제보**: 인게임 `[메뉴 → Bug Report]`

## 설치 및 업데이트

이 저장소는 **데이터 패치 팩**을 배포합니다. 최신 원클릭 APK(런처)와 설치 안내는
[네이버 카페](https://cafe.naver.com/flatblack1)에서 확인할 수 있습니다.

1. 앱을 처음 설치하면 게임 데이터가 자동으로 다운로드됩니다.
   (Android 스마트폰 / PC `LD플레이어 14` · Wi-Fi 권장 · 여유 공간 50GB 이상 권장)
2. 이후 데이터 패치는 앱 실행 시 자동으로 확인·적용됩니다.
3. 수동으로 적용할 때는 최신 릴리스의 `latest.json`을 폰의
   `내장 메모리/Download/updates/latest.json`에 덮어쓰고 앱을 다시 실행합니다.
   - 없는 팩만 자동으로 내려받아 설치하며, 받은 zip은 설치 후 앱이 정리합니다.
   - zip 파일을 직접 압축 해제하지 마세요.

## 팩 구성

- **346팩** = 업스트림 Elvlin 팩 47개 + 한국어 팩 299개
  - `ko-clean` 9 · `ko-story` 51 · `ko-story-ext` 86 · `ko-ui` 152 · `ko-restore` 1
- **스토리**: `ko-story-01~51` (2.87 GB) + `ko-story-ext-01~86` (4.64 GB)
  - `common_lang` CPK 중 `_sg.txt`의 영어 칸(1번 열)을 한국어로 바꾼 파일. 원본 CPK 엔트리 구조는 그대로 유지
- **UI·배너·도감·복원**: `ko-ui-01~152` 등 — 텍스트·배너·도감·상점·연출·편의 패치
- 각 팩은 `native/...` 경로를 담고 있으며, 앱의 `DataPack` 규칙에 따라 적용됩니다.
- `ko-ui-07`·`ko-ui-14`·`ko-ui-21` 팩은 별도 브랜치(`ko-ui-07`, `ko-ui-v9`, `ko-ui-v10`)의 파일을 내려받으므로 해당 브랜치는 삭제하지 마세요.

## 감사 및 안내

- **원작자**: [Elvlin(엘빈) 님](https://github.com/Elvlin/exvius-offline) — Exvius Offline 원작 및 업데이트
- **일판 한글화**: 갈루아 님 — 감사합니다
- **비영리 · 무료 공유**: 상업적 의도나 수익 목적이 없는 팬 프로젝트입니다.
- **저작권 존중**: 게임 본체·캐릭터·이미지·원본 데이터의 저작권은 원작사(Square Enix 등)에 있습니다.
  권리자의 요청이 있으면 즉시 배포를 중단합니다.
- **커뮤니티**: [cafe.naver.com/flatblack1](https://cafe.naver.com/flatblack1)

Fan by Hazelnut.
