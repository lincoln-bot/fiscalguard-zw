import json
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from scripts.evaluate_receipts import evaluate


def fixtures(folder):
    cases = json.loads((Path(__file__).parent / "layouts/reference.json").read_text())
    for case in cases:
        pdf = Canvas(str(folder / case["files"][0]))
        for i, line in enumerate(case.pop("lines")):
            pdf.drawString(
                42, 780 - i * 24, line.format(buyer="2" * 10, supplier="1" * 10)
            )
        pdf.save()
    (folder / "ground_truth.json").write_text(json.dumps(cases))
    return cases


def test_layouts(tmp_path):
    fixtures(tmp_path)
    report = evaluate(tmp_path)
    print(report["overall"])
    assert report["gate"] == "PASS" and report["overall"]["false_flags"] == 0
    assert len(report["layouts"]) == 3
    assert all(m["accuracy"] == 1 for m in report["overall"]["fields"].values())


def test_empty_and_wrong_decisions(tmp_path, monkeypatch):
    labels = tmp_path / "ground_truth.json"
    labels.write_text("[]")
    assert evaluate(tmp_path)["gate"] == "UNMEASURED"
    cases = fixtures(tmp_path)
    cases[0]["status"] = "APPROVED"
    cases[2]["status"] = "FLAGGED"
    labels.write_text(json.dumps(cases))
    report = evaluate(tmp_path)
    assert report["gate"] == "FAIL"
    assert report["overall"]["false_flags"] == report["overall"]["false_approvals"] == 1
