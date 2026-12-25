"""Recover table interiors from vector rules, including split and filled rules."""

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
