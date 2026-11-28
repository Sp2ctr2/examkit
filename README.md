# examkit — 시험지 사진/스캔/PDF → 손글씨 없는 원본 양식 PDF

필기된 시험지(폰 사진, 스캐너 이미지, PDF)를 받아 **원본과 같은 위치·자간·글꼴로 다시 조판한** 깨끗한 PDF를 만든다.
학교·용지·단 수는 **프로필**로 바꾼다 (A4/B4/A3/B5/Letter, 1~3단, 테두리 유무, 하단 쪽번호·문구 양식).
국어·영어·수학(수식)·과학 모두 같은 흐름.

```bash
examkit/ek setup                      # 컨테이너마다 1회: opencv, 글꼴 9종, KaTeX, OCR(tesseract kor+eng)
examkit/ek profiles                   # 양식 목록
examkit/ek new  WORK/수학 a4-2col      # 시험 폴더 + 프로필 지정  → 사진/PDF를 WORK/수학/src/ 에
examkit/ek auto WORK/수학              # ★ 펴기→물결보정→레이아웃 초안→OCR 초안 → (검수 위해 멈춤, 종료코드 2)
#   … c/p{n}.txt 검수(ocr=1 지우기), p{n}.py 박스/그림/마스크 확인 …
examkit/ek auto WORK/수학              # 2회차: 빌드 → 엄격 QA → out/<title>.pdf + jpg
examkit/ek selftest                    # 엔진 자체 점검 (SELFTEST PASS 여야 함)
```

## 웹사이트로 쓰기 (휴대폰·태블릿·PC 어디서나)

사이트: **https://sp2ctr2.github.io/examkit/**  — 화면(`site/`)은 GitHub Pages, 처리 엔진은 클라우드 서버(Docker)에서 돈다.
서버 주소가 `site/config.js`에 들어가기 전까지 사이트는 샘플 3개를 보여주는 읽기 전용 모드다.

1. **서버 만들기** (한 번) — 둘 중 하나
   * Render: https://render.com/deploy?repo=https://github.com/Sp2ctr2/examkit → GitHub로 로그인 → *Apply*.
     `render.yaml`대로 2 GB 서버 + 5 GB 디스크(`/data`, 시험·계정 저장)가 만들어진다. 512 MB 요금제는 사진 펴기·PDF 렌더에 모자란다.
   * Fly.io: `fly launch --copy-config --no-deploy && fly volumes create examkit_data --size 5 && fly deploy`
     (안 쓸 때 자동으로 꺼져 요금이 적다. 첫 요청은 몇 초 늦음)
2. **사이트에 서버 주소 넣기** — `site/config.js`를 GitHub에서 고쳐 커밋:
   `window.EK_API = 'https://examkit-xxxx.onrender.com';` → 1분 뒤 사이트가 로그인 화면으로 바뀐다.
3. 접속 → **계정 만들기** → 새 시험 → 사진 찍어 올리기(휴대폰은 카메라 바로 열림) → **자동 처리**.
   사람마다 따로 저장되고, 시험 목록·이미지·파일·작업이 **본인 것만** 보인다.

서버 설정(환경 변수): `EK_CORS`(사이트 주소, 기본 `https://sp2ctr2.github.io`), `EK_JOBS`(동시 작업 수, 기본 2),
`EK_EXTRA=--no-signup`(계정 만들기 끄기 — 이후 `ek ui /data --add-user 이름`으로 관리자가 추가).
로그인은 토큰(Authorization 헤더)이라 Safari처럼 다른 사이트 쿠키를 막는 브라우저에서도 된다.
직접 돌리기: `docker build -t examkit . && docker run -p 8765:8765 -v examkit:/data -e EK_CORS=https://sp2ctr2.github.io examkit`.

## 설치 (Linux · macOS · Windows)

필요: Python 3.9+, Node.js 18+, Chrome/Edge 또는 Chromium (없으면 setup이 Playwright Chromium 설치).
선택: poppler(`pdftoppm`, 없으면 PyMuPDF 사용), tesseract + 한국어 데이터(OCR 초안용).

