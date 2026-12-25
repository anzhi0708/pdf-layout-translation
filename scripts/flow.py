"""Checkpointed translation batches and bounded visual QA for layout.py."""

import argparse
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

import geometry
import layout as core
import pymupdf as pdf

require = core.require
ENGINE = Path(__file__).with_name("layout.py")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, data):
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, mode="w", encoding="utf8"
    ) as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    try:
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def grid(p, lines):
    cells = {}
    tables = []
    warnings = []
    if p.rotation or not lines:
        return tables, cells, warnings
    try:
        for table in p.find_tables().tables:
            tables.append([table.row_count, table.col_count, list(table.bbox)])
            for raw in table.cells:
                if raw is None:
                    continue
                rect = pdf.Rect(raw)
                hits = [
                    line for line in lines if pdf.Rect(line["box"]).intersects(rect)
                ]
                if len(hits) == 1 and rect.contains(pdf.Rect(hits[0]["box"])):
                    inner = rect + (2, 1, -2, -1)
                    if not inner.is_empty:
                        line = pdf.Rect(hits[0]["box"])
                        left, right = line.x0 - rect.x0, rect.x1 - line.x1
                        align = (
                            "center"
                            if abs(left - right) < 3
                            else ("left" if left > 0 and left < right else "right")
                        )
                        if align == "left":
                            inner.x0 = max(inner.x0, line.x0)
                        if align == "right":
                            inner.x1 = min(inner.x1, line.x1)
                        cells[hits[0]["id"]] = {
                            "box": [round(x, 2) for x in inner],
                            "align": align,
                        }
    except (ValueError, RuntimeError, IndexError, TypeError, AttributeError) as exc:
        warnings.append(str(exc)[:180])
    return tables, cells, warnings


def prepare(a):
    w = a.work
    w.mkdir(parents=True, exist_ok=True)
    if (w / "state.json").exists():
        old = read(w / "state.json")
        require(
            old["sha256"] == core.digest(a.source)
            and Path(old["source"]) == a.source.resolve(),
            "source changed; use a new work directory",
        )
        require(old["scope"] == a.scope, "scope changed; use a new work directory")
        return show(w, old, a.limit)
    require(
        not any(w.iterdir()),
        "use a fresh work directory; import an old layout via --layout",
    )
    with pdf.open(a.source) as doc:
        require(doc.is_pdf and not doc.needs_pass, "expected a readable PDF")
        data = core.inspect(doc, a.source)
        if a.layout:
            require(
                read(a.layout) == data,
                "layout differs from source or parser; omit --layout",
            )
        groups, representatives, review, cells = {}, {}, {}, {}
        for page, p in zip(data["pages"], doc):
            lines = page["lines"]
            tables, hints, warnings = (
                ([], [], ["table detection disabled"])
                if a.no_tables
                else grid(p, lines)
            )
            cells.update(hints)
            review[page["page"]] = {
                "rotation": p.rotation,
                "tables": tables,
                "warnings": warnings,
                "image_boxes": [list(v["bbox"]) for v in p.get_image_info()],
                "no_text": not lines,
                "special": [
                    v["id"] for v in lines if v["mixed"] or not v["horizontal"]
                ],
            }
            for v in lines:
                text = v["text"]
                if a.scope == "han" and not re.search(
                    r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]", text
                ):
                    continue
                key = representatives.setdefault(text, v["id"])
                groups.setdefault(key, []).append(v["id"])
        state = {
            "sha256": data["sha256"],
            "scope": a.scope,
            "source": str(a.source.resolve()),
            "groups": groups,
            "answers": {},
            "cells": cells,
            "vision": "unverified",
        }
    save(w / "layout.json", data)
    save(w / "review.json", review)
    save(w / "state.json", state)
    print(
        f"{len(review)} pages; {sum(len(r['tables']) for r in review.values())} tables; "
        f"{sum(bool(r['image_boxes']) for r in review.values())} pages with images. Review review.json after draft."
    )
    show(w, state, a.limit)


def index(data):
    return {v["id"]: v for p in data["pages"] for v in p["lines"]}


def show(w, state, limit):
    require(1 <= limit <= 50, "limit must be 1..50")
    groups, answers = state["groups"], state["answers"]
    pending = [k for k in groups if k not in answers]
    items = index(read(w / "layout.json"))
    rows = {k: items[k]["text"] for k in pending[:limit]}
    print(
        f"Decisions {len(answers)}/{len(groups)} unique lines; {len(pending)} pending; vision={state['vision']}"
    )
    print(json.dumps(rows, ensure_ascii=False))
    if not groups:
        print(
            "No matching native text. Review scope, image labels, outlines and scans."
        )


def apply(w, state, a):
    changes = read(a.file)
    require(isinstance(changes, dict) and changes, "expected a nonempty ID-to-text map")
    lines = index(read(w / "layout.json"))
    for k, text in changes.items():
        require(k in state["groups"], f"unknown representative {k}")
        require(
            text is None or (isinstance(text, str) and text.strip()),
            f"{k}: use null to keep source",
        )
        if text is not None:
            require(text.strip() != lines[k]["text"], f"{k}: use null to keep source")
            require(
                core.tokens(text) == core.tokens(lines[k]["text"]),
                f"{k}: numeric change",
            )
        if k in state["answers"]:
            require(
                a.replace or state["answers"][k] == text,
                f"{k}: use --replace to change a decision",
            )
        state["answers"][k] = text
    save(w / "state.json", state)
    show(w, state, a.limit)


