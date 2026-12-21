# diff-review-page

git commit 범위 하나를 한국어 HTML page 한 장으로 만드는 Claude Code skill입니다. 바뀐 함수마다 그 함수가 하는 일을 적고, 전과 후의 code를 나란히 보여 줍니다. 자기 patch를 보내기 전에 훑어볼 때, 남의 patch나 PR branch를 읽을 때 씁니다. 읽기를 돕는 page이고, bug를 찾는 리뷰는 아닙니다.

첫 화면에는 commit마다 배경, 바뀐 함수의 목록과 역할, 전과 후의 호출 순서가 나옵니다.

![첫 화면: 바뀐 함수의 목록과 호출 순서](examples/first-screen.png)

그 아래에 함수마다 설명과 code가 나옵니다. 위험, 동작 변화, 물을 것은 code가 모두 끝난 뒤에 옵니다.

![함수 하나: 설명과 전후 code](examples/code.png)

그림에 나온 page는 [`examples/fsync-flush-seq-v4.html`](examples/fsync-flush-seq-v4.html)입니다. GitHub는 HTML을 그려 주지 않으므로 내려받아 browser로 엽니다.

## 설치

Claude Code 안에서 두 줄을 실행합니다.

```
/plugin marketplace add Daejun/diff-review-page
/plugin install diff-review-page@diff-review-page
```

GitHub SSH key가 없는 machine에서는 `CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1`을 설정한 뒤 실행합니다.

plugin 없이 일반 skill로 쓰려면 저장소를 clone한 뒤 skill dir을 복사합니다.

```
git clone https://github.com/Daejun/diff-review-page.git
mkdir -p ~/.claude/skills
cp -r diff-review-page/plugins/diff-review-page/skills/diff-review-page ~/.claude/skills/
```

## 부르는 법

git 저장소와 범위를 말하면 됩니다.

- "`main..my-branch` diff 리뷰 page 만들어 줘"
- "이 commit을 함수별로 뭐가 바뀌었는지 설명해 줘"
- "v2가 v1이랑 code가 뭐가 달라졌나 보여 줘"
- "walk me through this diff"

page는 local file `<결과 dir>/<판 이름>.html`로 생깁니다. 결과 dir을 말하지 않으면 저장소 옆의 `<저장소 이름>-diff-review/`를 씁니다. 저장소는 읽기만 하고 checkout이나 fetch를 하지 않습니다.

page 하나에는 바뀐 줄 800줄, 바뀐 함수(struct와 선언도 하나로 셉니다) 40개, commit 12개까지 담습니다. 넘으면 만들지 않고 범위를 좁히라고 알립니다.

## 만드는 방식

code와 글을 나누어 만들고, 글은 git과 대조합니다.

1. **나누기**: script가 commit 범위를 바뀐 함수 단위로 나눕니다.
2. **글 쓰기**: Claude가 함수 전체와 부르는 곳을 읽고, 역할과 이번 변경을 `notes.json`에 씁니다.
3. **대조**: script가 글에 나온 `파일:줄`과 인용이 git에 있는지 봅니다. 하나라도 틀리면 page를 만들지 않습니다.
4. **그리기**: script가 code, 호출 순서, 부르는 곳을 git에서 꺼내 글과 합칩니다. 그다음 page의 code가 git과 같은지, 바뀐 줄이 빠지지 않았는지 다시 봅니다.
5. **반박**: 새 agent가 글의 주장을 code와 견주어 틀린 곳을 찾습니다.

3번의 대조는 줄과 인용이 있는지만 봅니다. 역할 설명의 뜻이 맞는지는 5번의 agent와 읽는 사람이 봅니다.

함수 단위로 나누는 것은 C, Python, shell file입니다. 다른 언어의 file은 바뀐 줄을 file마다 하나로 묶어 보여 줍니다.

## 필요한 것

Python 3와 git은 꼭 있어야 합니다. Python은 3.12에서만 시험했습니다. 나머지는 없어도 page가 만들어집니다.

| 도구 | 쓰는 곳 | 없으면 |
|---|---|---|
| Pygments | code의 syntax highlight | highlight 없이 그립니다 |
| Playwright의 chrome-headless-shell (Linux) | page의 screenshot을 찍고, 좁은 화면에서 넘치는지 점검 | "render 점검 안 함"을 찍고 이 점검만 건너뜁니다 |
| Pillow | 첫 함수 screenshot을 알맞게 자르기 | 자르지 않은 긴 그림이 남습니다 |
| [`prose:readable` skill](https://github.com/Daejun/readable-prose) | 글 다듬기 | `SKILL.md`의 글 규칙만으로 다듬습니다 |

chrome-headless-shell은 `npx playwright install chromium`으로 받습니다. script는 `~/.cache/ms-playwright` 아래에서 찾습니다.

## 들어 있는 것

아래 경로는 `plugins/diff-review-page/skills/diff-review-page/` 기준입니다.

| file | 하는 일 |
|---|---|
| `SKILL.md` | 만드는 순서, 글 쓰는 법, page 구성 |
| `references/notes-schema.md` | `notes.json`의 칸과 규칙, 채운 예 |
| `references/refute-prompt.md` | 반박 agent에게 주는 prompt |
| `scripts/dr_extract.py` | commit 범위를 함수 단위로 나누고 `notes.json`의 뼈대를 만듦 |
| `scripts/dr_check.py` | 글의 `파일:줄`, 인용, 수를 git과 출처 file에서 대조 |
| `scripts/dr_render.py` | HTML page를 그림 |
| `scripts/dr_pagecheck.py` | 그린 page의 code가 git과 같은지 대조 |
| `scripts/dr_shots.py` | screenshot을 찍고 좁은 화면에서 넘치는지 점검 |
| `scripts/dr_selftest.py` | script 전체의 자체 시험 |
| `scripts/dr_common.py` | script들이 함께 쓰는 code |
| `assets/` | page의 CSS와 JavaScript |

script를 고친 뒤에는 `python3 -I scripts/dr_selftest.py`를 돌립니다.

## License

MIT입니다. 다만 `examples/`의 page와 그림에 들어 있는 Linux kernel code는 GPL-2.0입니다. 자세한 것은 [`examples/README.md`](examples/README.md)에 있습니다.