```bash
git clone … && cd TRACE
examkit/ek setup          # 파이썬 패키지 · Playwright · 글꼴 9종 · KaTeX · (가능하면) tesseract
examkit/ek selftest       # SELFTEST PASS 확인 (5개 양식 × 사진/스캔/PDF, 약 2분)
examkit/ek ui WORK        # 브라우저에서 http://127.0.0.1:8765
```
Windows는 Git Bash에서 실행(Git for Windows). macOS·Windows·Linux 모두 GitHub Actions(`.github/workflows/examkit.yml`)에서
setup → selftest → UI 테스트를 매 커밋 돌린다. tesseract: macOS `brew install tesseract tesseract-lang`,
Windows는 UB-Mannheim 설치본(설치 시 Korean 선택).

## 0. 화면(UI)으로 쓰기 — `ek ui`

```bash
examkit/ek setup                       # 처음 한 번
examkit/ek ui WORK                     # → http://127.0.0.1:8765  (WORK 아래 폴더 하나 = 시험 하나)
examkit/ek ui WORK --port 9000 --host 0.0.0.0   # 다른 기기에서 접속 (같은 네트워크에서만, 인증 없음)
```

* **여러 사람이 함께 쓰기**: `examkit/ek ui WORK --host 0.0.0.0 --users` — 처음 접속하면 로그인/계정 만들기 화면이 나오고,
  사람마다 `WORK/users/<이름>/` 아래에만 저장된다. 시험 목록·이미지·파일·작업 기록 모두 **본인 것만** 보이고 열린다
  (다른 사람 것은 404). 비밀번호는 PBKDF2(20만 회)로만 저장. `--no-signup`이면 계정 만들기를 끄고
  `examkit/ek ui WORK --add-user 이름`으로 관리자가 추가. 확인: `examkit/ek usertest`.
  같은 네트워크 밖에서 쓰려면 앞단에 HTTPS(리버스 프록시)를 두는 것을 권장.
* **새 시험** → 제목·양식 → 사진/스캔/PDF를 창 어디든 끌어다 놓기 → **자동 처리**.
  **실행** 메뉴에서 단계별로(펴기 · 물결 보정 · 레이아웃 찾기 · 글자 인식 · 미리보기 · PDF 만들기, QA · 대조 시트 · 글꼴 맞추기),
  실행 중인 작업은 위쪽에 경과 시간과 **중지**, 아래 **작업 기록**에 실시간 로그와 지난 작업 목록.
* **원본**: 펴진 쪽(스캐너 앱처럼 그림자·책상·종이 밖 영역을 지운 보정본) / 원본 사진. 펴기가 틀린 쪽은 **모서리**로 4점 지정 → 그 쪽만 다시 편다.
* **편집**: 왼쪽 쪽 목록(검수할 쪽 표시), 보기 6가지 — 원본 · 결과 · 겹침(투명도) · **슬라이드**(손잡이로 원본/결과 비교) ·
  나란히 · **차이**(원본에만 있는 잉크 빨강, 결과에만 있는 잉크 파랑). Ctrl+휠·＋/− 확대, Space+끌기 이동, 보정 켜고 끄기.
  원본 위에서 끌어서 **가림**(손글씨 mask) · **박스** · **블록**(줄 자동 감지) 추가. 블록을 누르면 본문의 그 줄로.
  편집기(줄 번호, 블록 머리줄·옵션·«OCR?» 강조), **모든 쪽에서 찾기/모두 바꾸기**(Ctrl+Shift+F), Ctrl+S 저장, Ctrl+Enter 미리보기.
* **검수**: QA 결과, 검수할 곳 목록(바로 열기), 원본과 가장 다른 줄, 줄별 대조 시트, 글꼴 맞추기 결과표.
* **결과**: 쪽 미리보기, PDF 내려받기 / 새 창, PDF+JPG ZIP.  **설정**: 제목·학교·양식, **정답 그리드**(문항마다 ①–⑤ 누르기, 복수 정답 가능, 배점,
  선택형+서술형 합계), 서술형 예시답안, 정답 쪽 넣기, config.json.