def plan(w, state, a):
    src = Path(state["source"])
    require(core.digest(src) == state["sha256"], "wrong source SHA-256")
    data = read(w / "layout.json")
    require(data["sha256"] == state["sha256"], "layout mismatch")
    lines = index(data)
    answers, groups = state["answers"], state["groups"]
    pending = len(groups) - len(answers)
    result = {"sha256": state["sha256"], "edits": {}}
    edits = result["edits"]
    for rep, text in answers.items():
        if text is not None:
            for k in groups[rep]:
                edits[k] = {"text": text}
                if k in state["cells"]:
                    edits[k].update(state["cells"][k])
    if a.overrides:
        manual = read(a.overrides)
        require(
            set(manual) <= {"edits", "bookmarks", "metadata"}, "unknown override field"
        )
        for k, edit in manual.get("edits", {}).items():
            require(k in lines, f"unknown override {k}")
            if edit is None:
                edits.pop(k, None)
            else:
                edits[k] = edit
        for key in ("bookmarks", "metadata"):
            if key in manual:
                result[key] = manual[key]
    require(edits, "no translations to build; answer a batch first")
    fonts = {"regular": pdf.Font(fontfile=str(a.font))}
    if a.bold:
        fonts["bold"] = pdf.Font(fontfile=str(a.bold))
    issues = {}
    bounds = {}
    with pdf.open(src) as doc:
        for page, p in zip(data["pages"], doc):
            if any(v["id"] in edits for v in page["lines"]):
                bounds.update(geometry.cells(p, page["lines"]))
    # Defer unfit targets, never silently drop the original text.
    for page in data["pages"]:
        for line in page["lines"]:
            k = line["id"]
            if k not in edits:
                continue
            edit = edits[k]
            try:
                require(not page["rotation"] and line["horizontal"], "rotation")
                if not edit["text"]:
                    continue
                if k in bounds:
                    geometry.constrain(edit, line, bounds[k])
                if "\n" in edit["text"]:
                    edit.setdefault("leading", 1.4 if k in bounds else 1.55)
                b = core.checked_box(
                    edit.get("box", line["box"]),
                    pdf.Rect(0, 0, page["width"], page["height"]),
                )
                z = edit.get("size", line["size"])
                face = "bold" if edit.get("bold", line["bold"]) else "regular"
                if edit.pop("wrap", False):
                    edit["text"] = core.wrap_words(
                        fonts.get(face, fonts["regular"]), edit["text"], b.width, z
                    )
                    edit.setdefault("leading", 1.4 if k in bounds else 1.55)
                core.layout(
                    fonts.get(face, fonts["regular"]),
                    edit["text"],
                    b,
                    z,
                    edit.get("min_size", z * 0.8),
                    edit.get("align", "left"),
                    edit.get("leading"),
                )
            except ValueError as e:
                issues[k] = str(e)
                del edits[k]
    with pdf.open(src) as doc:
        for page, p in zip(data["pages"], doc):
            geometry.balance(p, page["lines"], edits, bounds)
    # Avoid incomplete multi-line moves if one target on the page failed.
    blocked = {k.split("-")[0] for k in issues}
    for k in list(edits):
        if k.split("-")[0] in blocked and edits[k]["text"] == "":
            raise ValueError(
                f"{k}: fix deferred edits before merging lines: {list(issues)[:5]}"
            )
    report = {
        "pending": pending,
        "deferred": issues,
        "planned": len(edits),
        "vision": state["vision"],
        "visual_qa_required": True,
    }
    run = w / a.label
    require(re.fullmatch(r"[A-Za-z0-9_-]+", a.label), "use a simple run name")
    run.mkdir()
    save(run / "report.json", report)
    save(run / "plan.json", result)
    print(
        f"{run}: {len(edits)} edits, {pending} pending, {len(issues)} deferred",
        flush=True,
    )
    if issues:
        print(list(issues.items())[:4], flush=True)
    require(
        not a.strict or (not pending and not issues),
        "strict build blocked; see report.json",
    )
    require(edits, "nothing fits; see report.json")
    out = run / ("candidate.pdf" if a.strict else "draft.pdf")
    args = [
        sys.executable,
        "-X",
        "utf8",
        str(ENGINE),
        "build",
        str(src),
        str(run / "plan.json"),
        str(out),
        "--font",
        str(a.font),
    ]
    if a.bold:
        args += ["--bold", str(a.bold)]
    subprocess.run(args, check=True)
    if a.strict or a.rules or a.no_han:
        audit = [
            sys.executable,
            "-X",
            "utf8",
            str(ENGINE.with_name("review.py")),
            "audit",
            str(src),
            str(out),
            str(run / "audit.json"),
        ]
        if a.rules:
            audit.extend(["--rules", str(a.rules)])
        if a.no_han:
            audit.append("--no-han")
        subprocess.run(audit, check=True)
    print(out)


