"""Run the original smoke suite and exercise resumable local translation."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import smoke

FLOW = smoke.CLI.with_name("flow.py")


def run(*args, fail=""):
    r = subprocess.run(
        [sys.executable, "-X", "utf8", FLOW, *args],
        check=False,
        capture_output=True,
        encoding="utf8",
    )
    if fail:
        assert r.returncode and fail in r.stderr, r.stderr
    elif r.returncode:
        raise RuntimeError(r.stderr)
    return r.stdout


def test_flow():
    with TemporaryDirectory() as folder:
        d = Path(folder)
        smoke.demo(d)
        w = d / "work"
        source = d / "source.pdf"
        batch = d / "batch.json"
        font = d / "sample.ttf"
        plan = json.loads((d / "plan.json").read_text(encoding="utf8"))
        plan.pop("sha256")
        init = ["init", w, source, "--scope", "han", "--layout", d / "layout.json"]
        assert "0/3" in run(*init)
        assert "p1-1" in run("page", w, "1")
        with smoke.pdf.open() as doc:
            page = doc.new_page()
            for i in range(5):
                page.draw_line((20, 20 + i * 40), (420, 20 + i * 40))
                page.draw_line((20 + i * 100, 20), (20 + i * 100, 180))
            for i in range(4):
                for j in range(4):
                    page.insert_text((30 + j * 100, 45 + i * 40), "Label")
            doc.save(d / "grid.pdf")
        assert "0/1" in run("init", d / "grid", d / "grid.pdf")
        grid = json.loads((d / "grid/state.json").read_text(encoding="utf8"))
        assert len(grid["cells"]) == 16 and len(grid["groups"]["p1-1"]) == 16
        run("probe", w)
        assert "manual-review" in run("probe", w, "unavailable")

        def send(obj, fail=""):
            batch.write_text(json.dumps(obj), encoding="utf8")
            return run("apply", w, batch, fail=fail)

        send({"p1-1": "제어기", "p1-2": "123"}, fail="numeric change")
        assert "0/3" in run("next", w)
        send({"p1-1": "제어기"})
        assert "1/3" in run(*init)
        send({"p1-1": None}, fail="--replace")

        def draft(label, *args, fail=""):
            return run("draft", w, label, "--font", font, *args, fail=fail)

        draft("first")
        assert (w / "first/draft.pdf").exists()
        draft("pending", "--strict", fail="strict build blocked")
        assert not (w / "pending/candidate.pdf").exists()
        send({"p1-2": "출력 해상도", "p1-4": "주사율"})
        batch.write_text(
            json.dumps({"edits": {"p1-1": {"text": "X" * 200}}}), encoding="utf8"
        )
        draft("bad", "--strict", "--overrides", batch, fail="strict build blocked")
        batch.write_text(json.dumps(plan), encoding="utf8")
        draft("done", "--strict", "--overrides", batch, "--no-han")
        assert (w / "done/audit.json").exists()
        smoke.cli("verify", source, w / "done/plan.json", w / "done/candidate.pdf")
        crop = [
            "crop",
            source,
            d / "clip.png",
            "--unit",
            "px",
            "--box",
            "0",
            "0",
            "200",
            "80",
        ]
        run(*crop, fail="--raster-size")
        assert "200 x 80" in run(*crop, "--raster-size", "840", "440")
        run(
            "crop",
            d / "before/page-001.png",
            d / "png.png",
            "--unit",
            "px",
            "--box",
            "5",
            "5",
            "100",
            "100",
        )
        run(
            "crop",
            source,
            d / "bad.png",
            "--box",
            "800",
            "600",
            "900",
            "700",
            fail="outside",
        )
        assert not (d / "bad.png").exists()
        assert "0/6" in run("init", d / "all", source, "--no-tables")
        print(
            "PASS: batches, tables, resume, partial draft, strict gates, vision fallback, crops and verification"
        )


if __name__ == "__main__":
    test_flow()