* 시험 목록: 검색, ⋯ 메뉴(제목 바꾸기 · 복제 · 삭제 = `.trash` 폴더로 이동). 환경 설정: 라이트/다크/시스템, 단축키(?) 목록.
* `ek uidemo WORK OUT [시험..]` — 화면의 읽기 전용 정적 사본(JSON+이미지)을 만든다. 공유용 링크에 올리면 편집·처리 없이 둘러볼 수 있다.

## 1. 양식 프로필 (`profiles/*.json`, 자세히: `profiles/README.md`)

| 프로필 | 용도 |
|---|---|
| `a4-1col` | A4 1단, 테두리 없음 (종이 가장자리 기준 펴기) |
| `a4-2col` | A4 2단, 테두리 없음, 가운데 구분선 (기본값) |
| `a4-2col-frame` | A4 2단, 인쇄된 외곽 테두리 기준 펴기 |
| `b4-2col-frame` | B4 2단 테두리형 일반 양식 |
| `scan-a4` | 이미 평평한 스캔본/PDF — 기울기만 보정 |
| `scan-a4-1col` | 이미 평평한 스캔본/PDF, A4 1단 |
| `letter-1col` / `letter-2col` | US Letter 1단 / 2단 (미국식 시험지) |
| `scan-letter` | 이미 평평한 스캔본/PDF, US Letter 1단 |
| `b4-3col-frame` | B4 3단 테두리형 |
| `cnu-b4` | 조선대학교부속중학교 정기시험 (B4, 하단 저작권 문구·`전체-쪽`·학교명·확인란) |

`config.json`의 `"profile"`로 고르고, 시험마다 다른 값은 `"profile_override": {...}`로 덮어쓴다.
새 학교 양식은 비슷한 프로필을 `"extends"`해서 테두리·단 구분선·하단 요소만 적으면 된다.

## 2. 입력

* `src/`에 쪽 순서대로: `01.jpg, 02.jpg …` 또는 PDF(모든 쪽 자동 분리). HEIC는 jpg로 변환해서.
* 펴기 기준(anchor) — 프로필이 정함, `config.json`의 `"anchor"`로 바꿀 수 있음:
  * `frame` 인쇄된 외곽 테두리 (구겨진 사진도 자동 인식. 실패하면 `paper`로 넘어가거나 corners.json 요청)
  * `paper` 종이 가장자리 (테두리 없는 시험지)
  * `scan` 스캐너/PDF: 기울기 보정 + 검은 여백 제거
* 원근은 호모그래피로 먼저 제거하고 남은 휨만 Coons 패치로 편다 (기울어진 사진도 1px 수준).
  흐리거나 옅은 사진은 잉크 대비를 자동으로 맞춘다.
* 자동 인식이 틀린 쪽: `ek pts <dir> n out.png x,y …`로 모서리를 보고 `corners.json`에 `{"3": [[TL],[TR],[BR],[BL]]}`.
* 구겨진 종이: `ek dewarp`(auto에 포함)가 단마다 글줄의 물결을 편다.

## 3. 본문 입력 — `c/p{n}.txt` (문법 전체: `template/c/syntax.example.txt`)

