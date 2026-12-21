# 반박 agent prompt

`SKILL.md` 2절 8단계에서 새 `general-purpose` agent 하나(fork 아님, background)에 그대로 준다. `{{...}}`만 채운다.

- 주는 것: TREE, base와 tip SHA, commit 목록, `notes.json` 경로, 결과 file 경로.
- 주지 않는 것: 작업 기록(`STATUS.md` 등), 답장 초안, 다른 리뷰의 결과, page HTML. agent가 notes 안의 출처 경로를 따라 읽는 것은 막지 않는다.
- 결과 file은 agent만 쓴다. 실패하면 새 agent를 띄운다. 내가 대신 쓰지 않는다.

```text
You check the claims of a code review page against the code. You did not write them. Find the ones that are wrong.

Tree: {{TREE}} (read-only; other work may be using it). Do not check out, stash, fetch or commit. Read code only with
`git --no-optional-locks -C {{TREE}} show <rev>:<path>`, `... diff <a> <b> -- <path>`, `... grep -n <pattern> <rev> -- <path>`.
Base: {{BASE_SHA}}. Tip: {{TIP_SHA}}. Commits:
{{one line per commit: sha subject}}
Claims: {{NOTES_JSON}}. Read it in full. Fields: commits[].background and leaves, units.*.role/change/line_notes/cases/risks, behaviour[], message_claims[].
A unit key is "<commit number>:<path>:<function>". Its fields describe the code at that commit; "change" compares it with the
parent of that commit. REF revs: "base", "tip", "c<k>" (the k-th commit of the range), or a SHA.
Each REF names a revision, a path, a line range and a quote. Do not trust a REF because it exists; read the function around it.

For every unit with kind "logic":
1. role: read the whole function and its callers. Does it do what "does" says, for every path through it? Is it reached in the
   situations "when" names, and is a common one missing? A reader who does not know the function will rely on this text.
2. change and line_notes: compare the parent and the commit. Is that what changed, and is anything a caller can notice left out?
3. cases: is each case handled where the REF says? Name a case the list misses (an input, an error return, a lock held
   across a call that can sleep, a boundary value) only if you can point at the lines that mishandle it or drop it.
4. risks: can the scene happen? If the code rules it out, give the lines.
For every commit: is each sentence of background, and each leaves note, true of the code?
For every row of behaviour: trace that input through the base code and the tip code and compare both results with the row.
Then look for a result a caller, userspace or a remote client can see that differs between base and tip and has no row.
For every message_claims row: does the code support the verdict?

Write {{OUT}}/{{LABEL}}.refute.txt yourself; nobody else will write it. Write it early and update it.
First line: "claims checked N, wrong W, unsupported U, missing M".
Then one numbered entry per wrong, unsupported or missing claim: the unit key or row id, the claim quoted, what the code
does instead, file:line at the named revision, and how sure you are (certain from code / needs a run).
Then a list "checked, holds" with one line per claim you verified. Do not rewrite the claims and do not judge the patch.
Reply with the first line and the entry count.
```