def crop(a):
    require(36 <= a.dpi <= 600, "dpi must be 36..600")
    with pdf.open(a.source) as doc:
        require(1 <= a.page <= len(doc), "invalid page")
        p = doc[a.page - 1]
        bounds = p.rect
        if doc.is_pdf:
            target = bounds if not a.box else pdf.Rect(a.box)
            require(
                a.unit != "px" or a.raster_size,
                "PDF pixel crop needs --raster-size WIDTH HEIGHT",
            )
            if a.unit == "px":
                width, height = a.raster_size
                require(min(width, height) > 0, "invalid raster size")
                target = target * pdf.Matrix(
                    bounds.width / width, bounds.height / height
                )
        else:
            require(a.unit == "px", "standalone image crops use --unit px")
            info = p.get_image_info()[0]
            width, height = info["width"], info["height"]
            target = pdf.Rect(a.box or (0, 0, width, height)) * pdf.Matrix(
                bounds.width / width, bounds.height / height
            )
        if not a.box:
            target = bounds
        clip = target & bounds
        require(not clip.is_empty, "crop outside image; check coordinate units")
        if clip != target:
            print("Clipped to page bounds")
        require(
            clip.width * clip.height * (a.dpi / 72) ** 2 <= 40000000,
            "crop too large; lower DPI",
        )
        pix = p.get_pixmap(clip=clip, dpi=a.dpi, alpha=False)
        require(pix.width and pix.height, "empty crop")
        core.write_new(a.output, pix.tobytes("png"))
        print(f"{pix.width} x {pix.height} pixels")


def probe(w, state, answer):
    if answer is None:
        if not (w / "probe.png").exists():
            code = secrets.token_hex(3).upper()
            with pdf.open() as d:
                p = d.new_page(width=260, height=80)
                p.insert_text((24, 55), code, fontsize=40, fontname="cour")
                save(
                    w / "challenge.json",
                    {"hash": hashlib.sha256(code.encode()).hexdigest()},
                )
                core.write_new(w / "probe.png", p.get_pixmap().tobytes("png"))
        print(
            "Use a native image-view tool on probe.png once. No image tool? answer unavailable."
        )
        return
    ok = (
        answer.lower() != "unavailable"
        and hashlib.sha256(answer.strip().upper().encode()).hexdigest()
        == read(w / "challenge.json")["hash"]
    )
    state["vision"] = "probe-passed" if ok else "manual-review"
    save(w / "state.json", state)
    print(state["vision"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("init", "next", "apply", "draft", "probe", "crop", "page"):
        p = sub.add_parser(name)
        if name != "crop":
            p.add_argument("work", type=Path)
        if name in ("init", "next", "apply"):
            p.add_argument("--limit", type=int, default=16)
        if name == "init":
            p.add_argument("source", type=Path)
            p.add_argument("--scope", choices=("han", "all"), default="all")
            p.add_argument("--layout", type=Path)
            p.add_argument("--no-tables", action="store_true")
        if name == "apply":
            p.add_argument("file", type=Path)
            p.add_argument("--replace", action="store_true")
        if name == "draft":
            p.add_argument("label")
            p.add_argument("--font", type=Path, required=True)
            p.add_argument("--bold", type=Path)
            p.add_argument("--overrides", type=Path)
            p.add_argument("--strict", action="store_true")
            p.add_argument("--rules", type=Path)
            p.add_argument("--no-han", action="store_true")
        if name == "page":
            p.add_argument("number", type=int)
        if name == "probe":
            p.add_argument("answer", nargs="?")
        if name == "crop":
            p.add_argument("source", type=Path)
            p.add_argument("output", type=Path)
            p.add_argument("--page", type=int, default=1)
            p.add_argument("--dpi", type=int, default=144)
            p.add_argument("--box", nargs=4, type=float)
            p.add_argument("--unit", choices=("px", "pt"), default="pt")
            p.add_argument("--raster-size", nargs=2, type=int)
    a = parser.parse_args()
    if a.action == "crop":
        return crop(a)
    if hasattr(a, "limit"):
        require(1 <= a.limit <= 50, "limit must be 1..50")
    if a.action == "init":
        return prepare(a)
    state = read(a.work / "state.json")
    if a.action == "page":
        pages = read(a.work / "layout.json")["pages"]
        require(1 <= a.number <= len(pages), "invalid page")
        page = pages[a.number - 1]
        print(
            json.dumps(read(a.work / "review.json")[str(a.number)], ensure_ascii=False)
        )
        for line in page["lines"]:
            print(line["id"], line["box"], line["text"])
        return
    if a.action == "next":
        return show(a.work, state, a.limit)
    if a.action == "apply":
        return apply(a.work, state, a)
    if a.action == "probe":
        return probe(a.work, state, a.answer)
    plan(a.work, state, a)


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
        OSError,
        subprocess.CalledProcessError,
    ) as e:
        sys.exit(f"flow: {e}")
