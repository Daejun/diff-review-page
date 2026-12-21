# `<LABEL>.notes.json` schema

`dr_extract.py`가 뼈대(unit key, `hash`, 빈 글 칸, `commits[].order`, `sources`)를 쓰고, 글은 내가 채운다. `dr_check.py`가 아래 규칙을 기계로 본다.

## 모양

```
{
  "schema": 1,
  "kind": "own" | "others",
  "title": "h1 한 문장",            "short_title": "<title> 2~4단어 (map_blocks v2 diff 리뷰)",
  "tree", "base", "tip", "base_name", "tip_name", "label",   (extract가 쓴다. base와 tip은 full SHA)
  "workspace": "", "workdir": "<판정을 적는 STATUS.md가 있는 dir의 절대 경로, 없으면 빈 글>",
  "tool": "Claude Code", "model": "<model id>",
  "prev_label": "r1",               (--prev-*로 extract했을 때. chip "r1 판과 같음")
  "sources": [ {"id", "type": "mail"|"status"|"cover"|"review"|"doc", "path", "who", "date"} ],
  "verdict": {"what": "", "concern": "", "next": "", "extra": []},
  "behaviour": [ {"id": "B1", "input": "", "base": "", "new": "", "commit": "<sha 12자>",
                  "certainty": "code"|"run"|"open", "base_evidence": [REF], "new_evidence": [REF],
                  "run_evidence": {"path": "", "quote": ""}, "units": ["<unit key>"], "note": ""} ],
  "message_claims": [ {"commit": "<sha 12자>", "quote": "message 원문 한 문장",
                       "verdict": "holds"|"differs"|"unverified"|"needs-run"|"placeholder",
                       "note": "", "evidence": [REF], "units": []} ],
  "questions": [ {"q": "", "why": "", "units": [], "answer": "" | null, "answer_source": SRC | null} ],
  "not_covered": [ "" ],
  "commits": [ {"sha": "<full sha>", "summary": "", "background": "",
                "leaves": [ {"name": "바뀌지 않은 함수 이름", "note": "한 줄"} ], "order": ["<unit key>", ...]} ],
  "units": { "<unit key>": {
      "hash": "<extract가 쓴 값>", "stale": false,
      "kind": "logic" | "mechanical", "mechanical_reason": "",
      "role": {"short": "", "does": "", "when": ""},
      "change": "",
      "line_notes": [ {"line": "그 줄의 글자 그대로", "note": ""} ],
      "why": "",    "why_source": SRC,
      "cases": [ {"case": "", "handled_at": REF | null, "status": "ok"|"unverified"|"broken", "note": ""} ],
      "risks": [ {"sev": "high"|"mid"|"low", "at": REF, "scene": "", "certainty": "code"|"open", "source": SRC | null} ] } },
  "refute_note": "",                (반박 agent를 돌리지 않았을 때만: "안 함 (바뀐 줄 30줄 이하)")
  "refute_handling": [ "" ],        (반박 지적마다 어떻게 했나 한 줄)
  "orphaned": {}                    (extract가 옮긴, 지금 range에 없는 unit의 옛 글)
}

REF = {"rev": "base" | "tip" | "c<k>" | "<sha>", "path": "저장소 root부터", "lines": "139-189", "quote": "그 줄들에 있는 글자"}
SRC = {"type": "commit-msg", "commit": "<sha 12자>", "quote": ""}
    | {"type": "mail"|"status"|"cover"|"review"|"doc", "source": "<sources의 id>", "quote": ""}
    | {"type": "own-choice"}     우리 선택. kind가 own일 때만
    | {"type": "none"}           설명이 없다. others에서 주로 쓴다
```

- unit key: `<commit 순번>:<path>:<이름>`. 이름은 함수, `struct foo`, 여러 줄 `#define`, 초기화 변수, `(file scope)`.
- `rev`: `base`, `tip`, `c<k>`(range의 k번째 commit, `c0`은 base), SHA. commit k의 unit에서 "전"은 그 부모(`c<k-1>`)다.
- `quote`: 공백을 하나로 줄여 비교한다. 주석 줄의 머리 `*`, `/*`, `//`는 빼고도 비교한다. 비우면 결함이다.
- 글 안의 `path:줄`: unit의 칸은 그 unit의 commit, unit 밖 칸(verdict, behaviour, questions)은 tip의 줄로 본다. 다른 판의 줄을 말하려면 글이 아니라 REF로 쓴다.

## 칸마다 규칙

