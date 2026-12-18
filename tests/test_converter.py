"""Unit + live judeccaFIR E2E tests for judecca-convert-web."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES_DIR = os.path.join(ROOT, "examples")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from judecca_convert_web import (
    ConvertOptions,
    SUPPORTED_LANGUAGES,
    SUPPORTED_TARGETS,
    convert_all_tiers,
    convert_file,
    convert_source,
    detect_language,
    find_judecca_bin,
    verify_code,
)
from judecca_convert_web.cli import main as cli_main
from judecca_convert_web.emitters import decode_ghost, decode_j9
from judecca_convert_web.registry import normalize_language

LANGS = ['typescript', 'javascript', 'html', 'css']
EXT_CASES = [('a.ts', 'typescript'), ('a.tsx', 'typescript'), ('a.js', 'javascript'), ('a.jsx', 'javascript'), ('a.mjs', 'javascript'), ('a.cjs', 'javascript'), ('a.html', 'html'), ('a.htm', 'html'), ('a.css', 'css')]
# (example file, expected printed value or None for build/check-only)
EXAMPLES = [('vector2d.ts', '70'), ('canvas_bars.js', None), ('dashboard.html', None), ('theme.css', None)]
FOREIGN_LANGS = ['rust', 'go', 'python', 'c', 'cpp', 'csharp', 'java']


def _locate_test_judecca():
    for candidate in (os.environ.get("JUDECCA_BIN"), "/tmp/Judecca-FIR/judeccaFIR", find_judecca_bin()):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


JUDECCA_BIN = _locate_test_judecca()


def _default_target(fname: str) -> str:
    return "jjs" if fname.endswith((".html", ".htm", ".css")) else "jds"


class TestRegistry(unittest.TestCase):
    def test_languages_registered(self) -> None:
        self.assertEqual(set(SUPPORTED_LANGUAGES), set(LANGS))

    def test_all_6_targets_registered(self) -> None:
        self.assertEqual(set(SUPPORTED_TARGETS), {"jds", "jai", "jud", "j9", "ghost", "jjs"})

    def test_extension_detection(self) -> None:
        for fname, lang in EXT_CASES:
            self.assertEqual(detect_language(fname, ""), lang)

    def test_foreign_languages_rejected(self) -> None:
        for lang in FOREIGN_LANGS:
            with self.assertRaises(ValueError):
                normalize_language(lang)


class TestConversion(unittest.TestCase):
    def test_examples_convert_to_all_tiers(self) -> None:
        for fname, _ in EXAMPLES:
            path = os.path.join(EXAMPLES_DIR, fname)
            for target in SUPPORTED_TARGETS:
                res = convert_file(path, ConvertOptions(target=target))
                self.assertTrue(res.code.strip(), f"{fname} -> {target} produced empty output")

    def test_j9_and_ghost_lossless_roundtrip(self) -> None:
        fname = EXAMPLES[0][0]
        with open(os.path.join(EXAMPLES_DIR, fname), encoding="utf-8") as f:
            src = f.read()
        tiers = convert_all_tiers(src, ConvertOptions(source_lang=detect_language(fname, src)))
        self.assertEqual(decode_j9(tiers["j9"].code), tiers["jud"].code)
        self.assertEqual(decode_ghost(tiers["ghost"].code), tiers["jud"].code)
        self.assertIn("JUDECCA-9", tiers["j9"].code)
        self.assertIn("\u200b", tiers["ghost"].code)

    def test_cli_modes(self) -> None:
        fname = EXAMPLES[0][0]
        stem = os.path.splitext(fname)[0]
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, stem + ".jds")
            self.assertEqual(cli_main([os.path.join(EXAMPLES_DIR, fname), "-o", out, "--report"]), 0)
            self.assertTrue(os.path.isfile(out))

            all_dir = os.path.join(d, "all_tiers")
            self.assertEqual(cli_main([os.path.join(EXAMPLES_DIR, fname), "--to", "all", "-o", all_dir]), 0)
            for ext in (".jds", ".jai", ".jud", ".j9", ".ghost.j9", ".jjs"):
                self.assertTrue(os.path.isfile(os.path.join(all_dir, stem + ext)), f"missing {ext}")

            batch = os.path.join(d, "batch")
            self.assertEqual(cli_main([EXAMPLES_DIR, "-o", batch]), 0)
            for ex, _ in EXAMPLES:
                ex_stem = os.path.splitext(ex)[0]
                ext = ".jjs" if _default_target(ex) == "jjs" else ".jds"
                self.assertTrue(os.path.isfile(os.path.join(batch, ex_stem + ext)), f"batch missing {ex}")

    def test_html_modes_canvas_gui_http(self) -> None:
        html_path = os.path.join(EXAMPLES_DIR, "dashboard.html")
        r_jjs = convert_file(html_path, ConvertOptions(target="jjs", fir_domain="localhost"))
        for tok in ("web_clear", "web_rect", "fir_decoy_guard", "function scoreBonus"):
            self.assertIn(tok, r_jjs.code)
        r_gui = convert_file(html_path, ConvertOptions(target="jds", html_mode="gui"))
        self.assertIn("gui_open", r_gui.code)
        self.assertIn("gui_rect", r_gui.code)
        self.assertTrue(r_gui.needs_stdlib)
        r_http = convert_file(html_path, ConvertOptions(target="jds", html_mode="http", http_port=18888))
        self.assertIn("http_listen(18888)", r_http.code)
        self.assertIn("http_accept_reply", r_http.code)
        self.assertTrue(r_http.needs_stdlib)


@unittest.skipUnless(JUDECCA_BIN, "judeccaFIR binary not available for live E2E tests")
class TestRealJudeccaE2E(unittest.TestCase):
    def test_e2e_examples_all_6_tiers(self) -> None:
        for fname, want in EXAMPLES:
            if want is None:
                continue
            path = os.path.join(EXAMPLES_DIR, fname)
            # Tier 1 syntax check via `judeccaFIR check`
            r = convert_file(path, ConvertOptions(target="jds"))
            chk = verify_code(r.code, "jds", judecca_bin=JUDECCA_BIN)
            self.assertTrue(chk.ok, f"check failed for {fname}:\n{r.code}\nERR: {chk.stderr}")
            for target in SUPPORTED_TARGETS:
                res = convert_file(path, ConvertOptions(target=target))
                if target == "jjs":
                    vr = verify_code(res.code, "jjs", judecca_bin=JUDECCA_BIN)
                    self.assertTrue(vr.ok, f"{fname} -> jjs failed:\n{vr.stderr}")
                    continue
                vr = verify_code(res.code, target, judecca_bin=JUDECCA_BIN, run=True, with_stdlib=res.needs_stdlib)
                self.assertTrue(vr.ok, f"{fname} -> {target} failed:\n{res.code}\nERR: {vr.stderr}")
                lines = [ln.strip() for ln in vr.stdout.splitlines() if ln.strip()]
                self.assertIn(want, lines, f"{fname} -> {target}: expected {want} in {lines}")

    def test_e2e_javascript_wasm_and_jds(self) -> None:
        js_path = os.path.join(EXAMPLES_DIR, "canvas_bars.js")
        r_jjs = convert_file(js_path, ConvertOptions(target="jjs"))
        vr = verify_code(r_jjs.code, "jjs", judecca_bin=JUDECCA_BIN)
        self.assertTrue(vr.ok, f"JS -> .jjs failed:\n{r_jjs.code}\nERR: {vr.stderr}")
        r_jds = convert_file(js_path, ConvertOptions(target="jds"))
        chk = verify_code(r_jds.code, "jds", judecca_bin=JUDECCA_BIN)
        self.assertTrue(chk.ok, f"JS -> .jds check failed:\n{r_jds.code}\nERR: {chk.stderr}")

    def test_e2e_large_const_and_negation(self) -> None:
        src = "const BIG = 100000;\nfunction main() {\n    let x = -15;\n    let y = Math.abs(x);\n    return BIG / 1000 + y;\n}\n"
        res = convert_source(src, ConvertOptions(source_lang="javascript", target="jds"))
        vr = verify_code(res.code, "jds", judecca_bin=JUDECCA_BIN, run=True)
        self.assertTrue(vr.ok, f"large const/abs failed:\n{res.code}\nERR: {vr.stderr}")
        self.assertEqual(vr.stdout.strip(), "115")

    def test_e2e_html_wasm_gui_http(self) -> None:
        html_path = os.path.join(EXAMPLES_DIR, "dashboard.html")
        r_jjs = convert_file(html_path, ConvertOptions(target="jjs", fir_domain="localhost"))
        vr = verify_code(r_jjs.code, "jjs", judecca_bin=JUDECCA_BIN)
        self.assertTrue(vr.ok, f"HTML -> .jjs failed:\n{vr.stderr}")
        r_gui = convert_file(html_path, ConvertOptions(target="jds", html_mode="gui"))
        vr = verify_code(r_gui.code, "jds", judecca_bin=JUDECCA_BIN, run=True, with_stdlib=True)
        self.assertTrue(vr.ok, f"HTML -> .jds GUI failed:\n{vr.stderr}")
        r_http = convert_file(html_path, ConvertOptions(target="jds", html_mode="http", http_port=18888))
        vr = verify_code(r_http.code, "jds", judecca_bin=JUDECCA_BIN)
        self.assertTrue(vr.ok, f"HTML -> .jds HTTP check failed:\n{vr.stderr}")

    def test_e2e_css_wasm_and_gui(self) -> None:
        css_path = os.path.join(EXAMPLES_DIR, "theme.css")
        r_jjs = convert_file(css_path, ConvertOptions(target="jjs"))
        vr = verify_code(r_jjs.code, "jjs", judecca_bin=JUDECCA_BIN)
        self.assertTrue(vr.ok, f"CSS -> .jjs failed:\n{vr.stderr}")
        r_gui = convert_file(css_path, ConvertOptions(target="jds", html_mode="gui"))
        vr = verify_code(r_gui.code, "jds", judecca_bin=JUDECCA_BIN, run=True, with_stdlib=True)
        self.assertTrue(vr.ok, f"CSS -> .jds GUI failed:\n{vr.stderr}")


if __name__ == "__main__":
    unittest.main()