* `ek layout`이 단·박스·글줄을 찾아 블록과 `«row i»` 자리를 만들고, `ek ocr`이 그 자리를 OCR 초안으로 채운다.
  **OCR 초안 블록에는 `ocr=1`이 붙고, 지우기 전까지 QA가 FAIL** — 반드시 원본과 대조한 뒤 지운다.
  OCR 방식: 줄마다 띠를 잘라 인식(줄이 섞이지 않음). 엔진은 **PaddleOCR PP-OCRv5 한국어 모델**(ONNX, `ek setup`이 받음,
  없으면 Tesseract kor+eng로 자동 대체) → 한글 줄은 스캔의 실제 빈칸 폭으로 띄어쓰기 재구성(줄마다 글자/단어 간격 자동 분리)
  (밑줄·박스 선은 빼고 잼) → 인식기가 놓친 마침표·쉼표·말줄임표(……, ⋯⋯)를 인쇄 모양에서 복원
  → 줄 끝 연필 자국·`[뒷면 계속]` 제거 → 줄 앞 동그라미를 이미지로 감지해 ①~⑤ 복원, 배점 `[N점]` 자동 기입.
  신뢰도가 낮은 줄은 `«OCR? …»`로 표시(QA FAIL).
  정확도(`ek ocreval`, 글자 오류율): 실제 영어 시험 2.9%(줄의 57%가 완전히 정확), 실제 국어 시험 4.8%(필기 많은 사진, 50%),
  합성 사진·스캔 0.4~2.4%(줄의 79~96% 정확). 처음 Tesseract만 쓸 때는 각각 11% · 34%였다.
  OCR은 초안이다 — 최종 PDF의 정확도는 검수(편집 탭의 슬라이드·차이 보기, QA 줄 대조)로 맞춘다.
  수식은 OCR 대상이 아니므로 `$...$`로 직접 입력.
* 수식: `$\dfrac{1}{\tan 30^\circ}$`, `$\sqrt{3}$`, `$x^2-5x+6=0$`, `$\overline{AB}$` (KaTeX, 한글 수식편집기와 비슷한 모양).
  한글 수식처럼 큰 분수는 `\dfrac`. 문자 그대로의 `$`는 `\$`. 문법 오류는 빨간 점선으로 표시되고 빌드 로그에 나온다.
* 글꼴: 블록 옵션 `font=` — `batang`(함초롬바탕, 기본) `dotum`(함초롬돋움) `myeongjo`(나눔명조≈신명조/휴먼명조)
  `gothic`(나눔고딕) `noto-serif`(≈바탕) `noto-sans`(≈맑은 고딕) `times`(Times New Roman 메트릭) `arial`.
  줄 안에서만 `^^Times^^`. 본문 기본 글꼴은 프로필 `fonts.body`.
* `ek fontfit <dir>`: 글꼴 후보마다 시험지 전체를 렌더해 원본 글자 모양과 맞춰 보고, 블록별 최적 글꼴을 제안한다
  (2점 이상 차이 날 때만 바꾸라고 표시). **제안일 뿐** — 확대 비교로 확인 후 적용.
* 따옴표: 기본은 “ ” ‘ ’ 짝 맞춤. 원본이 곧은 따옴표면 블록에 `sq=1`.

## 4. 페이지 구성 — `p{n}.py` (예: `template/example_page.py.txt`)

`frame(n, total, cont=…, divx=…, divider_top=…)` 테두리·구분선·하단 요소(프로필),
`rect` `hline` `vline` `bogi`(〈보기〉) `grid`(채점 기준 표) `label/rlabel` `blank`(빈칸 밑줄),
`img(n, x0,y0,x1,y1, clean=[…])` 스캔에서 그림 잘라 넣기(연필 자국 지움), `mask(n, …)` 손글씨 영역 제외,
`place_all(n, path)` 본문 배치. 정답 쪽: `from answers import answer_key; def page(): return answer_key()`
(`config.json`: `answers`(숫자/문자열 "②,④"), `points`(선택), `essay`(서술형 예시답안), `answer_style` digit|circle).

## 5. 엄격 QA (`ek qa`, build 마지막에 자동) — FAIL이 하나라도 있으면 종료코드 1

* 미입력 `«row»`·`«OCR»`·`[?점]`, **검수 안 된 OCR 블록(ocr=1)**, 따옴표 짝, 감지 줄 수 ≠ 텍스트 줄 수
* 글자가 박스 테두리·단 구분선·가로선에 닿거나 넘음
* [점]이 단마다 한 세로줄이 아님(±3px), 선지 ①~⑤ 시작 위치 불일치(±4px)
* 단어 간격 사라짐, 발문 번호 누락, 정답/배점 개수 ≠ 문항 수, 시험지 [N점] ≠ config.points, 쪽 수
* WARN: 자간 매우 좁음, 장평 0.86 미만, 원본과 배치가 크게 다른 줄(`qa_lines.png`: 위=내 것/아래=원본)

