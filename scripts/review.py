"""Local PDF comparisons, terminology audit and table-aware plan refinement."""

import argparse
import itertools
import json
import re
import sys
from pathlib import Path

import geometry
import layout as core
import pymupdf as pdf


def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def write(path, data):
    core.write_new(path, json.dumps(data, ensure_ascii=False, indent=2).encode())


def diff(a):
    core.require(36 <= a.dpi <= 300, "dpi must be 36..300")
    changes = []
    with pdf.open(a.source) as left, pdf.open(a.target) as right:
        core.require(len(left) == len(right), "page count changed")
        for p, q in zip(left, right):
            n = p.number + 1
            core.require(
                p.rect == q.rect and p.rotation == q.rotation,
                f"geometry changed on page {n}",
            )
            core.require(p.rect.get_area() * (a.dpi / 72) ** 2 < 40000000, "lower DPI")
            u, v = [page.get_pixmap(dpi=a.dpi) for page in (p, q)]
            if u.digest == v.digest:
                continue
            # Compare strips in C first, then locate differing tiles in changed strips.
            x, y = u.samples_mv, v.samples_mv
            stride = u.stride
            tiles = []
            step = 48
            for row in range(0, u.height, step):
                end = min(row + step, u.height)
                if x[row * stride : end * stride] == y[row * stride : end * stride]:
                    continue
                for col in range(0, u.width, step):
                    edge = min(col + step, u.width)
                    for i in range(row, end):
                        start, stop = i * stride + col * u.n, i * stride + edge * u.n
                        if x[start:stop] != y[start:stop]:
                            tiles.append([col, row, edge, end])
                            break
            changes.append(
                {"page": n, "size_px": [u.width, u.height], "tiles_px": tiles}
            )
            if a.previews:
                for tag, pix in (("before", u), ("after", v)):
                    core.write_new(a.previews / f"{n:03}-{tag}.png", pix.tobytes("png"))
    write(
        a.output,
        {
            "dpi": a.dpi,
            "source": core.digest(a.source),
            "target": core.digest(a.target),
            "changes": changes,
        },
    )
    print("Changed pages:", [r["page"] for r in changes])


def spans(p):
    return [
        s
        for b in p.get_text("dict", flags=0)["blocks"]
        for l in b.get("lines", [])
        for s in l["spans"]
        if s["text"].strip()
    ]


