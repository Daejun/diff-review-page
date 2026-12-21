---
name: diff-review-page
description: git commit 범위 하나(내 patch, 남의 patch, PR branch)의 diff를 code 먼저 보이는 한국어 local HTML page로 만든다. 바뀐 함수의 역할과 호출 순서, 전과 후의 code 나란히, 그 뒤에 위험과 물음(file:line)이 온다. 읽기를 돕는 page이고 bug를 찾는 리뷰가 아니다. Use when the user says "diff 리뷰", "바뀌는 부분 검토", "바뀐 부분 설명해줘", "code 단위로 리뷰", "hunk별로 봐줘", "함수별로 뭐가 바뀌었나", "v1이랑 code가 뭐가 달라졌나", "review this diff", "walk me through this diff", "hunk by hunk", "annotated diff". Not for finding bugs (code-review) and not for a status page of ongoing work (one-page-summary).
---

# diff 리뷰 page

commit 범위 하나를 바뀐 함수(unit) 단위로 나누고, code를 먼저 보이는 local HTML page를 만든다. 맨 위에 바뀐 함수의 목록과 역할, 전과 후의 호출 순서가 있고, 그 아래에 함수마다 전과 후의 code가 나란히 있다. 위험과 물음은 code 뒤에 온다.

- **읽는 사람이 하려는 일은 code를 보며 어디가 어떻게 변했는지 아는 것이다.** 첫 diff가 몇 화면 아래에 있거나 글이 code보다 많으면 그 일을 할 수 없다. 글은 code를 읽게 돕는 만큼만 쓴다. diff를 말로 다시 쓰지 않는다.
- **함수마다 그 함수가 무슨 일을 하려고 있는지 쓴다.** 함수의 목적을 모르면 바뀐 줄의 뜻도 알 수 없다. `role` 칸이고 필수다.
- **code, 호출 순서, 부르는 곳은 script가 git에서 꺼내 그린다. 나는 글만 `notes.json`에 쓴다.** HTML을 손으로 쓰지 않고 code를 page에 옮겨 적지 않는다. 그래서 `dr_check.py`가 `파일:줄`, 인용, "base는 이렇게 한다"는 주장을 `git show <rev>:<path>`와 대조할 수 있다.
- **읽는 사람은 그 subsystem을 아는 개발자다.** 함수 이름과 `파일:줄`을 어디에나 쓴다.
- **이 page는 bug를 찾는 리뷰가 아니다.** page를 만들다 문제를 찾으면 page에만 묻어 두지 말고 사용자에게 따로 알린다. 판정을 적는 file(`STATUS.md` 등)이 작업 dir에 있으면 거기에 먼저 적는다.

