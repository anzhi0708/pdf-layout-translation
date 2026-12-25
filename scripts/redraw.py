"""Relabel explicitly selected regions in embedded RGB images."""

import argparse
import json
import re
import sys
from pathlib import Path

import layout as core
import pymupdf as pdf


def paint(doc, ref, items, fonts):
    # Retain original decoded samples outside each rectangle, even for
    # preblended soft masks. A mask may be shared with unrelated artwork.
    def samples(xref, space, channels):
        kind, cs = doc.xref_get_key(xref, "ColorSpace")
        if kind == "xref":
            cs = doc.xref_object(int(cs.split()[0])).strip()
        icc = re.fullmatch(r"\[\s*/ICCBased\s+(\d+)\s+\d+\s+R\s*\]", cs)
        if icc:
            profile = int(icc.group(1))
            core.require(
                doc.xref_get_key(profile, "N")[1] == str(channels),
                "ICC channels differ",
            )
            cs = doc.xref_get_key(profile, "Alternate")[1]
        core.require(
            cs == space
            and doc.xref_get_key(xref, "BitsPerComponent")[1] == "8"
            and doc.xref_get_key(xref, "Decode")[0] == "null",
            "expected plain 8-bit " + space,
        )
        w, h = (int(doc.xref_get_key(xref, k)[1]) for k in ("Width", "Height"))
        core.require(0 < w * h <= 40000000, "invalid or oversized image")
        raw = bytearray(doc.xref_stream(xref))
        core.require(len(raw) == w * h * channels, "unexpected sample count")
        return w, h, raw

    width, height, rgb = samples(ref, "/DeviceRGB", 3)
    kind, raw = doc.xref_get_key(ref, "SMask")
    core.require(
        doc.xref_get_key(ref, "Mask")[0] == "null" and kind in ("null", "xref"),
        "unsupported mask",
    )
    alpha = None
    preblend = False
    if kind == "xref":
        mask = int(raw.split()[0])
        w, h, alpha = samples(mask, "/DeviceGray", 1)
        core.require((width, height) == (w, h), "mask dimensions differ")
        matte = doc.xref_get_key(mask, "Matte")[1]
        preblend = matte != "null"
        if preblend:
            core.require(
                [float(v) for v in matte.strip("[]").split()] == [0, 0, 0],
                "unsupported matte",
            )
    boxes = []
    for item in items:
        core.require(
            set(item)
            <= {
                "box",
                "text",
                "size",
                "min_size",
                "color",
                "fill",
                "align",
                "bold",
                "leading",
                "wrap",
            },
            "unknown label field",
        )
        box = core.checked_box(item["box"], pdf.Rect(0, 0, width, height))
        core.require(
            all(isinstance(v, int) for v in item["box"]), "integer pixel box required"
        )
        core.require(
            not any(r.intersects(box) for r in boxes), "overlapping label regions"
        )
        boxes.append(box)
        fill = item["fill"]
        core.require(
            fill is not None or alpha is not None, "transparent fill needs soft mask"
        )
        size = item["size"]
        font = fonts["bold" if item.get("bold") else "regular"]
        area = pdf.Rect(0, 0, box.width, box.height)
        core.require(item["text"].strip(), "empty label")
        if item.get("wrap"):
            item["text"] = core.wrap_words(font, item["text"], area.width, size)
        rows = core.layout(
            font,
            item["text"],
            area,
            size,
            item.get("min_size", size * 0.8),
            item.get("align", "left"),
            item.get("leading", 1.4),
        )
        with pdf.open() as layer:
            page = layer.new_page(width=area.width, height=area.height)
            if fill is not None:
                core.require(0 <= fill <= 0xFFFFFF, "invalid fill")
                page.draw_rect(area, color=None, fill=pdf.sRGB_to_pdf(fill))
            page.insert_font(fontname="Label", fontbuffer=font.buffer)
            color = item.get("color", 0)
            core.require(0 <= color <= 0xFFFFFF, "invalid color")
            for x, y, z, row in rows:
                page.insert_text(
                    (x, y),
                    row,
                    fontsize=z,
                    fontname="Label",
                    color=pdf.sRGB_to_pdf(color),
                )
            transparent = fill is None
            patch = page.get_pixmap(alpha=transparent)
            data = patch.samples
            x0, y0, x1, y1 = item["box"]
            for j in range(y1 - y0):
                lo = (y0 + j) * width + x0
                hi = lo + x1 - x0
                row = data[j * patch.stride : (j + 1) * patch.stride]
                if alpha is not None:
                    alpha[lo:hi] = (
                        row[3::4] if transparent else bytes([255]) * (hi - lo)
                    )
                if transparent:
                    if preblend:
                        for i in range(3):
                            rgb[3 * lo + i : 3 * hi : 3] = row[i::4]
                    else:
                        rgb[3 * lo : 3 * hi] = color.to_bytes(3, "big") * (hi - lo)
                else:
                    rgb[3 * lo : 3 * hi] = row
    if alpha is not None:
        new = doc.get_new_xref()
        doc.update_object(new, doc.xref_object(mask))
        doc.update_stream(new, bytes(alpha))
        doc.xref_set_key(ref, "SMask", f"{new} 0 R")
    doc.update_stream(ref, bytes(rgb))


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "labels", "output"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--font", required=True)
    parser.add_argument("--bold")
    a = parser.parse_args()
    plan = json.loads(a.labels.read_text(encoding="utf-8-sig"))
    core.require(plan["sha256"] == core.digest(a.source), "wrong source")
    core.require(
        plan["images"] and not a.output.exists(), "empty plan or output already exists"
    )
    fonts = {"regular": pdf.Font(fontfile=a.font)}
    if a.bold:
        fonts["bold"] = pdf.Font(fontfile=a.bold)
    with pdf.open(a.source) as doc:
        core.require(
            doc.is_pdf
            and not doc.needs_pass
            and not doc.is_form_pdf
            and doc.get_sigflags() <= 0
            and not doc.metadata.get("encryption")
            and not any(p.first_annot for p in doc),
            "unsupported document protection, form or annotation",
        )
        placements = {}
        for p in doc:
            for im in p.get_image_info(xrefs=True):
                placements.setdefault(im["xref"], []).append(p.number + 1)
        touched = set()
        seen = set()
        for spec in plan["images"]:
            ref = spec["xref"]
            core.require(
                ref > 0 and ref not in seen and ref in placements,
                "invalid or repeated xref",
            )
            seen.add(ref)
            core.require(
                sorted(spec["pages"]) == placements[ref],
                "confirm all placements, including repeated page numbers",
            )
            core.require(spec["labels"], "missing labels")
            touched.update(placements[ref])
            paint(doc, ref, spec["labels"], fonts)

        blob = doc.tobytes(garbage=4, deflate=True)
    with pdf.open(a.source) as src, pdf.open(stream=blob, filetype="pdf") as dst:
        core.require(
            len(src) == len(dst)
            and src.metadata == dst.metadata
            and src.get_toc() == dst.get_toc(),
            "document properties changed",
        )
        for p, q in zip(src, dst):
            core.require(
                p.rect == q.rect and p.get_text() == q.get_text(),
                "native text or dimensions changed",
            )
            if p.number + 1 not in touched:
                core.require(
                    p.get_pixmap().digest == q.get_pixmap().digest,
                    "unexpected change on another page",
                )
    core.write_new(a.output, blob)
    print(
        "Relabeled pages",
        sorted(touched),
        "- inspect rendered differences and review raster text manually",
    )


if __name__ == "__main__":
    try:
        run()
    except (ValueError, KeyError, RuntimeError, OSError, TypeError) as exc:
        sys.exit(f"redraw: {exc}")
