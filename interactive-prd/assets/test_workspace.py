"""Run with python -I -B -X utf8 assets/test_workspace.py."""
from contextlib import closing, redirect_stdout
from copy import deepcopy
import io
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

ws = runpy.run_path(str(Path(__file__).with_name("workspace.py")))
save = ws["transaction"]


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "项目" / "prd"
        self.cfg = dict(id="demo", version="0.1", title="Demo", objects={"tasks": ["grid"]})
        graph = dict(controls=[
            dict(id="cell", title="Field", kind="input", order=0, parentId="row"),
            dict(id="row", title="Row", kind="row", order=0, parentId="grid"),
            dict(id="grid", title="Grid", kind="table", order=0, parentId=None)
        ], interactions=[dict(id="edit", fromId="cell", event="change", action="update",
                              toId="grid", condition="")],
           flows=[dict(id="flow", interactionId="edit", inputs=[], reads=[], writes=["value"],
                       outputs=[dict(controlId="row", fields=["changed"])], onError="")])
        seed = dict(id="demo", version="0.1", structure=graph)
        with redirect_stdout(io.StringIO()):
            self.start = ws["initialize"](self.root, self.cfg, seed)
        with closing(ws["connect"](self.root)) as db:
            self.data = ws["load"](db)
        self.data["revision"] += 1
        self.submission = dict(records=self.data, expected=self.start["etag"])

    def test_containment_is_separate_from_effects(self):
        with closing(ws["connect"](self.root)) as db:
            tree = ws["inspect_control"](db, "grid")
            self.assertEqual((tree["directCount"], tree["totalCount"]), (1, 2))
            self.assertEqual(tree["incoming"][0]["from_id"], "cell")
            self.assertEqual([c["depth"] for c in tree["descendants"]], [1, 2])
            self.assertEqual(ws["inspect_control"](db, "row")["incoming"][0]["relation"], "output")
        with self.assertRaises(ValueError):
            ws["initialize"](self.root, self.cfg, {})
        self.assertEqual(save(self.root, check=True), self.start)

    def test_invalid_graph_and_missing_snapshot_roll_back(self):
        for key, value in (("parentId", "cell"), ("parentId", "missing")):
            delta = deepcopy(self.submission)
            delta["records"]["structure"]["controls"][-1][key] = value
            with self.assertRaises(ValueError):
                save(self.root, delta)
        self.data["editions"].append(dict(name="0.1", next="0.2", note="", time="2026-01-01T00:00:00Z",
                                          controls=[], logs=[], snapshot="a" * 32))
        with self.assertRaises(ValueError):
            save(self.root, self.submission)
        self.assertEqual(save(self.root, check=True), self.start)

    def test_agent_edits_do_not_close_versions_or_replace_baselines(self):
        edit = deepcopy(self.submission)
        edit["records"]["revision"] = 0
        apply = ws["apply_edit"]
        self.assertEqual(apply(self.root, edit), self.start)
        changed = deepcopy(edit)
        changed["records"]["baseName"] = "reset"
        with self.assertRaises(ValueError):
            apply(self.root, changed)
        edit["records"]["structure"]["controls"][0]["title"] = "新名称"
        self.assertEqual(apply(self.root, edit)["revision"], 1)
        with closing(ws["connect"](self.root)) as db:
            current = ws["load"](db)
        self.assertEqual(current["history"][-1]["ids"], ["cell"])
        self.assertEqual(current["baseStructure"], self.data["baseStructure"])
        self.assertEqual(current["editions"], [])
        with self.assertRaises(ws["Conflict"]):
            apply(self.root, edit)

    def test_conflicting_save_and_rebuild(self):
        self.data["structure"]["controls"][0]["title"] = "新标题"
        result = save(self.root, self.submission)
        with self.assertRaises(ws["Conflict"]):
            save(self.root, self.submission)
        self.assertEqual(result["revision"], 1)
        with closing(ws["connect"](self.root)) as db:
            self.assertEqual(ws["load"](db), self.data)
        catalog = self.root / "runtime/project-data.js"
        catalog.write_text("old", encoding="utf-8")
        with self.assertRaises(ValueError):
            save(self.root, check=True)
        self.assertEqual(save(self.root), result)
        self.assertIn("新标题", catalog.read_text(encoding="utf-8"))

    def test_failed_publication_restores_sqlite_and_views(self):
        self.data["structure"]["controls"][0]["title"] = "不要保存"
        def fail_on_reader(path, content):
            if path.name == "project-data.js" and isinstance(content, str):
                raise OSError("simulated read-only file")
            ws["write"](path, content)
        with patch.dict(save.__globals__, write=fail_on_reader):
            with self.assertRaises(OSError):
                save(self.root, self.submission)
        self.assertEqual(save(self.root, check=True), self.start)


if __name__ == "__main__":
    unittest.main()
