#!/usr/bin/env python3
"""Build the diff review page from git and a notes file.

usage: dr_render.py OUT/LABEL.notes.json [--draft] [-o OUT/LABEL.html] [--src FILE_OR_DIR...]

dr_check runs first; with a defect nothing is written, unless --draft, which
writes the page with a "점검 미통과" band at the top.

The page shows the code first: a map per commit (background, changed functions
with their role, call tree before and after), then every function with the old
and the new code side by side, then risks, behaviour and questions. All code,
the call trees and the callers come from git (git show / diff / grep of the
recorded SHAs); only the prose comes from the notes. CSS and JS are inlined and
there are no remote resources.
"""
import argparse
import datetime
import difflib
import os
import re
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dr_common as C  # noqa: E402
import dr_check  # noqa: E402

try:
    from pygments import lex
    from pygments.lexers import get_lexer_for_filename
    from pygments.token import Comment, Keyword, Name, Number, String
    from pygments.util import ClassNotFound
    HAVE_PYGMENTS = True
except ImportError:  # pragma: no cover
    HAVE_PYGMENTS = False

esc = C.esc
KIND_TAG = {"new": ("새", "new"), "removed": ("지움", "gone"), "renamed": ("이름 바뀜", ""), "binary": ("binary", "")}
CASE_CHIP = {"unverified": ("확인 못 함", "wait"), "broken": ("깨짐", "bad")}
SEV_CHIP = {"high": ("높음", "bad"), "mid": ("중간", "wait"), "low": ("낮음", "todo")}
CERT_CHIP = {"code": ("code로 확정", "good"), "run": ("실행으로 확인", "good"), "open": ("확정 못 함", "wait")}
CLAIM_CHIP = {"holds": ("맞음", "good"), "differs": ("다름", "bad"), "unverified": ("확인 못 함", "wait"),
              "needs-run": ("측정 필요", "wait"), "placeholder": ("자리표시자", "todo")}
FOLD_MIN = 9          # fold a run of unchanged lines when this many would be hidden
CTX = 8               # unchanged lines shown around a change
MAX_CALLERS = 5       # callers shown next to a new function
MECH_FOLD = 40        # a mechanical unit with more changed lines starts folded


def chip(text, cls="todo"):
    return '<span class="chip %s">%s</span>' % (cls, esc(text))


# ---------------------------------------------------------------- highlight

def tok_class(tt):
    if tt in Comment.Preproc or tt in Comment.PreprocFile:
        return "s-pp"
    if tt in Comment:
        return "s-com"
    if tt in Keyword.Type:
        return "s-ty"
    if tt in Keyword:
        return "s-kw"
    if tt in Name.Function:
        return "s-fn"
    if tt in Name.Builtin:
        return "s-ty"
    if tt in String:
        return "s-str"
    if tt in Number:
        return "s-num"
    return ""


class Highlighter:
    def __init__(self, git):
        self.git = git
        self.cache = {}

    def lines(self, rev, path):
        """Per-line token lists [(class, text)] of path at rev."""
        key = (rev, path)
        if key in self.cache:
            return self.cache[key]
        text = self.git.show(rev, path)
        plain = C.lines_of(text)
        out = [[("", l)] for l in plain]
        if HAVE_PYGMENTS and text:
            try:
                lexer = get_lexer_for_filename(path, stripnl=False, stripall=False, ensurenl=False)
                cur = [[]]
                for tt, val in lex(text, lexer):
                    cls = tok_class(tt)
                    parts = val.split("\n")
                    for i, part in enumerate(parts):
                        if i:
                            cur.append([])
                        if part:
                            cur[-1].append((cls, part))
                if len(cur) >= len(plain) and all("".join(t for _, t in cur[i]) == plain[i] for i in range(len(plain))):
                    out = cur[:len(plain)]
            except ClassNotFound:
                pass
        self.cache[key] = out
        return out


def render_tokens(tokens, ranges=()):
    """HTML of one line from tokens, with char ranges wrapped in <span class="w">."""
    if not ranges:
        return "".join('<span class="%s">%s</span>' % (c, esc(t)) if c else esc(t) for c, t in tokens)
    marks = set()
    for a, b in ranges:
        marks.update(range(a, b))
    out = []
    pos = 0
    for c, t in tokens:
        i = 0
        while i < len(t):
            w = (pos + i) in marks
            j = i
            while j < len(t) and ((pos + j) in marks) == w:
                j += 1
            seg = esc(t[i:j])
            if c:
                seg = '<span class="%s">%s</span>' % (c, seg)
            if w:
                seg = '<span class="w">%s</span>' % seg
            out.append(seg)
            i = j
        pos += len(t)
    return "".join(out)


WORD_RE = re.compile(r"\w+|\s+|[^\w\s]")


def _tokens(text):
    toks, pos = [], []
    for m in WORD_RE.finditer(text):
        toks.append(m.group(0))
        pos.append(m.start())
    pos.append(len(text))
    return toks, pos