def audit(a):
    rules = read(a.rules) if a.rules else {}
    issues = []
    images = []

    def flag(n, kind, value):
        issues.append({"page": n, "kind": kind, "detail": value})

    with pdf.open(a.source) as src, pdf.open(a.target) as dst:
        core.require(len(src) == len(dst), "page count changed")
        for p, q in zip(src, dst):
            n = p.number + 1
            text = q.get_text(flags=0)
            original = p.get_text(flags=0)
            if p.rect != q.rect or p.rotation != q.rotation:
                flag(n, "geometry", "changed")
            if core.tokens(text) != core.tokens(original):
                flag(n, "numbers", "review native text")
            if a.no_han:
                for line in text.splitlines():
                    if re.search(
                        r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]", line
                    ):
                        flag(n, "residual", line[:120])
            for key, allowed in rules.get("terms", {}).items():
                variants = [allowed] if isinstance(allowed, str) else allowed
                if key in original and not any(term in text for term in variants):
                    flag(n, "term", [key, variants])
            for key, replacement in rules.get("avoid", {}).items():
                if key in text:
                    flag(n, "wording", [key, replacement])
            for match in re.finditer(r"(?<!\w)([^\W\d_]{2,})(?:[ \t]+\1)+(?!\w)", text):
                flag(n, "repeat", match.group())
            for im in q.get_image_info(xrefs=True):
                images.append(
                    {
                        "page": n,
                        "xref": im["xref"],
                        "size": [im["width"], im["height"]],
                        "box": list(im["bbox"]),
                    }
                )
            if not text.strip():
                flag(n, "no-native-text", "inspect visually")
            if p.rotation or q.rotation:
                flag(n, "rotation", "check manually")
                continue
            items = spans(q)
            lines = [{"id": i, "box": s["bbox"]} for i, s in enumerate(items)]
            # Use narrow centre probes so a bullet just outside a cell is visible.
            probes = []
            for line in lines:
                r = pdf.Rect(line["box"])
                cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
                probes.append(
                    {"id": line["id"], "box": [cx - 0.1, cy - 0.1, cx + 0.1, cy + 0.1]}
                )
            for i, cell in geometry.cells(p, probes).items():
                span = items[i]
                r = pdf.Rect(span["bbox"])
                if (
                    r.x0 < cell[0] + a.padding
                    or r.x1 > cell[2] - a.padding
                    or r.y0 < cell[1] - 0.5
                    or r.y1 > cell[3] + 0.5
                ):
                    flag(
                        n,
                        "cell",
                        {"text": span["text"][:60], "box": list(r), "cell": cell},
                    )
            for first, second in itertools.pairwise(items):
                y = second["origin"][1] - first["origin"][1]
                size = first["size"]
                if (
                    len(first["text"]) >= 18
                    and abs(first["origin"][0] - second["origin"][0]) < 2
                    and abs(second["size"] - size) < 0.2
                    and 0 < y < size * a.leading
                ):
                    flag(n, "tight-leading", [first["text"][:32], round(y / size, 2)])
        if a.no_han:
            for value in [
                *dst.metadata.values(),
                a.target.name,
                *[b[1] for b in dst.get_toc()],
            ]:
                if value and re.search(r"[\u3400-\u9fff]", value):
                    flag(0, "document-label", value)
    write(
        a.output,
        {
            "sha256": core.digest(a.target),
            "findings": issues,
            "images_to_review": images,
            "visual_review_required": True,
        },
    )
    print(f"{len(issues)} findings; {len(images)} image placements to review")
    if a.strict:
        core.require(not issues, "review findings")


def refine(a):
    plan = read(a.plan)
    core.require(core.digest(a.source) == plan["sha256"], "wrong source")
    with pdf.open(a.source) as src:
        data = core.inspect(src, a.source)
        count = 0
        for p, page in zip(src, data["pages"]):
            bounds = geometry.cells(p, page["lines"])
            for line in page["lines"]:
                k = line["id"]
                edit = plan["edits"].get(k)
                if not edit or not edit["text"]:
                    continue
                if k in bounds:
                    geometry.constrain(edit, line, bounds[k], a.padding)
                    count += 1
                if "\n" in edit["text"]:
                    edit.setdefault("leading", 1.4 if k in bounds else a.leading)
            geometry.balance(p, page["lines"], plan["edits"], bounds)
    write(a.output, plan)
    print(f"{count} cell edits constrained; rebuild and inspect before delivery")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    for name in ("diff", "audit", "refine"):
        p = sub.add_parser(name)
        p.add_argument("source", type=Path)
        p.add_argument("plan" if name == "refine" else "target", type=Path)
        p.add_argument("output", type=Path)
        if name == "diff":
            p.add_argument("--dpi", type=int, default=110)
            p.add_argument("--previews", type=Path)
        else:
            p.add_argument(
                "--padding", type=float, default=3 if name == "refine" else 1
            )
            p.add_argument(
                "--leading", type=float, default=1.55 if name == "refine" else 1.35
            )
        if name == "audit":
            p.add_argument("--rules", type=Path)
            p.add_argument("--no-han", action="store_true")
            p.add_argument("--strict", action="store_true")
    a = parser.parse_args()
    if a.mode != "diff":
        core.require(
            0 <= a.padding <= 24 and 1 <= a.leading <= 3, "invalid padding or leading"
        )
    {"diff": diff, "audit": audit, "refine": refine}[a.mode](a)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, RuntimeError, OSError, TypeError) as exc:
        sys.exit(f"review: {exc}")
