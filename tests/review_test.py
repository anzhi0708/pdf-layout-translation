"""Synthetic regression cases for table layout, review and embedded labels."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf as pdf

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def command(name, *args, error=""):
    r = subprocess.run(
        [sys.executable, "-X", "utf8", SCRIPTS / (name + ".py"), *args],
        encoding="utf8",
        capture_output=True,
        check=False,
    )
    if error:
        assert r.returncode and error in r.stderr, r.stderr
    else:
        assert not r.returncode, r.stderr


def save(path, data):
    path.write_text(json.dumps(data), encoding="utf8")
    return path


def read(path):
    return json.loads(path.read_bytes())


def test_review():
    with TemporaryDirectory() as folder:
        w = Path(folder)
        font = w / "example.ttf"
        font.write_bytes(pdf.Font("korea").buffer)
        src = w / "source.pdf"
        with pdf.open() as doc:
            p = doc.new_page(width=340, height=230)
            for x in (20, 100, 320):
                p.draw_rect((x, 20, x + 0.5, 100), fill=(0, 0, 0), color=None)
            for y in (20, 100):
                p.draw_line((20, y), (320, y))
            p.insert_font(fontname="CJK", fontfile=str(font))
            p.insert_text((106, 45), "说明", fontname="CJK", fontsize=12)
            p.insert_text((106, 75), "修改", fontname="CJK", fontsize=12)
            p.insert_text((25, 135), "产品", fontname="CJK", fontsize=12)
            pix = pdf.Pixmap(pdf.csRGB, 200, 40, bytes([10, 20, 30]) * 8000, False)
            mask = pdf.Pixmap(pdf.csGRAY, 200, 40, bytes([120]) * 8000, False)
            ref = p.insert_image(
                (20, 180, 220, 220), stream=pix.tobytes("png"), mask=mask.tobytes("png")
            )
            doc.new_page(width=340, height=230).insert_image(
                (20, 180, 220, 220), xref=ref
            )
            doc.new_page(width=340, height=230).insert_text((20, 30), "Keep")
            doc.save(src)
        sha = hashlib.sha256(src.read_bytes()).hexdigest()
        plan = save(
            w / "plan.json",
            {
                "sha256": sha,
                "edits": {
                    "p1-1": {"text": "Label", "box": [96, 25, 318, 52]},
                    "p1-2": {"text": "Update", "box": [96, 58, 318, 86]},
                    "p1-3": {
                        "text": "First line\nNext line",
                        "box": [25, 105, 315, 170],
                    },
                },
            },
        )
        refined = w / "fixed.json"
        command("review", "refine", src, plan, refined)
        edits = read(refined)["edits"]
        assert edits["p1-1"]["box"][0] >= 103 and edits["p1-2"]["box"][0] >= 103
        assert edits["p1-3"]["leading"] == 1.55
        rules = save(
            w / "terms.json",
            {
                "terms": {"说明": ["Description", "Note"]},
                "avoid": {"Update": "Revision"},
            },
        )
        for source, expected in [(plan, True), (refined, False)]:
            out = source.with_suffix(".pdf")
            report = w / (source.stem + "-audit.json")
            command("layout", "build", src, source, out, "--font", font)
            command(
                "review",
                "audit",
                src,
                out,
                report,
                "--no-han",
                "--rules",
                rules,
                "--strict",
                error="review findings",
            )
            flags = {r["kind"] for r in read(report)["findings"]}
            assert (
                {"term", "wording"} <= flags
                and ("cell" in flags) == expected
                and "residual" not in flags
            )
        command("review", "audit", src, src, w / "zh.json", "--no-han")
        assert "residual" in {r["kind"] for r in read(w / "zh.json")["findings"]}
        spec = {
            "xref": ref,
            "pages": [1],
            "labels": [
                {"box": [50, 0, 200, 40], "size": 18, "text": "Label", "fill": None}
            ],
        }
        labels = w / "labels.json"
        dst = w / "result.pdf"

        def redraw(error=""):
            save(labels, {"sha256": sha, "images": [spec]})
            command("redraw", src, labels, dst, "--font", font, error=error)

        redraw("all placements")
        spec["pages"] = [1, 2]
        spec["labels"][0]["text"] = "W" * 200
        redraw("overflow")
        spec["labels"][0]["text"] = "Label"
        redraw()
        with pdf.open(src) as before, pdf.open(dst) as after:
            for i in (0, 1):
                assert (
                    before[i].get_pixmap(clip=(20, 180, 60, 220)).digest
                    == after[i].get_pixmap(clip=(20, 180, 60, 220)).digest
                )
        command(
            "review", "diff", src, dst, w / "delta.json", "--previews", w / "changes"
        )
        changes = read(w / "delta.json")["changes"]
        assert [c["page"] for c in changes] == [1, 2] and all(
            c["tiles_px"] for c in changes
        )
        assert len(list((w / "changes").glob("*.png"))) == 4
        command("review", "diff", src, src, w / "same.json")
        assert not read(w / "same.json")["changes"]
        print(
            "PASS: table overflow, leading, terms, source script, shared masks, image bounds, diff and previews"
        )


def test_paragraphs():
    with TemporaryDirectory() as folder:
        w = Path(folder)
        font = w / "test.ttf"
        font.write_bytes(pdf.Font("korea").buffer)
        src = w / "body.pdf"
        with pdf.open() as doc:
            page = doc.new_page(width=320, height=220)
            for y, text in [(22, "Title"), (52, "One"), (110, "Two"), (170, "Next")]:
                page.insert_text((24, y), text, fontsize=10)
            doc.save(src)
        edits = {
            "p1-2": {
                "text": "First line\nSecond line\nThird line",
                "box": [24, 40, 290, 89],
            },
            "p1-3": {"text": "Fourth line\nLast line", "box": [24, 97, 290, 122]},
        }
        plan = save(
            w / "plan.json",
            {"sha256": hashlib.sha256(src.read_bytes()).hexdigest(), "edits": edits},
        )
        fixed = w / "fixed.json"
        command("review", "refine", src, plan, fixed)
        assert read(fixed)["edits"]["p1-2"]["group"] == "p1-2"
        command("layout", "build", src, fixed, w / "result.pdf", "--font", font)
        with pdf.open(w / "result.pdf") as doc:
            sizes = [
                s["size"]
                for b in doc[0].get_text("dict", flags=0)["blocks"]
                for line in b["lines"]
                for s in line["spans"]
                if 30 < s["origin"][1] < 155
            ]
            assert (
                len(sizes) == 5 and max(sizes) - min(sizes) < 0.01 and min(sizes) > 9.8
            ), sizes
        print("PASS: adjacent paragraphs share one rendered size")


if __name__ == "__main__":
    test_paragraphs()
    test_review()
