import ast
import os
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI_FILE = os.path.join(ROOT_DIR, "wdb-downloader.py")

HANDLERS = (
    "_auto_cek_update_appimage_startup",
    "aksi_cek_update_appimage_manual",
    "_tampilkan_dialog_update_appimage",
)


def _collect_top_level_name_refs(tree, target_name):
    refs = []

    def visit(node, in_lambda=False, in_nested_def=False):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            # Definitions at module top level are handled separately; do not
            # look for references inside any nested definition body.
            return
        if isinstance(node, ast.Lambda):
            # References inside lambda bodies do not need the name to exist
            # at module parse time.
            return
        if isinstance(node, ast.Name) and node.id == target_name:
            refs.append(node.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child)

    for stmt in tree.body:
        visit(stmt)
    return refs


class TestAppImageUiStaticOrder(unittest.TestCase):
    def test_handlers_defined_at_top_level_before_references(self):
        with open(UI_FILE, encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=UI_FILE)

        defined = {}
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in HANDLERS:
                defined[node.name] = node.lineno

        for name in HANDLERS:
            self.assertIn(name, defined, "{} is not defined at top level".format(name))

        for name in ("_auto_cek_update_appimage_startup", "aksi_cek_update_appimage_manual"):
            refs = _collect_top_level_name_refs(tree, name)
            self.assertTrue(refs, "no top-level reference found for {}".format(name))
            for lineno in refs:
                self.assertLess(
                    defined[name],
                    lineno,
                    "{} is defined at {} but referenced at {}".format(name, defined[name], lineno),
                )


if __name__ == "__main__":
    unittest.main()
