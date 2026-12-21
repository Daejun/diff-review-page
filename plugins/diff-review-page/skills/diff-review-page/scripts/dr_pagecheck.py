#!/usr/bin/env python3
"""Check a rendered diff review page against git, independent of dr_check.

usage: dr_pagecheck.py OUT/LABEL.html

The tree, base and tip are read from the page footer. It checks:

1. every code cell with id L<k>-<slug>-<n> shows line n of the file at commit k,
   every id O<k>-... cell shows line n at the parent of commit k;
2. the added and removed cells of each commit add up to git diff --numstat, so no
   changed line is missing from the page;
3. every caller line (data-ref="sha:path:line") equals that line at that commit;
4. every unit's path:a-b lies inside the file;
5. every in-page link target exists;
6. every path:line text in the page, outside quoted tool output (<pre class="plain">),
   names a file and a line that exist at the base or at one of the commits.
Last line "FAILURES: N"; exit 1 when N > 0.
"""
import html as H
import re
import subprocess
import sys

sys.dont_write_bytecode = True
if len(sys.argv) != 2:
    sys.exit(__doc__)
page = sys.argv[1]
text = open(page, encoding="utf-8").read()
tree = H.unescape(re.search(r'tree <span class="mono">([^<]+)</span>', text).group(1))


def git(*a):
    return subprocess.run(["git", "--no-optional-locks", "-C", tree] + list(a), stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL).stdout.decode("utf-8", "replace")


cache = {}


def lines(rev, path):
    if (rev, path) not in cache:
        t = git("show", "%s:%s" % (rev, path))
        cache[(rev, path)] = t.split("\n")[:-1] if t.endswith("\n") else t.split("\n")
    return cache[(rev, path)]


def strip(s):
    return H.unescape(re.sub(r"<[^>]+>", "", s))


base = re.search(r"base <span class=\"mono\">([0-9a-f]{40})", text).group(1)
tip = re.search(r"tip <span class=\"mono\">([0-9a-f]{40})", text).group(1)
commits = git("log", "--reverse", "--format=%H", "%s..%s" % (base, tip)).split()
parents = [base] + commits[:-1]
paths = set(git("diff", "--name-only", "--no-renames", base, tip).split("\n")) - {""}
for i, c in enumerate(commits):
    paths |= set(git("diff", "--name-only", "--no-renames", parents[i], c).split("\n")) - {""}
slug2path = {re.sub(r"[^A-Za-z0-9]+", "-", p).strip("-"): p for p in paths}
bad = 0
n_rows = 0
plain = re.sub(r'<span class="mvtag">.*?</span>', "", text)
cell_re = re.compile(r'<span class="n [^"]*" id="([LO])(\d+)-([A-Za-z0-9-]+)-(\d+)">(\d+)</span><span class="s [^"]*">(.*?)</span>(?=<span class="n|</div>)')
for side, k, sl, ln, shown, src in cell_re.findall(plain):
    path = slug2path.get(sl)
    if not path:
        print("unknown slug", sl)
        bad += 1
        continue
    rev = commits[int(k) - 1] if side == "L" else parents[int(k) - 1]
    want = lines(rev, path)[int(ln) - 1]
    n_rows += 1
    if ln != shown or (strip(src) != want and not (want == "" and strip(src) == " ")):
        bad += 1
        print("line mismatch", side, k, path, ln, repr(strip(src)[:50]), repr(want[:50]))
print("code cells checked:", n_rows, "of", len(re.findall(r'<span class="n [^"]*" id="', plain)))
if n_rows != len(re.findall(r'<span class="n [^"]*" id="', plain)):
    bad += 1
    print("some cells could not be parsed")

binary = "binary file이라" in text
for i, c in enumerate(commits):
    secs = re.findall(r'<article class="unit" id="[^"]*" data-k="%d">.*?</article>' % (i + 1), text, re.S)
    body = "".join(re.sub(r'<details class="prev">.*?</details>', "", x, flags=re.S) for x in secs)
    got = [len(re.findall(r'<span class="n %s' % x, body)) for x in ("add", "del")]
    want = [0, 0]
    for l in git("diff", "--numstat", parents[i], c).splitlines():
        a, d, path = l.split("\t")
        shown = any(s in body for s in ('id="L%d-' % (i + 1), 'id="O%d-' % (i + 1)))
        if a != "-" and shown:
            want = [want[0] + int(a), want[1] + int(d)]
    print("commit %d: page +%d -%d, git +%d -%d" % (i + 1, got[0], got[1], want[0], want[1]))
    # a page made with --paths shows less than the commit; more is always wrong
    limited = "--paths" in text or binary
    if got != want and not (limited and got[0] <= want[0] and got[1] <= want[1]):
        bad += 1
        print("changed lines missing or repeated")

n_ref = 0
for ref, ln, src in re.findall(r'data-ref="([^"]+)"><span class="n">(\d+)</span><span class="s">(.*?)</span></div>', plain):
    rev, path, n = ref.split(":")
    want = lines(rev, path)[int(n) - 1]
    n_ref += 1
    if n != ln or (strip(src) != want and not (want == "" and strip(src) == " ")):
        bad += 1
        print("caller line mismatch", ref)
print("caller lines checked:", n_ref)

n_meta = 0
for m in re.finditer(r'<article class="unit" id="[^"]*" data-k="(\d+)">.*?<span class="mono loc">((?:[\w.+-]+/)*[\w.+-]+):(\d+)-(\d+)</span>', text):
    k, path, a, b = int(m.group(1)), m.group(2), int(m.group(3)), int(m.group(4))
    n_meta += 1
    if a < 1 or b > max(len(lines(commits[k - 1], path)), len(lines(parents[k - 1], path))):
        print("unit range outside file", k, path, a, b)
        bad += 1
print("unit ranges checked:", n_meta)

ids = set(re.findall(r'id="([^"]+)"', text))
hrefs = re.findall(r'href="#([^"]+)"', text)
missing = [h for h in hrefs if h not in ids]
print("in-page links:", len(hrefs), "missing targets:", len(missing), missing[:5])
bad += len(missing)

# quoted tool output (range-diff, dr_check, the refute file) is not ours to check
vis = re.sub(r'<pre class="plain">.*?</pre>', "", text, flags=re.S)
vis = H.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<(style|script)[^>]*>.*?</\1>", "", vis, flags=re.S)))
n_pl = 0
for m in re.finditer(r"(?<![\w/.-])((?:[\w.+-]+/)*[\w.+-]+\.(?:c|h|S|rs|py|sh|rst)):(\d+)(?:-(\d+))?", vis):
    path, a, b = m.group(1), int(m.group(2)), int(m.group(3) or m.group(2))
    ok = any(b <= len(lines(r, path)) and lines(r, path) != [""] for r in [base] + commits)
    n_pl += 1
    if not ok:
        print("path:line not in any revision", m.group(0))
        bad += 1
print("path:line strings in visible text checked:", n_pl)
print("FAILURES:", bad)
sys.exit(1 if bad else 0)