## 5-1. 검수 후 남은 차이 고치기 (줄 옵션)

QA WARN은 "원본과 다르게 보일 수 있는 줄"이다. `ek check`/UI 나란히 보기로 확인하고:
* 다른 글꼴로 인쇄된 줄 → `{font=dotum}` (어느 글꼴인지는 `ek fontfit`이 줄 단위로 제안)
* 원본보다 넓거나 좁은 줄(공통 자간이 안 맞음) → `{own=1}`: 그 줄을 스캔에서 잰 폭에 맞춤
* 학생 필기가 겹쳐 대조가 안 되는 줄(확인 후) → `{pencil=1}`: 스캔 대조에서 제외
* 볼드 제목 줄 → `**…**` + `{font=gothic}` 등
영어/국어 실제 시험 둘 다 이 방법으로 QA 경고 0개.

## 5-2. 일관성 규칙 — `ek tidy` (자동 처리 때 글자 인식 다음에 자동, UI: 실행 → 정리·정렬, 결과는 검수 탭)

인쇄된 시험지는 규칙적이다: 한 문항의 선지 ①~⑤는 같은 표기·같은 자간, `[3점]`은 늘 같은 모양, 쪽마다 반복되는 머리글/바닥글은
글자 하나까지 같고, 같은 단의 상자는 가장자리를 공유하고, 학년·반·번호·성명 칸은 같은 폭이다. OCR과 사진에서 잰 좌표는 그렇지 않다.
규칙 하나가 그런 불규칙 하나를 고치거나, 추측이 될 때는 **확인**으로만 알린다. 순수 텍스트 처리라 시험 한 부에 0.1초 안팎.
**추측이 들어가는 규칙은 검수 전 OCR 블록(ocr=1)에만** 적용하고, 검수가 끝난 본문에는 일관성 규칙만 적용한다. 고친 파일은 `.bak`.

* 글자(T): 공백 정리 · 문장부호 앞 공백 · 문장 사이/쉼표 뒤 띄어쓰기 · 선지 번호 뒤 간격 통일 · 선지 번호 순서(①②②④⑤ → ③) ·
  문항 번호 순서(앞뒤가 맞는데 하나만 튀면 고침) · 배점 표기 통일(`[ 3 점 ]`, `(3점)` → 다수 표기) · 배점 범위 · 따옴표 통일(짝 맞춰) ·
  말줄임표 통일 · `<보기>` 표기 통일 · 빈칸 괄호 폭 통일 · 괄호/따옴표 짝(블록 단위) · 밑줄·굵게 표시 짝 · ㉠㉡㉢·ⓐⓑⓒ 순서 ·
  (A)(B)(C)·(가)(나)(다) 순서 · 쪽마다 반복되는 머리글·바닥글을 다수형으로 통일 · 시험 상용구 교정(“다음 글을 읽고 물음에 답하시오.” 등
  50여 개, 같은 길이의 글자 바꿈만 — 음절을 빼거나 더하지 않고 ‘않/못/옳/틀’은 건드리지 않음) · 선지 끝 마침표 맞춤(다른 선지가 모두
  마침표면) · 발문 끝 물음표 · 영어 줄 l/I · 숫자 속 O/l · 선지 개수(4·5개) · 정답·배점 개수와 합계 100점 · 남은 «OCR?» 표시
* 레이아웃(L): 같은 단 상자 가장자리 공유 · 표 칸 균등(거의 같은 칸은 정확히 같게) · 밑줄 빈칸 길이 통일 · 선지 칸(tab) 위치 통일 ·
  들여쓰기(x=)·오른쪽 한계(r=) 통일
