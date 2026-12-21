#!/usr/bin/env python3
"""Self-test of the diff-review-page scripts on a small git repository in a temporary directory.

usage: dr_selftest.py

The repository has one C file and two commits on a base: commit 1 moves part
of add() into a new function clamp() (with a comment block attached) and adds a
struct field; commit 2 renames old_name() to new_name() and adds a function.
It checks:
  - unit names, the attached comment, the renamed function as one unit,
    and +/- sums equal to git diff --numstat;
  - a filled notes file passes dr_check with 0 defects and renders;
  - the page shows roles, line notes, the call tree, callers, and code before risks;
  - a page with one altered or one missing code line fails dr_pagecheck;
  - broken notes each give a defect: a line number past the file, a quote that is
    not on the lines, an empty role or background, a note on a line that is not
    there, and notes written before the code changed (stale);
  - the text rules catch hanja, circled numbers, superscripts, TL;DR, two spaces
    after an English sentence end, and a transliterated term;
  - every code colour token reaches 4.5:1 on every code background (WCAG).
The directory is under /dev/shm when that exists. Removes only the directory it made. Exit 1 on any failure.
"""
import copy
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dr_common as C  # noqa: E402
import dr_check  # noqa: E402

BASE_C = """#include <stdio.h>

struct foo {
\tint a;
};

/*
 * Add two numbers and clamp the sum at zero.
 */
static int
add(int a, int b)
{
\tint s;

\ts = a + b;
\tif (s < 0) {
\t\tprintf("clamped %d to zero\\n", s);
\t\ts = 0;
\t}
\tprintf("sum %d\\n", s);
\treturn s;
}

static int old_name(int x)
{
\tint y = x * 2;

\treturn y;
}

int main(void)
{
\treturn add(1, 2) + old_name(3);
}
"""

C1_C = """#include <stdio.h>

struct foo {
\tint a;
\tint b;
};

/*
 * Add two numbers and clamp the sum at zero.
 */
static int
add(int a, int b)
{
\tint s;

\ts = clamp(a + b);
\tprintf("sum %d\\n", s);
\treturn s;
}

static int old_name(int x)
{
\tint y = x * 2;

\treturn y;
}

int main(void)
{
\treturn add(1, 2) + old_name(3);
}

/*
 * Clamp a sum at zero.
 */
static int
clamp(int s)
{
\tif (s < 0) {
\t\tprintf("clamped %d to zero\\n", s);
\t\ts = 0;
\t}
\treturn s;
}
"""

C2_C = C1_C.replace("static int old_name(int x)\n{\n\tint y = x * 2;\n",
                    "static int new_name(int x)\n{\n\tint y = x * 3;\n") \
           .replace("old_name(3)", "new_name(3)") \
           .replace("int main(void)", "/*\n * Twice a number.\n */\nstatic int twice(int x)\n{\n\treturn 2 * x;\n}\n\n"
                    "int main(void)")

C3_C = C2_C.replace("\treturn 2 * x;", "\treturn x + x;")

FAIL = []


def ok(cond, msg):
    print("%s %s" % ("PASS" if cond else "FAIL", msg))
    if not cond:
        FAIL.append(msg)


def git(d, *a):
    return subprocess.run(["git", "-C", d] + list(a), check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE).stdout.decode().strip()


def commit(d, text, msg):
    with open(os.path.join(d, "foo.c"), "w") as fh:
        fh.write(text)
    git(d, "add", "foo.c")
    git(d, "commit", "-q", "-m", msg)
    return git(d, "rev-parse", "HEAD")


def first_line(git_, rev, path, rng):
    lines = C.lines_of(git_.show(rev, path))
    for i in range(rng[0], rng[1] + 1):
        if lines[i - 1].strip():
            return i, lines[i - 1].strip()
    return rng[0], lines[rng[0] - 1].strip()


def filled_notes(ex):
    g = ex["git"]
    notes = {"schema": 1, "kind": "own", "title": "시험 page", "short_title": "selftest diff 리뷰",
             "tree": ex["tree"], "base": ex["base"], "tip": ex["tip"], "base_name": "base", "tip_name": "HEAD",
             "label": "t", "tool": "selftest", "model": "-", "sources": [],
             "verdict": {"what": "`clamp()`를 나누고 이름을 바꾼다.", "concern": "찾지 못함.", "next": "없음."},
             "behaviour": [], "message_claims": [], "questions": [], "not_covered": [], "orphaned": {},
             "commits": [{"sha": c["sha"], "summary": "요약.", "background": "배경 설명.", "order": c["units"],
                          "leaves": [{"name": "printf", "note": "글자를 찍는다."}] if c["idx"] == 1 else []}
                         for c in ex["commits"]],
             "units": {}}
    for k, u in ex["units"].items():
        nu = C.empty_unit(u)
        nu.update({"role": {"short": "짧은 설명", "does": "하는 일 설명.", "when": "언제 설명."},
                   "change": "바뀐 것 설명.", "why": "왜 설명.",
                   "why_source": {"type": "commit-msg", "commit": u["commit"][:12],
                                  "quote": g.message(u["commit"]).split("\n")[0]}})
        notes["units"][k] = nu
    ln, q = first_line(g, ex["base"], "foo.c", [9, 12])
    notes["behaviour"] = [{"id": "B1", "input": "음수 합", "base": "0", "new": "0", "commit": ex["tip"][:12], "certainty": "code",
                           "base_evidence": [{"rev": "base", "path": "foo.c", "lines": str(ln), "quote": q}],
                           "new_evidence": [], "units": [], "note": ""}]
    notes["units"]["1:foo.c:add"]["line_notes"] = [{"line": "s = clamp(a + b);", "note": "여기서 부른다."}]
    return notes