- **background**: 이 commit을 읽기 전에 알아야 할 것. 서너 문장, 다섯까지. 첫 화면에 보인다.
- **role**: 그 함수가 무슨 일을 하려고 있는가. `short`(목록용 한 구, 32자까지), `does`(두세 문장), `when`(어떤 상황에서 불리나). 함수면 셋 다, struct면 `short`와 `does`, file scope와 binary면 `short`가 필수다. 함수 전체와 부르는 곳을 읽고 쓴다.
- **change**: 이번 commit이 바꾼 것. 한두 문장, 셋까지. diff를 말로 되풀이하지 않는다.
- **line_notes**: `line`이 그 unit의 diff에 있어야 한다. 여러 번 나오면 첫 줄에 붙고 "볼 것"으로 찍힌다.
- **leaves**: 호출 순서에 함께 보일 바뀌지 않은 함수. 바뀐 함수의 code에 `이름(`이 있어야 한다.
- **why, why_source**: 이 변경이 왜 있는가. 인용은 원문 그대로 둔다 (영어 mail이면 영어). `why`에는 요청이 바라는 성질을 한국어로 쓴다. kind가 own이면 리뷰어의 말을 의도로 읽는다.
- **cases** (없어도 된다): 이 함수가 여전히 다뤄야 하는 입력과 상태 (hole, EOF 너머, 길이 0, 배열이 참, error 반환, lock을 쥔 채 잠드는 길). 처리하는 줄을 `handled_at`으로 가리킨다. 찾지 못하면 `null`과 `unverified`. page에는 `unverified`와 `broken`만 위험 표에 나온다.
- **risks**: `at`은 필수다. `scene`은 "어떤 입력이나 순서에서 무엇이 나오나" 한두 문장. 실행하지 않았으면 `certainty`는 `code`나 `open`이다. page를 만들다 찾은 새 문제는 사용자에게 따로 알린다. 작업 dir에 `STATUS.md`가 있으면 거기에 먼저 적고 `source: {"type": "status", ...}`로 건다.
- **behaviour**: caller, userspace, remote client가 보는 결과가 base와 달라지는 것. 입력 하나에 행 하나. 표 칸에는 짧은 구만 쓰고 까닭은 `note`에 쓴다. 달라지는 것이 없다고 주장하면 그것도 행 하나로 쓰고 근거를 붙인다. `certainty: run`은 이번 tip으로 돌린 log가 있을 때만이다. 다른 판으로 돌린 결과는 `code`로 두고 `note`에 판과 log 경로를 적는다.
- **message_claims**: commit message의 문장 가운데 code로 대조할 수 있는 것마다 한 행. `@R64B@` 같은 자리표시자가 든 문장은 `placeholder`로 두고 수치를 지어내지 않는다.
- **questions**: kind가 own이면 maintainer가 물을 것, others면 작성자에게 물을 것. 답을 알면 출처와 함께, 모르면 `null`. `why_source`가 `own-choice`나 `none`인 unit은 여기서 한 번은 묻는다.
- **kind: mechanical**: 옮기기, 이름 바꾸기, 공백. `mechanical_reason` 한 줄과 `role`이면 되고 나머지 칸은 비워도 된다. 옮긴 줄 비율이 0.9 아래인데 "옮김"이라고 쓰면 check가 "볼 것"으로 찍는다.
- **stale**: extract가 hash가 바뀐 unit에 세운다. 그 unit을 다시 읽고 글을 고친 뒤 `hash`를 `units.json`의 지금 값으로 바꾸고 `stale`을 false로 둔다.

분량 상한 (넘으면 "볼 것"): verdict 다섯 줄, `background` 다섯 문장, `role.does`와 `change` 세 문장, `role.when`과 `why` 두 문장, `cases` 여섯, `risks` 넷, `behaviour` 열두 행, `questions` 여덟.

## 채운 예 (설명용. 실제 code가 아니다)

```json
"1:fs/foo/foo_map.c:foo_map_range": {
  "hash": "3f2a9c1d7e0b", "stale": false, "kind": "logic", "mechanical_reason": "",
  "role": {"short": "file 범위를 disk extent로 바꿈",
           "does": "file의 한 범위가 disk 어디에 있는지 찾아 배열에 채운다. 쓰기용이면 빈 곳에 block을 할당한다.",
           "when": "client가 LAYOUTGET을 보냈을 때, layout을 만들면서."},
  "change": "전에는 extent 하나만 돌려주었다. 이제 배열이 차거나 범위가 끝날 때까지 채우고, lock은 loop 밖에서 한 번 잡는다.",
  "line_notes": [ {"line": "for (n = 0; n < nr && off < end; n++) {", "note": "lock을 놓지 않고 돈다."} ],
  "why": "호출 사이에 mapping이 바뀌지 않게 하려는 요청이다.",
  "why_source": {"type": "mail", "source": "maintainer-1007", "quote": "map the whole range under a single lock hold"},
  "cases": [
    {"case": "범위가 hole로 시작한다", "handled_at": {"rev": "tip", "path": "fs/foo/foo_map.c", "lines": "148-153", "quote": "if (imap.br_startblock == HOLESTARTBLOCK)"}, "status": "ok", "note": ""},
    {"case": "배열 크기가 0이다", "handled_at": null, "status": "unverified", "note": "부르는 쪽이 0을 넘기는지 보지 않았다"}
  ],
  "risks": [
    {"sev": "mid", "at": {"rev": "tip", "path": "fs/foo/foo_map.c", "lines": "160-162", "quote": "error = foo_alloc(ip, off, len);"},
     "scene": "두 번째 extent의 할당이 실패하면 첫 extent는 이미 배열에 들어 있다.", "certainty": "code", "source": null}
  ]
}
```

실제로 채운 notes 하나: 저장소의 [`examples/fsync-flush-seq-v4.notes.json`](https://github.com/Daejun/diff-review-page/blob/main/examples/fsync-flush-seq-v4.notes.json) (Linux kernel, kind own, commit 2개, unit 20개).
