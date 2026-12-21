#!/usr/bin/env python3
"""Screenshots of a diff review page and the phone-width overflow check.

usage: dr_shots.py OUT/LABEL.html SHOT_DIR [--anchor ID]

Uses Playwright's chrome-headless-shell (newest under ~/.cache/ms-playwright).
Writes phone.png (400x2400, top), desktop.png (1440x2400, top) and unit.png
(1440x1600, scrolled to the first unit or --anchor). Then it reads what page.js
measured, and prints 결함 (exit 1) when
  - the page is wider than a 400px window, or
  - the first code starts more than 1.5 screens down (1440x900).
볼 것 when the prose has more characters than the code (a very small diff can).

Without the shell it prints "render 점검 안 함" and exits 3.
"""
import argparse
import glob
import os
import re
import subprocess
import sys


def find_shell():
    cands = glob.glob(os.path.expanduser(
        "~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"))
    cands = [c for c in cands if os.access(c, os.X_OK)]
    if not cands:
        return None
    return max(cands, key=lambda p: int(re.search(r"shell-(\d+)", p).group(1)))


def run(bin_, args, timeout=60):
    cmd = [bin_, "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--virtual-time-budget=4000",
           "--timeout=20000"] + args
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)


def shot(bin_, shots_dir, name, size, url):
    out = os.path.join(os.path.abspath(shots_dir), name)
    if os.path.exists(out):
        os.remove(out)
    run(bin_, ["--window-size=" + size, "--screenshot=" + out, url])
    ok = os.path.exists(out)
    print("%s %s" % ("썼습니다" if ok else "실패", out))
    return out if ok else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("page")
    ap.add_argument("shots")
    ap.add_argument("--anchor")
    args = ap.parse_args()
    bin_ = find_shell()
    if not bin_:
        print("render 점검 안 함: chrome-headless-shell이 없습니다")
        sys.exit(3)
    page = os.path.abspath(args.page)
    os.makedirs(args.shots, exist_ok=True)
    url = "file://" + page
    anchor = args.anchor
    if not anchor:
        with open(page, encoding="utf-8") as fh:
            m = re.search(r'<article class="unit" id="([^"]+)"', fh.read())
        anchor = m.group(1) if m else None
    shots = [("phone.png", "400,2400", url), ("desktop.png", "1440,2400", url)]
    for name, size, u in shots:
        shot(bin_, args.shots, name, size, u)
    if anchor:
        # headless --screenshot does not paint a scrolled viewport, so take a tall
        # shot and crop it at the anchor's top, which page.js writes as data-hash-top
        dom = run(bin_, ["--window-size=1440,900", "--dump-dom", url + "#" + anchor]).stdout.decode("utf-8", "replace")
        m = re.search(r'<html[^>]*data-hash-top="(\d+)"', dom)
        top = int(m.group(1)) if m else 0
        out = shot(bin_, args.shots, "unit.png", "1440,%d" % (top + 1600), url)
        if out and top:
            try:
                from PIL import Image
                im = Image.open(out)
                im.crop((0, max(0, top - 16), im.width, min(im.height, top + 1584))).save(out)
                print("  잘랐습니다: %s 의 top %dpx부터" % (anchor, top))
            except ImportError:
                print("  PIL이 없어 자르지 않았습니다 (높이 %dpx)" % (top + 1600))
    dom = run(bin_, ["--window-size=400,800", "--dump-dom", url]).stdout.decode("utf-8", "replace")
    m = re.search(r'<html[^>]*data-overflow-x="(\w+)"', dom)
    val = m.group(1) if m else None
    print("phone 폭 넘침 (data-overflow-x at 400px): %s" % val)
    bad = 0
    if val != "false":
        print("결함: page가 400px 폭을 넘거나 page.js가 값을 쓰지 못했습니다")
        bad = 1
    dom = run(bin_, ["--window-size=1440,900", "--dump-dom", url]).stdout.decode("utf-8", "replace")
    got = {k: re.search(r'<html[^>]*data-%s="(\d+)"' % k, dom) for k in ("first-code", "code-chars", "prose-chars", "page-height")}
    if not all(got.values()):
        print("결함: page.js가 잰 값을 읽지 못했습니다")
        sys.exit(1)
    first, code, prose, height = (int(got[k].group(1)) for k in ("first-code", "code-chars", "prose-chars", "page-height"))
    print("첫 code %.1f화면, 전체 %.1f화면, 글 %d자, code %d자 (1440x900)" % (first / 900, height / 900, prose, code))
    if first > 1.5 * 900:
        print("결함: 첫 code가 1.5화면보다 아래에 있습니다. background나 role.short를 줄입니다")
        bad = 1
    if prose > code:
        print("볼 것: 글이 code보다 많습니다")
    sys.exit(bad)


if __name__ == "__main__":
    main()
