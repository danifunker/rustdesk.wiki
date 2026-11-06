#!/usr/bin/env python3
"""Publish a release of danifunker/rustdesk and keep the wiki's Downloads page current.

Every product has its own releases, named by tag:

  r-deskway-<version>               R-DeskWay, the Linux packages (unattended-wayland-ci)
  vintage-<platform>-<version>      one vintage agent (vintage-agents); a new release each
                                    time that agent is updated, e.g. vintage-winnt-20261030-feaa6be71
                                    (vintage-winnt-arm-<build>, vintage-winnt-alpha-<build>: series of their own)

Downloads.md is GENERATED from the releases list: for each platform it links the files of
the newest published release. Never edit it by hand; change PLATFORMS below instead.

  release.py publish TAG --title T --notes-file F [--target SHA] FILE...
        create the release (R-DeskWay is marked Latest, vintage never is), then refresh
  release.py upload TAG FILE...      add or replace files on a release, then refresh
  release.py refresh                 regenerate Downloads.md, commit and push the wiki if changed
  release.py refresh --dry-run       print the page instead

Run it from a clone of the wiki (git@github.com:danifunker/rustdesk.wiki.git); it pulls
before generating and pushes after. Needs `gh` logged in with write access to the repo.

Lives in the wiki rather than on a branch because the two product branches share no files
and master is kept a pure mirror of upstream, so this is the one place both can use.
"""
import argparse
import json
import os
import re
import subprocess
import sys

REPO = "danifunker/rustdesk"
WIKI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = "Downloads.md"
BLOB = f"https://github.com/{REPO}/blob/vintage-agents"

# One row per platform, in page order. `prefix` picks the release series (tag = prefix-version),
# `files` the downloads within it; checksums and MANIFESTs are found beside them.
PLATFORMS = [
    dict(prefix="r-deskway", product="R-DeskWay", machine="Linux — Debian / Ubuntu",
         cpu="x86_64 · aarch64 · riscv64", files=r"\.deb$", kind="Full RustDesk, unattended on Wayland"),
    dict(prefix="r-deskway", product="R-DeskWay", machine="Linux — Fedora / RHEL",
         cpu="x86_64 · aarch64", files=r"\.rpm$", kind="Full RustDesk, unattended on Wayland"),
    dict(prefix="r-deskway", product="R-DeskWay", machine="Linux — Arch",
         cpu="x86_64", files=r"\.pkg\.tar\.zst$", kind="Full RustDesk, unattended on Wayland"),
    dict(prefix="r-deskway", product="R-DeskWay", machine="Linux — any riscv64 distro (tarball with install.sh)",
         cpu="riscv64", files=r"riscv64\.tar\.gz$", kind="Full RustDesk, unattended on Wayland"),
    dict(prefix="vintage-macosx-ppc", product="R-DeskVint", machine="Mac OS X 10.4 Tiger / 10.5 Leopard",
         cpu="PowerPC G4 · G5", files=r"\.(dmg|tar\.gz)$", kind="Agent only",
         docs=f"{BLOB}/rustdesk-ppc-agent/README.md"),
    dict(prefix="vintage-classicmac", product="C-Desk-Vint",
         machine="Classic Mac OS — System 7.5.5 to Mac OS 9.2.2, and Classic under Mac OS X",
         cpu="68020 / 030 / 040 · PowerPC", files=r"\.(hda|sit\.hqx|mar)$", kind="Agent only",
         docs=f"{BLOB}/crustdesk-macos-classic/README.md"),
    dict(prefix="vintage-solaris-sparc", product="R-DeskVint", machine="Solaris 9 and later",
         cpu="64-bit SPARC", files=r"\.pkg$", kind="Agent only",
         docs=f"{BLOB}/rustdesk-sparc-agent/README.md"),
    dict(prefix="vintage-irix65", product="R-DeskVint", machine="IRIX 6.5",
         cpu="MIPS III and later (Indy, Indigo2, O2, Octane, Fuel, Tezro)", files=r"\.(tardist|tar\.gz)$",
         kind="Agent only", docs=f"{BLOB}/rustdesk-irix65-agent/README.md"),
    dict(prefix="vintage-irix53", product="C-Desk-Vint", machine="IRIX 5.3 and later",
         cpu="MIPS I and later, down to an R3000 IRIS Indigo", files=r"\.(tardist|tar)$", kind="Agent only",
         docs=f"{BLOB}/crustdesk-irix/README.md"),
    dict(prefix="vintage-winnt", product="C-Desk-Vint", machine="Windows NT 4.0, and Windows 98",
         cpu="x86", files=r"-x86-.*\.(exe|zip)$", kind="Agent only",
         docs=f"{BLOB}/crustdesk-winnt/README.md"),
    dict(prefix="vintage-winnt", product="C-Desk-Vint", machine="Windows NT 4.0",
         cpu="PowerPC", files=r"-PPC-.*\.(exe|zip)$", kind="Agent only",
         docs=f"{BLOB}/crustdesk-winnt/README.md"),
    # its own series (vintage-winnt-arm-<build>): built by PINT's build on a runner, not with
    # the x86 and PowerPC builds, so it is released on its own
    dict(prefix="vintage-winnt-arm", product="C-Desk-Vint",
         machine="Windows NT 4.0 on the Raspberry Pi (PINT)",
         cpu="ARM (Pi 2, 3, 4)", files=r"-ARM-.*\.(exe|zip)$", kind="Agent only",
         docs=f"{BLOB}/crustdesk-winnt/README.md"),
    # its own series too (vintage-winnt-alpha-<build>): built on an Alpha by Visual C++ 6.0
    dict(prefix="vintage-winnt-alpha", product="C-Desk-Vint", machine="Windows NT 4.0",
         cpu="DEC Alpha", files=r"-Alpha-.*\.(exe|zip)$", kind="Agent only",
         docs=f"{BLOB}/crustdesk-winnt/README.md"),
]