def check_with(path, notes):
    C.save_json(path, notes)
    ck, res = dr_check.run_check(path)
    return res


def contrast_test():
    css = open(os.path.join(HERE, "..", "assets", "page.css"), encoding="utf-8").read()
    root = css[css.index(":root"):css.index("}", css.index(":root"))]
    tok = dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", root))

    def lum(h):
        rgb = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    def ratio(a, b):
        la, lb = sorted((lum(a), lum(b)), reverse=True)
        return (la + 0.05) / (lb + 0.05)

    fgs = ["code-fg", "moved-fg", "moved", "muted", "syn-kw", "syn-type", "syn-str", "syn-num", "syn-com",
           "syn-fn", "syn-pp"]
    bgs = ["surface", "add-bg", "del-bg", "add-word", "del-word", "fold-bg", "change-bg", "band"]
    pairs = [(f, b) for f in fgs for b in bgs if not (f in ("muted", "moved", "moved-fg") and b.endswith("-word"))] + [("good", "add-bg"), ("bad", "del-bg"), ("good", "surface"),
                                                   ("bad", "surface"), ("accent", "accent-soft"),
                                                   ("accent", "add-bg"), ("accent", "del-bg"), ("wait", "wait-soft"), ("fg", "note-bg"), ("nav-link", "nav")]
    worst = min(((ratio(tok[f], tok[b]), f, b) for f, b in pairs))
    ok(worst[0] >= 4.5, "대비: 가장 낮은 값 %.2f (%s on %s), 기준 4.5" % worst)


