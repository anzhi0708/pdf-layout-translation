"""Generate a synthetic bilingual example, then exercise the installed CLI."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf as pdf

CLI = Path(__file__).resolve().parents[1] / "scripts/layout.py"


def cli(*args, fail=""):
    result = subprocess.run(
        [sys.executable, "-X", "utf8", CLI, *args],
        check=False,
        capture_output=True,
        encoding="utf-8",
    )
    if fail:
        assert result.returncode and fail in result.stderr, result.stderr
    elif result.returncode:
        raise RuntimeError(result.stderr)


def demo(folder):
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / "source.pdf"
    assert not path.exists(), "use an empty demo folder"
    font = folder / "sample.ttf"
    with font.open("xb") as stream:
        stream.write(pdf.Font("korea").buffer)
    with pdf.open() as doc:
        p = doc.new_page(width=420, height=220)
        p.insert_font(fontname="Demo", fontfile=str(font))
        p.draw_rect((25, 25, 395, 76), color=None, fill=(0.04, 0.23, 0.43))
        p.insert_text(
            (40, 58), "显示控制器", fontsize=19, fontname="Demo", color=(1, 1, 1)
        )
        for y in (96, 137, 178):
            p.draw_line((25, y), (395, y), width=0.6)
        for x in (25, 208, 395):
            p.draw_line((x, 96), (x, 178), width=0.6)
        for y, left, right in [
            (122, "输出分辨率", "1920 x 1080"),
            (163, "刷新率", "3840 Hz"),
        ]:
            p.insert_text((40, y), left, fontsize=12, fontname="Demo")
            p.insert_text((230, y), right, fontsize=12)
        doc.new_page(width=420, height=220).insert_text((25, 45), "A1  B2  C3")
        doc.set_metadata({"producer": "test", "author": "source"})
        doc.subset_fonts()
        doc.save(path, garbage=4, deflate=True)
    layout = folder / "layout.json"
    cli("inspect", path, layout)
    data = json.loads(layout.read_text(encoding="utf8"))
    plan = {
        "sha256": data["sha256"],
        "metadata": {"title": "제품 정보"},
        "bookmarks": [[1, "제품 정보", 1]],
        "edits": {
            "p1-1": {"text": "디스플레이 컨트롤러", "box": [40, 32, 380, 69]},
            "p1-2": {"text": "출력 해상도", "box": [40, 100, 196, 133]},
            "p1-4": {"text": "주사율", "box": [40, 141, 196, 174]},
        },
    }
    edits = folder / "plan.json"
    output = folder / "translated.pdf"
    edits.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf8")
    cli("build", path, edits, output, "--font", font)
    cli("verify", path, edits, output)
    cli("render", path, folder / "before", "--dpi", "110")
    cli("render", output, folder / "after", "--dpi", "110")
    assert (folder / "before/page-002.png").read_bytes() == (
        folder / "after/page-002.png"
    ).read_bytes()
    with pdf.open(output) as doc:
        assert "显示控制器" not in doc[0].get_text()
        assert "출력 해상도" in doc[0].get_text()
        assert len(doc[0].get_drawings()) == 7
    cli("build", path, edits, output, "--font", font, fail="output already exists")
    cases = [
        ({"text": "A" * 100}, "overflow"),
        ({"text": "123"}, "numeric values changed"),
        ({"text": "ABC", "box": [20, 110, 390, 130]}, "overlaps"),
        ({"text": "ABC", "box": [-5, 30, 300, 60]}, "invalid box"),
        ({"text": "\U0010ffff"}, "missing glyph"),
    ]
    with TemporaryDirectory() as temp:
        invalid = Path(temp) / "invalid.json"
        rejected = Path(temp) / "rejected.pdf"
        for change, reason in cases:
            plan["edits"]["p1-1"] = change
            invalid.write_text(json.dumps(plan), encoding="utf8")
            cli("build", path, invalid, rejected, "--font", font, fail=reason)
            assert not rejected.exists()
        plan["sha256"] = "wrong"
        invalid.write_text(json.dumps(plan), encoding="utf8")
        cli("build", path, invalid, rejected, "--font", font, fail="wrong source")
    print(
        "PASS: inspect, build, verify, render, metadata, bookmarks, graphics, unchanged page and 7 rejection cases"
    )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        demo(Path(sys.argv[1]))
    else:
        with TemporaryDirectory() as t:
            demo(Path(t))
