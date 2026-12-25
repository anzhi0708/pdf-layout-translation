"""Local PDF layout tools. No network requests or model credentials."""

import argparse
import collections
import hashlib
import json
import re
import sys
from pathlib import Path

import pymupdf as pdf


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_new(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as f:
        f.write(data)


def inspect(doc, src):
    pages = []
    for p in doc:
        lines = []
        for block in p.get_text("dict", flags=0)["blocks"]:
            for line in block.get("lines", []):
                spans = line["spans"]
                text = "".join(s["text"] for s in spans)
                if not text.strip():
                    continue
                s = max(spans, key=lambda v: len(v["text"].strip()))
                lines.append(
                    {
                        "id": f"p{p.number + 1}-{len(lines) + 1}",
                        "text": text.strip(),
                        "box": [round(x, 3) for x in line["bbox"]],
                        "size": round(s["size"], 3),
                        "color": s["color"],
                        "bold": bool(s["flags"] & 16),
                        "font": s["font"],
                        "horizontal": line["dir"][0] > 0.9999 and not line["wmode"],
                        "mixed": len(
                            {(v["font"], v["color"], v["size"]) for v in spans}
                        )
                        > 1,
                    }
                )
        pages.append(
            {
                "page": p.number + 1,
                "width": p.rect.width,
                "height": p.rect.height,
                "rotation": p.rotation,
                "images": len(p.get_image_info()),
                "needs_visual_review": True,
                "lines": lines,
            }
        )
    return {"sha256": digest(src), "pages": pages}


def render(doc, folder, dpi):
    require(36 <= dpi <= 600, "dpi must be 36..600")
    for p in doc:
        pix = p.get_pixmap(dpi=dpi, alpha=False)
        write_new(Path(folder) / f"page-{p.number + 1:03}.png", pix.tobytes("png"))


def norm(s):
    return "".join(s.split())


def tokens(s):
    return collections.Counter(re.findall(r"[+±−-]?[0-9]+(?:[.][0-9]+)*", s))


def checked_box(coords, bounds):
    box = pdf.Rect(coords)
    require(not box.is_empty and bounds.contains(box), f"invalid box {box}")
    return box


def wrap_words(font, text, width, size):
    """Keep explicit breaks, identifiers and numbers. Break only at spaces."""
    lines = []
    for paragraph in text.split("\n"):
        row = ""
        for word in paragraph.split(" "):
            candidate = f"{row} {word}" if row else word
            if row and word and font.text_length(candidate, fontsize=size) > width:
                lines.append(row.rstrip())
                row = word
            else:
                row = candidate
        lines.append(row)
    return "\n".join(lines)


def layout(font, text, box, size, minimum, align, leading=None):
    require(0 < minimum <= size <= 250, "invalid font size limits")
    require(align in ("left", "center", "right"), "invalid alignment")
    for c in set(text.replace("\n", "")):
        require(font.has_glyph(ord(c)), f"missing glyph {c!r} in {font.name}")
    rows = text.split("\n")
    require(all(r.strip() for r in rows), "use nonempty lines or an empty deletion")
    widths = [font.text_length(r, fontsize=1) for r in rows]
    require(leading is None or 1.0 <= leading <= 3.0, "invalid leading")
    step = max(leading or 1.18, font.ascender - font.descender)
    height = font.ascender - font.descender + step * (len(rows) - 1)
    z = min(size, box.width / max(widths), box.height / height)
    require(z + 0.001 >= minimum, f"overflow: needs {z:.2f}pt, minimum {minimum:.2f}pt")
    y = box.y0 + (box.height - height * z) / 2 + font.ascender * z
    factor = {"left": 0, "center": 0.5, "right": 1}[align]
    return [
        (box.x0 + (box.width - width * z) * factor, y + i * step * z, z, row)
        for i, (row, width) in enumerate(zip(rows, widths))
    ]


def patch(page, info, edits, fonts, min_scale):
    if not edits:
        return
    require(not page.rotation, "rotated pages require a custom transform")
    sources = {v["id"]: v for v in info["lines"]}
    require(set(edits) <= sources.keys(), "unknown source line")
    planned = []
    shared = {}
    fits = []
    obstacles = [pdf.Rect(v["box"]) for k, v in sources.items() if k not in edits]
    for key, edit in edits.items():
        item = sources[key]
        require(item["horizontal"], f"{key}: rotated text needs custom handling")
        text = edit["text"]
        require(isinstance(text, str), "replacement must be a string")
        if text == "":
            continue
        box = checked_box(edit.get("box", item["box"]), page.rect)
        for other in obstacles:
            overlap = box & other
            require(
                overlap.is_empty
                or overlap.height < 0.15 * min(box.height, other.height),
                f"{key}: target overlaps another line {other}",
            )
        obstacles.append(box)
        face = "bold" if edit.get("bold", item["bold"]) else "regular"
        font = fonts.get(face, fonts["regular"])
        size = edit.get("size", item["size"])
        color = edit.get("color", item["color"])
        require(isinstance(color, int) and 0 <= color <= 0xFFFFFF, "invalid RGB color")
        try:
            rows = layout(
                font,
                text,
                box,
                size,
                edit.get("min_size", size * min_scale),
                edit.get("align", "left"),
                edit.get("leading"),
            )
        except ValueError as e:
            raise ValueError(f"{key}: {e}") from e
        group = edit.get("group")
        if group:
            require(isinstance(group, str), "invalid paragraph group")
            shared[group] = min(shared.get(group, size), rows[0][2])
        fits.append((key, face, font, rows, color, box, size))
    for key, face, font, rows, color, box, size in fits:
        edit = edits[key]
        group = edit.get("group")
        if group:
            minimum = edit.get("min_size", size * min_scale)
            require(
                shared[group] >= minimum - 0.001,
                f"{key}: group below minimum font size",
            )
            rows = layout(
                font,
                edit["text"],
                box,
                shared[group],
                shared[group],
                edit.get("align", "left"),
                edit.get("leading"),
            )
        planned.append((face, font, rows, pdf.sRGB_to_pdf(color)))
    # Strike a narrow band inside each line, preserving rules and bitmap pixels.
    for key in edits:
        b = checked_box(sources[key]["box"], page.rect)
        y = (b.y0 + b.y1) / 2
        page.add_redact_annot(
            (b.x0, y - 0.25, b.x1, y + 0.25), fill=False, cross_out=False
        )
    page.apply_redactions(images=0, graphics=0, text=0)
    expected = norm("".join(v["text"] for k, v in sources.items() if k not in edits))
    require(
        norm(page.get_text(flags=0)) == expected,
        f"page {page.number + 1}: removal changed unrelated text or left residue",
    )
    names = {f[4] for f in page.get_fonts()}
    keys = {}
    for face, font, rows, rgb in planned:
        if face not in keys:
            key = "Layout" + face
            while key in names:
                key += "X"
            page.insert_font(fontname=key, fontbuffer=font.buffer)
            keys[face] = key
        for x, y, z, row in rows:
            page.insert_text((x, y), row, fontsize=z, fontname=keys[face], color=rgb)


def plan_for(doc, src, path):
    plan = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    require(
        set(plan) <= {"sha256", "edits", "metadata", "bookmarks"},
        "unexpected plan field",
    )
    require(isinstance(plan["edits"], dict), "edits must be an object")
    require(plan["sha256"] == digest(src), "wrong source SHA-256")
    info = inspect(doc, src)["pages"]
    ids = {v["id"]: p["page"] for p in info for v in p["lines"]}
    grouped = collections.defaultdict(dict)
    for key, edit in plan["edits"].items():
        require(key in ids, f"unknown id {key}")
        require(
            set(edit)
            <= {
                "text",
                "size",
                "bold",
                "align",
                "min_size",
                "color",
                "box",
                "leading",
                "group",
            },
            f"{key}: unknown edit field",
        )
        grouped[ids[key]][key] = edit
    return plan, info, grouped


def verify(original, result, plan, info, grouped):
    require(len(original) == len(result), "page count changed")
    for p, q, data in zip(original, result, info):
        n = data["page"]
        require(
            p.rect == q.rect and p.rotation == q.rotation, f"page {n}: geometry changed"
        )
        text = q.get_text(flags=0)
        expected = "".join(grouped[n].get(v["id"], v)["text"] for v in data["lines"])
        require(
            collections.Counter(norm(text)) == collections.Counter(norm(expected)),
            f"page {n}: extracted characters differ from plan",
        )
        original_lines = {v["id"]: v for v in data["lines"]}
        group_sizes = {}
        for key, edit in grouped[n].items():
            if edit["text"]:
                target = pdf.Rect(edit.get("box", original_lines[key]["box"]))
                if edit.get("group"):
                    spans = [
                        s
                        for b in q.get_text(
                            "dict", clip=target + (-1, -1, 1, 1), flags=0
                        )["blocks"]
                        for line in b["lines"]
                        for s in line["spans"]
                        if s["text"].strip()
                    ]
                    require(spans, f"{key}: missing paragraph")
                    z = group_sizes.setdefault(edit["group"], spans[0]["size"])
                    require(
                        all(abs(s["size"] - z) < 0.01 for s in spans),
                        f"{key}: inconsistent paragraph size",
                    )
                nearby = q.get_text("text", clip=target + (-1, -1, 1, 1), flags=0)
                require(
                    norm(edit["text"]) in norm(nearby),
                    f"{key}: missing at target location",
                )
            for line in edit["text"].splitlines():
                require(norm(line) in norm(text), f"{key}: missing text")
        require(
            tokens(p.get_text(flags=0)) == tokens(text),
            f"page {n}: numeric values changed",
        )
        if not grouped[n]:
            require(
                p.get_pixmap().digest == q.get_pixmap().digest,
                f"page {n}: rendering changed",
            )
    if "metadata" in plan:
        for field in (
            "author",
            "title",
            "subject",
            "creator",
            "producer",
            "keywords",
            "creationDate",
            "modDate",
        ):
            require(
                (result.metadata.get(field) or "") == plan["metadata"].get(field, ""),
                f"metadata mismatch: {field}",
            )
        require(not result.get_xml_metadata(), "document XMP remains")
    if "bookmarks" in plan:
        require(result.get_toc() == plan["bookmarks"], "bookmark mismatch")
    print(
        f"Checked {len(result)} pages and {len(plan['edits'])} edits. Visual review still required."
    )


def run():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    for mode in ("inspect", "render", "build", "verify"):
        arg = sub.add_parser(mode)
        arg.add_argument("source")
        if mode in ("build", "verify"):
            arg.add_argument("plan")
        arg.add_argument("output")
        if mode == "build":
            arg.add_argument("--font", required=True)
            arg.add_argument("--bold")
            arg.add_argument("--min-scale", type=float, default=0.8)
        if mode == "render":
            arg.add_argument("--dpi", type=int, default=144)
    a = cli.parse_args()
    pdf.TOOLS.set_small_glyph_heights(False)
    with pdf.open(a.source) as doc:
        require(doc.is_pdf and not doc.needs_pass, "expected a readable PDF")
        if a.action == "render":
            return render(doc, a.output, a.dpi)
        if a.action == "inspect":
            data = inspect(doc, a.source)
            return write_new(
                a.output, json.dumps(data, ensure_ascii=False, indent=2).encode()
            )
        plan, info, grouped = plan_for(doc, a.source, a.plan)
        if a.action == "verify":
            with pdf.open(a.output) as result:
                return verify(doc, result, plan, info, grouped)
        require(not Path(a.output).exists(), "output already exists")
        require(
            not doc.is_form_pdf
            and doc.get_sigflags() <= 0
            and not doc.metadata.get("encryption"),
            "forms, signatures or encryption require a separate workflow",
        )
        require(
            not any(p.first_annot for p in doc),
            "review existing annotations before editing",
        )
        require(0 < a.min_scale <= 1, "invalid minimum scale")
        fonts = {"regular": pdf.Font(fontfile=a.font)}
        if a.bold:
            fonts["bold"] = pdf.Font(fontfile=a.bold)
        for p, data in zip(doc, info):
            patch(p, data, grouped[data["page"]], fonts, a.min_scale)
        if "metadata" in plan:
            require(
                set(plan["metadata"]) <= {"title", "author", "subject", "keywords"},
                "bad metadata",
            )
            doc.set_metadata({})
            doc.set_metadata(plan["metadata"])
            doc.del_xml_metadata()
        if "bookmarks" in plan:
            doc.set_toc(plan["bookmarks"])
        if plan["edits"]:
            doc.subset_fonts()
        blob = doc.tobytes(garbage=4, deflate=True)
        with pdf.open(a.source) as src, pdf.open(stream=blob, filetype="pdf") as output:
            verify(src, output, plan, info, grouped)
        write_new(a.output, blob)


if __name__ == "__main__":
    try:
        run()
    except (ValueError, KeyError, OSError, RuntimeError) as error:
        sys.exit(f"layout: {error}")