| 사용자가 원하는 것 | 갈 곳 |
|---|---|
| bug 지적 목록 | `code-review`처럼 bug를 찾는 리뷰 |
| 작업을 처음 보는 사람용 한 장 | [`one-page-summary`](https://github.com/Daejun/one-page-summary) (있으면) |
| 바뀐 줄이 1,500줄을 넘거나 대부분 생성물, 기계적 치환 | page를 만들지 않고 그렇다고 말한다. commit 하나나 경로 하나로 좁혀 다시 부르게 한다 |

## 1. 입력과 git 규칙

| 입력 | 필수 | 어떻게 |
|---|---|---|
| TREE | 예 | git worktree 절대 경로. 읽기만 한다 |
| BASE, TIP | 예 | rev 둘. 받자마자 `git rev-parse`로 full SHA로 바꾸고 그 뒤로는 SHA만 쓴다. commit 하나만 받으면 `<sha>^`를 BASE로 쓰고, shallow라 부모가 없으면 BASE를 묻는다 |
| kind | 예 | `own`(사용자의 patch) 또는 `others`(남의 patch) |
| LABEL | 예 | 판 이름 (`v2`). 남의 patch는 상대가 붙인 판 이름 그대로 |
| OUT | 예 | 결과를 둘 dir. 사용자가 정하지 않으면 TREE 옆의 `<저장소 이름>-diff-review/`. TREE 안에 두지 않고 commit하지 않는다 |
| 출처 | 아니오 | 리뷰 mail이나 comment, cover letter, PR 본문, 설계 문서, 작업 기록. `--src`로 넘긴다 |
| 작업 dir | 아니오 | 판정을 적는 `STATUS.md`가 있는 dir. `--workdir`로 넘기면 footer에 그 경로가 적힌다. 그런 file이 없으면 넘기지 않는다 |
| 앞 판 | 아니오 | `--prev-base`, `--prev-tip`, `--prev-label`. range-diff와 unit별 "앞 판과 같음 / 바뀜" |

- git은 `git --no-optional-locks -C <TREE>`로 부르고 `rev-parse`, `log`, `show <rev>:<path>`, `diff`, `range-diff`, `grep <pattern> <rev> -- <path>`, `cat-file -e`만 쓴다. script도 이것만 쓴다.
- `checkout`, `switch`, `stash`, `fetch`, `worktree add`, `commit`을 하지 않는다. HEAD와 working file에 기대지 않는다. 다른 작업이 같은 worktree에서 다른 revision을 꺼내 build하고 있을 수 있다.
- `merge-base`에 기대지 않는다 (shallow clone에서 실패한다). BASE는 받은 값을 쓴다.
- 독립 리뷰를 맡은 agent가 읽는 dir에 OUT을 두지 않는다. 이 page의 해석이 섞이면 독립 리뷰가 아니게 된다.

## 2. 순서

단계를 건너뛰지 않는다. `S=<skill dir>/scripts`이고, `<skill dir>`은 이 skill을 부를 때 맨 위에 나오는 "Base directory for this skill" 경로다. script는 모두 `python3 -I`로 돈다.

1. **나누기**:
   ```bash
   python3 -I $S/dr_extract.py --tree TREE --base BASE --tip TIP --out OUT --label LABEL --kind own|others \
       [--prev-base REV --prev-tip REV --prev-label NAME] [--paths PATHSPEC...] [--src FILE_OR_DIR...] [--workdir DIR]
   ```
   commit마다 unit 표(이름, 종류, `+`/`-`, 옮긴 줄, hash)와 "numstat +a -d, unit 합 +a -d: 같음" 줄을 찍는다. 합이 다르거나 범위가 크면(바뀐 줄 800, unit 40, commit 12 초과) 멈춘다. 그때는 좁혀 다시 부르자고 사용자에게 말한다.
2. **code 읽기**: unit마다 양쪽 함수 전체를 읽는다 (`git show <부모>:<path>`, `git show <commit>:<path>`). 부르는 쪽을 찾는다 (`git grep -n <이름> <tip> -- <dir>`). 출처 file을 모두 읽는다.
3. **notes 쓰기**: 3절. schema와 채운 예는 `references/notes-schema.md`.
4. **글 다듬기**: notes의 글을 다 채운 뒤 5절의 규칙으로 처음부터 다시 읽고 고친다. `prose:readable` skill([readable-prose](https://github.com/Daejun/readable-prose) plugin)이 있으면 Skill tool로 불러 쓴다. 인용(`quote`)은 고치지 않는다.
5. **대조**: `python3 -I $S/dr_check.py OUT/LABEL.notes.json`. 끝 줄이 `결함 0`이 될 때까지 고친다. "볼 것"은 줄마다 고치거나 둘 까닭을 보고에 쓴다. 무엇을 보는지는 script 머리 docstring에 있다 (범위, 낡음, 덮임, `file:line`, base 주장, 왜의 출처, commit message, 실행 주장, 수, 글 규칙, 분량).
6. **그리기**: `python3 -I $S/dr_render.py OUT/LABEL.notes.json`. 대조를 먼저 돌리고 결함이 있으면 쓰지 않는다 (`--draft`면 "점검 미통과" 띠를 붙여 쓴다. 초안은 사용자에게 열어 주지 않는다).
7. **page 대조와 눈으로 보기**: `python3 -I $S/dr_pagecheck.py OUT/LABEL.html`가 page의 code 줄이 git 내용과 같은지, 바뀐 줄이 빠짐없이 있는지 (`git diff --numstat`과 비교), link 대상이 있는지 본다 (끝 줄 `FAILURES: 0`). `python3 -I $S/dr_shots.py OUT/LABEL.html OUT/shots`가 `phone.png`(400px), `desktop.png`(1440px), `unit.png`(첫 함수)를 만들고, 400px에서 넘치는지와 첫 code가 1.5화면 안에 있는지 (넘으면 결함), 글이 code보다 많은지 (볼 것) 잰다. PNG 셋을 Read로 연다. 볼 것: code가 상자를 넘지 않는가, 줄 번호와 code가 맞게 서는가, 접힌 곳의 summary가 읽히는가, phone 폭에서 글이 잘리지 않는가. 넘침 값이 `true`면 결함이다.
8. **반박 agent**: page를 처음 만들 때 한 번. 새 `general-purpose` agent 하나(fork 아님, background)에 `references/refute-prompt.md`의 prompt를 값만 채워 준다. 결과 file `OUT/LABEL.refute.txt`는 agent만 쓴다. 실패하면 새로 띄운다.
   - 하지 않는 때: 바뀐 줄이 30줄 이하인 범위. 그때는 `refute_note`에 "안 함 (바뀐 줄 30줄 이하)"를 쓴다. 갱신 때는 stale이었던 unit이 있을 때만, 그 unit에 대해서 돌린다.
   - 결과로 할 일: 지적마다 code에서 직접 확인한 뒤 notes를 고친다. 확인하지 못한 지적은 `certainty: open`으로 낮추거나 `not_covered`에 적는다. 지적마다 무엇을 했는지 `refute_handling`에 한 줄씩 쓴다. 고친 뒤 5~7단계를 다시 돈다. agent를 다시 띄우는 것은 한 번까지다.
   - agent가 도는 동안 같은 unit을 내가 다시 따라가지 않는다.
9. **열기 직전**: `tip_name`의 SHA를 다시 본다 (`dr_check` 1절이 tip이 움직였는지 찍는다). 작업 dir에 `STATUS.md`가 있으면 그 머리도 본다. page를 쓰는 동안 code나 판정이 바뀌었으면 1단계부터 다시 돈다. 그다음 page만 보고 두 가지에 답해 본다: 어느 함수가 무엇을 하려고 있고, 이번에 무엇이 달라졌나. 답하려고 scroll을 여러 번 했으면 글을 줄이거나 순서를 고친다.
10. **열기**: `xdg-open <절대 경로>` (macOS는 `open`). 밖에 publish하지 않는다. Artifact는 사용자가 "artifact로", "공유 link"라고 할 때만이다.
11. **보고**: 경로, 판정 상자 세 줄, 점검 한 줄 (`dr_check`의 결함과 볼 것 수, `dr_pagecheck`의 끝 줄, 반박 agent 첫 줄, screenshot을 봤는지). 하지 못한 점검은 하지 못했다고 쓴다. 작업 dir에 `STATUS.md`가 있으면 page의 경로와 `<base 12자>..<tip 12자>`를 한 줄로 남긴다.

## 3. notes 쓰는 법

아래 넷이 page의 앞쪽에 보이는 글이다.

- **배경 (`commits[].background`)**: 이 commit을 읽기 전에 알아야 할 것을 서너 문장으로 쓴다. 이 code가 program에서 무슨 일을 하는지, 무엇이 문제였는지, patch가 무엇을 고치는지.
- **역할 (`units[].role`)**: 바뀌지 않은 부분까지 포함해 그 함수가 무엇인지 쓴다. 함수 전체와 주석, 부르는 곳을 읽고 쓴다. 이름을 풀어 쓴 것("inodegc를 queue한다")은 역할이 아니다.
  - `short`: 함수 목록에 한 줄로 들어가는 구 (32자까지). 예: "정리할 inode를 대기열에 추가"
  - `does`: 하는 일. 두세 문장. 기다리는지, 무엇을 돌려주는지처럼 부르는 쪽에 중요한 것을 넣는다.
  - `when`: 언제 불리나. 어떤 system call이나 상황에서 여기에 오는지 쓴다. 함수 이름만 늘어놓지 않는다 (부르는 함수의 이름은 script가 붙인다).
- **이번 변경 (`units[].change`)**: 이 commit이 바꾼 것을 한두 문장으로 쓴다. code로 바로 보이는 것보다 code만으로는 알기 어려운 것(이제 무엇을 하지 않는가, 새로 나오는 tracepoint)을 쓴다. 새 함수면 "새 함수입니다."와 전에는 어디서 했는지.
- **줄 밑 메모 (`units[].line_notes`)**: 그 줄에서만 뜻이 있는 설명을 그 줄 밑에 단다. `line`은 그 줄의 글자 그대로(앞뒤 공백 빼고). 함수에 둘까지.

나머지는 code 뒤에 오거나, page의 구성을 정한다.

- **호출 순서**: script가 바뀐 함수끼리의 호출을 뽑는다. 바뀌지 않은 함수도 흐름을 아는 데 필요하면 `commits[].leaves`에 이름과 한 줄 설명을 적는다 (`flush_delayed_work`처럼 기다리는 곳, I/O를 보내는 곳). 넷까지.
- **읽는 순서 (`commits[].order`)**: 부르는 쪽이 먼저, 불리는 쪽이 나중이다. 새 helper가 변경의 중심이면 맨 앞에 둔다. struct와 선언은 끝에 둔다.
- **unit `kind`**: `logic` 또는 `mechanical`(옮기기, 이름 바꾸기, 공백. `mechanical_reason` 한 줄이 "이번 변경" 자리에 보인다). 둘 다 `role`은 쓴다.
- **왜**: `logic`이면 `why`와 `why_source`가 있어야 한다. 인용은 commit message나 출처 file에 있는 원문 그대로 둔다. 사용자의 patch에서 요청이나 message에 근거가 없는 변경은 `own-choice`, 남의 patch에서 설명이 없으면 `none`이다. 둘 다 `questions`에서 한 번 묻는다.
- **위험**: `at`(REF)은 필수다. 장면 한두 문장으로 쓴다: "A 뒤에 B가 오면 C가 된다". 확실성은 `code`(code로 확정)나 `open`(확정 못 함)이다. 확인하지 못했거나 깨진 경우(`cases`의 `unverified`, `broken`)도 위험 표에 나온다.
- **동작 변화 (`behaviour`)**: caller, userspace, remote client가 보는 결과가 base와 달라지는 것을 입력 하나에 행 하나로 쓴다. `base` 칸마다 base의 REF가 있어야 한다. `run`은 이번 tip으로 돌린 log가 있을 때만 쓴다.
- **commit message 대조**: code로 대조할 수 있는 문장마다 한 행. `@...@` 자리표시자가 든 문장은 `placeholder`다. 측정 문장은 `needs-run`이다. 수치를 지어내지 않는다. page에는 맞지 않거나 확인 못 한 문장만 나온다.
- **물을 것**: own이면 maintainer가 물을 것, others면 작성자에게 물을 것. 답은 출처와 함께 쓰고, 모르면 `null`이다.
- **판정**: 무엇을 바꾸나 (한두 문장), 걸리는 곳 (위험이나 message 문제 중 가장 큰 것, 없으면 "찾지 못함"과 본 범위), 다음 (누가 무엇을 하나).
- **REF와 글 안의 `path:줄`**: 경로는 저장소 root부터 쓴다. 다른 판의 줄은 글이 아니라 REF(`rev`)로 쓴다 (`references/notes-schema.md`). REF는 점검에 쓰이고, page에는 `path:줄`과 diff로 가는 link만 보인다.

## 4. page가 보이는 것

위에서부터:

1. 고정된 머리 줄: "바뀐 함수"와 commit마다 link.
2. 지도: commit마다 배경, file별 함수 목록 (새, 주석만, 기계적 표시와 `role.short`), 전과 후의 호출 순서 (빠진 호출은 빨강, 생긴 호출은 초록), 새 struct field를 쓰는 함수. commit이 둘까지면 첫 화면에 나란히 놓고, 셋부터는 맨 위에 색인만 두고 지도는 commit마다 그 code 앞에 둔다.
3. 함수마다: 하는 일, 언제, 이번 변경, 부르는 곳, 전과 후의 code를 화면 폭 전체로 나란히. 새 함수는 왼쪽에 함수, 오른쪽에 부르는 곳의 code. 바뀐 줄 앞뒤 8줄과 함수의 머리는 늘 보이고, 바뀌지 않은 9줄 이상과 긴 주석은 접는다. "함수 전체" 버튼이 모두 편다. 앞 판이 있으면 그 대비 diff가 접혀 붙는다.
4. code 뒤: 판정, 위험 표, 동작 변화, commit message 대조, 물을 것, 다루지 않은 것, 접힌 것 둘 (함수마다 왜와 출처, range-diff와 점검 결과), footer.

- syntax highlight, 줄 안에서 바뀐 낱말은 짙은 배경, 옮긴 줄(`git --color-moved=blocks`)은 기울인 흐린 글자와 "옮김" 표시다.
- 900px보다 좁으면 한 줄짜리 diff로 바뀐다 (전 쪽의 바뀌지 않은 줄을 뺀다).
- 부르는 곳은 바뀐 file이 있는 dir(앞의 두 단계, 예: `fs/xfs`) 안에서만 찾는다. 찾은 dir은 footer에 적힌다. function pointer로 불리는 함수는 등록한 줄을 보인다.
- 모양을 바꾸려면 `scripts/dr_render.py`나 `assets/page.css`를 고친다. theme은 light 하나다. 색은 모두 `page.css`의 `:root` token이라 dark가 필요하면 token block 하나와 `dr_selftest.py`의 대비 시험 짝을 더한다.

## 5. 글 규칙

- 한 문장에 판정 하나. 짧게 쓰고 결론을 먼저 쓴다.
- 한국어는 한글로만 쓰고 한자를 섞지 않는다. 기술 용어는 음차하거나 번역하지 않고 영어 원어로 쓴다 (hunk, extent, inode, layout). 요약 머리는 "개요"라고 쓴다. 원문자와 위첨자, 아래첨자는 글꼴에 따라 깨지므로 `1.`, `10^6`처럼 쓴다. 영어 문장 끝 뒤에는 공백 한 칸이다. `dr_check` 10절이 기계로 본다.
- 꼬리표는 그 세기대로: "code로 확정", "code로만 (실행 안 함)", "확정 못 함", "추정". 실행하지 않은 결과를 본 것처럼 쓰지 않는다. 다른 판으로 돌린 결과는 그 판의 이름과 함께 쓴다.
- 인용은 원문 그대로 둔다. 번역이 필요하면 `why`에 한국어로 한 문장 쓴다.
- kind가 own이면 리뷰어의 요청을 글자 그대로가 아니라 바라는 성질(의도)로 읽는다. kind가 others면 위험을 판정 문장보다 장면으로 쓴다.
- 결론이 바뀌면 `verdict`를 고친다. 뒤에 "번복" 절을 붙이지 않는다.

## 6. 갱신과 새 판

- **code가 바뀌면** 같은 LABEL로 `dr_extract.py`를 다시 돈다. hash가 같은 unit의 글은 남고, 바뀐 unit은 `stale: true`, 없어진 unit은 `orphaned`로 간다. 글은 지우지 않는다. stale unit을 다시 읽고 고친 뒤 `hash`를 `units.json`의 지금 값으로, `stale`을 false로 바꾸고 2절 4~9단계를 다시 돈다.
- **새 판(v3)이면** 새 LABEL로 만들고 `--prev-base`, `--prev-tip`, `--prev-label`에 앞 판을 준다. 함수마다 "앞 판과 같음 / 바뀜 / 이번 판에서 생김"이 붙고, 바뀐 함수에는 앞 판 대비 diff가 접혀 붙는다. range-diff가 commit을 짝지으면 짝끼리, 못 지으면 두 tip끼리 비교한다.
- notes의 base와 다른 base로 extract하면 멈춘다. base가 바뀌면 새 LABEL로 만든다.

## 7. 다른 리뷰와 함께 쓸 때

- 독립 리뷰를 따로 돌린다면 이 page, notes, 반박 결과를 그 리뷰어에게 넘기지 않는다. 우리 해석이 들어 있다.
- 다른 리뷰(`code-review` 등)의 지적은 code로 확인한 뒤 `risks`에 `source: review`로 걸 수 있다. 그 결과 file을 `--src`로 넘긴다.
- 남의 patch에 보낼 답장은 이 skill이 만들지 않는다.

## 8. 필요한 것과 없을 때

- Python 3와 git만 필수다. script는 표준 library로 돌고, 아래 셋은 있으면 쓴다.
- Pygments가 없으면 syntax highlight 없이 그린다 (`dr_render.py`가 그렇다고 찍는다).
- screenshot은 Playwright의 `~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell`을 쓴다 (`dr_shots.py`가 가장 새 것을 찾는다). 없으면 "render 점검 안 함"을 찍고 exit 3이다. 그때는 보고에도 그렇게 쓰고, page를 browser로 열어 본다.
- headless `--screenshot`은 scroll한 화면을 그리지 않아서, `unit.png`는 긴 화면을 찍고 Pillow로 자른다. Pillow가 없으면 자르지 않은 긴 그림이 남는다.
- snap으로 설치한 browser는 home 아래의 숨은 dir(`~/.claude` 등)에 있는 file을 열지 못한다. OUT을 그런 곳에 두지 않는다.
- 자체 시험: `python3 -I $S/dr_selftest.py` (임시 dir의 작은 git 저장소. unit 나누기, 이름 바뀐 함수, 붙은 주석, 반대 시험, 글 규칙, page 대조, 색 대비). script를 고치면 돌린다.
