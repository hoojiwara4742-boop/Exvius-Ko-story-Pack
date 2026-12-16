# FFBE Exvius Offline — 공식 한국어 스토리 팩 (`ko-story`)

`Elvlin/exvius-offline` v0.2.11(오프라인판)의 **스토리·이벤트·마을 대사**를 글로벌판 공식
한국어 텍스트로 바꾸는 추가 패치 팩입니다.

- 대상 파일: `common_lang` CPK 중 `_sg.txt`에 한국어가 있는 것 **3,831개**
- 적용된 공식 한국어 대사: **107,290줄** (한국어가 있는 파일 기준 84%)
- 팩: `ko-story-01.zip` ~ `ko-story-06.zip` (총 **2.87 GB**)

## 설치

1. 앱의 업데이트 매니페스트(`latest.json`, revision 56)를
   `내장 메모리/Download/updates/latest.json` 에 넣습니다.
2. 앱을 실행하면 이 릴리스의 팩을 자동으로 내려받아 설치합니다.
   (압축을 직접 풀지 마세요. 앱이 읽어서 스스로 설치하고, 설치 후 받은 zip은 앱이 지웁니다.)
3. 팩 하나가 0.5 GB 이하이므로 설치 중 최대 0.5 GB 정도의 임시 공간만 더 필요합니다.

## 내용

각 zip은 `native/common_lang/...` 경로를 담고 있고, 앱의 `DataPack` 규칙에 따라
`<files>/common_lang/...` 로 풀립니다. 원본 CPK 구조·엔트리는 그대로 두고
`_sg.txt`의 영어 칸(1번 열)만 한국어로 바꿔 덧붙인 파일입니다.

한국어 원문: 글로벌판 최종 콘텐츠 서버 아카이브(`ffbe-eos-contentserver-archive`)의
`common_lang` / `ko` CPK. 아카이브에 없는 신규 콘텐츠(오프라인판에서 복구·추가된 장면)는
영어 그대로 남습니다.

개인용 오프라인 포팅에 얹는 목적으로 만든 파일입니다. 원저작권은 SQUARE ENIX에 있습니다.
