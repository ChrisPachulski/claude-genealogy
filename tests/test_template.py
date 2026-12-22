import base64
import copy
import importlib.util
import io
import json
import re
import shutil
import socket
import select
import subprocess
import sys
import tempfile
import threading
import unittest
from typing import Self
from unittest import mock
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "genealogy"
TEMPLATE = PLUGIN / "assets" / "repo-template"
DOCS = PLUGIN / "assets" / "docs"
SCRIPTS = PLUGIN / "scripts"
HTML_PATH = TEMPLATE / "static" / "index.html"
sys.path.insert(0, str(SCRIPTS))

from tree_validate import validate_tree

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)

REQUIRED_TEMPLATE_FILES = (
    "README.md",
    "PRODUCT.md",
    "DESIGN.md",
    "MACHINE.example.md",
    ".gitignore",
    "serve.py",
    "static/index.html",
    "data/tree.example.json",
    "data/tree.schema.json",
)

REQUIRED_DOC_FILES = (
    "FAMILY-TREE.md",
    "RESUME-HERE.md",
    "grist-brief.md",
    "agent-report.md",
    "STATUS.md",
    "SYNTHESIS.md",
)

DESIGN_SECTIONS = (
    "Overview",
    "Colors",
    "Typography",
    "Elevation",
    "Components",
    "Do's and Don'ts",
)

MIT_LICENSE_TEXT = """MIT License

Copyright (c) 2026 Claude Genealogy contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE."""

STANDALONE_CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'"
)

FAKE_DOM_JS = """
class FakeNode {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.className = "";
    this._textContent = "";
    this.attributes = {};
    this.dataset = {};
  }
  set textContent(value) { this._textContent = String(value); this.children = []; }
  get textContent() {
    return [this._textContent, ...this.children.map((child) => child.textContent)]
      .filter(Boolean)
      .join("\\n");
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = []; this._textContent = ""; this.append(...children); }
}
const fakeElements = {};
globalThis.document = {
  createElement: (tagName) => new FakeNode(tagName),
  createElementNS: (namespace, tagName) => new FakeNode(tagName),
  createDocumentFragment: () => new FakeNode("fragment"),
  getElementById: (id) => (fakeElements[id] ??= new FakeNode("div"))
};
"""


def read_html() -> str:
    if not HTML_PATH.exists():
        raise AssertionError(f"missing viewer template: {HTML_PATH}")
    return HTML_PATH.read_text(encoding="utf-8")


def embedded_json(html: str, element_id: str) -> dict:
    match = re.search(
        rf'<script[^>]*id="{re.escape(element_id)}"[^>]*>(.*?)</script>',
        html,
        flags=re.DOTALL,
    )
    if match is None:
        raise AssertionError(f"missing embedded JSON block: {element_id}")
    return json.loads(match.group(1))


def load_fixture(name: str) -> dict:
    with (ROOT / "tests" / "fixtures" / name).open(encoding="utf-8") as fixture:
        return json.load(fixture)


def hardened_valid_tree() -> dict:
    tree = load_fixture("valid-tree.json")
    for person in tree["people"]:
        person.update(
            confidence="primary",
            citations=["source-birth-register"],
        )
        for event_name in ("birth", "death"):
            if event_name in person:
                person[event_name].update(
                    confidence="primary",
                    citations=["source-birth-register"],
                )
    photo_ids = [photo["id"] for photos in tree["photos"].values() for photo in photos]
    tree["sources"][0].update(
        layer="original",
        supports_relationships=["relationship-parent"],
        supports_photo_rights=photo_ids,
        supports_people=[person["id"] for person in tree["people"]],
    )
    for photos in tree["photos"].values():
        for photo in photos:
            photo["publication_rights"] = {
                "status": "public-domain",
                "basis": "Synthetic example is public domain.",
                "citations": ["source-birth-register"],
            }
    return tree


def viewer_javascript() -> str:
    match = re.search(r"^  <script>\n(.*?)^  </script>$", read_html(), re.MULTILINE | re.DOTALL)
    if match is None:
        raise AssertionError("missing executable viewer script")
    return match.group(1)