def main():
    d = tempfile.mkdtemp(prefix="drp-", dir="/dev/shm" if os.path.isdir("/dev/shm") else None)
    try:
        repo = os.path.join(d, "repo")
        out = os.path.join(d, "out")
        os.makedirs(repo)
        git(repo, "init", "-q")
        git(repo, "config", "user.email", "t@example.invalid")
        git(repo, "config", "user.name", "selftest")
        git(repo, "config", "commit.gpgsign", "false")
        base = commit(repo, BASE_C, "base")
        commit(repo, C1_C, "foo: move the clamp out of add()")
        t2 = commit(repo, C2_C, "foo: rename old_name() to new_name() and add twice()")

        ex = C.extract(repo, base, t2)
        names = sorted(ex["units"])
        print("units:", ", ".join(names))
        ok(not ex["problems"], "+/- 합이 numstat과 같다 %s" % [c["numstat"] for c in ex["commits"]])
        ok("1:foo.c:clamp" in ex["units"] and ex["units"]["1:foo.c:clamp"]["kind"] == "new", "새 함수 clamp가 unit 하나")
        cl = ex["units"].get("1:foo.c:clamp", {"rows": []})
        ok(any(r[3].startswith("/*") for r in cl["rows"]), "붙은 주석이 clamp unit에 든다")
        ok(cl.get("moved_in", 0) > 0, "clamp에 옮겨 온 줄이 있다 (%d)" % cl.get("moved_in", 0))
        ok("1:foo.c:struct foo" in ex["units"] and ex["units"]["1:foo.c:struct foo"]["kind"] == "type",
           "struct field 추가가 type unit")
        rn = ex["units"].get("2:foo.c:new_name")
        ok(rn is not None and rn["kind"] == "renamed" and rn["old_name"] == "old_name",
           "이름 바뀐 함수가 한 unit (old_name -> new_name)")
        ok("2:foo.c:old_name" not in ex["units"], "옛 이름 unit이 따로 없다")
        tw = ex["units"].get("2:foo.c:twice")
        ok(tw is not None and any(r[3].startswith(" * Twice") for r in tw["rows"]), "새 함수 twice에 주석이 붙는다")
        ok(not any(k.endswith("(file scope)") for k in ex["units"]), "file scope unit이 남지 않는다 (빈 줄도 함수에 붙음)")

        os.makedirs(out)
        npath = os.path.join(out, "t.notes.json")
        good = filled_notes(ex)
        C.save_json(os.path.join(out, "t.units.json"), {"paths": [], "squash": False})
        res = check_with(npath, good)
        ok(not res.defects, "채운 notes는 결함 0 (%s)" % res.defects[:3])
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "dr_render.py"), npath],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        page = os.path.join(out, "t.html")
        ok(r.returncode == 0 and os.path.exists(page), "render가 page를 쓴다")
        if os.path.exists(page):
            txt = open(page, encoding="utf-8").read()
            ok("{{" not in txt and 'id="L1-foo-c-' in txt and "data-overflow" not in txt[:200],
               "page에 줄 anchor가 있고 template 자리 표시가 없다")
            body = txt[txt.index("<main"):]
            ok("하는 일 설명." in body and "언제 설명." in body and "짧은 설명" in body, "함수마다 하는 일과 언제가 보인다")
            ok("여기서 부른다." in body, "줄 밑 메모가 보인다")
            ok(re.search(r'<div class="t add"[^>]*>.{0,40}<a class="fn" href="#u-1-foo-c-clamp">clamp\(\)</a>', body),
               "호출 순서에 새로 생긴 add() -> clamp()가 보인다")
            ok("부르는 곳 1" in body and 'data-ref="' in body, "새 함수 옆에 부르는 곳의 code가 보인다")
            ok(body.index('class="code"') < body.index('id="review"'), "code가 위험과 물음보다 앞에 있다")
            nav = txt[txt.index("<nav>"):txt.index("</nav>")]
            ok(re.findall(r'href="([^"]+)"', nav) == ["#top", "#c1", "#c2"], "머리 줄에는 바뀐 함수와 commit link만 있다")
            r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "dr_pagecheck.py"), page],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            ok(r.returncode == 0, "dr_pagecheck: page의 code 줄과 발췌가 git과 같다 (%s)"
               % r.stdout.decode().strip().split("\n")[-1])
            broken = os.path.join(out, "broken.html")
            for what, fn in (("줄 하나를 고친", lambda x: x.replace("sum %d", "sun %d")),
                             ("바뀐 줄 하나를 뺀", lambda x: re.sub(r'<div class="r one"><span class="n add".*?</div>', "", x, count=1))):
                with open(broken, "w", encoding="utf-8") as fh:
                    fh.write(fn(txt))
                r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "dr_pagecheck.py"), broken],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                ok(r.returncode == 1, "dr_pagecheck: %s page는 걸린다" % what)

        bad = copy.deepcopy(good)
        k = "1:foo.c:add"
        bad["behaviour"][0]["base_evidence"][0]["lines"] = "9999"
        res = check_with(npath, bad)
        ok(any("file 밖" in x for x in res.defects), "반대 시험 1: 없는 줄 번호가 결함")

        bad = copy.deepcopy(good)
        bad["behaviour"][0]["base_evidence"][0]["quote"] = "this text is not there"
        res = check_with(npath, bad)
        ok(any("인용" in x for x in res.defects), "반대 시험 2: 줄에 없는 인용이 결함")

        bad = copy.deepcopy(good)
        bad["units"][k]["role"]["does"] = ""
        bad["units"][k]["line_notes"][0]["line"] = "s = nothing();"
        bad["commits"][0]["background"] = ""
        res = check_with(npath, bad)
        ok(any("role.does 가 비었" in x for x in res.defects), "반대 시험 3: 하는 일이 빈 함수가 결함")
        ok(any("line_notes" in x for x in res.defects), "반대 시험 3: 없는 줄에 붙은 메모가 결함")
        ok(any("background" in x for x in res.defects), "반대 시험 3: 배경이 빈 commit이 결함")

        C.save_json(npath, good)
        git(repo, "commit", "-q", "--amend", "-m", "x") if False else None
        with open(os.path.join(repo, "foo.c"), "w") as fh:
            fh.write(C3_C)
        git(repo, "commit", "-q", "-a", "--amend", "--no-edit")
        t3 = git(repo, "rev-parse", "HEAD")
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "dr_extract.py"), "--tree", repo, "--base", base,
                            "--tip", t3, "--out", out, "--label", "t", "--kind", "own"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        ok(r.returncode == 0 and b"stale" in r.stdout, "dr_extract가 바뀐 unit을 stale로 표시한다")
        ck, res = dr_check.run_check(npath)
        ok(any("2:foo.c:twice" in x and "바뀌었" in x for x in res.defects), "반대 시험 4: notes 뒤에 code가 바뀌면 결함 (stale)")
        ok(not any("2:foo.c:new_name" in x and "바뀌었" in x for x in res.defects), "바뀌지 않은 unit은 stale이 아니다")

        samples = {"한자": "판정은 \u78ba\u5b9a이다", "원문자": "단계 \u2460 먼저", "위첨자/아래첨자": "10\u00b2 번",
                   "TL;DR": "TL" + ";DR 이렇다", "문장 끝 뒤 두 칸": "It holds." + " " * 2 + "Then it fails.",
                   "음차어": "아이" + "노드를 잠근다"}
        for name, text in samples.items():
            ok(any(h[0] == name for h in C.rule_hits(text)), "글 규칙: %s 를 잡는다" % name)
        ok(not C.rule_hits("존재하는 extent는 inode에 있다. It holds. Then"), "글 규칙: 존재, 한 칸은 잡지 않는다")
        contrast_test()
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("\n%s: 실패 %d" % ("selftest", len(FAIL)))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