SIDE = re.compile(r"(\.sha256|SHA256SUMS|MANIFEST\.txt)$")


def run(*cmd, **kw):
    return subprocess.run(cmd, check=True, text=True, **kw)


def releases():
    out = run("gh", "api", f"repos/{REPO}/releases?per_page=100", capture_output=True).stdout
    rels = [r for r in json.loads(out) if not r["draft"]]
    return sorted(rels, key=lambda r: r["published_at"] or "", reverse=True)


def series(tag, prefix):
    """The version part of `tag` if it belongs to the `prefix` series, else None."""
    if not tag.startswith(prefix + "-"):
        return None
    rest = tag[len(prefix) + 1:]
    return rest if rest[:1].isdigit() else None


def link(text, url):
    return f"[`{text}`]({url})"


def row(p, rel):
    assets = {a["name"]: a["browser_download_url"] for a in rel["assets"]}
    mains = sorted(n for n in assets if re.search(p["files"], n) and not SIDE.search(n))
    if not mains:
        return None
    dl, side = [], []
    for n in mains:
        # A per-file checksum goes beside its file; a SHA256SUMS or MANIFEST covering the row's
        # files goes in the last column.
        sha = f" ([sha256]({assets[n + '.sha256']}))" if n + ".sha256" in assets else ""
        dl.append(link(n, assets[n]) + sha)
    for n in sorted(assets):
        base = re.sub(r"\.(SHA256SUMS|MANIFEST\.txt)$", "", n)
        if base != n and any(m.startswith(base) for m in mains):
            side.append(f"[{'SHA256SUMS' if n.endswith('SHA256SUMS') else 'MANIFEST'}]({assets[n]})")
    version = series(rel["tag_name"], p["prefix"])
    notes = f"[{version}]({rel['html_url']}) · {rel['published_at'][:10]}"
    docs = f" · [docs]({p['docs']})" if p.get("docs") else ""
    return (f"| **{p['machine']}** | {p['cpu']} | **{p['product']}** | {notes}{docs} | "
            f"{'<br>'.join(dl)} | {' · '.join(side) or 'beside each file'} |")


