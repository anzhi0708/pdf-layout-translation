"""Recover table interiors from vector rules, including split and filled rules."""

import itertools

import pymupdf as pdf


def cells(page, lines):
    if page.rotation or not lines:
        return {}
    vertical, horizontal = [], []
    for path in page.get_drawings():
        for item in path["items"]:
            if item[0] == "l":
                r = pdf.Rect(item[1], item[2]).normalize()
            elif item[0] == "re":
                r = pdf.Rect(item[1])
            else:
                continue
            if r.height >= 7 and (r.width <= 2 or "s" in path["type"]):
                for x in {r.x0, r.x1}:
                    vertical.append((x, r.y0, r.y1))
            if r.width >= 7 and (r.height <= 2 or "s" in path["type"]):
                for y in {r.y0, r.y1}:
                    horizontal.append((y, r.x0, r.x1))
    result = {}
    if not vertical or not horizontal:
        return result

    def pair(rules, pos, cross):
        hits = [v for v, a, b in rules if a - 0.6 <= cross <= b + 0.6]
        return max((v for v in hits if v < pos), default=None), min(
            (v for v in hits if v > pos), default=None
        )

    for line in lines:
        r = pdf.Rect(line["box"])
        x, y = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
        l, h = pair(vertical, x, y)
        t, b = pair(horizontal, y, x)
        if None in (l, h, t, b):
            continue
        cell = pdf.Rect(l, t, h, b)
        if not (cell + (-1, -1, 1, 1)).contains(r):
            continue
        if not all(
            any(
                abs(v - edge) < 1.5 and a <= lo + 2 and z >= hi - 2 for v, a, z in rules
            )
            for rules, edges, lo, hi in [
                (vertical, (l, h), t, b),
                (horizontal, (t, b), l, h),
            ]
            for edge in edges
        ):
            continue
        result[line["id"]] = list(cell)
    return result


def constrain(edit, line, cell, padding=3):
    """Keep original row bands when multiple labels occupy one cell."""
    box = pdf.Rect(edit.get("box", line["box"]))
    r = pdf.Rect(cell)
    safe = r + (padding, 1, -padding, -1)
    if safe.is_empty:
        raise ValueError("cell too narrow")
    # For left-aligned content preserve its source indent when possible.
    if edit.get("align", "left") == "left" and box.x0 < safe.x0:
        box.x0 = max(safe.x0, min(line["box"][0], safe.x0 + 4))
    box = box & safe
    if box.is_empty:
        raise ValueError("target outside source cell")
    edit["box"] = list(box)


def balance(page, lines, edits, cells):
    """Share vertical space only between adjacent, matching body paragraphs."""
    if page.rotation:
        return
    blocks = []
    for line in lines:
        key = line["id"]
        e = edits.get(key, {})
        text = e.get("text", "")
        if not text:
            continue
        box = pdf.Rect(e.get("box", line["box"]))
        if (
            key in cells
            or not line["horizontal"]
            or "\n" not in text
            or e.get("align", "left") != "left"
            or "size" in e
            or "group" in e
            or box.width < 12 * line["size"]
            or any(
                row.lstrip().startswith(("•", "−", "- ", "▪"))
                for row in text.splitlines()
            )
        ):
            continue
        style = (
            line["font"],
            line["size"],
            e.get("bold", line["bold"]),
            e.get("color", line["color"]),
            e.get("leading", 1.55),
        )
        blocks.append((key, box, style, text.count("\n") + 1))
    if len(blocks) < 2:
        return
    obstacles = [
        pdf.Rect(d["rect"]) + (-0.1, -0.1, 0.1, 0.1) for d in page.get_drawings()
    ]
    obstacles.extend(pdf.Rect(im["bbox"]) for im in page.get_image_info())
    runs = []
    for block in sorted(blocks, key=lambda b: b[1].y0):
        key, box, style, _ = block
        if runs:
            _, prev, old, _ = runs[-1][-1]
            gap = box.y0 - prev.y1
            if (
                old == style
                and abs(prev.x0 - box.x0) < 1
                and abs(prev.x1 - box.x1) < 1
                and 0 <= gap <= style[1] * 1.6
            ):
                seam = pdf.Rect(box.x0, prev.y1 - 1, box.x1, box.y0 + 1)
                if not any(seam.intersects(r) for r in obstacles):
                    runs[-1].append(block)
                    continue
        runs.append([block])
    for run in runs:
        if len(run) < 2:
            continue
        key = run[0][0]
        gaps = [b[1].y0 - a[1].y1 for a, b in itertools.pairwise(run)] + [0]
        # Only borrow verified whitespace between this run and its neighbours.
        first, last = run[0][1], run[-1][1]
        frame = pdf.Rect(first.x0, first.y0, first.x1, last.y1)
        keys = {k for k, _, _, _ in run}
        other = list(obstacles)
        for line in lines:
            k = line["id"]
            edit = edits.get(k, line)
            if k not in keys and edit["text"]:
                other.append(pdf.Rect(edit.get("box", line["box"])))
        nearby = [r for r in other if r.x0 < frame.x1 and r.x1 > frame.x0]
        if any(r.intersects(frame) for r in nearby):
            continue
        size, leading = run[0][2][1], run[0][2][-1]
        weights = [1.33 + (n - 1) * leading for _, _, _, n in run]
        available = sum(b.height for _, b, _, _ in run)
        need = max(0, size * sum(weights) - available)
        above = max((r.y1 for r in nearby if r.y1 <= frame.y0), default=frame.y0)
        below = min((r.y0 for r in nearby if r.y0 >= frame.y1), default=frame.y1)
        up = min(need, max(0, frame.y0 - above - 0.9 * size), 1.4 * size)
        down = min(need - up, max(0, below - frame.y1 - 0.5 * size), 0.5 * size)
        unit = (available + up + down) / sum(weights)
        top = frame.y0 - up
        for (k, b, _, _), gap, n in zip(run, gaps, weights):
            edits[k]["box"] = [b.x0, top, b.x1, top + n * unit]
            edits[k]["group"] = key
            top += n * unit + gap
