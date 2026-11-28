# 양식 프로필 만들기

프로필 = 한 학교/양식의 **종이·펴기 기준·단·테두리·하단 요소·기본 글꼴**. 좌표는 스캔 픽셀(가로 1980,
세로 = 1980 × 용지 세로/가로; A4 2801, B4 2805). K=1인 일반 프로필에서는 스캔 좌표 = 출력 좌표.

```json
{
  "extends": "a4-2col-frame",            // 비슷한 프로필을 물려받고 다른 것만 적는다
  "label": "OO고 A4 2단",                  // 화면·자동 선택 기록에 쓰는 짧은 이름 (물려받지 말고 프로필마다 적는다)
  "desc": "OO고 정기고사: A4 2단, 굵은 테두리, 하단 학교명/쪽",
  "school": "OO고등학교",                  // config.json의 school이 없을 때 쓰는 기본값
  "paper": "A4",                         // A4 B4 A3 B5 A5 Letter Legal 8절 16절 또는 [가로mm, 세로mm]
  "anchor": "frame",                     // frame | paper | scan
  "scan_frame": [120, 120, 1860, 2650],  // anchor=frame: 펴진 사진에서 테두리가 놓일 자리 = 출력 위치
  "border": {"rect": [120, 120, 1860, 2650], "bw": 3},   // 그릴 외곽 테두리 (없으면 null)
  "content": [120, 120, 1860, 2650],     // 본문 영역 (단 경계 계산, 행 탐색 범위)
  "columns": 2, "divx": 990, "divider_bw": 2.5,  // 단 수, 구분선 x(여러 개면 리스트), 선 굵기
  "divider": true,                       // 구분선을 그릴지
  "spacing": "block",                    // 자간 통일 범위: block(문단마다) | column(단 전체, cnu-b4)
  "cont": {"x": 1830, "y": 2610, "size": 34, "cls": "gb", "fmt": "[{t}]"},   // '뒷면 계속' 표시
  "footer": [                            // 하단 요소. {n} {total} {school} {title} {subject} 치환
    {"t": "center", "y": 2725, "size": 28, "cls": "g", "text": "{n} / {total}"},
    {"t": "text",  "key": "sc", "x": 1404, "y": 2700, "w": 274, "size": 30, "cls": "g j", "text": "{school}"},
    {"t": "right", "x": 1850, "y": 2700, "size": 26, "text": "※ 무단 전재 금지"},
    {"t": "stamp", "x": 1700, "y": 2670, "h": 110, "label": "확인란"},
    {"t": "hline", "x0": 120, "x1": 1860, "y": 2680, "bw": 2},
    {"t": "rect",  "rect": [100, 100, 200, 160], "bw": 2}
  ],
  "fonts": {"body": "batang"}            // 본문 기본 글꼴 (별칭 또는 CSS 글꼴 이름)
}
```

* 위치 잡기: 사진 한 장을 `scan` 또는 `paper` 기준으로 `ek warp` → `ek grid`로 좌표 격자를 보고 테두리·하단 요소 위치를 읽는다.
* 머리말(시험 제목·학년반번호 표)은 학교마다 너무 달라서 프로필이 아니라 1쪽 `p1.py`에서 `rect/hline/label`로 그린다.
* `cnu-b4`는 옛 좌표계(K=1.115)를 쓰는 기존 시험 호환용 — 새 양식은 K=1로 만든다.
* 프로필을 추가/수정한 뒤에는 `ek selftest`가 계속 PASS인지 확인.
* 자동 선택: `ek new <dir> auto`(웹: 양식 "auto")로 만든 시험은 `ek auto`가 펴기 전에 원본 사진/PDF 몇 쪽을 보고
  (`engine/detect.py`: 인쇄 테두리, 스캔/사진, 단 구분선, 용지, 테두리 아래 하단 요소) 가장 맞는 프로필을 고른다.
  `ek detect <dir>`는 이것만 한다.  학교 전용 프로필(`school`이 있는 것)은 하단 요소(`footer`)가 원본과 분명히
  맞을 때만 골라지므로, 새 학교 양식을 추가할 때 `footer`를 원본 위치대로 적어 두면 자동 선택된다.