def run_node_validator(cases: list[dict]) -> dict[str, dict]:
    harness = f"""
const validationCases = {json.dumps(cases, ensure_ascii=False)};
const validationResults = {{}};
for (const validationCase of validationCases) {{
  try {{
    globalThis.GenealogyViewer.assertTree(validationCase.data);
    validationResults[validationCase.name] = {{ accepted: true, message: null }};
  }} catch (error) {{
    validationResults[validationCase.name] = {{
      accepted: false,
      message: error instanceof Error ? error.message : String(error)
    }};
  }}
}}
console.log(JSON.stringify(validationResults));
"""
    result = subprocess.run(
        ["node", "-"],
        input=viewer_javascript() + "\n" + harness,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(result.stdout + result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


def run_node_probe(harness: str) -> dict:
    result = subprocess.run(
        ["node", "-"],
        input=viewer_javascript() + "\n" + harness,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(result.stdout + result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


def import_server(path: Path):
    if not path.exists():
        raise AssertionError(f"missing local server: {path}")
    spec = importlib.util.spec_from_file_location("genealogy_template_serve", path)
    if spec is None or spec.loader is None:
        raise AssertionError("could not load template server")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RunningTemplateServer:
    def __init__(self, root: Path):
        server_module = import_server(root / "serve.py")
        self.server = server_module.make_server(root, host="127.0.0.1", port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        host, port = self.server.server_address[:2]
        self.base_url = f"http://{host}:{port}"
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def get(self, path: str) -> tuple[int, bytes, dict]:
        try:
            with urlopen(self.base_url + path, timeout=3) as response:
                return response.status, response.read(), dict(response.headers)
        except HTTPError as error:
            result = error.code, error.read(), dict(error.headers)
            error.close()
            return result

    def raw(self, request: bytes) -> tuple[int, bytes, dict]:
        host, port = self.server.server_address[:2]
        with socket.create_connection((host, port), timeout=3) as connection:
            connection.sendall(request)
            connection.shutdown(socket.SHUT_WR)
            chunks = []
            while chunk := connection.recv(64 * 1024):
                chunks.append(chunk)
        head, separator, body = b"".join(chunks).partition(b"\r\n\r\n")
        self.assert_response_separator(separator)
        lines = head.decode("iso-8859-1").split("\r\n")
        status = int(lines[0].split()[1])
        headers = dict(line.split(": ", 1) for line in lines[1:] if ": " in line)
        return status, body, headers

    @staticmethod
    def assert_response_separator(separator: bytes) -> None:
        if separator != b"\r\n\r\n":
            raise AssertionError("preview server returned a malformed HTTP response")


class TemplateFilesTests(unittest.TestCase):
    def test_required_scaffold_and_document_templates_exist(self) -> None:
        self.assertEqual(
            [name for name in REQUIRED_TEMPLATE_FILES if not (TEMPLATE / name).is_file()],
            [],
        )
        self.assertEqual(
            [name for name in REQUIRED_DOC_FILES if not (DOCS / name).is_file()],
            [],
        )

    def test_working_tree_is_private_and_publish_is_disposable(self) -> None:
        ignore = (TEMPLATE / ".gitignore").read_text(encoding="utf-8")
        readme = (TEMPLATE / "README.md").read_text(encoding="utf-8").casefold()

        for pattern in (
            "/publish/",
            "/research/",
            "/.planning/",
            "/data/*",
            "/img/",
            "/.env",
            "__pycache__/",
            "cookie",
            "session",
            "browser",
        ):
            self.assertIn(pattern, ignore)
        self.assertIn("!/data/tree.example.json", ignore)
        self.assertIn("!/data/tree.schema.json", ignore)
        for phrase in (
            "private working",
            "tool-owned",
            "disposable",
            "deploy only",
            "publish/",
            "publication derivatives",
            "originals stay elsewhere",
            "cleared media",
        ):
            self.assertIn(phrase, readme)

    def test_gitignore_enforces_private_working_media_and_data(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory) / "archive"
            shutil.copytree(TEMPLATE, project)
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)
            (project / "img").mkdir()
            (project / "img" / "local-original.png").write_bytes(PNG_BYTES)
            (project / "data" / "tree.json").write_text("{}", encoding="utf-8")

            ignored = {
                path: subprocess.run(
                    ["git", "check-ignore", "-q", path], cwd=project, check=False
                ).returncode
                for path in (
                    "img/local-original.png",
                    "data/tree.json",
                    "publish/index.html",
                    "research/source.pdf",
                    ".planning/plan.md",
                    "data/tree.example.json",
                    "data/tree.schema.json",
                )
            }

        for path in (
            "img/local-original.png",
            "data/tree.json",
            "publish/index.html",
            "research/source.pdf",
            ".planning/plan.md",
        ):
            self.assertEqual(ignored[path], 0, path)
        self.assertEqual(ignored["data/tree.example.json"], 1)
        self.assertEqual(ignored["data/tree.schema.json"], 1)

    def test_product_and_design_registers_match_the_implemented_tokens(self) -> None:
        product = (TEMPLATE / "PRODUCT.md").read_text(encoding="utf-8")
        design = (TEMPLATE / "DESIGN.md").read_text(encoding="utf-8")
        html = read_html()

        for heading in (
            "## Register",
            "## Users",
            "## Product Purpose",
            "## Brand Personality",
            "## Anti-references",
            "## Design Principles",
            "## Accessibility & Inclusion",
        ):
            self.assertIn(heading, product)
        self.assertRegex(product, r"## Register\s+product\b")

        self.assertTrue(design.startswith("---\n"))
        frontmatter = design.split("---", 2)[1]
        self.assertNotRegex(frontmatter, r"(?m)^version:")
        self.assertNotRegex(
            frontmatter,
            r"(?m)^\s+(?:primaryPattern|secondaryPattern|hypothesisPattern|sourceTickColor):",
        )
        sections = re.findall(r"^## (.+)$", design, flags=re.MULTILINE)
        self.assertEqual(tuple(sections), DESIGN_SECTIONS)

        design_colors = dict(
            re.findall(r'^  ([a-z-]+): "(oklch\([^)]+\))"$', frontmatter, re.MULTILINE)
        )
        canonical_root = html.split(":root {", 1)[1].split("}", 1)[0]
        css_colors = dict(re.findall(r"--([a-z-]+):\s*(oklch\([^)]+\));", canonical_root))
        for token in (
            "bg",
            "surface",
            "ink",
            "muted",
            "line",
            "primary",
            "evidence",
            "hypothesis",
            "conflict",
        ):
            self.assertEqual(design_colors[token], css_colors[token], token)

    def test_documents_are_synthetic_and_preserve_provenance_resume_and_audit_structure(self) -> None:
        corpus = "\n".join(
            path.read_text(encoding="utf-8")
            for path in [*(TEMPLATE / name for name in REQUIRED_TEMPLATE_FILES), *(DOCS / name for name in REQUIRED_DOC_FILES)]
            if path.suffix in {".md", ".html", ".json"}
        )
        lowered = corpus.casefold()
        self.assertNotIn("/users/", lowered)
        self.assertNotIn("alex example", read_html().casefold())
        self.assertNotIn("blair example", read_html().casefold())

        family_tree = (DOCS / "FAMILY-TREE.md").read_text(encoding="utf-8").casefold()
        resume = (DOCS / "RESUME-HERE.md").read_text(encoding="utf-8").casefold()
        report = (DOCS / "agent-report.md").read_text(encoding="utf-8").casefold()
        synthesis = (DOCS / "SYNTHESIS.md").read_text(encoding="utf-8").casefold()
        for phrase in ("relationship claims", "citations", "conflicts", "research walls"):
            self.assertIn(phrase, family_tree)
        for phrase in ("objective", "last verified", "next action", "privacy boundary"):
            self.assertIn(phrase, resume)
        for phrase in ("provenance", "negative searches", "confidence", "audit"):
            self.assertIn(phrase, report + synthesis)


class ViewerTests(unittest.TestCase):
    def test_viewer_has_one_strict_tree_marker_and_parseable_customization(self) -> None:
        html = read_html()
        self.assertEqual(html.count("<!-- GENEALOGY_TREE_DATA -->"), 1)
        self.assertIn('getElementById("genealogy-tree-data")', html)
        self.assertIn('fetch("/data/tree.json"', html)
        self.assertIn('id="genealogy-viewer-config"', html)
        self.assertIn('type="application/json"', html)

        config = embedded_json(html, "genealogy-viewer-config")
        self.assertEqual(
            set(config),
            {
                "familyLabel",
                "palette",
                "heritageLabels",
                "relationshipVocabulary",
                "placeRules",
            },
        )
        self.assertEqual(
            set(config["palette"]),
            {
                "bg",
                "surface",
                "ink",
                "muted",
                "line",
                "primary",
                "evidence",
                "hypothesis",
                "conflict",
            },
        )
        self.assertIn("CONFIG_KEYS", html)
        self.assertIn("PALETTE_KEYS", html)
        self.assertIn("tree.project.name", html)

    def test_viewer_exposes_evidence_state_and_all_tree_collections(self) -> None:
        html = read_html()
        lowered = html.casefold()
        for label in (
            "primary evidence",
            "secondary evidence",
            "hypothesis",
            "unresolved",
            "source",
            "citation",
            "confidence",
            "research wall",
        ):
            self.assertIn(label, lowered)
        for collection in ("people", "relationships", "sources", "stories", "photos", "walls"):
            self.assertRegex(html, rf"\b{collection}\b")
        for pattern in (
            "confidence-primary",
            "confidence-secondary",
            "confidence-hypothesis",
            "confidence-unknown",
            "citation-tick",
            "evidence-seam",
        ):
            self.assertIn(pattern, html)

    def test_header_and_section_counts_pluralize_by_count(self) -> None:
        probe = run_node_probe(
            "console.log(JSON.stringify({\n"
            '  header: `${plural(2, "person", "people")} \\u00b7 '
            '${plural(1, "claim")} \\u00b7 ${plural(3, "source")}`,\n'
            '  onePerson: plural(1, "person", "people"),\n'
            '  oneRecord: plural(1, "record"),\n'
            '  oneClaim: plural(1, "claim"),\n'
            '  oneWall: plural(1, "wall"),\n'
            '  oneSource: plural(1, "source"),\n'
            '  manyRecords: plural(2, "record"),\n'
            "}));"
        )
        self.assertEqual(probe["header"], "2 people · 1 claim · 3 sources")
        self.assertEqual(probe["onePerson"], "1 person")
        self.assertEqual(probe["oneRecord"], "1 record")
        self.assertEqual(probe["oneClaim"], "1 claim")
        self.assertEqual(probe["oneWall"], "1 wall")
        self.assertEqual(probe["oneSource"], "1 source")
        self.assertEqual(probe["manyRecords"], "2 records")

    def test_navigation_and_source_links_meet_minimum_tap_target(self) -> None:
        html = read_html()
        for selector in (".archive-nav a", ".source-link"):
            rule = re.search(rf"{re.escape(selector)} \{{(.*?)\}}", html, re.DOTALL)
            self.assertIsNotNone(rule, selector)
            self.assertIn("min-height: 24px", rule.group(1))

    def test_viewer_uses_safe_dom_and_clear_loading_error_and_empty_states(self) -> None:
        html = read_html()
        for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            self.assertNotIn(unsafe, html)
        for safe_api in ("createElement", "textContent", "replaceChildren"):
            self.assertIn(safe_api, html)
        for state in ("Loading archive", "Could not load archive", "No public people"):
            self.assertIn(state, html)
        self.assertIn("assertTree", html)
        self.assertIn('schema_version !== "1.0"', html)
        self.assertIn("showFatalError", html)
        self.assertIn("document.createDocumentFragment", html)

    def test_viewer_has_landmarks_keyboard_pointer_and_accessible_state(self) -> None:
        html = read_html()
        for snippet in (
            "<header",
            "<nav",
            "<main",
            "<section",
            "<aside",
            "<button",
            "<details",
            'role="status"',
            'aria-live="polite"',
            ":focus-visible",
            'addEventListener("click"',
            'addEventListener("keydown"',
            'case "ArrowDown"',
            'case "ArrowRight"',
            'case "ArrowUp"',
            'case "ArrowLeft"',
            'case "Escape"',
            'setAttribute("aria-controls", "archive-detail-region")',
            'id="archive-detail-region"',
            'tabindex="-1"',
        ):
            self.assertIn(snippet, html)
        self.assertRegex(
            html,
            r'id="archive-detail-region"[^>]*aria-live="polite"[^>]*aria-labelledby="detail-heading"',
        )
        self.assertIn("returnTarget.focus", html)

    def test_workspace_navigation_ignores_keys_bubbled_from_archive_detail(self) -> None:
        harness = r"""
const listeners = {};
const focusLog = [];
const makeTarget = (id, selectable) => ({
  id,
  classList: { contains: (name) => selectable && name === "selectable" },
  dataset: selectable ? { kind: "person", id } : {},
  focus() {
    focusLog.push(id);
    document.activeElement = this;
  }
});
const first = makeTarget("person-alex", true);
const second = makeTarget("person-blair", true);
const detail = makeTarget("archive-detail-region", false);
const clear = { addEventListener() {}, disabled: false };
const workspace = {
  addEventListener(type, listener) { listeners[type] = listener; },
  querySelectorAll() { return [first, second]; }
};
globalThis.document = {
  activeElement: detail,
  getElementById(id) {
    return { "archive-workspace": workspace, "clear-selection": clear }[id];
  }
};
state.selectedKind = "person";
state.selectedId = "person-alex";
installInteractions();

const fire = (key, target, active) => {
  focusLog.length = 0;
  document.activeElement = active;
  let prevented = false;
  listeners.keydown({ key, target, preventDefault() { prevented = true; } });
  return {
    active: document.activeElement.id,
    focusLog: [...focusLog],
    prevented,
    selectedKind: state.selectedKind,
    selectedId: state.selectedId
  };
};

const bubbled = {};
for (const key of ["ArrowDown", "ArrowRight", "ArrowUp", "ArrowLeft", "Home", "End"]) {
  bubbled[key] = fire(key, detail, detail);
}
const selectable = {
  ArrowDown: fire("ArrowDown", first, first),
  ArrowRight: fire("ArrowRight", first, first),
  ArrowUp: fire("ArrowUp", second, second),
  ArrowLeft: fire("ArrowLeft", second, second),
  Home: fire("Home", second, second),
  End: fire("End", first, first)
};
console.log(JSON.stringify({ bubbled, selectable }));
"""

        result = run_node_probe(harness)

        for key, outcome in result["bubbled"].items():
            self.assertEqual(outcome["active"], "archive-detail-region", key)
            self.assertEqual(outcome["focusLog"], [], key)
            self.assertFalse(outcome["prevented"], key)
            self.assertEqual(
                (outcome["selectedKind"], outcome["selectedId"]),
                ("person", "person-alex"),
                key,
            )
        for key in ("ArrowDown", "ArrowRight", "End"):
            self.assertEqual(result["selectable"][key]["active"], "person-blair", key)
            self.assertTrue(result["selectable"][key]["prevented"], key)
        for key in ("ArrowUp", "ArrowLeft", "Home"):
            self.assertEqual(result["selectable"][key]["active"], "person-alex", key)
            self.assertTrue(result["selectable"][key]["prevented"], key)

    def test_viewer_is_responsive_printable_and_reduced_motion_safe(self) -> None:
        html = read_html()
        self.assertIn("@media (max-width:", html)
        self.assertIn("@media print", html)
        self.assertIn("@media (prefers-reduced-motion: reduce)", html)
        self.assertRegex(html, r"prefers-reduced-motion: reduce[\s\S]*transition-duration:\s*0\.01ms")
        self.assertIn("grid-template-columns: minmax(0, 1fr) minmax(18rem, 24rem)", html)
        self.assertIn('id="print-evidence-register"', html)
        self.assertIn("renderPrintRegister", html)
        self.assertRegex(html, r"\.print-evidence-register\s*\{\s*display:\s*none")
        print_css = html.split("@media print", 1)[1]
        self.assertRegex(print_css, r"\.print-evidence-register\s*\{\s*display:\s*block")
        self.assertRegex(print_css, r"\.archive-workspace\s*\{\s*display:\s*none")
        self.assertNotIn("makeNode(\"details\"", html.split("function renderPrintRegister", 1)[1])

    def test_print_register_is_complete_selection_independent_and_privacy_filtered(self) -> None:
        tree = hardened_valid_tree()
        tree["people"][0].update(
            aliases=["A. Public Alias", "Alexis Public Alias"],
            notes="Public-only research note.",
        )
        tree["people"].append(
            {
                "id": "person-private",
                "name": "Private Example",
                "confidence": "primary",
                "citations": ["source-birth-register"],
                "privacy": "private",
                "aliases": ["Never Print Private Alias"],
                "notes": "Never print private notes.",
            }
        )
        tree["sources"][0]["supports_people"].append("person-private")
        tree["walls"].append(
            {
                "id": "wall-orphan-record",
                "title": "Orphan research wall",
                "status": "OFFLINE-ONLY",
                "summary": "This valid wall has no relationship pointing to it.",
            }
        )
        self.assertEqual(validate_tree(tree), [])
        config = embedded_json(read_html(), "genealogy-viewer-config")
        harness = f"""
class FakeNode {{
  constructor(tagName) {{
    this.tagName = tagName;
    this.children = [];
    this.className = "";
    this._textContent = "";
  }}
  set textContent(value) {{
    this._textContent = String(value);
    this.children = [];
  }}
  get textContent() {{
    return [this._textContent, ...this.children.map((child) => child.textContent)]
      .filter(Boolean)
      .join("\\n");
  }}
  append(...children) {{ this.children.push(...children); }}
  replaceChildren(...children) {{
    this.children = [];
    this._textContent = "";
    this.append(...children);
  }}
  setAttribute(name, value) {{ (this.attributes ??= {{}})[name] = String(value); }}
}}
const printContent = new FakeNode("div");
globalThis.document = {{
  createElement: (tagName) => new FakeNode(tagName),
  createElementNS: (namespace, tagName) => new FakeNode(tagName),
  createDocumentFragment: () => new FakeNode("fragment"),
  getElementById: (id) => id === "print-evidence-content" ? printContent : null
}};
state.config = {json.dumps(config, ensure_ascii=False)};
state.tree = assertTree({json.dumps(tree, ensure_ascii=False)});
const renderFor = (kind, id) => {{
  state.selectedKind = kind;
  state.selectedId = id;
  renderPrintRegister();
  return printContent.textContent;
}};
const relationshipSelection = renderFor("relationship", "relationship-parent");
const personSelection = renderFor("person", "person-blair");
console.log(JSON.stringify({{ relationshipSelection, personSelection }}));
"""

        result = run_node_probe(harness)
        relationship_output = result["relationshipSelection"]
        person_output = result["personSelection"]

        self.assertEqual(relationship_output, person_output)
        for value in (
            "A. Public Alias",
            "Alexis Public Alias",
            "Public-only research note.",
            "Complete research wall register",
            "wall-unknown-parent",
            "Unidentified parent",
            "GATED",
            "The relevant synthetic register is not online.",
            "wall-orphan-record",
            "Orphan research wall",
            "OFFLINE-ONLY",
            "This valid wall has no relationship pointing to it.",
            "Evidence layer: original",
            "Direct relationship support: relationship-parent",
            "Photo rights support: photo-alex",
            "Person identity support: person-alex, person-blair",
        ):
            self.assertIn(value, relationship_output)
        self.assertEqual(
            relationship_output.count("The relevant synthetic register is not online."),
            1,
        )
        for private_value in (
            "Private Example",
            "Never Print Private Alias",
            "Never print private notes.",
        ):
            self.assertNotIn(private_value, relationship_output)

    def test_viewer_declares_an_embedded_empty_favicon(self) -> None:
        html = read_html()
        self.assertIn('<link rel="icon" href="data:,">', html)
        server = (TEMPLATE / "serve.py").read_text(encoding="utf-8")
        self.assertIn("img-src 'self' data:; connect-src", server)
        self.assertNotIn("img-src 'self' data: https: http:", server)

    def test_viewer_declares_a_restrictive_standalone_content_security_policy(self) -> None:
        html = read_html()
        tag = (
            '<meta http-equiv="Content-Security-Policy" '
            f'content="{STANDALONE_CSP}">'
        )

        self.assertIn(tag, html)
        self.assertLess(html.index(tag), html.index('<link rel="icon"'))
        self.assertLess(html.index(tag), html.index("<style>"))
        for forbidden in ("http:", "https:", "*", "'unsafe-eval'", "script-src 'self'"):
            self.assertNotIn(forbidden, STANDALONE_CSP)

    def test_evidence_colors_keep_hypothesis_amber_and_conflict_error_only(self) -> None:
        html = read_html()

        hypothesis_legend = re.search(
            r"\.legend-line\.hypothesis\s*\{([^}]+)\}", html
        ).group(1)
        hypothesis_seam = re.search(
            r"\.confidence-hypothesis \.evidence-seam\s*\{([^}]+)\}", html
        ).group(1)
        unknown_seam = re.search(
            r"\.confidence-unknown \.evidence-seam\s*\{([^}]+)\}", html
        ).group(1)
        error_state = re.search(
            r'\.viewer-state\[data-state="error"\]\s*\{([^}]+)\}', html
        ).group(1)

        self.assertIn("var(--hypothesis)", hypothesis_legend)
        self.assertIn("var(--hypothesis)", hypothesis_seam)
        self.assertNotIn("var(--conflict)", hypothesis_legend + hypothesis_seam)
        self.assertIn("var(--muted)", unknown_seam)
        self.assertIn("var(--conflict)", error_state)
        self.assertEqual(html.count("var(--conflict)"), error_state.count("var(--conflict)"))

    def test_viewer_parser_matches_all_existing_validator_fixtures(self) -> None:
        cases = []
        expected = {}
        for path in sorted((ROOT / "tests" / "fixtures").glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            cases.append({"name": path.name, "data": data})
            expected[path.name] = not validate_tree(data)

        results = run_node_validator(cases)

        self.assertEqual(set(results), set(expected))
        for name, is_valid in expected.items():
            self.assertEqual(results[name]["accepted"], is_valid, (name, results[name]))

    def test_viewer_parser_requires_valid_source_layers_and_known_relationship_support(self) -> None:
        base = hardened_valid_tree()
        cases = [{"name": "valid", "data": base}]

        def invalid(name, mutate) -> None:
            data = copy.deepcopy(base)
            mutate(data)
            cases.append({"name": name, "data": data})

        invalid("source layer missing", lambda tree: tree["sources"][0].pop("layer"))
        invalid("source layer bad", lambda tree: tree["sources"][0].update(layer="transcript"))
        invalid(
            "support list duplicate",
            lambda tree: tree["sources"][0].update(
                supports_relationships=["relationship-parent", "relationship-parent"]
            ),
        )
        invalid(
            "support ref missing",
            lambda tree: tree["sources"][0].update(supports_relationships=["relationship-missing"]),
        )
        invalid(
            "support ref unknown",
            lambda tree: tree["sources"][0].update(
                supports_relationships=["relationship-unknown-parent"]
            ),
        )

        prototype_safe = copy.deepcopy(base)
        prototype_safe["relationships"][0]["id"] = "constructor"
        prototype_safe["sources"][0]["supports_relationships"] = ["constructor"]
        cases.append({"name": "prototype safe relationship id", "data": prototype_safe})

        results = run_node_validator(cases)

        self.assertTrue(results["valid"]["accepted"], results["valid"])
        self.assertTrue(
            results["prototype safe relationship id"]["accepted"],
            results["prototype safe relationship id"],
        )
        self.assertIn("layer is required", results["source layer missing"]["message"])
        self.assertIn("layer is not supported", results["source layer bad"]["message"])
        self.assertIn("unique", results["support list duplicate"]["message"])
        for name in ("support ref missing", "support ref unknown"):
            self.assertIn("known relationship claim", results[name]["message"], name)

    def test_viewer_parser_requires_cited_events_and_public_death_evidence(self) -> None:
        base = hardened_valid_tree()
        cases = [{"name": "valid", "data": base}]

        def invalid(name, mutate) -> None:
            data = copy.deepcopy(base)
            mutate(data)
            cases.append({"name": name, "data": data})

        invalid(
            "event confidence missing",
            lambda tree: tree["people"][0]["birth"].pop("confidence"),
        )
        invalid(
            "event citations missing",
            lambda tree: tree["people"][0]["birth"].pop("citations"),
        )
        invalid(
            "event citations empty",
            lambda tree: tree["people"][0]["birth"].update(citations=[]),
        )

        def cite_derivative_event(tree, confidence="primary") -> None:
            tree["sources"].append(
                {
                    "id": "source-derivative-event",
                    "title": "Derivative event source",
                    "citation": "Synthetic derivative event summary.",
                    "layer": "derivative",
                    "supports_people": [tree["people"][0]["id"]],
                }
            )
            tree["people"][0]["birth"].update(
                confidence=confidence,
                citations=["source-derivative-event"],
            )

        invalid("primary event derivative only", cite_derivative_event)
        secondary_event = copy.deepcopy(base)
        cite_derivative_event(secondary_event, confidence="secondary")
        cases.append({"name": "valid secondary derivative event", "data": secondary_event})
        invalid("public death missing", lambda tree: tree["people"][0].pop("death"))
        invalid(
            "public death hypothesis",
            lambda tree: tree["people"][0]["death"].update(confidence="hypothesis"),
        )

        def cite_event_for_other_person(
            tree, *, field="birth", confidence="secondary", layer="derivative"
        ) -> None:
            tree["sources"].append(
                {
                    "id": "source-other-person-event",
                    "title": "Other person's event source",
                    "citation": "Synthetic event record for another person.",
                    "layer": layer,
                    "supports_people": [tree["people"][1]["id"]],
                }
            )
            tree["people"][0][field].update(
                confidence=confidence,
                citations=["source-other-person-event"],
            )

        invalid("secondary event citation unbound", cite_event_for_other_person)
        invalid(
            "primary original event citation unbound",
            lambda tree: cite_event_for_other_person(
                tree, confidence="primary", layer="original"
            ),
        )
        invalid(
            "public death citation unbound",
            lambda tree: cite_event_for_other_person(
                tree, field="death", confidence="secondary"
            ),
        )

        def mix_bound_and_unbound_event_citations(tree) -> None:
            cite_event_for_other_person(tree)
            tree["people"][0]["birth"]["citations"].insert(0, "source-birth-register")

        invalid("event includes unbound citation", mix_bound_and_unbound_event_citations)

        results = run_node_validator(cases)

        for name in ("valid", "valid secondary derivative event"):
            self.assertTrue(results[name]["accepted"], (name, results[name]))
        self.assertIn("confidence is required", results["event confidence missing"]["message"])
        self.assertIn("citations is required", results["event citations missing"]["message"])
        self.assertIn("at least one source ID", results["event citations empty"]["message"])
        self.assertIn(
            "primary event requires an original or authoritative source",
            results["primary event derivative only"]["message"],
        )
        self.assertIn("death is required for a public person", results["public death missing"]["message"])
        for name in (
            "public death hypothesis",
            "secondary event citation unbound",
            "primary original event citation unbound",
            "public death citation unbound",
            "event includes unbound citation",
        ):
            self.assertFalse(results[name]["accepted"], (name, results[name]))
        self.assertIn(
            "public death evidence cannot be hypothetical",
            results["public death hypothesis"]["message"],
        )
        for name in (
            "secondary event citation unbound",
            "primary original event citation unbound",
            "public death citation unbound",
            "event includes unbound citation",
        ):
            self.assertIn("explicitly support this person ID", results[name]["message"], name)

    def test_viewer_parser_rejects_uncited_known_evidence_and_unrelated_primary_sources(self) -> None:
        base = hardened_valid_tree()
        cases = [{"name": "valid", "data": base}]

        def invalid(name, mutate) -> None:
            data = copy.deepcopy(base)
            mutate(data)
            cases.append({"name": name, "data": data})

        invalid(
            "secondary relationship uncited",
            lambda tree: tree["relationships"][0].update(confidence="secondary", citations=[]),
        )
        invalid(
            "story uncited",
            lambda tree: tree["stories"]["person-alex"][0].update(citations=[]),
        )
        invalid(
            "photo uncited",
            lambda tree: tree["photos"]["person-alex"][0].update(citations=[]),
        )

        def cite_unrelated_source(tree) -> None:
            tree["sources"].append(
                {
                    "id": "source-unrelated",
                    "title": "Unrelated original",
                    "citation": "Synthetic unrelated record.",
                    "layer": "original",
                }
            )
            tree["relationships"][0]["citations"] = ["source-unrelated"]

        invalid("primary unrelated citation", cite_unrelated_source)

        results = run_node_validator(cases)

        self.assertTrue(results["valid"]["accepted"], results["valid"])
        for name in (
            "secondary relationship uncited",
            "story uncited",
            "photo uncited",
        ):
            self.assertIn("at least one source ID", results[name]["message"], name)
        self.assertIn(
            "direct support from an original or authoritative cited source",
            results["primary unrelated citation"]["message"],
        )

    def test_source_register_renders_layer_and_direct_relationship_support_as_text(self) -> None:
        tree = hardened_valid_tree()
        tree["sources"].append(
            {
                "id": "source-unused",
                "title": "Unused synthetic ledger",
                "citation": "Synthetic ledger that no record cites.",
                "layer": "index",
            }
        )
        config = embedded_json(read_html(), "genealogy-viewer-config")
        harness = f"""
class FakeNode {{
  constructor(tagName) {{
    this.tagName = tagName;
    this.children = [];
    this.className = "";
    this._textContent = "";
  }}
  set textContent(value) {{ this._textContent = String(value); this.children = []; }}
  get textContent() {{
    return [this._textContent, ...this.children.map((child) => child.textContent)]
      .filter(Boolean)
      .join("\\n");
  }}
  append(...children) {{ this.children.push(...children); }}
  replaceChildren(...children) {{ this.children = []; this._textContent = ""; this.append(...children); }}
}}
FakeNode.prototype.setAttribute = function (name, value) {{ (this.attributes ??= {{}})[name] = String(value); }};
Object.defineProperty(FakeNode.prototype, "dataset", {{ get() {{ return (this._dataset ??= {{}}); }} }});
const sourceList = new FakeNode("ol");
const sourceCount = new FakeNode("span");
globalThis.document = {{
  createElement: (tagName) => new FakeNode(tagName),
  getElementById: (id) => ({{ "source-list": sourceList, "source-count": sourceCount }})[id]
}};
state.config = {json.dumps(config, ensure_ascii=False)};
state.tree = assertTree({json.dumps(tree, ensure_ascii=False)});
renderSources();
console.log(JSON.stringify({{ text: sourceList.textContent, count: sourceCount.textContent }}));
"""

        result = run_node_probe(harness)

        self.assertIn("Evidence layer: original", result["text"])
        self.assertIn("Direct relationship support: 1 claim", result["text"])
        self.assertIn("Photo rights support: 1 photo", result["text"])
        self.assertIn("Person identity support: 2 people", result["text"])
        self.assertNotIn("support: relationship-parent", result["text"])
        self.assertNotIn("person-alex, person-blair", result["text"])
        self.assertEqual(result["count"], "2 sources")
        self.assertNotIn("None declared", result["text"])
        self.assertIn("Used by", result["text"])
        self.assertIn("Cited for identity, birth, death", result["text"])
        self.assertIn("Direct support for identity, photo rights for photo-alex", result["text"])
        self.assertIn("Alex Example, Parent of, Blair Example", result["text"])
        self.assertIn("Cited for the relationship \u00b7 Direct support for the relationship", result["text"])
        self.assertIn("Not cited by any record in this archive.", result["text"])
        html = read_html()
        self.assertIn('Object.hasOwn(source, "supports_relationships")', html)
        self.assertNotIn("innerHTML", html)

    def test_viewer_parser_requires_bound_person_identity_evidence(self) -> None:
        base = hardened_valid_tree()
        cases = [{"name": "valid", "data": base}]

        def invalid(name, mutate) -> None:
            data = copy.deepcopy(base)
            mutate(data)
            cases.append({"name": name, "data": data})

        invalid("confidence missing", lambda tree: tree["people"][0].pop("confidence"))
        invalid("confidence invalid", lambda tree: tree["people"][0].update(confidence="certain"))
        invalid("citations missing", lambda tree: tree["people"][0].pop("citations"))
        invalid("citations empty", lambda tree: tree["people"][0].update(citations=[]))
        invalid(
            "citation unknown",
            lambda tree: tree["people"][0].update(citations=["source-missing"]),
        )
        invalid(
            "person support type",
            lambda tree: tree["sources"][0].update(supports_people="person-alex"),
        )
        invalid(
            "person support duplicate",
            lambda tree: tree["sources"][0].update(
                supports_people=["person-alex", "person-alex"]
            ),
        )
        invalid(
            "person support unknown",
            lambda tree: tree["sources"][0].update(supports_people=["person-missing"]),
        )
        invalid(
            "identity citation unbound",
            lambda tree: tree["sources"][0].update(supports_people=[]),
        )

        def mix_bound_and_unbound_identity_citations(tree) -> None:
            tree["sources"].append(
                {
                    "id": "source-other-person-identity",
                    "title": "Other person's identity source",
                    "citation": "Synthetic identity record for another person.",
                    "layer": "derivative",
                    "supports_people": [tree["people"][1]["id"]],
                }
            )
            tree["people"][0]["citations"].append("source-other-person-identity")

        invalid("identity includes unbound citation", mix_bound_and_unbound_identity_citations)
        invalid(
            "primary identity derivative",
            lambda tree: tree["sources"][0].update(layer="derivative"),
        )

        secondary = copy.deepcopy(base)
        for person in secondary["people"]:
            person["confidence"] = "secondary"
            person["citations"] = ["source-derivative-identity"]
        secondary["sources"].append(
            {
                "id": "source-derivative-identity",
                "title": "Derivative identity source",
                "citation": "Synthetic derivative identity summary.",
                "layer": "derivative",
                "supports_people": [person["id"] for person in secondary["people"]],
            }
        )
        cases.append({"name": "valid secondary derivative", "data": secondary})

        results = run_node_validator(cases)

        for name in ("valid", "valid secondary derivative"):
            self.assertTrue(results[name]["accepted"], (name, results[name]))
        self.assertIn("confidence is required", results["confidence missing"]["message"])
        self.assertIn("confidence is not supported", results["confidence invalid"]["message"])
        self.assertIn("citations is required", results["citations missing"]["message"])
        self.assertIn("at least one source ID", results["citations empty"]["message"])
        self.assertIn("unknown source", results["citation unknown"]["message"])
        self.assertIn("must be an array", results["person support type"]["message"])
        self.assertIn("unique", results["person support duplicate"]["message"])
        self.assertIn("known person", results["person support unknown"]["message"])
        self.assertIn("explicitly support this person ID", results["identity citation unbound"]["message"])
        self.assertFalse(
            results["identity includes unbound citation"]["accepted"],
            results["identity includes unbound citation"],
        )
        self.assertIn(
            "explicitly support this person ID",
            results["identity includes unbound citation"]["message"],
        )
        self.assertIn(
            "original or authoritative source",
            results["primary identity derivative"]["message"],
        )

    def test_viewer_parser_applies_status_dependent_photo_publication_rights(self) -> None:
        base = hardened_valid_tree()
        cases = [{"name": "valid", "data": base}]

        for status in ("restricted", "unknown"):
            data = copy.deepcopy(base)
            data["photos"]["person-alex"][0]["publication_rights"] = {
                "status": status,
                "basis": "Publication clearance is not established.",
            }
            data["sources"][0]["supports_photo_rights"] = []
            cases.append({"name": f"valid {status} without citations", "data": data})

        optional_unsupported = copy.deepcopy(base)
        optional_unsupported["photos"]["person-alex"][0]["publication_rights"] = {
            "status": "unknown",
            "basis": "Publication clearance is unknown.",
            "citations": ["source-birth-register"],
        }
        optional_unsupported["sources"][0]["supports_photo_rights"] = []
        cases.append({"name": "valid unknown without direct support", "data": optional_unsupported})

        def invalid(name, mutate) -> None:
            data = copy.deepcopy(base)
            mutate(data)
            cases.append({"name": name, "data": data})

        invalid(
            "rights missing",
            lambda tree: tree["photos"]["person-alex"][0].pop("publication_rights"),
        )
        invalid(
            "rights extra",
            lambda tree: tree["photos"]["person-alex"][0]["publication_rights"].update(
                notes="not allowed"
            ),
        )
        invalid(
            "rights status",
            lambda tree: tree["photos"]["person-alex"][0]["publication_rights"].update(
                status="fair-use"
            ),
        )
        invalid(
            "rights basis",
            lambda tree: tree["photos"]["person-alex"][0]["publication_rights"].update(
                basis=""
            ),
        )
        invalid(
            "cleared rights citations missing",
            lambda tree: tree["photos"]["person-alex"][0]["publication_rights"].pop(
                "citations"
            ),
        )
        invalid(
            "cleared rights citations empty",
            lambda tree: tree["photos"]["person-alex"][0]["publication_rights"].update(
                citations=[]
            ),
        )

        def empty_uncleared_citations(tree) -> None:
            tree["photos"]["person-alex"][0]["publication_rights"] = {
                "status": "restricted",
                "basis": "Publication is restricted.",
                "citations": [],
            }
            tree["sources"][0]["supports_photo_rights"] = []

        invalid("uncleared rights citations empty", empty_uncleared_citations)
        invalid(
            "rights citation unknown",
            lambda tree: tree["photos"]["person-alex"][0]["publication_rights"].update(
                citations=["source-missing"]
            ),
        )
        invalid(
            "rights source support type",
            lambda tree: tree["sources"][0].update(supports_photo_rights="photo-alex"),
        )
        invalid(
            "rights source support duplicate",
            lambda tree: tree["sources"][0].update(
                supports_photo_rights=["photo-alex", "photo-alex"]
            ),
        )
        invalid(
            "rights source support unknown",
            lambda tree: tree["sources"][0].update(
                supports_photo_rights=["photo-missing"]
            ),
        )
        invalid(
            "rights citation lacks direct support",
            lambda tree: tree["sources"][0].update(supports_photo_rights=[]),
        )

        def malformed_optional_citations(tree) -> None:
            tree["photos"]["person-alex"][0]["publication_rights"] = {
                "status": "unknown",
                "basis": "Publication clearance is unknown.",
                "citations": "source-birth-register",
            }

        invalid("uncleared rights citations malformed", malformed_optional_citations)

        results = run_node_validator(cases)

        self.assertTrue(results["valid"]["accepted"], results["valid"])
        for name in (
            "valid restricted without citations",
            "valid unknown without citations",
            "valid unknown without direct support",
        ):
            self.assertTrue(results[name]["accepted"], (name, results[name]))
        self.assertIn("publication_rights is required", results["rights missing"]["message"])
        self.assertIn("notes is not supported", results["rights extra"]["message"])
        self.assertIn("status is not supported", results["rights status"]["message"])
        self.assertIn("basis must be a non-empty string", results["rights basis"]["message"])
        self.assertIn("citations", results["cleared rights citations missing"]["message"])
        self.assertIn("at least one source ID", results["cleared rights citations empty"]["message"])
        self.assertFalse(
            results["uncleared rights citations empty"]["accepted"],
            results["uncleared rights citations empty"],
        )
        self.assertIn("at least one source ID", results["uncleared rights citations empty"]["message"])
        self.assertIn("unknown source", results["rights citation unknown"]["message"])
        self.assertIn("must be an array", results["rights source support type"]["message"])
        self.assertIn("unique", results["rights source support duplicate"]["message"])
        self.assertIn("known photo", results["rights source support unknown"]["message"])
        self.assertIn(
            "explicitly supports publication rights for this photo",
            results["rights citation lacks direct support"]["message"],
        )
        self.assertIn(
            "array of source IDs",
            results["uncleared rights citations malformed"]["message"],
        )

    def test_viewer_parser_requires_photo_ids_to_be_globally_unique(self) -> None:
        tree = hardened_valid_tree()
        tree["photos"]["person-blair"] = [
            copy.deepcopy(tree["photos"]["person-alex"][0])
        ]

        result = run_node_validator([{"name": "duplicate", "data": tree}])["duplicate"]

        self.assertFalse(result["accepted"], result)
        self.assertIn("globally unique", result["message"])

    def test_viewer_parser_allows_only_relative_img_raster_photo_paths(self) -> None:
        base = hardened_valid_tree()
        cases = [{"name": "valid", "data": base}]

        nested = copy.deepcopy(base)
        nested["photos"]["person-alex"][0]["path"] = "img/portraits/alex-example.webp"
        cases.append({"name": "valid nested", "data": nested})

        rejected_paths = {
            "external http": "http://images.example.test/photo.png",
            "external https": "https://images.example.test/photo.png",
            "protocol relative": "//images.example.test/photo.png",
            "data URL": "data:image/png;base64,AAAA",
            "file URL": "file:///tmp/photo.png",
            "root relative": "/img/photo.png",
            "traversal": "img/../photo.png",
            "encoded traversal": "img/%2e%2e/photo.png",
            "encoded slash": "img/portraits%2Fphoto.png",
            "wrong directory": "research/photo.png",
            "unsupported avif": "img/photo.avif",
            "non raster": "img/photo.svg",
        }
        for name, path in rejected_paths.items():
            data = copy.deepcopy(base)
            data["photos"]["person-alex"][0]["path"] = path
            cases.append({"name": name, "data": data})

        results = run_node_validator(cases)

        for name in ("valid", "valid nested"):
            self.assertTrue(results[name]["accepted"], (name, results[name]))
        for name in rejected_paths:
            self.assertFalse(results[name]["accepted"], (name, results[name]))
            self.assertIn("relative img/ raster path", results[name]["message"], name)

    def test_safe_photo_url_supports_subpath_and_standalone_file_viewing(self) -> None:
        harness = """
const standaloneRoot = "file:///" + "Users/example/archive/";
const resolvePhoto = (href, origin, path) => {
  globalThis.window = { location: { href, origin } };
  return safePhotoUrl(path);
};
const results = {
  subpath: resolvePhoto(
    "https://archive.example/repo/index.html",
    "https://archive.example",
    "img/portraits/alex-example.webp"
  ),
  standalone: resolvePhoto(
    standaloneRoot + "index.html",
    "null",
    "img/portraits/alex-example.webp"
  ),
  external: resolvePhoto(
    "https://archive.example/repo/index.html",
    "https://archive.example",
    "https://images.example.test/alex-example.webp"
  ),
  traversal: resolvePhoto(
    "https://archive.example/repo/index.html",
    "https://archive.example",
    "img/../alex-example.webp"
  )
};
console.log(JSON.stringify(results));
"""

        results = run_node_probe(harness)

        self.assertEqual(
            results["subpath"],
            "https://archive.example/repo/img/portraits/alex-example.webp",
        )
        self.assertEqual(
            results["standalone"],
            "file:///" + "Users/example/archive/img/portraits/alex-example.webp",
        )
        self.assertIsNone(results["external"])
        self.assertIsNone(results["traversal"])

    def test_live_and_print_person_and_photo_details_render_evidence(self) -> None:
        tree = hardened_valid_tree()
        uncleared = copy.deepcopy(tree)
        uncleared["photos"]["person-alex"][0]["publication_rights"] = {
            "status": "unknown",
            "basis": "Publication clearance is still under review.",
        }
        uncleared["sources"][0]["supports_photo_rights"] = []
        config = embedded_json(read_html(), "genealogy-viewer-config")
        harness = f"""
class FakeNode {{
  constructor(tagName) {{
    this.tagName = tagName;
    this.children = [];
    this.className = "";
    this._textContent = "";
  }}
  set textContent(value) {{ this._textContent = String(value); this.children = []; }}
  get textContent() {{
    return [this._textContent, ...this.children.map((child) => child.textContent)]
      .filter(Boolean)
      .join("\\n");
  }}
  append(...children) {{ this.children.push(...children); }}
  replaceChildren(...children) {{ this.children = []; this._textContent = ""; this.append(...children); }}
}}
FakeNode.prototype.setAttribute = function (name, value) {{ (this.attributes ??= {{}})[name] = String(value); }};
Object.defineProperty(FakeNode.prototype, "dataset", {{ get() {{ return (this._dataset ??= {{}}); }} }});
const printContent = new FakeNode("div");
globalThis.document = {{
  createElement: (tagName) => new FakeNode(tagName),
  createElementNS: (namespace, tagName) => new FakeNode(tagName),
  createDocumentFragment: () => new FakeNode("fragment"),
  getElementById: (id) => id === "print-evidence-content" ? printContent : null
}};
globalThis.window = {{
  location: {{ href: "https://archive.example/", origin: "https://archive.example" }}
}};
state.config = {json.dumps(config, ensure_ascii=False)};
const renderEvidence = (data) => {{
  state.tree = assertTree(data);
  const live = renderPersonDetail(state.tree.people[0]).textContent;
  renderPrintRegister();
  return {{ live, print: printContent.textContent }};
}};
const cleared = renderEvidence({json.dumps(tree, ensure_ascii=False)});
const uncleared = renderEvidence({json.dumps(uncleared, ensure_ascii=False)});
console.log(JSON.stringify({{ cleared, uncleared }}));
"""

        result = run_node_probe(harness)

        for output in result["cleared"].values():
            self.assertIn("Identity confidence", output)
            self.assertIn("Primary evidence", output)
            self.assertIn("Identity citations (1)", output)
            self.assertIn("Rights status", output)
            self.assertIn("public-domain", output)
            self.assertIn("Rights basis", output)
            self.assertIn("Synthetic example is public domain.", output)
            self.assertIn("Rights citations (1)", output)
            self.assertIn("Example birth register", output)
        for output in result["uncleared"].values():
            self.assertIn("Identity confidence", output)
            self.assertIn("Primary evidence", output)
            self.assertIn("Identity citations (1)", output)
            self.assertIn("Rights status", output)
            self.assertIn("unknown", output)
            self.assertIn("Rights basis", output)
            self.assertIn("Publication clearance is still under review.", output)
            self.assertIn("Rights citations (0)", output)
        self.assertNotIn("innerHTML", read_html())

    def test_viewer_parser_rejects_nested_shape_reference_and_evidence_mutations(self) -> None:
        base = hardened_valid_tree()
        cases: list[dict] = []

        def invalid(name, mutate) -> None:
            data = copy.deepcopy(base)
            mutate(data)
            self.assertTrue(validate_tree(data), name)
            cases.append({"name": name, "data": data})

        invalid("root missing", lambda tree: tree.pop("walls"))
        invalid("root extra", lambda tree: tree.update(extra=[]))
        invalid("root type", lambda tree: tree.update(people={}))
        invalid("schema version", lambda tree: tree.update(schema_version="2.0"))
        invalid("project missing", lambda tree: tree["project"].pop("name"))
        invalid("project extra", lambda tree: tree["project"].update(extra=True))
        invalid("project id", lambda tree: tree["project"].update(id="bad id"))
        invalid("project name", lambda tree: tree["project"].update(name=""))
        invalid("project description", lambda tree: tree["project"].update(description=3))
        invalid("person missing", lambda tree: tree["people"][0].pop("name"))
        invalid("person extra", lambda tree: tree["people"][0].update(extra=True))
        invalid("person id", lambda tree: tree["people"][0].update(id="_bad"))
        invalid("person aliases type", lambda tree: tree["people"][0].update(aliases="alias"))
        invalid("person alias empty", lambda tree: tree["people"][0].update(aliases=[""]))
        invalid("person alias duplicate", lambda tree: tree["people"][0].update(aliases=["A", "A"]))
        invalid("person privacy", lambda tree: tree["people"][0].update(privacy="unknown"))
        invalid("person summary", lambda tree: tree["people"][0].update(summary=1))
        invalid("person notes", lambda tree: tree["people"][0].update(notes=[]))
        invalid("person duplicate", lambda tree: tree["people"].append(copy.deepcopy(tree["people"][0])))
        invalid("event type", lambda tree: tree["people"][0].update(birth=[]))
        invalid("event empty", lambda tree: tree["people"][0].update(birth={}))
        invalid("event extra", lambda tree: tree["people"][0]["birth"].update(extra=True))
        invalid("event date", lambda tree: tree["people"][0]["birth"].update(date=""))
        invalid("event place", lambda tree: tree["people"][0]["birth"].update(place=1))
        invalid("event confidence", lambda tree: tree["people"][0]["birth"].update(confidence="certain"))
        invalid("event citations type", lambda tree: tree["people"][0]["birth"].update(citations="source-birth-register"))
        invalid("event citations duplicate", lambda tree: tree["people"][0]["birth"].update(citations=["source-birth-register", "source-birth-register"]))
        invalid("event citation ref", lambda tree: tree["people"][0]["birth"].update(citations=["source-missing"]))
        invalid("source missing", lambda tree: tree["sources"][0].pop("citation"))
        invalid("source extra", lambda tree: tree["sources"][0].update(extra=True))
        invalid("source title", lambda tree: tree["sources"][0].update(title=""))
        invalid("source url", lambda tree: tree["sources"][0].update(url=""))
        invalid("source accessed", lambda tree: tree["sources"][0].update(accessed=1))
        invalid("source repository", lambda tree: tree["sources"][0].update(repository=[]))
        invalid("source notes", lambda tree: tree["sources"][0].update(notes=1))
        invalid("source duplicate", lambda tree: tree["sources"].append(copy.deepcopy(tree["sources"][0])))
        invalid("wall missing", lambda tree: tree["walls"][0].pop("summary"))
        invalid("wall extra", lambda tree: tree["walls"][0].update(extra=True))
        invalid("wall status", lambda tree: tree["walls"][0].update(status="OPEN"))
        invalid("wall duplicate", lambda tree: tree["walls"].append(copy.deepcopy(tree["walls"][0])))
        invalid("known missing", lambda tree: tree["relationships"][0].pop("to"))
        invalid("known extra", lambda tree: tree["relationships"][0].update(extra=True))
        invalid("known from ref", lambda tree: tree["relationships"][0].update(**{"from": "person-missing"}))
        invalid("known to ref", lambda tree: tree["relationships"][0].update(to="person-missing"))
        invalid("known confidence", lambda tree: tree["relationships"][0].update(confidence="certain"))
        invalid("known citations type", lambda tree: tree["relationships"][0].update(citations={}))
        invalid("known citation duplicate", lambda tree: tree["relationships"][0].update(citations=["source-birth-register", "source-birth-register"]))
        invalid("known primary empty", lambda tree: tree["relationships"][0].update(citations=[]))
        invalid("relationship duplicate", lambda tree: tree["relationships"].append(copy.deepcopy(tree["relationships"][0])))
        invalid("unknown false", lambda tree: tree["relationships"][1].update(unknown=False))
        invalid("unknown missing", lambda tree: tree["relationships"][1].pop("wall_id"))
        invalid("unknown extra", lambda tree: tree["relationships"][1].update(citations=[]))
        invalid("unknown wall ref", lambda tree: tree["relationships"][1].update(wall_id="wall-missing"))
        invalid("stories owner", lambda tree: tree["stories"].update(**{"person-missing": []}))
        invalid("stories type", lambda tree: tree["stories"].update(**{"person-alex": {}}))
        invalid("story missing", lambda tree: tree["stories"]["person-alex"][0].pop("text"))
        invalid("story extra", lambda tree: tree["stories"]["person-alex"][0].update(extra=True))
        invalid("story id", lambda tree: tree["stories"]["person-alex"][0].update(id="bad id"))
        invalid("story date", lambda tree: tree["stories"]["person-alex"][0].update(date=1))
        invalid("story citations", lambda tree: tree["stories"]["person-alex"][0].update(citations=["source-missing"]))
        invalid("story duplicate", lambda tree: tree["stories"]["person-alex"].append(copy.deepcopy(tree["stories"]["person-alex"][0])))
        invalid("photos owner", lambda tree: tree["photos"].update(**{"person-missing": []}))
        invalid("photos type", lambda tree: tree["photos"].update(**{"person-alex": {}}))
        invalid("photo missing", lambda tree: tree["photos"]["person-alex"][0].pop("alt"))
        invalid("photo extra", lambda tree: tree["photos"]["person-alex"][0].update(extra=True))
        invalid("photo path", lambda tree: tree["photos"]["person-alex"][0].update(path=""))
        invalid("photo caption", lambda tree: tree["photos"]["person-alex"][0].update(caption=[]))
        invalid("photo date", lambda tree: tree["photos"]["person-alex"][0].update(date=1))
        invalid("photo citations", lambda tree: tree["photos"]["person-alex"][0].update(citations=["source-missing"]))
        invalid("photo duplicate", lambda tree: tree["photos"]["person-alex"].append(copy.deepcopy(tree["photos"]["person-alex"][0])))

        valid_event = copy.deepcopy(base)
        valid_event["people"][0]["birth"].update(
            confidence="primary", citations=["source-birth-register"]
        )
        cases.append({"name": "valid event evidence", "data": valid_event})

        results = run_node_validator(cases)

        for case in cases[:-1]:
            self.assertFalse(results[case["name"]]["accepted"], (case["name"], results[case["name"]]))
        self.assertTrue(results["valid event evidence"]["accepted"])

    def test_event_provenance_and_prototype_safe_configuration_are_rendered(self) -> None:
        html = read_html()
        self.assertNotIn("function formatEvent(", html)
        for snippet in (
            "renderEventEvidence",
            '"Event confidence"',
            '"Event citations"',
            "appendCitationDetails",
            "Object.hasOwn(state.config.relationshipVocabulary",
            "Object.hasOwn(state.config.placeRules.labels",
            "Object.hasOwn(state.tree.stories",
            "Object.hasOwn(state.tree.photos",
        ):
            self.assertIn(snippet, html)

    def test_viewer_accepts_subscription_required_walls_and_still_rejects_unknown_statuses(self: Self) -> None:
        base = hardened_valid_tree()
        accepted = ("ONLINE-EXHAUSTED", "OFFLINE-ONLY", "GATED", "TOOLING-GATED", "SUBSCRIPTION-REQUIRED")
        rejected = ("OPEN", "subscription-required", "SUBSCRIPTION_REQUIRED", "PAYWALLED", "")
        cases = []
        for status in (*accepted, *rejected):
            data = copy.deepcopy(base)
            data["walls"][0]["status"] = status
            cases.append({"name": f"status {status!r}", "data": data})

        results = run_node_validator(cases)

        for status in accepted:
            self.assertTrue(results[f"status {status!r}"]["accepted"], (status, results[f"status {status!r}"]))
        for status in rejected:
            outcome = results[f"status {status!r}"]
            self.assertFalse(outcome["accepted"], (status, outcome))
            self.assertIn("status is not supported", outcome["message"], status)

    def test_readable_dates_life_lines_and_wall_labels_never_infer(self: Self) -> None:
        html = read_html()
        self.assertNotIn("new Date(", html)
        self.assertNotIn("Date.parse", html)
        config = embedded_json(html, "genealogy-viewer-config")
        harness = f"""
state.config = {json.dumps(config, ensure_ascii=False)};
const event = (date, confidence = "primary") => ({{ date, confidence, citations: ["source"] }});
const placed = (date, place) => ({{ ...event(date), place }});
console.log(JSON.stringify({{
  dates: [
    "1900-01-01", "1904-02-29", "2000-02-29", "1900-02-29", "1900-13-01",
    "1900-02-30", "1900-00-10", "1900-01", "1900", "about 1900", "1 Jan 1900"
  ].map((value) => readableDate(value)),
  both: lifeSummary({{ birth: placed("1900-01-01", "Exampleton"), death: event("1970-02-03") }}),
  birthOnly: lifeSummary({{ birth: event("1900") }}),
  deathOnly: lifeSummary({{ death: event("1970-02-03") }}),
  verbatim: lifeSummary({{ birth: event("about 1900"), death: event("1970s") }}),
  hypothesis: lifeSummary({{ birth: event("1900-01-01", "hypothesis"), death: event("1970") }}),
  placeOnly: lifeSummary({{ birth: {{ place: "Exampleton", confidence: "secondary", citations: ["source"] }} }}),
  none: lifeSummary({{}}),
  walls: ["GATED", "SUBSCRIPTION-REQUIRED", "ONLINE-EXHAUSTED", "OFFLINE-ONLY", "TOOLING-GATED"].map(wallStatusText)
}}));
"""

        result = run_node_probe(harness)

        self.assertEqual(
            result["dates"],
            ["1 January 1900", "29 February 1904", "29 February 2000", None, None, None, None, None, None, None, None],
        )
        self.assertEqual(
            result["both"],
            {"visual": "1900\u20131970 \u00b7 Exampleton", "spoken": "born 1900 in Exampleton, died 1970"},
        )
        self.assertEqual(result["birthOnly"], {"visual": "b. 1900", "spoken": "born 1900"})
        self.assertEqual(result["deathOnly"], {"visual": "d. 1970", "spoken": "died 1970"})
        self.assertEqual(
            result["verbatim"],
            {"visual": "b. about 1900 \u00b7 d. 1970s", "spoken": "born about 1900, died 1970s"},
        )
        self.assertEqual(
            result["hypothesis"],
            {"visual": "1900 (hypothesis)\u20131970", "spoken": "born 1900 (hypothesis), died 1970"},
        )
        self.assertEqual(result["placeOnly"], {"visual": "Exampleton", "spoken": "born in Exampleton"})
        self.assertIsNone(result["none"])
        self.assertEqual(
            result["walls"],
            [
                "Access gated (GATED)",
                "Subscription required (SUBSCRIPTION-REQUIRED)",
                "Online search exhausted (ONLINE-EXHAUSTED)",
                "Next record is offline (OFFLINE-ONLY)",
                "Blocked by current tools (TOOLING-GATED)",
            ],
        )

    def test_detail_panels_lead_with_names_link_evidence_and_hide_privacy_only_in_snapshots(self: Self) -> None:
        tree = hardened_valid_tree()
        config = embedded_json(read_html(), "genealogy-viewer-config")
        harness = FAKE_DOM_JS + f"""
globalThis.window = {{
  location: {{ href: "https://archive.example/", origin: "https://archive.example" }}
}};
state.config = {json.dumps(config, ensure_ascii=False)};
state.tree = assertTree({json.dumps(tree, ensure_ascii=False)});
const links = (node, found = []) => {{
  if (node.className === "citation-link") found.push(node.href);
  if (node.className === "record-link") found.push(node.dataset.kind + ":" + node.dataset.id);
  for (const child of node.children) links(child, found);
  return found;
}};
const collect = (node, className, found = []) => {{
  if (node.className === className) found.push(node);
  for (const child of node.children) collect(child, className, found);
  return found;
}};
state.embedded = false;
const previewPerson = renderPersonDetail(state.tree.people[0]);
state.embedded = true;
const snapshotPerson = renderPersonDetail(state.tree.people[0]);
const known = renderRelationshipDetail(state.tree.relationships[0]);
const unknown = renderRelationshipDetail(state.tree.relationships[1]);
const overview = renderOverview();
console.log(JSON.stringify({{
  preview: previewPerson.textContent,
  snapshot: snapshotPerson.textContent,
  personLinks: links(previewPerson),
  kinLinks: collect(previewPerson, "record-link kin-link").map((node) => node.dataset.kind + ":" + node.dataset.id),
  claimLinks: collect(previewPerson, "claim-link").map((node) => [
    node.dataset.kind + ":" + node.dataset.id, node.attributes["aria-label"]
  ]),
  known: known.textContent,
  knownLinks: links(known),
  unknown: unknown.textContent,
  overview: overview.textContent,
  phrase: relationshipPhrase(state.tree.relationships[0]),
  unknownPhrase: relationshipPhrase(state.tree.relationships[1])
}}));
"""

        result = run_node_probe(harness)

        self.assertIn("Privacy\nPublic", result["preview"])
        self.assertNotIn("Privacy", result["snapshot"])
        for output in (result["preview"], result["snapshot"]):
            self.assertIn("1900\u20131970 \u00b7 Exampleton", output)
            self.assertIn("1 January 1900", output)
            self.assertIn("3 February 1970", output)
            self.assertNotIn("1900-01-01", output)
            self.assertIn("Parents\nUnidentified parent\nOpen question", output)
            self.assertIn("Children\nBlair Example\n1925–2000\nPrimary evidence", output)
            self.assertIn("An original or official record supports this identity.", output)
            self.assertIn("Event citations (1)", output)
            self.assertNotIn("Event citations\n1", output)
            self.assertIn("Stories (1)", output)
        self.assertIn("#source/source-birth-register", result["personLinks"])
        self.assertEqual(result["kinLinks"], ["person:person-blair"])
        self.assertEqual(
            result["claimLinks"],
            [
                ["relationship:relationship-unknown-parent", "Alex Example, Child of, Unknown person: Unresolved, 0 sources"],
                ["relationship:relationship-parent", "Alex Example, Parent of, Blair Example: Primary evidence, 1 source"],
            ],
        )
        self.assertEqual(result["phrase"], "Alex Example, Parent of, Blair Example")
        self.assertEqual(result["unknownPhrase"], "Alex Example, Child of, Unknown person")
        self.assertEqual(
            result["knownLinks"],
            ["person:person-alex", "person:person-blair", "#source/source-birth-register"],
        )
        self.assertNotIn("Source state", result["known"])
        self.assertIn("Unidentified parent", result["unknown"])
        self.assertIn("Access gated (GATED)", result["unknown"])
        self.assertIn("Unknown person", result["unknown"])
        self.assertNotIn("Heritage terms", result["overview"])
        for line in (
            "Primary evidence\n1 claim",
            "Secondary evidence\n0 claims",
            "Hypothesis\n0 claims",
            "Unresolved endpoint, held at a research wall\n1 claim",
            "Research walls\n1",
            "Stories\n1",
            "Photos\n1",
        ):
            self.assertIn(line, result["overview"])

    def test_print_register_omits_empty_media_headings_but_keeps_uncited_claims(self: Self) -> None:
        tree = hardened_valid_tree()
        config = embedded_json(read_html(), "genealogy-viewer-config")
        harness = FAKE_DOM_JS + f"""
state.config = {json.dumps(config, ensure_ascii=False)};
state.tree = assertTree({json.dumps(tree, ensure_ascii=False)});
renderPrintRegister();
console.log(JSON.stringify({{ text: document.getElementById("print-evidence-content").textContent }}));
"""

        text = run_node_probe(harness)["text"]

        self.assertIn("Stories (1)", text)
        self.assertIn("Photos (1)", text)
        self.assertNotIn("Stories (0)", text)
        self.assertNotIn("Photos (0)", text)
        self.assertIn("Relationship citations (0)", text)
        self.assertIn("No citation is attached to this item.", text)
        self.assertIn("Direct relationship support: relationship-parent", text)
        html = read_html()
        print_css = html.split("@media print", 1)[1]
        self.assertRegex(print_css, r"\.print-keep\s*\{\s*break-inside:\s*avoid")
        self.assertNotRegex(print_css, r"\.print-record\s*\{[^}]*break-inside")
        self.assertIn('makeNode("section", "print-record print-keep")', html)
        self.assertIn('makeNode("article", "print-record print-keep")', html)

    def test_seam_patterns_differ_by_line_not_colour_alone(self: Self) -> None:
        html = read_html()
        css = html.split("<style>", 1)[1].split("</style>", 1)[0]
        patterns = {
            confidence: re.search(
                rf"\.confidence-{confidence} \.evidence-seam line\s*\{{([^}}]+)\}}", css
            )
            for confidence in ("secondary", "hypothesis", "unknown")
        }
        dash_arrays = {
            confidence: re.search(r"stroke-dasharray:\s*([^;]+);", match.group(1)).group(1)
            for confidence, match in patterns.items()
            if match is not None
        }
        self.assertEqual(set(dash_arrays), {"secondary", "hypothesis", "unknown"})
        self.assertEqual(len(set(dash_arrays.values())), 3, dash_arrays)
        self.assertNotIn("gradient", css)
        self.assertIn('class="legend-line hypothesis"', html)
        self.assertIn("createElementNS(SVG_NAMESPACE", html)

    def test_footer_and_preview_banner_do_not_overclaim_clearance(self: Self) -> None:
        html = read_html()
        server = (TEMPLATE / "serve.py").read_text(encoding="utf-8")
        self.assertNotIn("privacy-cleared view", html)
        self.assertIn(
            '<footer class="archive-footer" id="archive-footer">Working preview of private data. Not cleared for publication.</footer>',
            html,
        )
        self.assertIn('PREVIEW_FOOTER = "Working preview of private data. Not cleared for publication."', html)
        self.assertIn('EMBEDDED_FOOTER = "Generated snapshot', html)
        self.assertIn("state.embedded ? EMBEDDED_FOOTER : PREVIEW_FOOTER", html)
        self.assertNotIn("Previewing public routes", server)
        self.assertIn("Working preview of private data", server)
        self.assertIn("Not cleared for publication", server)

    def test_register_tools_filter_people_and_claims_and_escape_clears_the_field_first(self: Self) -> None:
        html = read_html()
        self.assertIn("const FILTER_THRESHOLD = 8;", html)
        self.assertIn(
            'element("register-tools").hidden = state.tree.people.length <= FILTER_THRESHOLD\n'
            "        && state.tree.relationships.length <= FILTER_THRESHOLD;",
            html,
        )
        self.assertIn(
            '<div class="register-tools" id="register-tools" role="search" aria-label="Filter the archive" hidden>',
            html,
        )
        self.assertIn("<label>Find a person or claim", html)
        self.assertIn('<input id="register-filter" type="search"', html)
        self.assertIn("<label>Claim confidence", html)
        for value, label in (
            ("", "All claims"),
            ("primary", "Primary evidence"),
            ("secondary", "Secondary evidence"),
            ("hypothesis", "Hypothesis"),
            ("unknown", "Unresolved"),
        ):
            self.assertIn(f'<option value="{value}">{label}</option>', html)
        self.assertIn('id="register-filter-status" role="status" aria-live="polite"', html)
        self.assertIn('event.key === "Escape" && filter.value !== ""', html)
        self.assertIn("event.stopPropagation()", html)
        self.assertIn('.filter((button) => !button.closest?.("[hidden]"))', html)
        self.assertIn("revealRecord(kind, id);", html)

        tree = hardened_valid_tree()
        tree["people"][0]["aliases"] = ["A. Public Alias"]
        config = embedded_json(html, "genealogy-viewer-config")
        harness = FAKE_DOM_JS + f"""
FakeNode.prototype.addEventListener = function () {{}};
state.config = {json.dumps(config, ensure_ascii=False)};
state.tree = assertTree({json.dumps(tree, ensure_ascii=False)});
renderPeople();
renderRelationships();
const field = document.getElementById("register-filter");
const select = document.getElementById("confidence-filter");
const snapshot = () => ({{
  people: document.getElementById("people-list").children.map((item) => [item.textContent.split("\\n")[0], Boolean(item.hidden)]),
  claims: document.getElementById("relationship-list").children.map((item) => [item.dataset.confidence || "note", Boolean(item.hidden)]),
  peopleCount: document.getElementById("people-count").textContent,
  claimCount: document.getElementById("relationship-count").textContent,
  status: document.getElementById("register-filter-status").textContent
}});
const run = (query, confidence) => {{ field.value = query; select.value = confidence; applyFilters(); return snapshot(); }};
console.log(JSON.stringify({{
  alias: run("public alias", ""),
  unresolved: run("", "unknown"),
  nothing: run("nobody", ""),
  reset: run("", "")
}}));
"""

        result = run_node_probe(harness)

        self.assertEqual(
            result["alias"]["people"],
            [["Alex Example", False]],
        )
        self.assertEqual(result["alias"]["claims"], [["note", False]])
        self.assertEqual(result["alias"]["peopleCount"], "1 of 2 records")
        self.assertEqual(result["alias"]["claimCount"], "0 of 2 claims")
        self.assertEqual(result["alias"]["status"], "1 of 2 people and 0 of 2 claims shown")
        self.assertEqual(result["unresolved"]["claims"], [["unknown", False]])
        self.assertEqual(result["unresolved"]["peopleCount"], "2 records")
        self.assertEqual(result["unresolved"]["claimCount"], "1 of 2 claims")
        self.assertEqual(result["nothing"]["people"], [["No person matches this filter.", False]])
        self.assertEqual(result["nothing"]["claims"], [["note", False]])
        self.assertEqual(result["reset"]["people"], [["Alex Example", False], ["Blair Example", False]])
        self.assertEqual(result["reset"]["claims"], [["primary", False], ["unknown", False]])
        self.assertEqual(result["reset"]["status"], "2 of 2 people and 2 of 2 claims shown")
        self.assertEqual(result["reset"]["claimCount"], "2 claims")

    def test_life_line_takes_years_only_from_complete_iso_shapes(self: Self) -> None:
        config = embedded_json(read_html(), "genealogy-viewer-config")
        harness = f"""
state.config = {json.dumps(config, ensure_ascii=False)};
const event = (date) => ({{ date, confidence: "secondary", citations: ["source"] }});
console.log(JSON.stringify({{
  range: lifeSummary({{ birth: event("1900-1905"), death: event("1970-02") }}),
  about: lifeSummary({{ birth: event("abt 1900") }}),
  badMonthDay: lifeSummary({{ birth: event("1900-13"), death: event("1970-02-30") }}),
  notLeap: lifeSummary({{ birth: event("1900-02-29"), death: event("1904-02-29") }}),
  fiveDigits: lifeSummary({{ death: event("19000") }}),
  years: ["1900", "1900-01", "1900-01-31", "1900-1905", "1970-02", "abt 1900", "1900-00", "1900-04-31"].map(recordedYear)
}}));
"""

        result = run_node_probe(harness)

        self.assertEqual(
            result["range"],
            {"visual": "b. 1900-1905 \u00b7 d. 1970", "spoken": "born 1900-1905, died 1970"},
        )
        self.assertEqual(result["about"], {"visual": "b. abt 1900", "spoken": "born abt 1900"})
        self.assertEqual(
            result["badMonthDay"],
            {"visual": "b. 1900-13 \u00b7 d. 1970-02-30", "spoken": "born 1900-13, died 1970-02-30"},
        )
        self.assertEqual(
            result["notLeap"],
            {"visual": "b. 1900-02-29 \u00b7 d. 1904", "spoken": "born 1900-02-29, died 1904"},
        )
        self.assertEqual(result["fiveDigits"], {"visual": "d. 19000", "spoken": "died 19000"})
        self.assertEqual(result["years"], ["1900", "1900", "1900", None, "1970", None, None, None])

    def test_default_vocabulary_reads_unknown_parents_as_child_of(self: Self) -> None:
        html = read_html()
        config = embedded_json(html, "genealogy-viewer-config")
        self.assertEqual(config["relationshipVocabulary"]["child"], "Child of")
        self.assertEqual(config["relationshipVocabulary"]["parent"], "Parent of")
        example = json.loads((TEMPLATE / "data" / "tree.example.json").read_text(encoding="utf-8"))
        unknown = [edge for edge in example["relationships"] if edge.get("unknown") is True]
        self.assertEqual([edge["type"] for edge in unknown], ["child"])
        self.assertEqual(
            {wall["id"]: wall["title"] for wall in example["walls"]},
            {"wall-unknown-parent": "Unidentified parent"},
        )
        harness = f"""
state.config = {json.dumps(config, ensure_ascii=False)};
state.tree = assertTree({json.dumps(example, ensure_ascii=False)});
console.log(JSON.stringify({{
  child: relationshipLabel("child"),
  parent: relationshipLabel("parent"),
  phrases: state.tree.relationships.map((relationship) => relationshipPhrase(relationship))
}}));
"""

        result = run_node_probe(harness)

        self.assertEqual(result["child"], "Child of")
        self.assertEqual(result["parent"], "Parent of")
        self.assertEqual(
            result["phrases"],
            ["Alex Example, Parent of, Blair Example", "Alex Example, Child of, Unknown person"],
        )

    def test_used_by_lists_disambiguate_people_who_share_a_name(self: Self) -> None:
        tree = hardened_valid_tree()
        tree["people"].extend(
            [
                {
                    "id": "person-alex-younger",
                    "name": "Alex Example",
                    "confidence": "primary",
                    "citations": ["source-birth-register"],
                    "birth": {
                        "date": "1950-05-06",
                        "confidence": "primary",
                        "citations": ["source-birth-register"],
                    },
                },
                {
                    "id": "person-alex-undated",
                    "name": "Alex Example",
                    "confidence": "primary",
                    "citations": ["source-birth-register"],
                },
            ]
        )
        tree["sources"][0]["supports_people"].extend(["person-alex-younger", "person-alex-undated"])
        config = embedded_json(read_html(), "genealogy-viewer-config")
        harness = FAKE_DOM_JS + f"""
state.config = {json.dumps(config, ensure_ascii=False)};
state.tree = assertTree({json.dumps(tree, ensure_ascii=False)});
renderSources();
const labels = [];
const walk = (node) => {{
  if (node.className === "record-link") labels.push(node.textContent);
  node.children.forEach(walk);
}};
walk(document.getElementById("source-list"));
console.log(JSON.stringify({{ labels, blair: displayName("person-blair") }}));
"""

        result = run_node_probe(harness)

        self.assertIn("Alex Example (1900\u20131970)", result["labels"])
        self.assertIn("Alex Example (b. 1950)", result["labels"])
        self.assertIn("Alex Example (person-alex-undated)", result["labels"])
        self.assertIn("Alex Example (1900\u20131970), Parent of, Blair Example", result["labels"])
        self.assertNotIn("Alex Example", result["labels"])
        self.assertEqual(result["blair"], "Blair Example")

    def test_print_relationship_register_draws_the_seam_beside_the_words(self: Self) -> None:
        tree = hardened_valid_tree()
        config = embedded_json(read_html(), "genealogy-viewer-config")
        harness = FAKE_DOM_JS + f"""
state.config = {json.dumps(config, ensure_ascii=False)};
state.tree = assertTree({json.dumps(tree, ensure_ascii=False)});
renderPrintRegister();
const seams = [];
const walk = (node) => {{
  if (String(node.className).startsWith("print-seam ")) {{
    const line = node.children[0];
    seams.push({{
      className: node.className,
      svgClass: line.children[0].attributes.class,
      text: node.textContent
    }});
  }}
  node.children.forEach(walk);
}};
walk(document.getElementById("print-evidence-content"));
console.log(JSON.stringify({{ seams }}));
"""

        seams = run_node_probe(harness)["seams"]

        self.assertEqual(
            seams,
            [
                {"className": "print-seam confidence-primary", "svgClass": "seam-line", "text": "Primary evidence"},
                {"className": "print-seam confidence-unknown", "svgClass": "seam-line", "text": "Unresolved"},
            ],
        )
        html = read_html()
        print_css = html.split("@media print", 1)[1].split("</style>", 1)[0]
        self.assertNotRegex(print_css, r"\.(?:print-seam|evidence-seam|seam-line)[^{]*\{[^}]*display:\s*none")
        self.assertRegex(html, r"\.print-seam \.evidence-seam\s*\{[^}]*width:\s*3rem")

    def test_audit_fix_round_layout_and_keyboard_details(self: Self) -> None:
        html = read_html()
        self.assertIn('${plural(citations.length, "citation")}`', html)
        self.assertNotIn("citations.length} citations", html)
        self.assertIn('selectables[next].scrollIntoView?.({ block: "nearest", behavior: "instant" });', html)
        self.assertIn("grid-template-columns: repeat(auto-fill, minmax(min(100%, 15rem), 1fr));", html)
        scroll_margin = re.search(
            r"\.selectable,\s*\.citation-link,\s*\.wall-link,\s*\.record-link\s*\{([^}]+)\}", html
        )
        self.assertIsNotNone(scroll_margin)
        self.assertIn("scroll-margin-block: 0.5rem;", scroll_margin.group(1))
        selection = html.split("function selectItem", 1)[1].split("function clearSelection", 1)[0]
        self.assertNotIn("scrollIntoView", selection)
        self.assertIn('element("archive-detail-region").focus({ preventScroll: true });', selection)

    def test_namesakes_are_disambiguated_wherever_a_name_stands_for_another_record(self: Self) -> None:
        tree = hardened_valid_tree()
        tree["people"].append(
            {
                "id": "person-alex-younger",
                "name": "Alex Example",
                "confidence": "primary",
                "citations": ["source-birth-register"],
                "privacy": "public",
                "birth": {"date": "1950-05-06", "confidence": "primary", "citations": ["source-birth-register"]},
                "death": {"date": "2010-07-08", "confidence": "primary", "citations": ["source-birth-register"]},
            }
        )
        tree["sources"][0]["supports_people"].append("person-alex-younger")
        config = embedded_json(read_html(), "genealogy-viewer-config")
        harness = FAKE_DOM_JS + f"""
FakeNode.prototype.addEventListener = function () {{}};
globalThis.window = {{
  location: {{ href: "https://archive.example/", origin: "https://archive.example" }}
}};
state.config = {json.dumps(config, ensure_ascii=False)};
state.tree = assertTree({json.dumps(tree, ensure_ascii=False)});
const collect = (node, test, found = []) => {{
  if (test(node)) found.push(node);
  node.children.forEach((child) => collect(child, test, found));
  return found;
}};
renderRelationships();
const rows = collect(document.getElementById("relationship-list"), (node) => String(node.className).includes("relation-row"));
renderPeople();
const people = collect(document.getElementById("people-list"), (node) => node.className === "record-name");
const known = renderRelationshipDetail(state.tree.relationships[0]);
const blair = renderPersonDetail(state.tree.people[1]);
renderPrintRegister();
const printed = document.getElementById("print-evidence-content");
console.log(JSON.stringify({{
  ledgerFrom: rows.map((row) => row.children[0].textContent),
  ledgerAria: rows.map((row) => row.attributes["aria-label"]),
  people: people.map((node) => node.textContent),
  heading: relationshipPhrase(state.tree.relationships[0]),
  knownLinks: collect(known, (node) => node.className === "record-link").map((node) => node.textContent),
  blairKin: collect(blair, (node) => node.className === "record-link kin-link").map((node) => [node.dataset.id, node.textContent]),
  blairClaims: collect(blair, (node) => node.className === "claim-link").map((node) => node.attributes["aria-label"]),
  printHeadings: collect(printed, (node) => node.tagName === "h3").map((node) => node.textContent),
  printText: printed.textContent,
  unique: displayName("person-blair")
}}));
"""

        result = run_node_probe(harness)

        older = "Alex Example (1900\u20131970)"
        self.assertEqual(result["ledgerFrom"], [older, older])
        self.assertEqual(
            result["ledgerAria"][0],
            f"{older}, Parent of, Blair Example; Primary evidence; 1 citation",
        )
        self.assertEqual(result["ledgerAria"][1], f"{older}, Child of, unknown person; Unresolved; 0 citations")
        self.assertEqual(result["people"], ["Alex Example", "Blair Example", "Alex Example"])
        self.assertEqual(result["heading"], f"{older}, Parent of, Blair Example")
        self.assertEqual(result["knownLinks"], [older, "Blair Example"])
        self.assertEqual(result["blairKin"], [["person-alex", "Alex Example\n1900–1970"]])
        self.assertEqual(
            result["blairClaims"], [f"{older}, Parent of, Blair Example: Primary evidence, 1 source"]
        )
        self.assertIn("Alex Example", result["printHeadings"])
        self.assertIn(f"{older}, Parent of, Blair Example", result["printHeadings"])
        self.assertIn(f"From\n{older}", result["printText"])
        self.assertEqual(result["unique"], "Blair Example")
        self.assertIn(
            'kind === "person" ? selection.name : kind === "source" ? selection.title : relationshipPhrase(selection, nameBeside(selection))',
            read_html(),
        )

    def test_upstream_selection_links_type_ramp_and_source_detail_are_carried(self: Self) -> None:
        html = read_html()
        self.assertIn(
            "const SELECTION_HASH = /^#(person|relationship|source)\\/([A-Za-z0-9][A-Za-z0-9._-]*)$/;",
            html,
        )
        for snippet in (
            'history.pushState(jumpFrom ? { jumpFrom, returnsByBack } : null, "", hash);',
            'history.replaceState(null, "", window.location.pathname + window.location.search);',
            'window.addEventListener("popstate", () => {',
            "That link points to a record that is not in this public archive.",
            '<details class="reading-guide" id="reading-guide">',
            'aria-keyshortcuts="Escape"',
            "Close <kbd>Esc</kbd>",
        ):
            self.assertIn(snippet, html)
        css = html.split("<style>", 1)[1].split("</style>", 1)[0]
        sizes = set(re.findall(r"font-size:\s*([^;]+);", css))
        self.assertEqual(sizes, {"0.75rem", "0.875rem", "1rem", "1.25rem", "clamp(1.25rem, 2vw, 1.75rem)"})
        design = (TEMPLATE / "DESIGN.md").read_text(encoding="utf-8")
        for token in ("archive-display:", "section-title:", "small:", "archive-id:", "body:"):
            self.assertIn(token, design.split("---", 2)[1])
        self.assertIn("Sizes stay on one ramp", design)
        self.assertIn("#kind/id", design)

        tree = hardened_valid_tree()
        tree["relationships"].insert(
            0,
            {
                "id": "relationship-blair-alex",
                "from": "person-blair",
                "to": "person-alex",
                "type": "sibling",
                "confidence": "secondary",
                "citations": ["source-birth-register"],
            },
        )
        tree["sources"][0].update(repository="Synthetic Archive", accessed="2026-01-02", notes="Synthetic note.")
        config = embedded_json(html, "genealogy-viewer-config")
        harness = FAKE_DOM_JS + f"""
FakeNode.prototype.addEventListener = function () {{}};
globalThis.window = {{
  location: {{ href: "https://archive.example/", origin: "https://archive.example", hash: "" }}
}};
state.config = {json.dumps(config, ensure_ascii=False)};
state.tree = assertTree({json.dumps(tree, ensure_ascii=False)});
renderRelationships();
renderSources();
const collect = (node, test, found = []) => {{
  if (test(node)) found.push(node);
  node.children.forEach((child) => collect(child, test, found));
  return found;
}};
let unknownSource = null;
try {{ resolveSelection(state.tree, "source", "source-missing"); }} catch (error) {{ unknownSource = error.message; }}
const detail = renderSourceDetail(resolveSelection(state.tree, "source", "source-birth-register"));
console.log(JSON.stringify({{
  ledgerFrom: document.getElementById("relationship-list").children
    .filter((item) => item.dataset.confidence)
    .map((item) => item.children[0].dataset.id),
  sourceIds: document.getElementById("source-list").children.map((item) => item.id),
  sourceTitleLinks: collect(document.getElementById("source-list"), (node) => node.className === "source-title-link").map((node) => node.href),
  detail: detail.textContent,
  detailLinks: collect(detail, (node) => node.className === "record-link").map((node) => node.href),
  unknownSource,
  href: selectionHref("relationship", "relationship-parent")
}}));
"""

        result = run_node_probe(harness)

        self.assertEqual(
            result["ledgerFrom"],
            ["relationship-parent", "relationship-unknown-parent", "relationship-blair-alex"],
        )
        self.assertEqual(result["sourceIds"], ["source/source-birth-register"])
        self.assertEqual(result["sourceTitleLinks"], ["#source/source-birth-register"])
        for text in (
            "Synthetic Register, Exampleton, entry 1 (1900).",
            "Evidence layer\noriginal",
            "Repository\nSynthetic Archive",
            "Accessed\n2 January 2026",
            "Notes: Synthetic note.",
            "Person identity support: 2 people",
            "Used by 4 records",
            "Cited for identity, birth, death",
        ):
            self.assertIn(text, result["detail"])
        self.assertIn("#person/person-alex", result["detailLinks"])
        self.assertIn("#relationship/relationship-parent", result["detailLinks"])
        self.assertEqual(result["unknownSource"], "Unknown source selection: source-missing")
        self.assertEqual(result["href"], "#relationship/relationship-parent")

    def test_port_audit_history_entries_jump_unwinding_source_detail_and_tools_escape(self: Self) -> None:
        html = read_html()
        tree = hardened_valid_tree()
        tree["sources"][0].update(repository="Synthetic Archive", accessed="2026-01-02")
        config = embedded_json(html, "genealogy-viewer-config")
        harness = FAKE_DOM_JS + f"""
document.querySelectorAll = () => [];
document.querySelector = () => null;
const entries = [{{ hash: "", state: null }}];
let index = 0;
let backCalls = 0;
globalThis.window = {{
  location: {{ get hash() {{ return entries[index].hash; }}, pathname: "/", search: "", href: "https://archive.example/", origin: "https://archive.example" }},
  matchMedia: () => ({{ matches: false }})
}};
globalThis.history = {{
  get state() {{ return entries[index].state; }},
  pushState(value, title, hash) {{ entries.splice(index + 1); entries.push({{ hash, state: value }}); index += 1; }},
  replaceState(value, title, url) {{ entries[index] = {{ hash: url.startsWith("#") ? url : "", state: value }}; }},
  back() {{ backCalls += 1; index -= 1; }}
}};
const copy = () => entries.map((entry) => [entry.hash, entry.state]);
recordLocation("#relationship/relationship-parent");
recordLocation("#source/source-birth-register", "#relationship/relationship-parent", true);
recordLocation("#source/source-birth-register");
recordLocation("#source/source-birth-register");
const sameHash = copy();

entries.splice(0, entries.length,
  {{ hash: "", state: null }},
  {{ hash: "#relationship/relationship-parent", state: null }},
  {{ hash: "#people", state: null }},
  {{ hash: "#source/source-birth-register", state: {{ jumpFrom: "#relationship/relationship-parent", returnsByBack: false }} }});
index = 3;
let focused = 0;
const origin = {{ isConnected: true, focus() {{ focused += 1; }}, scrollIntoView() {{}} }};
state.jumpHash = "#source/source-birth-register";
state.jumpOrigin = origin;
returnFromJump();
const viaSection = {{ entries: copy(), index, backCalls, focused, jumpOrigin: state.jumpOrigin, jumpHash: state.jumpHash }};

entries.splice(0, entries.length,
  {{ hash: "#relationship/relationship-parent", state: null }},
  {{ hash: "#source/source-birth-register", state: {{ jumpFrom: "#relationship/relationship-parent", returnsByBack: true }} }});
index = 1;
state.jumpHash = "#source/source-birth-register";
state.jumpOrigin = origin;
returnFromJump();
const viaBack = {{ index, backCalls }};

entries.splice(0, entries.length, {{ hash: "#people", state: null }});
index = 0;
focused = 0;
state.tree = assertTree({json.dumps(tree, ensure_ascii=False)});
state.config = {json.dumps(config, ensure_ascii=False)};
state.jumpHash = "#source/source-birth-register";
state.jumpOrigin = origin;
applyLocation();
const sectionPop = {{ focused, jumpOrigin: state.jumpOrigin }};

const detail = renderSourceDetail(state.tree.sources[0]).textContent;
console.log(JSON.stringify({{ sameHash, viaSection, viaBack, sectionPop, detail }}));
"""

        result = run_node_probe(harness)

        jump_state = {"jumpFrom": "#relationship/relationship-parent", "returnsByBack": True}
        self.assertEqual(
            result["sameHash"],
            [
                ["", None],
                ["#relationship/relationship-parent", None],
                ["#source/source-birth-register", jump_state],
                ["#source/source-birth-register", None],
            ],
        )
        self.assertEqual(result["viaSection"]["backCalls"], 0)
        self.assertEqual(result["viaSection"]["entries"][3], ["#relationship/relationship-parent", None])
        self.assertEqual(result["viaSection"]["focused"], 1)
        self.assertIsNone(result["viaSection"]["jumpOrigin"])
        self.assertIsNone(result["viaSection"]["jumpHash"])
        self.assertEqual(result["viaBack"], {"index": 0, "backCalls": 1})
        self.assertEqual(result["sectionPop"], {"focused": 0, "jumpOrigin": None})

        detail = result["detail"]
        self.assertIn("Person identity support: 2 people", detail)
        self.assertNotIn("source-birth-register", detail)
        self.assertNotIn("Evidence layer: original", detail)
        self.assertEqual(detail.count("Synthetic Archive"), 1)
        self.assertEqual(detail.count("2 January 2026"), 1)
        self.assertEqual(detail.count("original"), 1)

        tools = html.split('element("register-tools").addEventListener("keydown", (event) => {', 1)
        self.assertEqual(len(tools), 2)
        self.assertIn('if (event.key === "Escape") {\n          event.stopPropagation();', tools[1].split("});", 1)[0])

    def test_synthetic_example_is_strictly_valid(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / "tree_validate.py"),
                str(TEMPLATE / "data" / "tree.example.json"),
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout), [])


CHART_PROBE_JS = r"""
const drawFamily = (tree, focus, close = null) => {
  const kin = kinship(tree);
  const groups = kinGroups(kin);
  const start = focus ?? mostTraced(kin, tree.people.map((person) => person.id));
  const group = groups.find((ids) => ids.includes(start));
  const layout = routeFamily(kin, placeFamily(kin, start, close));
  const left = group.filter((id) => !layout.cards.has(id));
  const labelled = new Set(layout.tags.flatMap((tag) => [tag.go, ...(tag.fold ? tag.owners.flatMap((id) => [...kin.people.get(id).parent.keys()]) : [])]));
  const overlaps = [];
  for (const row of layout.rows) {
    for (let place = 1; place < row.length; place += 1) {
      const apart = Math.abs(row[place].y - row[place - 1].y) >= CARD.height + 8;
      if (row[place].x - row[place - 1].x < CARD.width + 8 && !apart) {
        overlaps.push([row[place - 1].id, row[place].id]);
      }
    }
  }
  const crossed = [];
  for (const line of layout.lines) {
    for (let place = 1; place < line.points.length; place += 1) {
      const [ax, ay] = line.points[place - 1];
      const [bx, by] = line.points[place];
      for (const card of layout.cards.values()) {
        const acrossCard = Math.max(ax, bx) > card.x - CARD.width / 2 + 0.5 && Math.min(ax, bx) < card.x + CARD.width / 2 - 0.5;
        const downCard = Math.max(ay, by) > card.y + 0.5 && Math.min(ay, by) < card.y + CARD.height - 0.5;
        if (acrossCard && downCard) {
          crossed.push([line.claims[0], card.id]);
        }
      }
    }
  }
  return {
    start,
    groups: groups.map((ids) => [...ids].sort()),
    everyone: [...layout.cards.keys()].sort().join() === [...group].sort().join(),
    overlaps,
    crossed,
    left,
    // Someone next to a drawn person, who is left out and whom no label leads to.
    lost: layout.tags.some((tag) => tag.card) ? [] : left.filter((id) => (
      relativesOf(kin, id).some((other) => layout.cards.has(other) && kin.people.get(id).child.has(other)) && !labelled.has(id)
    )),
    y: Object.fromEntries([...layout.cards.values()].map((card) => [card.id, card.y])),
    rows: Object.fromEntries([...layout.cards.values()].map((card) => [card.id, card.row])),
    x: Object.fromEntries([...layout.cards.values()].map((card) => [card.id, card.x])),
    lines: layout.lines.map((line) => [[...line.claims].sort(), line.confidence, line.people]),
    tags: layout.tags.map((tag) => [tag.owner.id, tag.side, tag.missing ? "unknown " + tag.missing : tag.fold ? "older" : tag.go || "card"])
  };
};
"""


def chart_tree(claims: list[tuple[str, ...]], alone: tuple[str, ...] = ()) -> dict:
    """A valid fictional tree from (from, type, to[, confidence]) claims; a "?" endpoint is a research wall."""
    names = list(dict.fromkeys([*(name for claim in claims for name in (claim[0], claim[2]) if name != "?"), *alone]))
    source = {
        "id": "source-register",
        "title": "Invented register",
        "citation": "Invented register, page 1.",
        "layer": "original",
        "supports_people": names,
        "supports_relationships": [],
    }
    relationships = []
    for number, (origin, kind, target, *confidence) in enumerate(claims):
        edge = {"id": f"claim-{number}", "from": origin, "type": kind}
        if target == "?":
            edge.update(unknown=True, wall_id="wall-register")
        else:
            edge.update(to=target, confidence=(confidence or ["primary"])[0], citations=["source-register"])
            source["supports_relationships"].append(edge["id"])
        relationships.append(edge)
    evidence = {"confidence": "primary", "citations": ["source-register"]}
    return {
        "schema_version": "1.0",
        "project": {"id": "invented-family", "name": "Invented Family"},
        "people": [
            {
                "id": name,
                "name": f"{name.title()} Example",
                "privacy": "public",
                "birth": {"date": str(1800 + place), **evidence},
                "death": {"date": str(1880 + place), **evidence},
                **evidence,
            }
            for place, name in enumerate(names)
        ],
        "relationships": relationships,
        "walls": [
            {
                "id": "wall-register",
                "title": "Missing register",
                "status": "OFFLINE-ONLY",
                "summary": "The invented register is not online.",
            }
        ],
        "stories": {},
        "photos": {},
        "sources": [source],
    }


# A screen for the chart without a browser: only sizes are real, and the camera moves at once.
CHART_SCREEN_JS = """
const openScreen = ({ width, height, tools }) => {
  Object.assign(globalThis, {
    requestAnimationFrame: () => 0, cancelAnimationFrame: () => {}, setTimeout: () => 0,
    getComputedStyle: () => ({ fontSize: "16px" }), ResizeObserver: class { observe() {} },
    window: { matchMedia: () => ({ matches: true }), innerHeight: height + 76 }
  });
  Object.assign(document, { documentElement: {}, visibilityState: "visible" });
  Object.assign(document.getElementById("tree-chart"), {
    clientWidth: width, clientHeight: height, getBoundingClientRect: () => ({ top: 76, bottom: height + 76 })
  });
  document.getElementById("tree-tools").offsetHeight = tools;
  state.view = "people";
  openChart();
};
// Which of a person, their parents and their grandparents cannot be seen, and which rows on screen are empty.
const lookAt = (id, { left, right, top, bottom }) => {
  const parents = [...chart.kin.people.get(id).parent.keys()];
  const wanted = [id, ...parents, ...parents.flatMap((parent) => [...chart.kin.people.get(parent).parent.keys()])];
  const { layout } = chart.groups[0];
  const { x, y, scale } = chart.camera;
  const box = (card) => [
    (card.x - CARD.width / 2 - x) * scale + chart.width / 2, (card.x + CARD.width / 2 - x) * scale + chart.width / 2,
    (card.y - y) * scale + chart.height / 2, (card.y + CARD.height - y) * scale + chart.height / 2
  ];
  const inside = ([from, to, head, foot]) => from >= left - 3 && to <= right + 3 && head >= top - 1 && foot <= bottom + 1;
  const touches = ([from, to, head, foot]) => to > left && from < right && foot > top && head < bottom;
  return {
    wanted: wanted.length, names: 16 * scale,
    hidden: wanted.filter((other) => !layout.cards.has(other) || !inside(box(layout.cards.get(other)))),
    empty: layout.rows.filter((row) => {
      const [, , head, foot] = box(row[0]);
      return foot > top && head < bottom && !row.some((card) => touches(box(card)));
    }).length
  };
};
"""


def pedigree(generations: int, confidence: str = "primary") -> list[tuple[str, ...]]:
    """Claims for one person, a brother or sister in every couple's household, and both parents all the way up."""
    claims: list[tuple[str, ...]] = []
    for number in range(1, 2 ** (generations - 1)):
        father, mother = f"p{number * 2}", f"p{number * 2 + 1}"
        claims.append((father, "spouse", mother, confidence))
        for child in (f"p{number}", f"s{number}") if number < 4 else (f"p{number}",):
            claims.extend((parent, "parent", child, confidence) for parent in (father, mother))
    return claims


def draw_family(tree: dict, focus: str | None = None, close: dict | None = None) -> dict:
    """The chart's own layout of a tree, with every overlap or crossed card it contains."""
    return run_node_probe(
        CHART_PROBE_JS
        + f"\nconst tree = assertTree({json.dumps(tree)});"
        + f"\nconsole.log(JSON.stringify(drawFamily(tree, {json.dumps(focus)} ?? undefined, {json.dumps(close)})));"
    )


class TreeChartTests(unittest.TestCase):
    def assert_clean_drawing(self: Self, drawing: dict) -> None:
        """Everyone is placed once, no two cards overlap, and no line runs across a card."""
        self.assertTrue(drawing["everyone"])
        self.assertEqual(drawing["overlaps"], [])
        self.assertEqual(drawing["crossed"], [])

    def test_ancestors_stand_above_children_below_and_partners_beside(self: Self) -> None:
        drawing = draw_family(
            chart_tree(
                [
                    ("ada", "spouse", "bram"),
                    ("ada", "parent", "corin"),
                    ("bram", "parent", "corin"),
                    ("corin", "spouse", "delia"),
                    ("corin", "parent", "edric"),
                    ("delia", "parent", "edric"),
                    ("corin", "parent", "fenna"),
                    ("delia", "parent", "fenna"),
                ]
            ),
            "corin",
        )
        self.assert_clean_drawing(drawing)
        rows = drawing["rows"]
        self.assertEqual([rows[name] for name in ("ada", "bram", "corin", "delia", "edric", "fenna")], [0, 0, 1, 1, 2, 2])
        self.assertEqual(drawing["x"]["delia"] - drawing["x"]["corin"], 200)
        self.assertLess(drawing["x"]["edric"], drawing["x"]["fenna"])
        self.assertEqual(drawing["tags"], [])

    def test_showcase_family_is_drawn_in_full_from_every_person(self: Self) -> None:
        tree = json.loads((PLUGIN / "evals" / "showcase-tree.json").read_text(encoding="utf-8"))
        default = draw_family(tree)
        self.assertEqual(default["start"], "person-tobias-marrow-1892")
        for person in tree["people"]:
            drawing = draw_family(tree, person["id"])
            self.assert_clean_drawing(drawing)
            drawn = {claim for claims, _, _ in drawing["lines"] for claim in claims}
            self.assertEqual(drawn, {edge["id"] for edge in tree["relationships"]}, person["id"])
            self.assertEqual(
                sorted(tag for tag in drawing["tags"] if tag[2].startswith("unknown")),
                [
                    ["person-hester-marrow", "above", "unknown parent"],
                    ["person-rose-marrow", "above", "unknown parent"],
                ],
            )

    def test_cousins_who_marry_are_drawn_once_and_joined_to_both_families(self: Self) -> None:
        drawing = draw_family(
            chart_tree(
                [
                    ("ada", "spouse", "bram"),
                    *((parent, "parent", child) for parent in ("ada", "bram") for child in ("corin", "delia")),
                    ("corin", "parent", "edric"),
                    ("delia", "parent", "fenna"),
                    ("edric", "spouse", "fenna"),
                    ("edric", "parent", "gideon"),
                    ("fenna", "parent", "gideon"),
                ]
            )
        )
        self.assert_clean_drawing(drawing)
        self.assertEqual(drawing["start"], "gideon")
        self.assertEqual(abs(drawing["x"]["edric"] - drawing["x"]["fenna"]), 200)
        self.assertEqual(drawing["tags"], [])
        self.assertEqual({claim for claims, _, _ in drawing["lines"] for claim in claims}, {f"claim-{n}" for n in range(10)})

    def test_second_marriages_half_siblings_and_one_known_parent_keep_their_own_lines(self: Self) -> None:
        tree = chart_tree(
            [
                ("ada", "spouse", "bram"),
                ("ada", "spouse", "corin"),
                ("ada", "parent", "delia"),
                ("bram", "parent", "delia"),
                ("ada", "parent", "edric"),
                ("corin", "parent", "edric"),
                ("ada", "parent", "fenna"),
                ("fenna", "child", "?"),
            ]
        )
        for focus in ("ada", "delia", "edric", "fenna", "corin"):
            drawing = draw_family(tree, focus)
            self.assert_clean_drawing(drawing)
            self.assertEqual({drawing["rows"][name] for name in ("ada", "bram", "corin")}, {0}, focus)
            self.assertEqual({drawing["rows"][name] for name in ("delia", "edric", "fenna")}, {1}, focus)
            lines = [claims for claims, _, _ in drawing["lines"]]
            for claims in (["claim-2", "claim-3"], ["claim-4", "claim-5"], ["claim-6"], ["claim-7"]):
                self.assertIn(claims, lines, focus)
            self.assertIn(["fenna", "above", "unknown parent"], drawing["tags"], focus)

    def test_each_line_carries_its_own_proof_and_splits_when_parents_differ(self: Self) -> None:
        drawing = draw_family(
            chart_tree(
                [
                    ("ada", "spouse", "bram", "secondary"),
                    ("ada", "parent", "corin", "primary"),
                    ("bram", "parent", "corin", "hypothesis"),
                    ("ada", "parent", "delia", "secondary"),
                    ("bram", "parent", "delia", "secondary"),
                    ("ada", "child", "?"),
                ]
            )
        )
        self.assertEqual(
            sorted((claims, confidence) for claims, confidence, _ in drawing["lines"]),
            [
                (["claim-0"], "secondary"),
                (["claim-1"], "primary"),
                (["claim-2"], "hypothesis"),
                (["claim-3", "claim-4"], "secondary"),
                (["claim-5"], "unknown"),
            ],
        )

    def test_adoptive_step_and_foster_parents_are_drawn_and_named(self: Self) -> None:
        tree = chart_tree(
            [
                ("ada", "step-parent", "delia", "hypothesis"),
                ("bram", "parent", "delia", "hypothesis"),
                ("corin", "parent", "delia", "hypothesis"),
                ("ada", "parent", "edric", "hypothesis"),
                ("bram", "adoptive-parent", "fenna", "hypothesis"),
                ("gideon", "foster-parent", "fenna", "hypothesis"),
            ]
        )
        self.assertEqual(validate_tree(tree), [])
        drawing = draw_family(tree, "delia")
        self.assert_clean_drawing(drawing)
        self.assertEqual({claim for claims, _, _ in drawing["lines"] for claim in claims}, {f"claim-{n}" for n in range(6)})
        self.assertIn(["delia", "above", "ada"], drawing["tags"])

        config = embedded_json(read_html(), "genealogy-viewer-config")
        self.assertNotIn("step-parent", config["relationshipVocabulary"])
        harness = FAKE_DOM_JS + f"""
state.config = {json.dumps(config, ensure_ascii=False)};
state.tree = assertTree({json.dumps(tree)});
const card = (id) => {{
  const block = document.createElement("div");
  appendPersonRelationships(block, personById(id));
  return block.textContent;
}};
console.log(JSON.stringify({{
  labels: ["adoptive-parent", "step-parent", "foster-parent"].map(relationshipLabel),
  delia: card("delia"), fenna: card("fenna"), spoken: describePerson(personById("fenna"))
}}));
"""
        result = run_node_probe(harness)
        self.assertEqual(result["labels"], ["Adoptive parent of", "Step-parent of", "Foster parent of"])
        self.assertIn("· step-parent", result["delia"])
        self.assertNotIn("Edric Example", result["delia"])
        self.assertIn("Fenna Example", result["delia"])
        self.assertIn("· adoptive parent", result["fenna"])
        self.assertIn("· foster parent", result["fenna"])
        self.assertIn("Child of Bram Example (adoptive parent) and Gideon Example (foster parent)", result["spoken"])

    def test_opening_and_tapping_show_parents_and_all_four_grandparents(self: Self) -> None:
        tree = chart_tree(pedigree(5))
        tree["project"]["start_person"] = "p1"
        screens = {
            "laptop": ({"width": 1280, "height": 700, "tools": 60}, {"offsetWidth": 400, "offsetHeight": 700}),
            "phone": ({"width": 390, "height": 768, "tools": 98}, {"offsetWidth": 390, "offsetHeight": 371}),
        }
        for name, (screen, panel) in screens.items():
            width, height = screen["width"], screen["height"]
            beside = (
                {"left": 0, "right": width - 400, "top": 60, "bottom": height}
                if name == "laptop"
                else {"left": 0, "right": width, "top": 0, "bottom": height - 371}
            )
            harness = FAKE_DOM_JS + CHART_SCREEN_JS + f"""
state.tree = assertTree({json.dumps(tree)});
openScreen({json.dumps(screen)});
const seen = {{ open: lookAt("p1", {{ left: 0, right: {width}, top: {screen["tools"]}, bottom: {height} }}) }};
const panel = document.getElementById("archive-detail-column");
Object.assign(panel, {json.dumps(panel)});
panel.dataset.open = "true";
document.getElementById("tree-tools").offsetHeight = {60 if name == "laptop" else 0};
for (const id of ["s1", "p2", "p3", "s2", "p5", "p7", "p1"]) {{
  showOnChart("person", id, false);
  seen[id] = lookAt(id, {json.dumps(beside)});
}}
console.log(JSON.stringify(seen));
"""
            for place, view in run_node_probe(harness).items():
                with self.subTest(screen=name, person=place):
                    self.assertEqual(view["wanted"], 7)
                    self.assertEqual(view["hidden"], [])
                    self.assertEqual(view["empty"], 0)
                    self.assertGreaterEqual(view["names"], 14)

    def test_close_view_leaves_out_only_older_people_and_labels_the_way_to_them(self: Self) -> None:
        showcase = json.loads((PLUGIN / "evals" / "showcase-tree.json").read_text(encoding="utf-8"))
        remarried = chart_tree(
            [
                *pedigree(4),
                *(("p4", "spouse", "ada"), ("p4", "parent", "bram"), ("ada", "parent", "bram")),
                *(("p5", "spouse", "corin"), ("p5", "parent", "delia"), ("corin", "parent", "delia")),
                *(("p14", "child", "?"), ("p15", "child", "?"), ("p6", "sibling", "edric")),
                *(("fenna", "step-parent", "p1"), ("p2", "spouse", "fenna")),
            ]
        )
        loop = chart_tree([("ada", "parent", "bram"), ("bram", "parent", "corin"), ("corin", "parent", "ada")])
        for name, tree in {"showcase": showcase, "remarried": remarried, "loop": loop}.items():
            for person in tree["people"]:
                for stacked in (False, True):
                    with self.subTest(tree=name, person=person["id"], stacked=stacked):
                        drawing = draw_family(tree, person["id"], {"stacked": stacked})
                        self.assertEqual(drawing["overlaps"], [])
                        self.assertEqual(drawing["crossed"], [])
                        self.assertEqual(drawing["lost"], [])
        for stacked in (False, True):
            drawing = draw_family(remarried, "p1", {"stacked": stacked})
            self.assertTrue({"p2", "p3", "p4", "p5", "p6", "p7", "fenna"} <= set(drawing["x"]))
            self.assertTrue({"p8", "p9", "p12", "p15"} <= set(drawing["left"]))
            self.assertEqual(drawing["x"]["p4"] == drawing["x"]["p5"], stacked)
            self.assertEqual(drawing["x"]["p6"] == drawing["x"]["p7"], stacked)

    def test_older_generations_are_counted_and_whole_tree_shows_everyone(self: Self) -> None:
        harness = FAKE_DOM_JS + CHART_SCREEN_JS + f"""
const read = {{}};
for (const [name, screen] of [["laptop", {{ width: 1280, height: 700, tools: 60 }}], ["phone", {{ width: 390, height: 768, tools: 98 }}]]) {{
  chart.groupOf.clear();
  state.tree = assertTree({json.dumps(chart_tree(pedigree(5)) | {"project": {"id": "a", "name": "A", "start_person": "p1"}})});
  openScreen(screen);
  const folds = chart.groups[0].layout.tags.filter((tag) => tag.fold).map((tag) => {{
    const node = makeTag(tag);
    return [node.dataset.go, node.textContent, node.attributes["aria-label"]];
  }});
  showWholeTree();
  read[name] = {{ folds, drawn: chart.groups[0].layout.cards.size, people: state.tree.people.length }};
}}
console.log(JSON.stringify(read));
"""
        read = run_node_probe(harness)
        self.assertEqual(
            read["laptop"]["folds"],
            [[f"p{n}", "↑\n6 more above", f"6 more above P{n} Example. Show them"] for n in (4, 5, 6, 7)],
        )
        self.assertEqual(
            read["phone"]["folds"],
            [
                ["p2", "↑\n12 more above", "12 more above P4 Example and P5 Example. Show them"],
                ["p3", "↑\n12 more above", "12 more above P6 Example and P7 Example. Show them"],
            ],
        )
        for view in read.values():
            self.assertEqual(view["drawn"], view["people"])

    def test_cards_show_short_dates_in_plain_words(self: Self) -> None:
        cases = [
            ("ABT 1950", None, "b. about 1950"),
            ("about 1950", None, "b. about 1950"),
            ("BET 1947 AND 1949", None, "b. 1947–49"),
            ("between 1947 and 1949", None, "b. 1947–49"),
            ("between 1899 and 1901", None, "b. 1899–1901"),
            ("BET 3 MAR 1947 AND 9 MAY 1947", None, "b. 1947"),
            ("30 January 1899", None, "b. 1899"),
            ("30 JAN 1899/00", "1972-05-12", "1899/00–1972"),
            ("Julian 5 MAR 1868", "ABT 1940", "1868–about 1940"),
            ("about 1868", "about 1940", "c. 1868–c. 1940"),
            ("between 1947 and 1949", "after 1990", "1947/49–after 1990"),
            (None, "BEF 1900", "d. before 1900"),
            (None, "before 1900", "d. before 1900"),
            ("30 January 1899", "1972-05-12", "1899–1972"),
            ("5 March 1868 (Julian calendar)", None, "b. 1868"),
            ("about 5 March 1868 (Julian calendar)", None, "b. about 1868"),
            ("from January 1899", None, "b. from 1899"),
            ("until 1899", None, "b. until 1899"),
            ("before 30 January 1899", None, "b. until 1899"),
            ("after 30 January 1899", None, "b. from 1899"),
            ("BEF 1899-01-30", None, "b. until 1899"),
            ("AFT MAR 1899", None, "b. from 1899"),
            ("between 30 January 1899 and 5 March 1901", None, "b. 1899–1901"),
            ("from 3 May 1947 to June 1949", None, "b. 1947–49"),
            ("about 1950 (the year after the flood of 1949)", None, "b. about 1950"),
            ("1899 or 1900", None, "b. 1899/1900"),
            ("30 January 1899 or 1900", "1972-05-12", "1899/1900–1972"),
            ("about January 1899 or 1900", None, "b. about 1899/1900"),
            ("before 30 January 1899 or 1900", None, "b. until 1899/1900"),
            ("5 March 1699 or 1700 (Julian calendar)", None, "b. 1699/1700"),
            ("about 1699 or 1700", "about 1760 or 1761", "c. 1699/00–c. 1760/61"),
            ("between 1699 or 1700 and 1710", None, "b. 1699–1710"),
            ("between 1700 and 30 January 1709 or 1710", None, "b. 1700–10"),
            ("BET 1698 AND 1699/00", None, "b. 1698–1700"),
            ("in the 1890s", None, "b. 1890s"),
            ("1899 or the year after", None, "b. after 1899"),
            ("the flood year, 1899", None, "b. about 1899"),
            ("(the winter of the great snow)", "1972", "d. 1972"),
            ("(the winter of the great snow)", None, None),
            ("44 BC", None, None),
            (None, None, None),
            (None, "", None),
        ]
        people = []
        for born, died, _ in cases:
            person = {"confidence": "hypothesis"}
            for key, value in (("birth", born), ("death", died)):
                if value is not None:
                    person[key] = {"confidence": "hypothesis", "citations": ["source"]} | ({"date": value} if value else {})
            people.append(person)
        harness = FAKE_DOM_JS + f"console.log(JSON.stringify({json.dumps(people)}.map((person) => cardDates(person)?.text ?? null)));"
        self.assertEqual(run_node_probe(harness), [expected for _, _, expected in cases])

    def test_cards_mark_a_date_only_when_it_is_less_certain_than_the_person(self: Self) -> None:
        cases = [
            ("hypothesis", "hypothesis", "hypothesis", ["1900–1970", None]),
            ("hypothesis", "primary", "secondary", ["1900–1970", None]),
            ("primary", "hypothesis", "primary", ["1900?–1970", "hypothesis"]),
            ("primary", "secondary", "primary", ["1900–1970", "secondary"]),
            ("secondary", "secondary", "hypothesis", ["1900–1970?", "hypothesis"]),
            ("primary", "primary", "primary", ["1900–1970", None]),
        ]
        people = [
            {"confidence": own, "birth": {"date": "1900", "confidence": born}, "death": {"date": "1970", "confidence": died}}
            for own, born, died, _ in cases
        ]
        harness = (
            FAKE_DOM_JS + f"console.log(JSON.stringify({json.dumps(people)}.map(cardDates).map(({{ text, doubt }}) => [text, doubt])));"
        )
        self.assertEqual(run_node_probe(harness), [expected for *_, expected in cases])
        css = read_html().split("<style>", 1)[1].split("</style>", 1)[0]
        self.assertRegex(css, r"\.tree-edge rect \{[^}]*stroke-dasharray: 6 4;")
        self.assertRegex(css, r"\.confidence-hypothesis > \.tree-edge rect \{[^}]*stroke-dasharray: 9 3 2 3;")
        edges = FAKE_DOM_JS + f"""
state.tree = assertTree({json.dumps(chart_tree([("ada", "parent", "bram")]))});
console.log(JSON.stringify(["primary", "secondary", "hypothesis"].map((confidence) => {{
  personById("ada").confidence = confidence;
  return makePersonCard("ada").children.some((child) => child.attributes.class === "tree-edge");
}})));
"""
        self.assertEqual(run_node_probe(edges), [False, True, True])

    def test_opened_card_marks_a_date_only_when_it_is_less_certain_than_the_claim_beside_it(self: Self) -> None:
        tree = chart_tree(
            [
                ("ada", "parent", "corin", "hypothesis"),
                ("bram", "parent", "corin", "primary"),
                ("ada", "parent", "delia", "hypothesis"),
            ]
        )
        # Ada and Corin share a name, so their dates also stand in the words of a claim.
        for person in tree["people"]:
            person["name"] = "Ada Example" if person["id"] == "corin" else person["name"]
            person["privacy"] = "living"
            for record in (person, person["birth"], person["death"]):
                record["confidence"] = "hypothesis"
        harness = FAKE_DOM_JS + f"""
state.config = {json.dumps(embedded_json(read_html(), "genealogy-viewer-config"))};
state.tree = assertTree({json.dumps(tree)});
const card = () => renderPersonDetail(personById("corin")).textContent.split("\\n");
const claim = (id) => {{
  const relationship = state.tree.relationships.find((candidate) => candidate.id === id);
  return relationshipPhrase(relationship, nameBeside(relationship));
}};
const hypothesis = card();
personById("corin").confidence = "primary";
console.log(JSON.stringify({{ hypothesis, primary: card()[0], claims: [claim("claim-0"), claim("claim-1")] }}));
"""
        read = run_node_probe(harness)
        card = read["hypothesis"]
        self.assertEqual(card[:2], ["1801–1881", "Hypothesis. This is a lead, not proved yet."])
        self.assertEqual(read["primary"], "1801 (hypothesis)–1881 (hypothesis)")
        beside = {name: card[card.index(name) + 1] for name in ("Ada Example", "Bram Example", "Delia Example")}
        self.assertEqual(
            beside,
            {
                "Ada Example": "1800–1880",
                "Bram Example": "1802 (hypothesis)–1882 (hypothesis)",
                "Delia Example": "1803–1883 (both hypotheses)",
            },
        )
        self.assertEqual(
            read["claims"],
            [
                "Ada Example (1800–1880), Parent of, Ada Example (1801–1881)",
                "Bram Example, Parent of, Ada Example (1801 (hypothesis)–1881 (hypothesis))",
            ],
        )
        html = read_html()
        self.assertIn("<span>Hypothesis: a lead, not proved yet</span>", html)
        for untrue in ("records suggest", "not settled"):
            self.assertNotIn(untrue, html)

    def test_unproved_tree_says_so_once_and_the_note_can_be_closed(self: Self) -> None:
        def unproved(tree: dict) -> dict:
            """The same tree with every claim about people and events a hypothesis."""
            for person in tree["people"]:
                for record in (person, person["birth"], person["death"]):
                    record["confidence"] = "hypothesis"
            return tree

        claims = [("ada", "parent", "bram", "hypothesis")]
        one_date = unproved(chart_tree(claims))
        one_date["people"][0]["birth"]["confidence"] = "secondary"
        trees = [unproved(chart_tree(claims)), unproved(chart_tree([("ada", "parent", "bram")])), one_date, chart_tree(claims)]
        self.assertEqual(run_node_probe(f"console.log(JSON.stringify({json.dumps(trees)}.map(nothingIsProved)));"), [True, False, False, False])
        html = read_html()
        self.assertEqual(html.count("Nothing in this tree is proved yet."), 1)
        self.assertIn('<button id="tree-notice-close" type="button" aria-label="Close this note">', html)

    def test_impossible_families_still_draw_and_point_to_the_far_relative(self: Self) -> None:
        loop = draw_family(chart_tree([("ada", "parent", "bram"), ("bram", "parent", "ada")]))
        self.assert_clean_drawing(loop)
        self.assertEqual(sorted(tag[2] for tag in loop["tags"]), ["ada", "bram"])
        ring = draw_family(
            chart_tree([("ada", "parent", "bram"), ("bram", "parent", "corin"), ("corin", "parent", "ada"), ("ada", "parent", "ada")])
        )
        self.assert_clean_drawing(ring)
        uncle = draw_family(
            chart_tree(
                [("ada", "parent", "bram"), ("ada", "parent", "corin"), ("bram", "parent", "delia"), ("corin", "spouse", "delia")]
            )
        )
        self.assert_clean_drawing(uncle)
        three = draw_family(
            chart_tree([("ada", "parent", "delia"), ("bram", "parent", "delia"), ("corin", "parent", "delia", "hypothesis")])
        )
        self.assert_clean_drawing(three)
        self.assertIn(["delia", "above", "corin"], three["tags"])

    def test_unconnected_families_are_grouped_and_nobody_is_lost(self: Self) -> None:
        tree = chart_tree(
            [("ada", "parent", "bram"), ("corin", "spouse", "delia"), ("edric", "godparent", "ada")], alone=("fenna",)
        )
        self.assertEqual(validate_tree(tree), [])
        drawing = draw_family(tree)
        self.assertEqual(sorted(drawing["groups"]), [["ada", "bram"], ["corin", "delia"], ["edric"], ["fenna"]])
        self.assertEqual(drawing["start"], "bram")

    def test_start_person_is_accepted_and_ignored_when_it_names_nobody(self: Self) -> None:
        html = read_html()
        self.assertIn('allowed: ["id", "name", "description", "start_person"]', html)
        self.assertIn("chart.start = chart.kin.people.has(project.start_person)", html)
        cases = []
        for name, value in (("known", "person-alex"), ("nobody", "person-nobody"), ("malformed", "not an id"), ("number", 4)):
            tree = hardened_valid_tree()
            tree["project"]["start_person"] = value
            cases.append({"name": name, "data": tree})
        results = run_node_validator(cases)
        self.assertTrue(results["known"]["accepted"], results["known"]["message"])
        self.assertTrue(results["nobody"]["accepted"], results["nobody"]["message"])
        self.assertFalse(results["malformed"]["accepted"])
        self.assertFalse(results["number"]["accepted"])

    def test_large_families_read_only_what_is_near_the_screen(self: Self) -> None:
        claims: list[tuple[str, ...]] = []
        for number in range(1, 3000):
            claims.append((f"p{(number - 1) // 3}", "parent", f"p{number}"))
        harness = CHART_PROBE_JS + f"""
const tree = assertTree({json.dumps(chart_tree(claims))});
const kin = kinship(tree);
const layout = routeFamily(kin, placeFamily(kin, "p0"));
const near = {{ cards: 0 }};
const middle = layout.cards.get("p1500");
const area = [middle.x - 640, middle.x + 640, middle.y - 400, middle.y + 400];
cardsNear(layout, ...area, () => {{ near.cards += 1; }});
near.lines = itemsNear(layout, "lines", ...area).size;
console.log(JSON.stringify({{ all: layout.cards.size, lines: layout.lines.length, ...near }}));
"""
        result = run_node_probe(harness)
        self.assertEqual(result["all"], 3000)
        self.assertGreaterEqual(result["cards"], 5)
        self.assertLess(result["cards"], 60)
        self.assertLess(result["lines"], 3000)
        self.assertGreater(result["lines"], 0)
        html = read_html()
        for scan in ("state.tree.people.find(", "state.tree.sources.find(", "state.tree.people.filter((candidate)"):
            self.assertNotIn(scan, html)

    def test_long_registers_show_a_page_and_turn_to_the_linked_record(self: Self) -> None:
        tree = chart_tree([(f"p{number}", "sibling", f"p{number + 1}") for number in range(449)])
        config = embedded_json(read_html(), "genealogy-viewer-config")
        harness = FAKE_DOM_JS + f"""
document.querySelectorAll = () => [];
state.config = {json.dumps(config, ensure_ascii=False)};
state.tree = assertTree({json.dumps(tree)});
renderPeopleAndClaims();
const list = document.getElementById("people-list");
const page = () => [list.children.length, list.children[0].children[0].dataset.id, document.getElementById("people-range").textContent];
const first = page();
revealRecord("person", "p449");
const last = page();
document.getElementById("register-filter").value = "p449";
applyFilters();
const filtered = page();
revealRecord("person", "p3");
console.log(JSON.stringify({{ first, last, filtered, cleared: page(), field: document.getElementById("register-filter").value }}));
"""
        result = run_node_probe(harness)
        self.assertEqual(result["first"], [200, "p0", "1 to 200 of 450"])
        self.assertEqual(result["last"], [50, "p400", "401 to 450 of 450"])
        self.assertEqual(result["filtered"], [1, "p449", "1 to 1 of 1"])
        self.assertEqual(result["cleared"], [200, "p0", "1 to 200 of 450"])
        self.assertEqual(result["field"], "")

    def test_search_finds_people_by_name_alias_and_plain_letters(self: Self) -> None:
        tree = chart_tree([("ada", "parent", "bram"), ("corin", "parent", "delia")])
        tree["people"][0]["name"] = "Zoë Łąkowa"
        tree["people"][1]["aliases"] = ["Abraham Zoellner"]
        harness = f"""
state.tree = assertTree({json.dumps(tree)});
console.log(JSON.stringify(["zoe", "lakowa zoe", "zoell", "corin", "example", "nobody", "  "].map((query) => findPeople(query))));
"""
        self.assertEqual(
            run_node_probe(harness),
            [["ada", "bram"], ["ada"], ["bram"], ["corin"], ["bram", "corin", "delia"], [], []],
        )

    def test_chart_is_named_reachable_and_usable_by_touch_and_keyboard(self: Self) -> None:
        html = read_html()
        for snippet in (
            '<section class="tree-view" id="tree" aria-labelledby="tree-heading">',
            'id="tree-chart" role="group" aria-label="Family tree chart" aria-describedby="tree-help"',
            'id="tree-find" type="search" role="combobox"',
            'aria-label="Zoom in"',
            'aria-label="Zoom out"',
            '<button id="tree-whole" type="button">Whole tree</button>',
            'id="tree-status" role="status" aria-live="polite"',
            'target.addEventListener("pointerdown"',
            'target.addEventListener("wheel"',
            'card.setAttribute("aria-label", describePerson(person));',
            "if (prefersReducedMotion() || duration === 0",
        ):
            self.assertIn(snippet, html)
        css = html.split("<style>", 1)[1].split("</style>", 1)[0]
        self.assertRegex(css, r"\.tree-chart \{[^}]*touch-action: none;")
        self.assertNotRegex(css, r"(?:html|body) \{[^}]*touch-action")
        for selector in (r"\.tree-search input,\s*\.tree-families select,\s*\.tree-controls button,\s*\.reading-guide summary",):
            self.assertRegex(css, selector + r" \{\s*height: 2\.75rem;")
        self.assertRegex(css, r"\.kin-link \{[^}]*min-height: 2\.75rem;")
        self.assertRegex(css, r"\.tree-name \{[^}]*font-size: 1rem;")
        navigation = html.split('<nav class="archive-nav"', 1)[1].split("</nav>", 1)[0]
        self.assertEqual(
            re.findall(r'href="#([a-z-]+)"', navigation), ["tree", "people", "relationships", "sources", "research-walls"]
        )

        tree = chart_tree([("ada", "spouse", "bram"), ("ada", "parent", "corin"), ("corin", "child", "?")])
        harness = f"""
state.tree = assertTree({json.dumps(tree)});
console.log(JSON.stringify(state.tree.people.map(describePerson)));
"""
        self.assertEqual(
            run_node_probe(harness),
            [
                "Ada Example, born 1800, died 1880. Partner of Bram Example. Parent of Corin Example. Identity: primary evidence",
                "Bram Example, born 1801, died 1881. Partner of Ada Example. Identity: primary evidence",
                "Corin Example, born 1802, died 1882. Child of Ada Example. Another parent is unknown. Identity: primary evidence",
            ],
        )

    def test_chart_lines_use_the_same_four_patterns_as_the_seams(self: Self) -> None:
        css = read_html().split("<style>", 1)[1].split("</style>", 1)[0]
        for confidence in ("secondary", "hypothesis", "unknown"):
            seam = re.search(rf"\.confidence-{confidence} \.evidence-seam line\s*\{{[^}}]*stroke-dasharray:\s*([^;]+);", css)
            line = re.search(rf"\.tree-line\.confidence-{confidence}\s*\{{[^}}]*stroke-dasharray:\s*([^;]+);", css)
            self.assertIsNotNone(line, confidence)
            self.assertEqual(line.group(1), seam.group(1), confidence)
        self.assertNotRegex(css, r"\.tree-line\.confidence-primary\s*\{[^}]*stroke-dasharray")

    def test_print_register_is_built_for_printing_only(self: Self) -> None:
        html = read_html()
        opening = html.split("function renderArchive() {", 1)[1].split("\n    }\n", 1)[0]
        for deferred in ("renderPrintRegister", "renderPeople", "renderRelationships", "renderSources", "renderWalls"):
            self.assertNotIn(deferred, opening)
        self.assertIn('window.addEventListener("beforeprint", preparePrint);', html)
        self.assertIn('window.addEventListener("afterprint", clearPrint);', html)
        self.assertIn('window.matchMedia("print").addEventListener("change"', html)


class TemplateServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name) / "archive"
        shutil.copytree(TEMPLATE, self.root)
        shutil.copy2(self.root / "data" / "tree.example.json", self.root / "data" / "tree.json")
        (self.root / "img").mkdir()
        (self.root / "img" / "alex-example.png").write_bytes(PNG_BYTES)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_exact_public_routes_are_served_with_security_headers(self) -> None:
        with RunningTemplateServer(self.root) as server:
            root_status, root_body, headers = server.get("/")
            tree_status, tree_body, _ = server.get("/data/tree.json")
            image_status, image_body, image_headers = server.get("/img/alex-example.png")

        self.assertEqual(root_status, 200)
        self.assertIn(b"<!doctype html>", root_body.lower())
        self.assertEqual(tree_status, 200)
        self.assertEqual(json.loads(tree_body), json.loads((self.root / "data" / "tree.json").read_text()))
        self.assertEqual(image_status, 200)
        self.assertEqual(image_body, PNG_BYTES)
        self.assertEqual(image_headers["Content-Type"], "image/png")
        content_security_policy = headers["Content-Security-Policy"]
        self.assertIn("img-src 'self' data:", content_security_policy)
        self.assertNotIn("https:", content_security_policy)
        self.assertNotIn("http:", content_security_policy)
        for header in (
            "Content-Security-Policy",
            "X-Content-Type-Options",
            "Referrer-Policy",
            "Permissions-Policy",
            "Cross-Origin-Opener-Policy",
            "Cross-Origin-Resource-Policy",
        ):
            self.assertIn(header, headers)
        self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")

    def test_missing_malformed_duplicate_and_foreign_hosts_fail_closed(self) -> None:
        with RunningTemplateServer(self.root) as server:
            host, port = server.server.server_address[:2]
            expected_host = f"{host}:{port}"
            requests = {
                "missing": b"GET /data/tree.json HTTP/1.1\r\nConnection: close\r\n\r\n",
                "missing port": (
                    f"GET /data/tree.json HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n"
                ).encode("ascii"),
                "malformed": (
                    f"GET /data/tree.json HTTP/1.1\r\nHost: {expected_host}:extra\r\n"
                    "Connection: close\r\n\r\n"
                ).encode("ascii"),
                "foreign": (
                    "GET /data/tree.json HTTP/1.1\r\nHost: attacker.example\r\n"
                    "Connection: close\r\n\r\n"
                ).encode("ascii"),
                "combined": (
                    f"GET /data/tree.json HTTP/1.1\r\nHost: {expected_host}, attacker.example\r\n"
                    "Connection: close\r\n\r\n"
                ).encode("ascii"),
                "duplicate": (
                    f"GET /data/tree.json HTTP/1.1\r\nHost: {expected_host}\r\n"
                    "Host: attacker.example\r\nConnection: close\r\n\r\n"
                ).encode("ascii"),
            }
            responses = {name: server.raw(request) for name, request in requests.items()}

        for name, (status, body, headers) in responses.items():
            with self.subTest(name=name):
                self.assertGreaterEqual(status, 400)
                self.assertLess(status, 500)
                self.assertEqual(body, b"")
                self.assertEqual(headers.get("Content-Length"), "0")
                self.assertNotIn(b'"project"', body)

    def test_absolute_form_request_targets_are_not_routed(self) -> None:
        with RunningTemplateServer(self.root) as server:
            host, port = server.server.server_address[:2]
            expected_host = f"{host}:{port}"
            request = (
                f"GET http://{expected_host}/data/tree.json HTTP/1.1\r\n"
                f"Host: {expected_host}\r\nConnection: close\r\n\r\n"
            ).encode("ascii")
            status, body, _ = server.raw(request)

        self.assertEqual(status, 404)
        self.assertNotIn(b'"project"', body)

    def test_private_encoded_traversal_symlink_and_non_raster_routes_are_404(self) -> None:
        (self.root / "research").mkdir()
        (self.root / "research" / "notes.md").write_text("private", encoding="utf-8")
        (self.root / "img" / "note.txt").write_text("not an image", encoding="utf-8")
        (self.root / "img" / "fake.png").write_bytes(b"not a png")
        (self.root / "img" / "photo.avif").write_bytes(
            b"\x00\x00\x00\x18ftypavif\x00\x00\x00\x00"
        )
        outside = Path(self.temporary_directory.name) / "outside.png"
        outside.write_bytes(PNG_BYTES)
        (self.root / "img" / "escape.png").symlink_to(outside)

        paths = (
            "/research/notes.md",
            "/.planning/plan.md",
            "/PRODUCT.md",
            "/DESIGN.md",
            "/MACHINE.example.md",
            "/serve.py",
            "/static/index.html",
            "/data/tree.example.json",
            "/data/tree.schema.json",
            "/data/../README.md",
            "/img/%2e%2e/README.md",
            "/img/%252e%252e/README.md",
            "/img/note.txt",
            "/img/fake.png",
            "/img/photo.avif",
            "/img/escape.png",
            "/?debug=1",
        )
        with RunningTemplateServer(self.root) as server:
            statuses = {path: server.get(path)[0] for path in paths}

        self.assertEqual(statuses, {path: 404 for path in paths})
        self.assertNotIn(".avif", import_server(TEMPLATE / "serve.py").RASTER_SIGNATURES)

    def test_server_cli_has_no_host_override(self) -> None:
        content = (TEMPLATE / "serve.py").read_text(encoding="utf-8")
        self.assertNotIn('add_argument("--host"', content)
        result = subprocess.run(
            [sys.executable, str(TEMPLATE / "serve.py"), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("--host", result.stdout)
        self.assertIn("--port", result.stdout)

    def test_server_prints_its_address_at_once_when_output_is_piped(self: Self) -> None:
        process = subprocess.Popen(
            [sys.executable, str(TEMPLATE / "serve.py"), "--port", "0"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        try:
            ready, _, _ = select.select([process.stdout], [], [], 5)
            banner = process.stdout.readline() if ready else ""
        finally:
            process.terminate()
            process.wait(timeout=5)
            process.stdout.close()

        self.assertIn("Working preview of private data at http://127.0.0.1:", banner)
        self.assertIn("Not cleared for publication.", banner)

    def test_server_cli_reports_invalid_ports_without_tracebacks(self) -> None:
        for port in ("80", "-1", "65536"):
            with self.subTest(port=port):
                result = subprocess.run(
                    [sys.executable, str(TEMPLATE / "serve.py"), "--port", port],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=3,
                )

                self.assertNotEqual(result.returncode, 0)
                self.assertIn("error:", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_make_server_rejects_every_nonliteral_loopback_host_before_binding(self) -> None:
        server_module = import_server(TEMPLATE / "serve.py")

        with mock.patch.object(server_module, "ThreadingHTTPServer") as server_class:
            for host in ("localhost", "::1", "0.0.0.0", "127.0.0.2", "192.168.1.10"):
                with self.subTest(host=host), self.assertRaisesRegex(
                    ValueError,
                    "127.0.0.1",
                ):
                    server_module.make_server(self.root, host=host, port=0)

        server_class.assert_not_called()

    def test_make_server_rejects_invalid_and_http_default_ports_before_binding(self) -> None:
        server_module = import_server(TEMPLATE / "serve.py")

        with mock.patch.object(server_module, "ThreadingHTTPServer") as server_class:
            for port, message in ((-1, "between"), (80, "port 80"), (65536, "between")):
                with self.subTest(port=port), self.assertRaisesRegex(ValueError, message):
                    server_module.make_server(self.root, host="127.0.0.1", port=port)

        server_class.assert_not_called()

    def test_raster_signature_sniff_reads_only_32_bytes(self) -> None:
        server_module = import_server(TEMPLATE / "serve.py")

        class TrackingStream(io.BytesIO):
            def __init__(self, value: bytes):
                super().__init__(value)
                self.read_sizes = []

            def read(self, size=-1):
                self.read_sizes.append(size)
                return super().read(size)

        stream = TrackingStream(PNG_BYTES + b"x" * 1_000_000)
        with mock.patch.object(Path, "open", return_value=stream):
            header = server_module._read_raster_header(Path("unused.png"))

        self.assertEqual(header, (PNG_BYTES + b"x" * 1_000_000)[:32])
        self.assertEqual(stream.read_sizes, [32])


class TemplateBundleIntegrationTests(unittest.TestCase):
    def test_template_bundles_to_a_standalone_index(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory) / "archive"
            shutil.copytree(TEMPLATE, project)
            shutil.copy2(project / "data" / "tree.example.json", project / "data" / "tree.json")
            output = project / "publish" / "index.html"

            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "bundle.py"),
                    str(project),
                    "--output",
                    str(output),
                ],
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(output.is_file())
            bundled = output.read_text(encoding="utf-8")
            self.assertNotIn("<!-- GENEALOGY_TREE_DATA -->", bundled)
            self.assertEqual(bundled.count('id="genealogy-tree-data"'), 1)
            self.assertIn(
                '<meta http-equiv="Content-Security-Policy" '
                f'content="{STANDALONE_CSP}">',
                bundled,
            )
            tree = embedded_json(bundled, "genealogy-tree-data")
            self.assertEqual(tree["project"]["name"], "Example Family")
            self.assertFalse((project / "publish" / "data").exists())

    def test_complete_mit_notice_survives_standalone_bundle(self) -> None:
        source = read_html()
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory) / "archive"
            shutil.copytree(TEMPLATE, project)
            shutil.copy2(project / "data" / "tree.example.json", project / "data" / "tree.json")
            output = project / "publish" / "index.html"

            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "bundle.py"),
                    str(project),
                    "--output",
                    str(output),
                ],
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            bundled = output.read_text(encoding="utf-8")

        for content in (source, bundled):
            self.assertIn("Archival viewer template and generated viewer code", content)
            self.assertIn(MIT_LICENSE_TEXT, content)


if __name__ == "__main__":
    unittest.main()
