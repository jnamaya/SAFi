import base64
import hashlib
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DIAGRAMS = (ROOT / "public" / "js" / "ui" / "ui-diagrams.js").read_text(encoding="utf-8")
MESSAGES = (ROOT / "public" / "js" / "ui" / "ui-messages.js").read_text(encoding="utf-8")
INDEX = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
BUNDLE = ROOT / "public" / "js" / "lib" / "mermaid.min.js"


def _function_source(name):
    start = DIAGRAMS.index(f"function {name}(")
    return DIAGRAMS[start:DIAGRAMS.index("\n}\n", start)]


class TestMermaidBundle(unittest.TestCase):

    def test_vendored_bundle_matches_the_integrity_hash(self):
        digest = base64.b64encode(hashlib.sha384(BUNDLE.read_bytes()).digest()).decode()
        pinned = re.search(r"MERMAID_INTEGRITY = 'sha384-([^']+)'", DIAGRAMS).group(1)
        self.assertEqual(digest, pinned, "mermaid.min.js changed: re-audit it, then update the hash")

    def test_bundle_is_not_loaded_on_startup(self):
        self.assertNotIn("lib/mermaid", INDEX, "Mermaid must only load when a diagram is shown")
        self.assertIn("script.integrity = MERMAID_INTEGRITY", _function_source("loadMermaid"))


class TestMermaidConfiguration(unittest.TestCase):

    def test_rendering_uses_the_strict_security_level(self):
        self.assertRegex(DIAGRAMS, r"securityLevel: 'strict'")
        self.assertNotRegex(DIAGRAMS, r"securityLevel: '(loose|antiscript)'")
        self.assertRegex(DIAGRAMS, r"startOnLoad: false")


class TestMarkdownFenceHook(unittest.TestCase):

    def test_mermaid_fences_become_a_placeholder_that_keeps_the_source(self):
        renderer = MESSAGES[MESSAGES.index("renderer.code = function (token) {"):]
        renderer = renderer[:renderer.index("\n};")]
        branch = renderer.index("if (lang.toLowerCase() === 'mermaid') return _diagramBlockHtml(token.text);")
        self.assertLess(branch, renderer.index("hljs."), "the mermaid branch must run before highlighting")

        placeholder = MESSAGES[MESSAGES.index("function _diagramBlockHtml(source) {"):]
        placeholder = placeholder[:placeholder.index("\n}\n")]
        self.assertIn('data-diagram-state="pending"', placeholder)
        self.assertIn('class="diagram-source"><code>${escapeHtml(source)}</code>', placeholder)
        self.assertIn("code-copy-btn", placeholder)

    def test_both_display_paths_render_diagrams(self):
        display = MESSAGES[MESSAGES.index("export function displayMessage("):]
        display = display[:display.index("\nexport function ")]
        self.assertEqual(display.count("renderDiagramsIn(chatBubble);"), 2, "animated and static paths")
        self.assertIn("import { renderDiagramsIn } from './ui-diagrams.js';", MESSAGES)


class TestLabelsSurviveSanitising(unittest.TestCase):

    def test_purify_bundle_forbids_the_label_container(self):
        purify = (ROOT / "public" / "js" / "lib" / "purify.min.js").read_text(encoding="utf-8")
        self.assertIn('"foreignobject"', purify.lower())

    def test_labels_are_drawn_as_svg_text(self):
        config = DIAGRAMS[DIAGRAMS.index("const BASE_CONFIG = {"):DIAGRAMS.index("\n};")]
        self.assertIn("htmlLabels: false,", config)
        self.assertNotRegex(config, r"htmlLabels: (true|null|!0)")
        self.assertNotRegex(config, r"flowchart:\s*\{")

    def test_sanitiser_is_not_relaxed_to_allow_it(self):
        parse = _function_source("parseSvg")
        self.assertIn("USE_PROFILES: { svg: true, svgFilters: true, html: true }", parse)
        self.assertIn("ADD_TAGS: ['style']", parse)
        self.assertNotRegex(parse, r"(?i)foreignobject")

    def test_a_pass_that_loses_text_rejects_the_diagram(self):
        sanitize = _function_source("sanitizeSvg")
        guard = "if (labelText(parseSvg(svg, false)) !== labelText(svgEl)) return null;"
        self.assertIn(guard, sanitize)
        self.assertLess(sanitize.index(guard), sanitize.index("return svgEl.outerHTML;"))


if __name__ == "__main__":
    unittest.main()
