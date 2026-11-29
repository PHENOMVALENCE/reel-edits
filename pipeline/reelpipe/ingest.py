"""Inbox ingest: wait until new clips stop growing, dedupe, probe, proxy and sheet them."""
from __future__ import annotations

import shutil
import time
from pathlib import Path

from .media import contact_sheet, make_proxy, motion_profile, probe, sha256
from .project import VIDEO_EXT, Project


def pending_files(proj: Project) -> list[Path]:
    return sorted(p for p in proj.inbox.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXT and not p.name.startswith("."))


def stable(paths: list[Path], wait=2.0) -> list[Path]:
    """Files whose size did not change over ``wait`` seconds (still-uploading files are skipped)."""
    sizes = {p: p.stat().st_size for p in paths}
    time.sleep(wait)
    return [p for p in paths if p.exists() and p.stat().st_size == sizes[p] and sizes[p] > 0]


def next_id(cat: dict) -> str:
    n = max([int(k[1:]) for k in cat["clips"] if k[1:].isdigit()] + [0]) + 1
    return f"C{n:03d}"


def ingest(proj: Project, wait=2.0, log=print) -> list[str]:
    """Move stable inbox files into ``media/``, analyse them and add them to the catalog.

    Returns the ids of newly added clips. Duplicates (same content hash) are discarded.
    Files that fail to probe are moved to ``inbox/rejected/`` with a note.
    """
    proj.ensure()
    cat = proj.catalog()
    known = {c["sha256"]: cid for cid, c in cat["clips"].items()}
    added = []
    for src in stable(pending_files(proj), wait):
        digest = sha256(src)
        if digest in known:
            log(f"skip duplicate {src.name} (same as {known[digest]})")
            src.unlink()
            continue
        try:
            info = probe(src)
            if info["duration"] < 0.5:
                raise ValueError("shorter than 0.5 s")
        except Exception as e:  # unreadable or unsupported
            rej = proj.inbox / "rejected"; rej.mkdir(exist_ok=True)
            shutil.move(str(src), rej / src.name)
            (rej / f"{src.name}.txt").write_text(f"rejected: {e}\n")
            log(f"rejected {src.name}: {e}")
            continue
        cid = next_id(cat)
        dst = proj.media / f"{cid}{src.suffix.lower()}"
        shutil.move(str(src), dst)
        proxy = proj.proxies / f"{cid}.mp4"
        make_proxy(dst, proxy)
        contact_sheet(proxy, proj.sheets / f"{cid}.png", f"{cid}  {src.name}")
        cat["clips"][cid] = {
            "id": cid, "file": dst.name, "original_name": src.name, "sha256": digest,
            "added": time.strftime("%Y-%m-%dT%H:%M:%S"), **info,
            "motion": motion_profile(proxy), "review": None,
        }
        known[digest] = cid
        added.append(cid)
        proj.save_catalog(cat)
        log(f"ingested {src.name} -> {cid} ({info['duration']:.1f}s, {info['width']}x{info['height']} @ {info['fps']:g}fps)")
    return added