def word_ranges(rows):
    """Changed char ranges of paired -/+ rows in each change block: {row index: [(a, b)]}.

    The k-th removed row pairs with the k-th added row; a pair whose word-level
    similarity is below 0.5 is left unmarked.
    """
    out = {}
    i = 0
    n = len(rows)
    while i < n:
        if rows[i][0] != "-":
            i += 1
            continue
        j = i
        while j < n and rows[j][0] == "-":
            j += 1
        k = j
        while k < n and rows[k][0] == "+":
            k += 1
        for d, a in zip(range(i, j), range(j, k)):
            if rows[d][4] or rows[a][4]:
                continue
            ta, pa = _tokens(rows[d][3])
            tb, pb = _tokens(rows[a][3])
            sm = difflib.SequenceMatcher(None, ta, tb, autojunk=False)
            if sm.ratio() < 0.5:
                continue
            rd, ra = [], []
            for op, a1, a2, b1, b2 in sm.get_opcodes():
                if op == "equal":
                    continue
                if a2 > a1:
                    rd.append((pa[a1], pa[a2]))
                if b2 > b1:
                    ra.append((pb[b1], pb[b2]))
            if rd:
                out[d] = rd
            if ra:
                out[a] = ra
        i = max(k, i + 1)
    return out


# ---------------------------------------------------------------- calls (from git)

FUNC_KINDS = ("new", "modified", "removed", "renamed")


def code_only(text, path):
    """Text with comments blanked, line numbers kept."""
    if path.endswith((".py", ".sh")):
        return re.sub(r"(?m)(^|\s)#.*$", r"\1", text or "")
    t = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), text or "", flags=re.S)
    return re.sub(r"//[^\n]*", "", t)


class Calls:
    """Who calls what at a revision, looked up with git show and git grep."""

    def __init__(self, git, files):
        self.git = git
        dirs = {"/".join(f.split("/")[:-1][:2]) or "." for f in files}
        self.dirs = sorted(d for d in dirs if not any(d != e and d.startswith(e + "/") for e in dirs))
        self._outline, self._code, self._grep = {}, {}, {}

    def outline(self, rev, path):
        k = (rev, path)
        if k not in self._outline:
            items = C.outline(self.git.show(rev, path), path)
            self._outline[k] = (items, [x["start"] for x in items])
        return self._outline[k]

    def code(self, rev, path):
        k = (rev, path)
        if k not in self._code:
            self._code[k] = code_only(self.git.show(rev, path), path).split("\n")
        return self._code[k]

    def body(self, rev, path, name):
        t = code_only(C.item_text(self.git, rev, path, name), path)
        if path.endswith((".py", ".sh")):
            return t.split("\n", 1)[1] if "\n" in t else ""
        return t[t.index("{"):] if "{" in t else ""

    def callees(self, rev, path, name, wanted):
        """The wanted functions that name calls, in source order."""
        out = []
        for m in re.finditer(r"\b(\w+)\s*\(", self.body(rev, path, name)):
            if m.group(1) in wanted and m.group(1) != name and m.group(1) not in out:
                out.append(m.group(1))
        return out

    def uses(self, rev, name):
        """(calls, stored): [(path, line, enclosing function)] and [(path, line, text)] under self.dirs."""
        k = (rev, name)
        if k in self._grep:
            return self._grep[k]
        calls, stored = [], []
        if re.fullmatch(r"\w+", name):
            for l in self.git.run("grep", "-nwI", name, rev, "--", *self.dirs, ok=(0, 1)).splitlines():
                _, path, ln, _ = l.split(":", 3)
                ln = int(ln)
                code = self.code(rev, path)[ln - 1]
                items, starts = self.outline(rev, path)
                it = C.find_item(items, starts, ln)
                fn = it["name"] if it else None
                if fn and fn != name and re.search(r"\b%s\s*\(" % name, code):
                    calls.append((path, ln, fn))
                elif re.search(r"(=\s*|,\s*|&)%s\s*[,;)}]" % name, code):
                    stored.append((path, ln, code.strip()))
        self._grep[k] = (calls, stored)
        return self._grep[k]


# ---------------------------------------------------------------- page