* 빌드 때(B, `align.py` + 쪽 맞춤 스크립트): 같은 단 줄 왼쪽 끝 공유 · 양쪽 맞춤 줄 오른쪽 끝 공유 · **한 문항 선지는 한 자간**
  (선지마다 원본 폭에 맞는 자간을 구한 뒤 그 중앙값을 다 같이 쓰고, 넘치는 줄만 따로 좁힘) · 선지 시작 위치 통일 · 나열 줄(ㄱ. ㄴ. ㄷ.) 한 자간
* 표(`tables.py`): 괘선 표(학년·반·번호·성명, 채점 기준, 배점표)를 찾아 `grid(...)`로 — 폭이 6% 안에서 같은 칸은 정확히 같게
  (라벨 칸끼리, 빈 칸끼리), 칸 글자는 읽어서 가운데 정렬, 한 표의 글자는 한 크기·한 줄 높이.

## 6. 사용자 요구사항 / 교훈 (반드시 지킬 것)

* **원본과 같게**: 줄 위치·줄바꿈·박스 위치는 원본대로. 손글씨(○×, 빗금, 메모, 답, 확인란 도장)는 전부 제거, 인쇄된 밑줄/네모는 유지.
* **자간 통일**: 같은 문단(일반 프로필: 블록, cnu-b4: 단 전체) 안에서는 글자간격을 고정하고 양쪽정렬은 단어 간격으로.
  발문끼리, 선지끼리는 시험 전체에서 같은 자간. 띄어쓰기가 사라지면 안 됨.
* **선지**: ①~⑤ 시작 위치 한 줄, 둘째 줄은 일정한 들여쓰기. **[N점]**: 단마다 같은 세로 위치.
* **박스**: 글자가 테두리에 닿거나 넘으면 안 됨 (엔진이 BOXPAD=12px 자동 적용).
* **너무 긴 줄**: 글자를 쥐어짜지 말 것 — 발문·지문 모두 장평(scaleX)으로, 글자 높이는 유지.
* **수식**: 한글 수식편집기 모양(분수 막대 얇게, 근호 정확히). x, y 같은 변수는 수식 안에서만 이탤릭.
* 결과는 PDF + JPG 둘 다. 파일명은 사용자가 정한 이름(config.title). 정답은 받은 정답지 그대로 마지막 쪽에.
* 마지막에 반드시 전 쪽을 원본과 나란히(`ek check`) 확인하고, 어색한 곳은 고친 뒤 보낸다.
* **시험 내용·PDF는 저장소에 커밋하지 않는다** (킷 코드만). 시험 폴더는 scratchpad 아래.

## 7. 단계별 명령

```bash
ek warp|dewarp|layout|ocr <dir> [pages]   ek grid <dir>   ek boxes <dir> n   ek rows <dir> n x0 x1 y0 y1
ek quick <dir> (미리보기 m*.png)   ek check <dir> [n] (단별 대조 시트)   ek score <dir>   ek fontfit <dir> [fonts]
ek build <dir> [name]   ek qa <dir>   ek uitest [chromium firefox webkit]   ek selftest [a4photo b4frame pdfscan a4onecol b4threecol]   ek ocreval <dir>   ek ui [work_root]
```

## 8. 내부 구조

* 좌표는 모두 **스캔 픽셀**(펴진 사진, 가로 1980). 출력 쪽 = 스캔 × 세로배율 K (일반 프로필 K=1, cnu-b4 K=1.115). `engine/geom.py`.
* build: `all.py`(p*.py → exam.html, meta/masks/layout.json) → `raw.js`(자간 0 렌더, 글자 위치) → `opt2.py`(줄마다 원본 잉크와
  맞는 자간/단어간격/시작 x) → `render.js`+`measure.py` ×4(위치 보정) → 최종 렌더 → PDF(Chromium) → JPG → `qa.py`.
* `selftest.py`: 합성 시험지(한글·영어·수식·박스·선지·배점)를 실제처럼 찍은 사진(원근·휨·조명·연필)과 기울어진 PDF로 만들어
  전 과정을 돌리고 원본과 비교. 통과 기준은 실제로 납품한 영어 시험(문자 위치 중앙값 4.7px, 잉크 일치 0.75)보다 엄격.