def render(rels):
    lines = [
        "# Downloads",
        "",
        "The newest release of every R-Desk product, one row per platform. **R-DeskWay** is full "
        "RustDesk for Linux that can be controlled unattended on Wayland. **R-DeskVint** and "
        "**C-Desk-Vint** are *agents only* for vintage machines: they can be controlled *from* a "
        "current RustDesk client but cannot control anything themselves. Install steps, "
        "requirements and what was tested are in each release's notes (the version link) and the "
        "agent's docs.",
        "",
        "Unofficial fork of [RustDesk](https://github.com/rustdesk/rustdesk), not affiliated with or "
        "endorsed by the RustDesk project.",
        "",
        "| Your machine | CPU | Product | Release | Download | Checksums, what was tested |",
        "|---|---|---|---|---|---|",
    ]
    for p in PLATFORMS:
        rel = next((r for r in rels if series(r["tag_name"], p["prefix"])), None)
        r = rel and row(p, rel)
        if r:
            lines.append(r)
    lines += ["", "## Every release", "", "| Release | Tag | Published |", "|---|---|---|"]
    for r in rels:
        lines.append(f"| [{r['name'] or r['tag_name']}]({r['html_url']}) | `{r['tag_name']}` | "
                     f"{(r['published_at'] or '')[:10]} |")
    lines += ["", "---", "",
              "_Generated by `tools/release.py` in this wiki from the releases list. Do not edit by "
              "hand: run `tools/release.py refresh` after any release change._", ""]
    return "\n".join(lines)


def refresh(dry_run=False):
    if not dry_run:
        run("git", "-C", WIKI, "pull", "-q", "--rebase")
    page = render(releases())
    if dry_run:
        print(page)
        return
    path = os.path.join(WIKI, PAGE)
    old = open(path).read() if os.path.exists(path) else None
    if old == page:
        print("Downloads.md is already current")
        return
    open(path, "w").write(page)
    run("git", "-C", WIKI, "add", PAGE)
    run("git", "-C", WIKI, "commit", "-q", "-m", "Downloads: regenerated from the releases list")
    run("git", "-C", WIKI, "push", "-q")
    print(f"Downloads.md updated: https://github.com/{REPO}/wiki/Downloads")


def publish(a):
    cmd = ["gh", "release", "create", a.tag, "-R", REPO, "--title", a.title, "--notes-file", a.notes_file]
    if a.target:
        cmd += ["--target", run("git", "rev-parse", a.target, capture_output=True).stdout.strip()]
    # Only R-DeskWay may hold GitHub's single "Latest" badge.
    cmd += ["--latest" if series(a.tag, "r-deskway") else "--latest=false"]
    if not (series(a.tag, "r-deskway") or a.tag.startswith("vintage-")):
        sys.exit(f"{a.tag}: tags are r-deskway-<version> or vintage-<platform>-<version>")
    run(*cmd, *a.files)
    refresh()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("publish")
    p.add_argument("tag")
    p.add_argument("--title", required=True)
    p.add_argument("--notes-file", required=True)
    p.add_argument("--target", help="commit the release was built from (default: the default branch)")
    p.add_argument("files", nargs="+")
    u = sub.add_parser("upload")
    u.add_argument("tag")
    u.add_argument("files", nargs="+")
    r = sub.add_parser("refresh")
    r.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if a.cmd == "publish":
        publish(a)
    elif a.cmd == "upload":
        run("gh", "release", "upload", a.tag, "-R", REPO, "--clobber", *a.files)
        refresh()
    else:
        refresh(a.dry_run)


if __name__ == "__main__":
    main()