class Page:
    def __init__(self, notes_path, ck, res, draft):
        self.notes_path = os.path.abspath(notes_path)
        self.out_dir = os.path.dirname(self.notes_path)
        self.label = os.path.basename(self.notes_path)[: -len(".notes.json")]
        self.ck = ck
        self.res = res
        self.n = ck.notes
        self.ex = ck.ex
        self.git = ck.git
        self.hl = Highlighter(self.git)
        self.draft = draft
        self.ids = set()
        self.ujson = ck.ujson
        self.prev = self.ujson.get("prev")
        self.prev_units = self.ujson.get("units", {})
        self.calls = Calls(self.git, [f for c in self.ex["commits"] for f in c["files"]])
        self.nc = {c.get("sha"): c for c in self.n.get("commits", [])}
        self.key_of = {}
        for k, u in self.ex["units"].items():
            self.key_of.setdefault((u["commit_idx"], u["name"]), k)
            if u.get("old_name"):
                self.key_of.setdefault((u["commit_idx"], u["old_name"]), k)

    # -- anchors and links
    def anchor(self, sha, path, line):
        """Id of the row that shows path:line as it is at sha, if the page has one."""
        here = self.git.show(sha, path) if sha else None
        if here is None:
            return None
        for c in reversed(self.ex["commits"]):
            info = self.ex["files"].get((c["idx"], path))
            for side, text in (("L", info["new_text"]), ("O", info["old_text"])) if info else ():
                aid = "%s%d-%s-%d" % (side, c["idx"], C.slug(path), line)
                if text == here and aid in self.ids:
                    return aid
        return None

    def text(self, s, sha=None):
        sha = sha or self.n["tip"]
        return C.inline(s or "", lambda path, line: self.anchor(sha, path, line))

    def ref(self, ref):
        """path:lines of a REF, linked to the diff when the page shows that line."""
        sha = self.ck.rev(ref.get("rev"))
        rng = C.parse_lines(ref.get("lines"))
        aid = self.anchor(sha, ref.get("path", ""), rng[0]) if rng else None
        t = '<span class="mono">%s:%s</span>' % (esc(ref.get("path")), esc(ref.get("lines")))
        old = "" if sha != self.n["base"] else " (base)"
        return ('<a href="#%s">%s</a>' % (aid, t) if aid else t) + old

    def uid(self, key):
        return "u-" + C.slug(key)

    def title(self, u):
        if u["kind"] == "file-scope":
            return "함수 밖 (%s)" % os.path.basename(u["path"])
        if u["kind"] == "binary":
            return u["path"]
        return u["name"] + ("()" if u["kind"] in FUNC_KINDS else "")

    def fn(self, idx, name, shown=None):
        """Function name, linked when the commit changes it."""
        k = self.key_of.get((idx, name))
        lab = esc((shown or name) + ("" if re.search(r"[\s(]", name) else "()"))
        if k:
            return '<a class="fn" href="#%s">%s</a>' % (self.uid(k), esc(self.title(self.ex["units"][k])) if not shown else lab)
        return '<span class="fn">%s</span>' % lab

    def unit_link(self, key):
        u = self.ex["units"].get(key)
        if not u:
            return esc(key)
        many = "%d/%d " % (u["commit_idx"], len(self.ex["commits"])) if len(self.ex["commits"]) > 1 else ""
        return '%s<a class="fn" href="#%s">%s</a>' % (many, self.uid(key), esc(self.title(u)))

    def order(self, c):
        o = [k for k in self.nc.get(c["sha"], {}).get("order", []) if k in c["units"]]
        return o + [k for k in c["units"] if k not in o]

    def role(self, key):
        return self.n["units"].get(key, {}).get("role") or {}

    # -- map: files, roles, call tree
    @staticmethod
    def comment_only(u):
        if not u["path"].endswith((".c", ".h")):
            return False
        ch = [r[3] for r in u["rows"] if r[0] != " "]
        return bool(ch) and all(re.match(r"\s*(/?\*|$)", t) for t in ch)

    def file_table(self, c):
        out = []
        for path in c["files"]:
            lis = []
            for k in c["units"]:
                u = self.ex["units"][k]
                if u["path"] != path:
                    continue
                tag, cls = KIND_TAG.get(u["kind"], ("", ""))
                if not tag and self.comment_only(u):
                    tag = "주석만"
                if not tag and self.n["units"].get(k, {}).get("kind") == "mechanical":
                    tag = "기계적"
                lis.append('<li><span><a class="fn" href="#%s">%s</a>%s</span><span><b>+%d</b> <s>-%d</s></span>'
                           '<span class="role">%s</span></li>'
                           % (self.uid(k), esc(self.title(u)), '<em class="%s">%s</em>' % (cls, tag) if tag else "",
                              u["plus"], u["minus"], self.text(self.role(k).get("short"))))
            out.append('<div class="file">%s</div><ul>%s</ul>' % (esc(path), "".join(lis)))
        return "".join(out)

    def edges(self, c, side):
        """{unit name: [callee names]} of the functions this commit changes, on one side."""
        us = [self.ex["units"][k] for k in self.order(c)]
        us = [u for u in us if u["kind"] in FUNC_KINDS and u["kind"] != ("new" if side == "old" else "removed")]
        new_of = {(u.get("old_name") or u["name"]) if side == "old" else u["name"]: u["name"] for u in us}
        leaves = [x["name"] for x in self.nc.get(c["sha"], {}).get("leaves", [])]
        rev = c["parent"] if side == "old" else c["sha"]
        out = {}
        for here, name in new_of.items():
            u = self.ex["units"][self.key_of[(c["idx"], name)]]
            path = (u.get("old_path") or u["path"]) if side == "old" else u["path"]
            out[name] = [new_of.get(x, x) for x in self.calls.callees(rev, path, here, set(new_of) | set(leaves))]
        return out, {v: k for k, v in new_of.items()}

    def tree(self, c, side):
        (mine, shown_as), (other, _) = self.edges(c, side), self.edges(c, "new" if side == "old" else "old")
        called = {x for v in mine.values() for x in v}
        lines, seen = [], set()

        def walk(n, depth, mark):
            kids = mine.get(n, [])
            again = n in seen and kids
            lines.append('<div class="t %s" style="padding-left:%dch">%s%s%s</div>' % (
                mark, 1 + 2 * depth, "<i>└ </i>" if depth else "", self.fn(c["idx"], n, shown_as.get(n, n)),
                " <i>(위와 같음)</i>" if again else ""))
            if again:
                return
            seen.add(n)
            for k in kids:
                walk(k, depth + 1, "" if k in other.get(n, []) else "del" if side == "old" else "add")
        roots = [n for n in mine if n not in called]
        for n in roots + [n for n in mine if n in called]:
            if n not in seen and (n in roots or mine[n]):
                walk(n, 0, "")
        return "".join(lines), any(mine.values()), mine

    def call_box(self, c):
        (old, has_old, eo), (new, has_new, en) = self.tree(c, "old"), self.tree(c, "new")
        if not has_old and not has_new:
            return ""
        if eo == en:
            return '<div class="ba one"><div><h4>부르는 순서 (바뀌지 않음)</h4>%s</div></div>' % new
        return ('<div class="ba"><div><h4>전: 부르는 순서</h4>%s</div><div><h4>후: 부르는 순서</h4>%s</div></div>' % (old, new))

    def fields(self, c):
        """New struct fields and the functions of this commit that use them."""
        us = [self.ex["units"][k] for k in c["units"]]
        out = []
        for u in us:
            if u["kind"] != "type" or not u["path"].endswith((".c", ".h")):
                continue
            added = code_only("\n".join(r[3] for r in u["rows"] if r[0] == "+"), u["path"])
            for f in re.findall(r"(\w+)(?:\[[^\]]*\])?\s*(?::\s*\d+\s*)?;", added):
                users = [v["name"] for v in us if v["kind"] in ("new", "modified", "renamed")
                         and re.search(r"\b%s\b" % f, self.calls.body(c["sha"], v["path"], v["name"]))]
                if users:
                    out.append('<div class="t"><code>%s</code> <i>읽거나 쓰는 함수:</i> %s</div>'
                               % (esc(f), ", ".join(self.fn(c["idx"], x) for x in users)))
        return '<div class="flds">%s</div>' % "".join(out) if out else ""

    def leaves(self, c):
        ls = self.nc.get(c["sha"], {}).get("leaves", [])
        if not ls:
            return ""
        return '<div class="leaf">바뀌지 않지만 위에 나오는 함수%s</div>' % "".join(
            "<div><code>%s()</code> %s</div>" % (esc(x["name"]), self.text(x["note"])) for x in ls)

    def commit_title(self, c):
        many = "%d/%d " % (c["idx"], len(self.ex["commits"])) if len(self.ex["commits"]) > 1 else ""
        return '%s%s' % (many, esc(c["subject"]))

    def map(self, c, own_title=True):
        t = '<h2><a href="#c%d">%s</a> <b>+%d</b> <s>-%d</s></h2>' % (
            c["idx"], self.commit_title(c), c["numstat"][0], c["numstat"][1]) if own_title else ""
        return '<section class="onemap">%s<p class="bg">%s</p>%s%s%s%s</section>' % (
            t, self.text(self.nc.get(c["sha"], {}).get("background"), c["sha"]), self.file_table(c), self.call_box(c),
            self.fields(c), self.leaves(c))

    # -- code
    def cell(self, u, side, r, words, also_old=False):
        if r is None:
            return '<span class="n nil"></span><span class="s nil"></span>'
        tag, o, n, txt, mv = r
        ln = o if side == "old" else n
        rev, path = (u["parent"], u["old_path"] or u["path"]) if side == "old" else (u["commit"], u["path"])
        toks = self.hl.lines(rev, path)
        toks = toks[ln - 1] if ln and 0 < ln <= len(toks) else [("", txt)]
        if "".join(t for _, t in toks) != txt:
            toks = [("", txt)]
        cls = {"+": "add", "-": "del", " ": "ctx"}[tag] + (" old" if side == "old" else "")
        aid = "%s%d-%s-%s" % ("O" if side == "old" else "L", u["commit_idx"], C.slug(u["path"]), ln)
        ida = "" if aid in self.ids else ' id="%s"' % aid
        self.ids.add(aid)
        return '<span class="n %s"%s>%s</span><span class="s %s%s">%s%s</span>' % (
            cls, ida, ln, cls, " mv" if mv else "", render_tokens(toks, words) or " ",
            '<span class="mvtag">옮김</span>' if mv else "")

    @staticmethod
    def pair_rows(rows):
        """[(old row, new row, old words, new words)], removed and added lines side by side."""
        wr, out, i = word_ranges(rows), [], 0
        while i < len(rows):
            if rows[i][0] == " ":
                out.append((rows[i], rows[i], (), ()))
                i += 1
                continue
            d, a = [], []
            while i < len(rows) and rows[i][0] != " ":
                (d if rows[i][0] == "-" else a).append(i)
                i += 1
            for k in range(max(len(d), len(a))):
                x, y = (d[k] if k < len(d) else None), (a[k] if k < len(a) else None)
                out.append((None if x is None else rows[x], None if y is None else rows[y], wr.get(x, ()), wr.get(y, ())))
        return out

    def line_notes(self, u, key):
        return [(x.get("line", "").strip(), x.get("note", "")) for x in self.n["units"].get(key, {}).get("line_notes", [])]

    def code_split(self, u, notes):
        rows = self.pair_rows(u["rows"])
        same = [a is b for a, b, _, _ in rows]
        changed = [i for i, s in enumerate(same) if not s]
        txt = [(b or a)[3] for a, b, _, _ in rows]
        is_c = u["path"].endswith((".c", ".h"))
        head = -1
        if u["kind"] in FUNC_KINDS or u["kind"] == "type":     # the signature always shows
            head = next((i for i, t in enumerate(txt) if not re.match(r"\s*(/?\*|//)", t) and
                         ("{" in t if is_c else re.match(r"\s*(def|class|async|function|\w+\s*\(\))", t))), -1)
        show = [i <= head or any(abs(i - c) <= CTX for c in changed) for i in range(len(rows))]
        i = 0
        while i < len(rows):          # a gap too short to fold is shown
            j = i
            while j < len(rows) and not show[j]:
                j += 1
            if 0 < j - i < FOLD_MIN:
                show[i:j] = [True] * (j - i)
            i = max(j, i + 1)
        com = set()                   # unchanged comment blocks of 4 or more lines fold on their own
        i = 0
        while is_c and i < len(rows):
            j = i
            if txt[i].strip().startswith("/*"):
                while j < len(rows) - 1 and "*/" not in txt[j]:
                    j += 1
                if j - i >= 3 and all(same[i:j + 1]):
                    com.update(range(i, j + 1))
            i = j + 1
        out, hid, left = [], [], list(notes)

        def line(i):
            a, b, wa, wb = rows[i]
            h = '<div class="r">%s%s</div>' % (self.cell(u, "old", a, wa), self.cell(u, "new", b, wb))
            for x in [x for x in left if x[0] == (b or a)[3].strip()][:1]:
                left.remove(x)
                h += '<div class="lnote%s"><span>%s</span></div>' % ("" if b else " o", self.text(x[1], u["commit"]))
            return h

        def flush():
            if not hid:
                return
            allcom = all(i in com for i in hid)
            if len(hid) >= FOLD_MIN or allcom:
                a, b = (rows[hid[0]][1] or rows[hid[0]][0]), (rows[hid[-1]][1] or rows[hid[-1]][0])
                out.append('<details class="fold"><summary>바뀌지 않은 %s%d줄 펼치기 (%s-%s)</summary>%s</details>' % (
                    "주석 " if allcom else "", len(hid), a[2] or a[1], b[2] or b[1], "".join(line(i) for i in hid)))
            else:
                out.extend(line(i) for i in hid)
            hid.clear()
        last = None
        for i in range(len(rows)):
            if last and same[i] and same[i - 1] and rows[i][0][1] != last[1] + 1:
                flush()
                out.append('<div class="gap">⋯</div>')
            if same[i]:
                last = rows[i][0]
            if show[i] and i not in com:
                flush()
                out.append(line(i))
            else:
                hid.append(i)
        flush()
        return ('<div class="code"><div class="r cap"><span>전 %s</span><span>후 %s</span></div>%s</div>'
                % (C.short(u["parent"]), C.short(u["commit"]), "".join(out)))

    def code_new(self, u, notes):
        """A new function on the left, the code that calls it on the right."""
        left, todo = [], list(notes)
        for r in u["rows"]:
            left.append('<div class="r one">%s</div>' % self.cell(u, "new", r, ()))
            for x in [x for x in todo if x[0] == r[3].strip()][:1]:
                todo.remove(x)
                left.append('<div class="lnote one"><span>%s</span></div>' % self.text(x[1], u["commit"]))
        calls, stored = self.calls.uses(u["commit"], u["name"])
        right = []
        for path, ln, what in calls[:MAX_CALLERS]:
            toks = self.hl.lines(u["commit"], path)
            ls = "".join('<div class="r one%s" data-ref="%s:%s:%d"><span class="n">%d</span><span class="s">%s</span></div>' % (
                " me" if k == ln else "", C.short(u["commit"]), esc(path), k, k, render_tokens(toks[k - 1]) or " ")
                for k in range(max(1, ln - 1), min(len(toks), ln + 1) + 1))
            right.append('<div class="r cap"><span>%s <i>%s:%d</i></span></div>%s'
                         % (self.fn(u["commit_idx"], what), esc(path), ln, ls))
        for path, ln, t in stored[:MAX_CALLERS]:
            right.append('<div class="r cap"><span>function pointer <i>%s:%d</i><br><code>%s</code></span></div>' % (esc(path), ln, esc(t)))
        n = len(calls)
        cap = "부르는 곳 %d%s" % (n, " (앞의 %d곳만)" % MAX_CALLERS if n > MAX_CALLERS else "") if n or not stored else "부르는 곳"
        if not n and not stored:
            cap = "부르는 곳을 찾지 못함 (%s 안)" % ", ".join(self.calls.dirs)
        return ('<div class="pair"><div class="code"><div class="r cap"><span>새 함수 <i>전에는 없었습니다</i></span></div>%s</div>'
                '<div class="code"><div class="r cap top"><span>%s</span></div>%s</div></div>' % ("".join(left), esc(cap), "".join(right)))

    # -- one unit
    def about(self, u, nu):
        role = nu.get("role") or {}
        change = nu.get("mechanical_reason") if nu.get("kind") == "mechanical" else nu.get("change")
        rows = [("하는 일", role.get("does"), ""), ("언제", role.get("when"), ""), ("이번 변경", change, ' class="ch"')]
        return "<dl>%s</dl>" % "".join("<dt>%s</dt><dd><span%s>%s</span></dd>" % (k, cl, self.text(v, u["commit"]))
                                       for k, v, cl in rows if v)

    def called_by(self, u):
        if u["kind"] not in ("modified", "renamed", "removed"):
            return ""
        rev, name = (u["parent"], u.get("old_name") or u["name"]) if u["kind"] == "removed" else (u["commit"], u["name"])
        calls, stored = self.calls.uses(rev, name)
        fs = list(dict.fromkeys(f for _, _, f in calls))
        if fs:
            t = "부르는 곳%s: %s%s" % (" (지우기 전)" if u["kind"] == "removed" else "", ", ".join(self.fn(u["commit_idx"], f) for f in fs[:6]),
                                    " 외 %d" % (len(fs) - 6) if len(fs) > 6 else "")
        elif stored:
            t = "function pointer로 불림: " + ", ".join('<code>%s</code> <span class="mono">%s:%d</span>' % (esc(x), esc(p), n)
                                                      for p, n, x in stored[:2])
        else:
            return ""
        return '<p class="by">%s</p>' % t

    def unit(self, key):
        u, nu = self.ex["units"][key], self.n["units"].get(key, {})
        notes = self.line_notes(u, key)
        if u["kind"] == "binary":
            code = '<p class="by">binary file이라 줄을 보이지 않습니다.</p>'
        elif u["kind"] == "new" and all(r[0] == "+" for r in u["rows"]):
            code = self.code_new(u, notes)
        else:
            code = self.code_split(u, notes)
        if nu.get("kind") == "mechanical" and u["plus"] + u["minus"] > MECH_FOLD:
            code = '<details class="mech"><summary>code 펼치기 (+%d -%d)</summary>%s</details>' % (u["plus"], u["minus"], code)
        tags = []
        tag, cls = KIND_TAG.get(u["kind"], ("", ""))
        if tag:
            tags.append('<em class="%s">%s</em>' % (cls, esc(tag if u["kind"] != "renamed" else "전 이름 %s()" % u["old_name"])))
        pu, pl = self.prev_units.get(key, {}), self.n.get("prev_label") or "앞"
        if self.prev and pu.get("prev") in ("same", "changed", "new-in-this"):
            tags.append("<em>%s</em>" % esc({"same": "%s와 같음" % pl, "changed": "%s에서 바뀜" % pl, "new-in-this": "이번 판에서 생김"}[pu["prev"]]))
        if nu.get("stale") or nu.get("hash") != u["hash"]:
            tags.append('<em class="gone">code가 바뀜</em>')
        rng = u["new_range"] or u["old_range"]
        loc = '<span class="mono loc">%s:%d-%d</span>' % (esc(u["path"]), rng[0], rng[1]) if rng else '<span class="mono loc">%s</span>' % esc(u["path"])
        more = '<button type="button" class="whole">함수 전체</button>' if 'class="fold"' in code else ""
        extra = ""
        if self.prev and pu.get("prev") == "changed":
            extra = self.prev_diff(u, pu, pl)
        return '<article class="unit" id="%s" data-k="%d"><h3><span class="nm">%s</span>%s%s <b>+%d</b> <s>-%d</s>%s</h3>%s%s%s%s</article>' % (
            self.uid(key), u["commit_idx"], esc(self.title(u)), loc, "".join(tags), u["plus"], u["minus"], more,
            self.about(u, nu), self.called_by(u), code, extra)

    def prev_diff(self, u, pu, pl):
        pc = pu.get("prev_commit") or self.prev["prev_tip"]
        cc = u["commit"] if pu.get("paired") else self.n["tip"]
        a, b = (C.item_text(self.git, x, u["path"], u["name"]) or "" for x in (pc, cc))
        rows = []
        for l in list(difflib.unified_diff(a.split("\n"), b.split("\n"), n=3, lineterm=""))[2:]:
            cls = "add" if l.startswith("+") else "del" if l.startswith("-") else "ctx"
            rows.append('<div class="s %s">%s</div>' % (cls, esc(l)))
        base = '<p class="by">base도 바뀌었습니다 (부모 commit의 이 함수가 서로 다릅니다).</p>' if pu.get("base_changed") else ""
        return ('<details class="prev"><summary>%s 대비 바뀐 곳 (%s, 이번 %s)</summary>%s<div class="code">%s</div></details>'
                % (esc(pl), esc(C.short(pc)), esc(C.short(cc)), base, "".join(rows)))

    def commit_section(self, c, with_map):
        msg = c["message"] if c.get("squash") else self.git.message(c["sha"])
        return ('<section class="commit" id="c%d"><h2>%s <b>+%d</b> <s>-%d</s></h2><details class="msgbox"><summary>commit message 원문</summary>'
                '<pre class="plain">%s</pre></details>%s%s</section>' % (
                    c["idx"], self.commit_title(c), c["numstat"][0], c["numstat"][1], esc(msg.rstrip()),
                    self.map(c, False) if with_map else "", "".join(self.unit(k) for k in self.order(c))))

    # -- after the code
    def src_chip(self, src):
        t = (src or {}).get("type")
        if t in (None, "own-choice", "none"):
            return chip({"own-choice": "우리 선택", "none": "설명 없음"}.get(t, "출처 없음"), "wait" if t else "bad")
        if t == "commit-msg":
            return chip("commit message", "acc")
        s = self.ck.source(src.get("source")) or {}
        return chip(", ".join(x for x in (s.get("who"), s.get("date")) if x) or src.get("source", ""), "acc")

    def table(self, heads, rows):
        return '<div class="tbl"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (
            "".join("<th>%s</th>" % h for h in heads), "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % x for x in r) for r in rows))

    def verdict(self):
        v = self.n.get("verdict", {})
        items = [("무엇을 바꾸나", v.get("what")), ("걸리는 곳", v.get("concern")), ("다음", v.get("next"))]
        return '<ul class="verdict">%s%s</ul>' % (
            "".join("<li><strong>%s</strong>: %s</li>" % (a, self.text(b)) for a, b in items if b),
            "".join("<li>%s</li>" % self.text(x) for x in v.get("extra", [])))

    def risks(self):
        rows = []
        for c in self.ex["commits"]:
            for k in self.order(c):
                nu, sha = self.n["units"].get(k, {}), self.ex["units"][k]["commit"]
                for r in nu.get("risks", []):
                    rows.append((chip(*SEV_CHIP.get(r.get("sev"), (r.get("sev"), "todo"))), self.unit_link(k), self.text(r.get("scene"), sha),
                                 self.ref(r["at"]) if r.get("at") else "",
                                 chip(*CERT_CHIP.get(r.get("certainty"), (r.get("certainty"), "todo"))) + (" " + self.src_chip(r["source"]) if r.get("source") else "")))
                for x in nu.get("cases", []):
                    if x.get("status") in CASE_CHIP:
                        rows.append((chip(*CASE_CHIP[x["status"]]), self.unit_link(k), "%s %s" % (self.text(x.get("case"), sha), self.text(x.get("note"), sha)),
                                     self.ref(x["handled_at"]) if x.get("handled_at") else "", ""))
        return "<h3>위험</h3>" + self.table(("크기", "함수", "장면", "자리", "확실성"), rows) if rows else ""

    def behaviour(self):
        rows = []
        for b in self.n.get("behaviour", []):
            run = b.get("run_evidence") or {}
            cert = chip(*CERT_CHIP.get(b.get("certainty"), (b.get("certainty"), "todo")))
            if b.get("certainty") == "run":
                cert += '<br><span class="mono" title="%s">%s</span>' % (esc(run.get("path")), esc(os.path.basename(run.get("path") or "")))
            rows.append((esc(b.get("id", "")), self.text(b.get("input")), self.text(b.get("base"), self.n["base"]), self.text(b.get("new")),
                         " ".join([self.text(b.get("note", ""))] + [self.unit_link(k) for k in b.get("units", [])]), cert))
        return "<h3>동작 변화 (base 대비)</h3>" + self.table(("#", "입력이나 상황", "base", "새 결과", "참고", "확실성"), rows) if rows else ""

    def claims(self):
        rows = []
        for m in self.n.get("message_claims", []):
            if m.get("verdict") != "holds":
                rows.append(("<blockquote>%s</blockquote>" % esc(m.get("quote")), chip(*CLAIM_CHIP.get(m.get("verdict"), (m.get("verdict"), "todo"))),
                             self.text(m.get("note"))))
        n = len(self.n.get("message_claims", []))
        if not n:
            return ""
        done = '<p class="by">code와 대조한 문장 %d개 가운데 %d개는 맞습니다.</p>' % (n, n - len(rows))
        return "<h3>commit message 대조</h3>" + done + (self.table(("문장 (원문)", "판정", "까닭"), rows) if rows else "")

    def questions(self):
        items, asked = [], set()
        for q in self.n.get("questions", []):
            asked.update(q.get("units", []))
            ans = "%s %s" % (self.src_chip(q.get("answer_source")), self.text(q["answer"])) if q.get("answer") else chip("답 없음", "wait")
            items.append("<li><strong>%s</strong> %s %s<br>답: %s</li>" % (
                self.text(q.get("q")), self.text(q.get("why")), " ".join(self.unit_link(k) for k in q.get("units", [])), ans))
        for k, nu in self.n.get("units", {}).items():
            t = (nu.get("why_source") or {}).get("type")
            if t in ("own-choice", "none") and k not in asked:
                items.append("<li>%s: 왜의 출처가 %s입니다. 물음이 아직 없습니다</li>" % (self.unit_link(k), "우리 선택" if t == "own-choice" else "없음"))
        if not items:
            return ""
        return "<h3>%s</h3><ol>%s</ol>" % ("maintainer가 물을 것" if self.n.get("kind") == "own" else "작성자에게 물을 것", "".join(items))

    def whys(self):
        rows = []
        for c in self.ex["commits"]:
            for k in self.order(c):
                nu = self.n["units"].get(k, {})
                if nu.get("why"):
                    s = nu.get("why_source") or {}
                    q = "<blockquote>%s</blockquote>" % esc(s["quote"]) if s.get("quote") else ""
                    rows.append((self.unit_link(k), self.text(nu["why"], self.ex["units"][k]["commit"]), self.src_chip(s) + q))
        return '<details><summary>함수마다 왜 바꿨나와 그 출처 (%d)</summary>%s</details>' % (len(rows), self.table(("함수", "왜", "출처"), rows)) if rows else ""

    def refute_line(self):
        p = os.path.join(self.out_dir, "%s.refute.txt" % self.label)
        if self.n.get("refute_note"):
            return self.n["refute_note"]
        if not os.path.exists(p):
            return "결과 없음"
        with open(p, encoding="utf-8", errors="replace") as fh:
            return "%s, 처리 %d건" % (fh.readline().strip(), len(self.n.get("refute_handling", [])))

    def details(self):
        n, r, det = self.n, self.res, []
        if self.prev:
            det.append('<h4>range-diff (%s %s..%s 대비)</h4><pre class="plain">%s</pre>' % (
                esc(n.get("prev_label") or "앞 판"), esc(C.short(self.prev["prev_base"])), esc(C.short(self.prev["prev_tip"])), esc(self.prev["range_diff"])))
            if self.prev.get("only_in_prev"):
                det.append("<p>앞 판에만 있는 unit: %s</p>" % esc(", ".join(self.prev["only_in_prev"])))
        srcs = "".join('<li>%s %s <span class="mono">%s</span></li>' % (
            esc(s.get("type")), esc(", ".join(x for x in (s.get("who"), s.get("date")) if x)), esc(s.get("path"))) for s in n.get("sources", []))
        if srcs:
            det.append("<h4>출처 file</h4><ul>%s</ul>" % srcs)
        det.append('<h4>dr_check</h4><pre class="plain">%s\n\n결함 %d, 볼 것 %d</pre>' % (esc("\n".join(r.lines).strip()), len(r.defects), len(r.looks)))
        p = os.path.join(self.out_dir, "%s.refute.txt" % self.label)
        if os.path.exists(p):
            with open(p, encoding="utf-8", errors="replace") as fh:
                det.append('<h4>반박 agent 결과</h4><pre class="plain">%s</pre>' % esc(fh.read()))
        if n.get("refute_handling"):
            det.append("<h4>반박 지적을 어떻게 했나</h4><ul>%s</ul>" % "".join("<li>%s</li>" % self.text(x) for x in n["refute_handling"]))
        return "<details><summary>range-diff, 출처, 점검 결과</summary>%s</details>" % "".join(det)

    def footer(self):
        n, foot = self.n, []
        if n.get("workdir"):
            foot.append('판정의 주인: <span class="mono">%s</span>' % esc(os.path.join(n["workdir"], "STATUS.md")))
        cnt = self.res.counts
        foot += ['notes: <span class="mono">%s</span>' % esc(self.notes_path), 'tree <span class="mono">%s</span>' % esc(n["tree"]),
                 'base <span class="mono">%s</span> (%s)' % (esc(n["base"]), esc(n.get("base_name", ""))),
                 'tip <span class="mono">%s</span> (%s)' % (esc(n["tip"]), esc(n.get("tip_name", ""))),
                 "부르는 곳은 %s 안에서 찾음" % esc(", ".join(self.calls.dirs)),
                 "대조: file:line %d개, 인용 %d개, 확정 못 함 %d개" % (cnt["refs"] + cnt["inline_refs"], cnt["quotes"], cnt["open"]),
                 "반박 agent: %s" % esc(self.refute_line()),
                 "도구 %s, model %s" % (esc(n.get("tool", "")), esc(n.get("model", ""))),
                 "만든 시각 %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M")]
        return "<footer>%s</footer>" % " · ".join(foot)

    def review(self):
        nc = self.n.get("not_covered")
        return '<section id="review"><h2>판정, 위험, 물음</h2>%s%s%s%s%s%s%s%s</section>' % (
            self.verdict(), self.risks(), self.behaviour(), self.claims(), self.questions(),
            "<h3>다루지 않은 것</h3><ul>%s</ul>" % "".join("<li>%s</li>" % self.text(x) for x in nc) if nc else "",
            self.whys(), self.details())

    def nav(self):
        out = ['<a href="#top">바뀐 함수</a>']
        out += ['<a href="#c%d">%s</a>' % (c["idx"], self.commit_title(c)) for c in self.ex["commits"]]
        return "<nav>%s</nav>" % "".join(out)

    def bands(self):
        out = []
        if self.draft and self.res.defects:
            out.append('<div class="band">점검 미통과: 결함 %d. 이 page는 초안입니다 (dr_check)</div>' % len(self.res.defects))
        stale = [k for k, u in self.ex["units"].items()
                 if self.n["units"].get(k, {}).get("hash") != u["hash"] or self.n["units"].get(k, {}).get("stale")]
        if stale:
            out.append('<div class="band">code가 바뀜: 함수 %d개의 글이 지금 code보다 오래됐습니다</div>' % len(stale))
        return "".join(out)

    def build(self):
        cs = self.ex["commits"]
        # up to two commits share the first screen; a longer series gets an index and one map per commit
        together = len(cs) <= 2
        code = "".join(self.commit_section(c, not together) for c in cs)      # first: it registers the line anchors
        if together:
            top = '<div class="maps n%d">%s</div>' % (len(cs), "".join(self.map(c) for c in cs))
        else:
            top = '<ol class="index">%s</ol>' % "".join('<li><a href="#c%d">%s</a> <b>+%d</b> <s>-%d</s> %s</li>' % (
                c["idx"], esc(c["subject"]), c["numstat"][0], c["numstat"][1], self.text(self.nc.get(c["sha"], {}).get("summary"))) for c in cs)
        assets = []
        for f in ("page.css", "page.js"):
            with open(os.path.join(HERE, "..", "assets", f), encoding="utf-8") as fh:
                assets.append(fh.read())
        title = self.n.get("short_title") or "%s diff 리뷰" % (self.n.get("tip_name") or "")
        return ('<!doctype html>\n<html lang="ko">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n'
                '<title>%s</title>\n<style>\n%s</style>\n</head>\n<body>\n%s\n<main id="top">\n%s%s\n%s\n%s\n%s\n</main>\n<script>\n%s</script>\n</body>\n</html>\n'
                % (esc(title), assets[0], self.nav(), self.bands(), top, code, self.review(), self.footer(), assets[1]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("notes")
    ap.add_argument("--draft", action="store_true")
    ap.add_argument("-o", "--output")
    ap.add_argument("--src", nargs="*", default=[])
    args = ap.parse_args()
    ck, res = dr_check.run_check(args.notes, args.src)
    if ck.ex is None:
        print("\n".join(res.lines))
        C.die("범위를 풀지 못해 page를 만들지 않습니다")
    if res.defects and not args.draft:
        print("\n".join(res.lines))
        print("\n결함 %d, 볼 것 %d" % (len(res.defects), len(res.looks)))
        C.die("결함이 있어 page를 쓰지 않습니다 (--draft면 초안으로 씁니다)")
    page = Page(args.notes, ck, res, args.draft)
    html_text = page.build()
    out = args.output or os.path.join(page.out_dir, "%s.html" % page.label)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html_text)
    if not HAVE_PYGMENTS:
        print("Pygments가 없어 highlight 없이 그렸습니다")
    print("썼습니다: %s (%d KB, unit %d, 결함 %d, 볼 것 %d%s)" % (os.path.abspath(out), len(html_text.encode()) // 1024,
          len(page.ex["units"]), len(res.defects), len(res.looks), ", 초안" if res.defects else ""))


if __name__ == "__main__":
    main()
