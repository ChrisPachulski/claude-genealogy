import json
import os
import re
import subprocess
import tempfile
import unittest
from typing import Self
from pathlib import Path
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "genealogy"
TEMPLATE = PLUGIN / "assets" / "repo-template"
SKILL = PLUGIN / "skills" / "genealogy"
REFERENCES = SKILL / "references"
RECIPES = REFERENCES / "recipes"
HOOKS = PLUGIN / "hooks" / "examples"

PHASES = ("init", "research", "pull", "check", "audit", "render", "publish", "status")
REFERENCE_FILES = (
    "evidence-rules.md",
    "confidence-taxonomy.md",
    "citation-standard.md",
    "identity-resolution.md",
    "source-menu.md",
    "fleet-dimensions.md",
    "audit-protocols.md",
    "browser-handoff.md",
    "viewer.md",
    "design-seed.md",
    "starting-a-project.md",
)
RECIPE_FILES = (
    "public-archives.md",
    "geneteka.md",
    "metryki.md",
    "panb.md",
    "freereg.md",
    "insee-deaths.md",
    "arolsen.md",
    "archive-org.md",
)
ACCESS_CLASSES = {
    "public",
    "interactive",
    "gated",
    "subscription",
    "offline",
    "tooling-gated",
}
WALL_VERDICTS = {
    "ONLINE-EXHAUSTED",
    "OFFLINE-ONLY",
    "GATED",
    "SUBSCRIPTION-REQUIRED",
    "TOOLING-GATED",
}
RECIPE_HOSTS = {
    "public-archives.md": {
        "www.archivesportaleurope.net",
        "www.szukajwarchiwach.gov.pl",
        "archiwa.gov.pl",
    },
    "geneteka.md": {"geneteka.genealodzy.pl", "genealodzy.pl"},
    "metryki.md": {"metryki.genealodzy.pl", "skanoteka.genealodzy.pl"},
    "panb.md": {"archives.gnb.ca", "archives2.gnb.ca"},
    "freereg.md": {"www.freereg.org.uk"},
    "insee-deaths.md": {"www.insee.fr", "www.data.gouv.fr"},
    "arolsen.md": {"collections.arolsen-archives.org"},
    "archive-org.md": {"archive.org"},
}


def read(path: Path) -> str:
    if not path.is_file():
        raise AssertionError(f"missing required file: {path.relative_to(ROOT)}")
    return path.read_text(encoding="utf-8")


def frontmatter(path: Path) -> tuple[dict[str, object], str]:
    content = read(path)
    match = re.match(r"\A---\n(.*?)\n---\n(.*)\Z", content, re.DOTALL)
    if match is None:
        raise AssertionError(f"missing frontmatter: {path.relative_to(ROOT)}")
    metadata: dict[str, object] = {}
    list_key = None
    for line in match.group(1).splitlines():
        if line.startswith("  - ") and list_key:
            metadata[list_key].append(line[4:].strip().strip('"\''))
            continue
        key, separator, value = line.partition(":")
        if not separator:
            raise AssertionError(f"invalid frontmatter line in {path.name}: {line}")
        key = key.strip()
        value = value.strip().strip('"\'')
        if value:
            metadata[key] = value
            list_key = None
        else:
            metadata[key] = []
            list_key = key
    return metadata, match.group(2)


def run(command: list[str], *, cwd: Path, input_text: str | None = None, env=None):
    return subprocess.run(
        command,
        cwd=cwd,
        input=input_text,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


class PluginContentTests(unittest.TestCase):
    def _init_privacy_repo(
        self,
        parent: Path,
        *,
        include_tree: bool = True,
        tree_text: str | None = None,
        publish_index: bool = True,
        commit: bool = False,
    ) -> Path:
        repo = parent / "project"
        repo.mkdir()
        self.assertEqual(run(["git", "init", "-q"], cwd=repo).returncode, 0)
        self.assertEqual(
            run(["git", "config", "user.email", "test@example.invalid"], cwd=repo).returncode,
            0,
        )
        self.assertEqual(
            run(["git", "config", "user.name", "Genealogy Test"], cwd=repo).returncode,
            0,
        )

        if include_tree:
            if tree_text is None:
                tree_data = json.loads(
                    (ROOT / "tests" / "fixtures" / "valid-tree.json").read_text(
                        encoding="utf-8"
                    )
                )
                tree_data["photos"] = {}
                tree_text = json.dumps(tree_data)
            tree = repo / "data" / "tree.json"
            tree.parent.mkdir(parents=True)
            tree.write_text(tree_text, encoding="utf-8")
        if publish_index:
            index = repo / "publish" / "index.html"
            index.parent.mkdir(parents=True)
            index.write_text(read(TEMPLATE / "static" / "index.html"), encoding="utf-8")

        self.assertEqual(run(["git", "add", "--all"], cwd=repo).returncode, 0)
        if commit:
            committed = run(["git", "commit", "-qm", "baseline"], cwd=repo)
            self.assertEqual(committed.returncode, 0, committed.stderr)
        return repo

    def _stage_text(self, repo: Path, relative: str, content: str = "synthetic") -> Path:
        path = repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        staged = run(["git", "add", "--", relative], cwd=repo)
        self.assertEqual(staged.returncode, 0, staged.stderr)
        return path

    def _run_privacy_hook(self, repo: Path, scanner: Path | None = None):
        env = os.environ.copy()
        env["GENEALOGY_PRIVACY_SCAN"] = str(
            scanner if scanner is not None else PLUGIN / "scripts" / "privacy_scan.py"
        )
        return run([str(HOOKS / "pre-commit-privacy.sh")], cwd=repo, env=env)

    def test_required_references_recipes_and_command_routes_exist(self) -> None:
        for relative in REFERENCE_FILES:
            self.assertTrue((REFERENCES / relative).is_file(), relative)
        for relative in RECIPE_FILES:
            self.assertTrue((RECIPES / relative).is_file(), relative)

        commands = {path.stem: path for path in (PLUGIN / "commands").glob("*.md")}
        self.assertEqual(set(commands), set(PHASES))
        for phase, path in commands.items():
            content = read(path)
            self.assertIn("genealogy:genealogy", content)
            match = re.search(r"Route this command to its `([^`]+)` phase", content)
            self.assertIsNotNone(match, phase)
            self.assertEqual(match.group(1), phase)

    def test_installed_commands_use_plugin_root_for_bundled_runtime_assets(self) -> None:
        core = read(SKILL / "SKILL.md")
        self.assertIn("${CLAUDE_PLUGIN_ROOT}", core)
        self.assertIn("assets/repo-template", core)
        self.assertIn("scripts/init_project.py", core)

        commands = {
            name: read(PLUGIN / "commands" / f"{name}.md")
            for name in ("init", "render", "publish")
        }
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/scripts/init_project.py", commands["init"])
        for name in ("render", "publish"):
            self.assertIn("${CLAUDE_PLUGIN_ROOT}/scripts/tree_validate.py", commands[name])
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/scripts/privacy_scan.py", commands["publish"])
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/scripts/bundle.py", commands["publish"])
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/scripts/coverage_check.py", commands["publish"])

    def test_init_offers_three_ways_in_and_keeps_imports_unproved(self: Self) -> None:
        init = read(PLUGIN / "commands" / "init.md")
        core = read(SKILL / "SKILL.md")
        guide = read(REFERENCES / "starting-a-project.md")

        self.assertIn("If `$ARGUMENTS` is empty, ask this and nothing else", init)
        for choice in ("> 1. A family tree", "> 2. A spreadsheet", "> 3. Only what I remember."):
            self.assertIn(choice, init)
        self.assertIn('"${CLAUDE_PLUGIN_ROOT}/scripts/import_family.py"', init)
        self.assertIn("--from-memory", init)
        self.assertIn("They do the\nexport themselves.", init)
        self.assertIn("Never automate any of these sites.", guide)
        self.assertIn("Every imported claim stays a `hypothesis`", core)
        self.assertIn("Exporting to GEDCOM is not supported.", core)

    def test_publish_has_the_user_confirm_names_before_bundling(self: Self) -> None:
        publish = read(PLUGIN / "commands" / "publish.md")
        listing = publish.index('scripts/privacy_scan.py" "/absolute/project/data/tree.json" --names')
        self.assertLess(listing, " ".join(publish.split()).index("Do not bundle until the user has confirmed the list."))
        self.assertIn("Show every contact detail the same way", publish)
        self.assertLess(listing, publish.index("scripts/bundle.py"))
        self.assertIn("Never confirm a person yourself.", publish)

    def test_publish_offers_a_private_page_and_leaves_accounts_and_consent_to_the_user(self: Self) -> None:
        publish = " ".join(read(PLUGIN / "commands" / "publish.md").split())

        self.assertIn("> 2. Only people you invite.", publish)
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/scripts/share_privately.py", publish)
        self.assertIn("Never ask for, type, or read a password or a token.", publish)
        self.assertIn("A yes for one deploy is not a yes for the next.", publish)
        self.assertIn("never run `netlify deploy` by hand", publish)

    def test_publish_leaves_living_people_out_and_keeps_the_list_private(self: Self) -> None:
        publish = read(PLUGIN / "commands" / "publish.md")
        commands = [line for line in publish.splitlines() if line.startswith("python3 ")]

        for name in ("privacy_scan.py", "bundle.py"):
            lines = [line for line in commands if name in line]
            self.assertTrue(lines)
            self.assertTrue(all("--leave-out-living" in line for line in lines), lines)
        self.assertIn("never put it in `publish/`", publish)
        self.assertIn("lets that person appear", publish)

    def test_skill_keeps_coverage_check_out_of_the_strict_gate_list(self) -> None:
        core = read(SKILL / "SKILL.md")
        self.assertIn("coverage_check.py", core)

        gate_lines = [line for line in core.splitlines() if "strict gates" in line]
        self.assertEqual(len(gate_lines), 1, gate_lines)
        gate_line = gate_lines[0]
        self.assertIn("tree_validate.py", gate_line)
        self.assertIn("privacy_scan.py", gate_line)
        self.assertNotIn("coverage_check.py", gate_line)

        self.assertRegex(core, r"(?m)^- completeness report \(non-blocking\): .*coverage_check\.py`$")

    def test_publish_loads_applicable_recipe_rights_rules(self) -> None:
        core = read(SKILL / "SKILL.md").casefold()
        publish_routes = re.findall(r"(?m)^- `publish`: (.*)$", core)
        self.assertTrue(publish_routes)
        self.assertTrue(any("source menu" in route for route in publish_routes))
        self.assertIn("applicable source recipes", core)
        self.assertIn("item-level rights", core)

    def test_skill_progressively_routes_phases_and_recipes_to_direct_links(self) -> None:
        content = read(SKILL / "SKILL.md")
        self.assertIn("## Load references by phase", content)
        for phase in PHASES:
            self.assertRegex(content, rf"(?m)^- `{phase}`: .*\]\(references/")
        for relative in REFERENCE_FILES:
            self.assertIn(f"](references/{relative})", content, relative)
        for relative in RECIPE_FILES:
            self.assertIn(f"](references/recipes/{relative})", content, relative)
        load_section = content.split("## Load references by phase", 1)[1].split(
            "## Apply these rules in every phase", 1
        )[0]
        research_route = re.search(r"(?m)^- `research`: (.*)$", load_section)
        self.assertIsNotNone(research_route)
        self.assertIn(
            "](references/fleet-dimensions.md)",
            research_route.group(1),
        )

    def test_every_local_markdown_link_resolves(self) -> None:
        missing = []
        for path in PLUGIN.rglob("*.md"):
            for target in re.findall(r"\[[^\]]*\]\(([^)]+)\)", read(path)):
                target = target.strip().strip("<>")
                if target.startswith(("https://", "http://", "mailto:", "#")):
                    continue
                relative = unquote(target.split("#", 1)[0])
                if relative and not (path.parent / relative).resolve().exists():
                    missing.append(f"{path.relative_to(ROOT)} -> {target}")
        self.assertEqual(missing, [])

    def test_recipe_frontmatter_urls_and_bounded_contract_are_machine_checkable(self) -> None:
        for filename in RECIPE_FILES:
            metadata, body = frontmatter(RECIPES / filename)
            self.assertEqual(metadata.get("last_verified"), "2026-07-18", filename)
            self.assertIn(metadata.get("access_class"), ACCESS_CLASSES, filename)
            self.assertIsInstance(metadata.get("default_action"), str, filename)
            urls = metadata.get("official_urls")
            self.assertIsInstance(urls, list, filename)
            self.assertTrue(urls, filename)
            hosts = set()
            for url in urls:
                parsed = urlsplit(url)
                self.assertEqual(parsed.scheme, "https", (filename, url))
                self.assertTrue(parsed.netloc, (filename, url))
                hosts.add(parsed.hostname)
            self.assertLessEqual(RECIPE_HOSTS[filename], hosts, filename)
            for heading in (
                "## Safe bounded steps",
                "## Capture",
                "## Evidence limitations",
                "## Handoff or wall",
            ):
                self.assertIn(heading, body, (filename, heading))
            self.assertIn(
                "This default class describes the frontmatter action, not the whole site.",
                body,
                filename,
            )
            for pointer_field in ("site", "identifiers", "access_class", "user_action"):
                self.assertIn(pointer_field, body, (filename, pointer_field))

    def test_access_classes_and_wall_verdicts_are_defined_in_the_handoff_reference(self) -> None:
        handoff = read(REFERENCES / "browser-handoff.md")
        audit = read(REFERENCES / "audit-protocols.md")

        for access_class in ACCESS_CLASSES:
            self.assertIn(f"`{access_class}`", handoff, access_class)
        for verdict in WALL_VERDICTS:
            self.assertIn(f"`{verdict}`", handoff, verdict)
            self.assertIn(f"`{verdict}`", audit, verdict)

    def test_subscription_sources_are_never_automated_or_treated_as_exhausted(self) -> None:
        handoff = read(REFERENCES / "browser-handoff.md").casefold()
        evidence = read(REFERENCES / "evidence-rules.md").casefold()
        menu = read(REFERENCES / "source-menu.md").casefold()

        self.assertIn("never fetch, crawl, or automate them", handoff)
        self.assertIn("never assume the account exists", handoff)
        self.assertIn("subscription-required", menu)
        self.assertIn("known sources without a recipe", menu)
        self.assertIn("listed so you know they exist, **not** enabled", menu)
        for surface in ("record image", "user-submitted family tree", "derivative"):
            self.assertIn(surface, evidence, surface)
        self.assertIn(
            "agreement across\nuser trees is evidence of copying, not of fact",
            evidence.replace("\r\n", "\n"),
        )

    def test_recipes_encode_verified_source_specific_limits(self) -> None:
        recipes = {name: read(RECIPES / name).casefold() for name in RECIPE_FILES}
        public_archives_metadata, public_archives_body = frontmatter(
            RECIPES / "public-archives.md"
        )
        self.assertEqual(public_archives_metadata.get("access_class"), "interactive")
        self.assertEqual(
            public_archives_metadata.get("default_action"),
            "search-archives-portal-ui",
        )
        self.assertIn("access_class: interactive", public_archives_body)

        for phrase in (
            "official repository first",
            "aggregator second",
            "archives portal europe",
            "metadata usage",
            "szukaj w archiwach",
            "poland",
        ):
            self.assertIn(phrase, recipes["public-archives.md"])
        for name in ("geneteka.md", "metryki.md"):
            self.assertIn("interactive", recipes[name])
            self.assertIn("no documented api", recipes[name])
        for phrase in ("manually via the search page", "user performs the search"):
            self.assertIn(phrase, recipes["freereg.md"])
        for phrase in ("sensitive personal data", "consent", "gated"):
            self.assertIn(phrase, recipes["arolsen.md"])
        for phrase in ("documented api", "documented cli", "rate-aware", "item-level rights"):
            self.assertIn(phrase, recipes["archive-org.md"])

    def test_panb_recipe_distinguishes_visse_from_collections_portal(self) -> None:
        metadata, body = frontmatter(RECIPES / "panb.md")
        lowered = body.casefold()
        self.assertEqual(metadata.get("access_class"), "interactive")
        self.assertEqual(metadata.get("default_action"), "run-visse-browser-search")
        self.assertIn("access_class: interactive", body)
        for phrase in (
            "provincial archives of new brunswick",
            "legacy visse",
            "public, interactive",
            "separate new collections portal",
            "tool-specific `403`",
            "tooling-gated",
        ):
            self.assertIn(phrase, lowered)
        self.assertNotIn("visse currently returns", lowered)

    def test_insee_recipe_covers_official_files_and_redistribution_exclusions(self) -> None:
        metadata, body = frontmatter(RECIPES / "insee-deaths.md")
        lowered = body.casefold()
        for phrase in (
            "data.gouv api",
            "public",
            "must not certify life status",
            "opposition-to-redistribution exclusion list",
            "third-party redistribution or publication",
        ):
            self.assertIn(phrase, lowered)
        self.assertIn(
            "https://www.insee.fr/fr/information/4190491",
            metadata["official_urls"],
        )
        self.assertIn(
            "https://www.insee.fr/fr/information/4769950",
            metadata["official_urls"],
        )

    def test_evidence_identity_and_research_wave_contracts_are_present(self) -> None:
        evidence = read(REFERENCES / "evidence-rules.md").casefold()
        for phrase in (
            "extracted fact",
            "hypothesis",
            "conflict",
            "negative search",
            "relationship edge",
        ):
            self.assertIn(phrase, evidence)

        confidence = read(REFERENCES / "confidence-taxonomy.md").casefold()
        for label in ("primary", "secondary", "hypothesis", "confidence laundering"):
            self.assertIn(label, confidence)

        citation = read(REFERENCES / "citation-standard.md").casefold()
        for field in ("repository", "collection", "record", "image", "page", "entry", "accessed"):
            self.assertIn(field, citation)
        self.assertIn("citation locator", citation)

        identity = read(REFERENCES / "identity-resolution.md").casefold()
        for phrase in ("identity non-conflation", "stable person id", "do not merge"):
            self.assertIn(phrase, identity)

        menu = read(REFERENCES / "source-menu.md").casefold()
        for phrase in (
            "anchor",
            "fan/collateral",
            "migration inversion",
            "creative record-class wave",
            "do-not-re-grind registry",
            "primary-image verification",
        ):
            self.assertIn(phrase, menu)

    def test_fleet_wall_browser_and_audit_contracts_are_present(self) -> None:
        fleet = read(REFERENCES / "fleet-dimensions.md")
        for field in ("status", "mission", "methods", "findings", "negatives", "conflicts"):
            self.assertIn(field, fleet.casefold())
        self.assertIn("{site, identifiers, access_class, user_action}", fleet)
        self.assertIn(
            "](../../../assets/docs/agent-report.md)",
            fleet,
        )

        browser = read(REFERENCES / "browser-handoff.md")
        self.assertIn(
            "public fetch/API → ordinary browser → interactive authenticated/consent handoff → honest wall",
            browser,
        )
        for verdict in ("ONLINE-EXHAUSTED", "OFFLINE-ONLY", "GATED", "TOOLING-GATED"):
            self.assertIn(verdict, browser)
        for phrase in ("credentials", "cookies", "browser profiles", "session tokens"):
            self.assertIn(phrase, browser.casefold())

        audit = read(REFERENCES / "audit-protocols.md").casefold()
        for phrase in ("claim-evidence matrix", "identity", "citation", "conflict", "negative", "privacy"):
            self.assertIn(phrase, audit)

    def test_viewer_publication_and_design_seed_boundaries_are_present(self) -> None:
        viewer = read(REFERENCES / "viewer.md")
        for path in ("research/", "data/", ".planning/", "publish/"):
            self.assertIn(path, viewer)
        self.assertIn("relationship", viewer.casefold())
        self.assertIn("confidence", viewer.casefold())
        self.assertIn("citation", viewer.casefold())

        design = read(REFERENCES / "design-seed.md")
        for phrase in ("Daylight Register", "customizable seed", "not a mandatory house style"):
            self.assertIn(phrase, design)

    def test_agent_report_template_exposes_exact_fleet_contract(self) -> None:
        report = read(PLUGIN / "assets" / "docs" / "agent-report.md")
        for heading in (
            "## Status",
            "## Mission",
            "## Methods",
            "## Findings",
            "## Negatives",
            "## Conflicts",
            "## Structured pointers",
        ):
            self.assertIn(heading, report)
        self.assertIn("{site, identifiers, access_class, user_action}", report)
        for access_class in ACCESS_CLASSES:
            self.assertIn(access_class, report, access_class)
        for verdict in WALL_VERDICTS:
            self.assertIn(verdict, report, verdict)

    def test_skill_maps_every_working_template_and_the_report_shape(self: Self) -> None:
        core = read(SKILL / "SKILL.md")
        documents = core.split("## Keep the working documents", 1)[1].split("\n## ", 1)[0]
        templates = sorted(path.name for path in (PLUGIN / "assets" / "docs").glob("*.md"))
        self.assertEqual(len(templates), 6, templates)
        for name in templates:
            self.assertRegex(documents, rf"(?m)^- `{re.escape(name)}`: ", name)
        self.assertIn(".planning/", documents)

        shape = core.split("## What the researcher gets back", 1)[1].split("\n## ", 1)[0]
        for part in (
            "Answer so far",
            "Strongest citation and its limit",
            "Unresolved alternatives",
            "Searches and checks run",
            "Next action",
        ):
            self.assertIn(f"**{part}**", shape, part)
        for phrase in ("Omit any part that would be empty", "unavailable", "FILE_READ_ERROR"):
            self.assertIn(phrase, shape, phrase)

    def test_audit_and_status_name_the_installed_scripts_they_run(self: Self) -> None:
        expected = {
            "audit": ("tree_validate.py", "privacy_scan.py", "coverage_check.py"),
            "status": ("tree_validate.py", "coverage_check.py"),
        }
        for name, scripts in expected.items():
            command = read(PLUGIN / "commands" / f"{name}.md")
            for script in scripts:
                self.assertIn(f"${{CLAUDE_PLUGIN_ROOT}}/scripts/{script}", command, (name, script))
            self.assertIn("What the researcher gets back", command, name)
            self.assertIn("FILE_READ_ERROR", command, name)

    def test_a_private_preview_never_runs_the_publication_scan(self: Self) -> None:
        render = read(PLUGIN / "commands" / "render.md")
        core = read(SKILL / "SKILL.md")

        self.assertNotIn("privacy_scan.py", render)
        self.assertIn("not hold back a preview because of it", " ".join(render.split()))
        self.assertIn("never blocks a preview", core)

    def test_render_offers_a_non_overwriting_viewer_upgrade(self: Self) -> None:
        render = read(PLUGIN / "commands" / "render.md")
        self.assertIn(
            '"/absolute/project/static/index.html" "${CLAUDE_PLUGIN_ROOT}/assets/repo-template/static/index.html"',
            render,
        )
        self.assertIn("without their approval", render)
        self.assertIn("VIEWER_OUTDATED", render)
        viewer = read(REFERENCES / "viewer.md")
        upgrade = viewer.split("## Upgrade an existing project's viewer", 1)[1]
        for phrase in (
            "SUBSCRIPTION-REQUIRED",
            "VIEWER_OUTDATED",
            "genealogy-viewer-config",
            "unused name",
            "approval",
        ):
            self.assertIn(phrase, upgrade, phrase)

    def test_hook_examples_are_disabled_executable_and_use_event_specific_semantics(self) -> None:
        readme = read(HOOKS / "README.md")
        stop = HOOKS / "stop-validate.sh"
        pre_commit = HOOKS / "pre-commit-privacy.sh"
        for script in (stop, pre_commit):
            self.assertTrue(script.is_file(), script.name)
            self.assertTrue(os.access(script, os.X_OK), script.name)
            syntax = run(["bash", "-n", str(script)], cwd=ROOT)
            self.assertEqual(syntax.returncode, 0, syntax.stderr)

        for payload in ("", "{}", '{"stop_hook_active":true}', "not-json"):
            result = run([str(stop)], cwd=ROOT, input_text=payload)
            self.assertEqual(result.returncode, 0, result.stderr)
            output = json.loads(result.stdout)
            self.assertEqual(set(output), {"systemMessage", "continue", "suppressOutput"})
            self.assertIsInstance(output["systemMessage"], str)
            self.assertIs(output["continue"], True)
            self.assertIs(output["suppressOutput"], False)
            self.assertNotIn("additionalContext", result.stdout)

        for phrase in ("disabled", "opt in", "copy", "settings.local.json", "pipe-test"):
            self.assertIn(phrase, readme.casefold())
        self.assertNotIn("jq", readme.casefold())
        pre_commit_text = read(pre_commit)
        self.assertIn('["git", "ls-files", "--stage", "-z"', pre_commit_text)
        self.assertIn('raw_part in {b"", b".", b".."}', pre_commit_text)
        self.assertIn('git show ":data/tree.json"', pre_commit_text)
        self.assertIn("--publish-dir", pre_commit_text)
        self.assertNotIn("systemMessage", pre_commit_text)

    def test_stop_hook_blocks_an_invalid_existing_tree_with_valid_stop_json(self) -> None:
        hook = HOOKS / "stop-validate.sh"
        self.assertTrue(hook.is_file())
        env = os.environ.copy()
        env["GENEALOGY_TREE_VALIDATE"] = str(PLUGIN / "scripts" / "tree_validate.py")
        valid = (ROOT / "tests" / "fixtures" / "valid-tree.json").read_text(encoding="utf-8")

        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            (project / "data").mkdir()
            tree = project / "data" / "tree.json"
            tree.write_text(valid, encoding="utf-8")
            valid_result = run([str(hook)], cwd=project, input_text="{}", env=env)
            self.assertEqual(valid_result.returncode, 0, valid_result.stderr)
            self.assertEqual(
                set(json.loads(valid_result.stdout)),
                {"systemMessage", "continue", "suppressOutput"},
            )

            missing_env = env.copy()
            missing_env["GENEALOGY_TREE_VALIDATE"] = str(project / "missing-validator.py")
            missing_result = run(
                [str(hook)], cwd=project, input_text="{}", env=missing_env
            )
            self.assertEqual(missing_result.returncode, 0, missing_result.stderr)
            missing = json.loads(missing_result.stdout)
            self.assertEqual(missing.get("decision"), "block")
            self.assertIn("GENEALOGY_TREE_VALIDATE", missing.get("reason", ""))
            self.assertIn("validator", missing.get("reason", "").casefold())
            self.assertNotIn("failed genealogy validation", missing.get("reason", "").casefold())

            tree.write_text("{}", encoding="utf-8")
            invalid_result = run([str(hook)], cwd=project, input_text="{}", env=env)
            self.assertEqual(invalid_result.returncode, 0, invalid_result.stderr)
            blocked = json.loads(invalid_result.stdout)
            self.assertEqual(blocked.get("decision"), "block")
            self.assertIsInstance(blocked.get("reason"), str)
            self.assertIn("failed genealogy validation", blocked["reason"].casefold())
            self.assertNotIn("GENEALOGY_TREE_VALIDATE", blocked["reason"])
            self.assertNotIn("additionalContext", invalid_result.stdout)

    def test_pre_commit_uses_staged_tree_and_publish_blobs_not_worktree(self) -> None:
        private = (ROOT / "tests" / "fixtures" / "living-contact.json").read_text(
            encoding="utf-8"
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = self._init_privacy_repo(Path(temporary_directory))
            tree = repo / "data" / "tree.json"
            safe_tree = tree.read_text(encoding="utf-8")

            tree.write_text(private, encoding="utf-8")
            (repo / "publish" / "untracked-private.txt").write_text(
                "ignored worktree file", encoding="utf-8"
            )
            staged_safe = self._run_privacy_hook(repo)
            self.assertEqual(staged_safe.returncode, 0, staged_safe.stdout + staged_safe.stderr)
            self.assertIn("Privacy scan passed.", staged_safe.stdout)

            self.assertEqual(run(["git", "add", "data/tree.json"], cwd=repo).returncode, 0)
            tree.write_text(safe_tree, encoding="utf-8")
            staged_private = self._run_privacy_hook(repo)
            self.assertNotEqual(staged_private.returncode, 0)
            self.assertIn("PERSON_NOT_PUBLISHABLE", staged_private.stdout)

            staged_note = self._stage_text(repo, "publish/notes.txt")
            staged_note.unlink()
            staged_publish = self._run_privacy_hook(repo)
            self.assertNotEqual(staged_publish.returncode, 0)
            self.assertIn("PUBLISH_FILE_NOT_ALLOWLISTED", staged_publish.stdout)

    def test_pre_commit_snapshot_uses_canonical_publish_path_policy(self) -> None:
        cases = (
            ("case-insensitive", "publish/ReSeArCh/notes.txt", "PUBLISH_RESEARCH_ARTIFACT"),
            ("private", "publish/private/notes.txt", "PUBLISH_PRIVATE_ARTIFACT"),
            ("secret", "publish/secret-note.txt", "PUBLISH_PRIVATE_ARTIFACT"),
            ("raw", "publish/raw/record.txt", "PUBLISH_RAW_EVIDENCE"),
            ("evidence", "publish/evidence/record.txt", "PUBLISH_RAW_EVIDENCE"),
            ("tree", "publish/family-tree.json", "PUBLISH_SOURCE_TREE"),
            ("data", "publish/data/export.txt", "PUBLISH_SOURCE_TREE"),
            ("nested-publish", "publish/publish/index.html", "PUBLISH_FORBIDDEN_PATH"),
            ("not-allowlisted", "publish/notes.txt", "PUBLISH_FILE_NOT_ALLOWLISTED"),
        )
        for label, relative, issue_code in cases:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as temporary_directory:
                repo = self._init_privacy_repo(Path(temporary_directory))
                self._stage_text(repo, relative)
                result = self._run_privacy_hook(repo)
                self.assertNotEqual(result.returncode, 0, relative)
                self.assertIn(issue_code, result.stdout + result.stderr)

    def test_pre_commit_rejects_staged_publish_symlinks_without_following_them(self) -> None:
        for label, target in (
            ("file-target", "../data/tree.json"),
            ("directory-target", "../data"),
        ):
            with self.subTest(label=label), tempfile.TemporaryDirectory() as temporary_directory:
                repo = self._init_privacy_repo(Path(temporary_directory))
                link = repo / "publish" / f"{label}.png"
                link.symlink_to(target)
                staged = run(["git", "add", "--", str(link.relative_to(repo))], cwd=repo)
                self.assertEqual(staged.returncode, 0, staged.stderr)
                mode = run(
                    ["git", "ls-files", "--stage", "--", str(link.relative_to(repo))],
                    cwd=repo,
                )
                self.assertTrue(mode.stdout.startswith("120000 "), mode.stdout)

                result = self._run_privacy_hook(repo)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("staged publish symlink", result.stderr.casefold())

    def test_pre_commit_evaluates_rename_destination(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = self._init_privacy_repo(Path(temporary_directory), commit=True)
            destination = repo / "publish" / "private-index.html"
            renamed = run(
                ["git", "mv", "--", "publish/index.html", str(destination.relative_to(repo))],
                cwd=repo,
            )
            self.assertEqual(renamed.returncode, 0, renamed.stderr)
            result = self._run_privacy_hook(repo)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("PUBLISH_PRIVATE_ARTIFACT", result.stdout)

    def test_pre_commit_ignores_paths_deleted_from_index(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = self._init_privacy_repo(Path(temporary_directory))
            self._stage_text(repo, "publish/research/old.txt")
            committed = run(["git", "commit", "-qm", "unsafe baseline"], cwd=repo)
            self.assertEqual(committed.returncode, 0, committed.stderr)
            deleted = run(["git", "rm", "-q", "--", "publish/research/old.txt"], cwd=repo)
            self.assertEqual(deleted.returncode, 0, deleted.stderr)
            result = self._run_privacy_hook(repo)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Privacy scan passed.", result.stdout)

    def test_pre_commit_snapshot_handles_newline_filename(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = self._init_privacy_repo(Path(temporary_directory))
            self._stage_text(repo, 'publish/line\nbreak".txt')
            result = self._run_privacy_hook(repo)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("PUBLISH_FILE_NOT_ALLOWLISTED", result.stdout)

    def test_pre_commit_fails_closed_without_indexed_tree(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = self._init_privacy_repo(
                Path(temporary_directory), include_tree=False, publish_index=True
            )
            result = self._run_privacy_hook(repo)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("indexed data/tree.json", result.stderr)

    def test_pre_commit_fails_usefully_without_scanner(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = self._init_privacy_repo(Path(temporary_directory), commit=True)
            self._stage_text(repo, "publish/index.html", "updated")
            missing = self._run_privacy_hook(repo, repo / "missing-privacy-scan.py")
            self.assertEqual(missing.returncode, 2)
            self.assertIn("GENEALOGY_PRIVACY_SCAN", missing.stderr)

    def test_pre_commit_scans_committed_index_tree_when_publish_changes(self) -> None:
        private = (ROOT / "tests" / "fixtures" / "living-contact.json").read_text(
            encoding="utf-8"
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = self._init_privacy_repo(
                Path(temporary_directory), tree_text=private, commit=True
            )
            self._stage_text(repo, "publish/index.html", "updated")
            result = self._run_privacy_hook(repo)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("PERSON_NOT_PUBLISHABLE", result.stdout)

    def test_no_hooks_are_enabled(self) -> None:
        for manifest in (
            ROOT / ".claude-plugin" / "marketplace.json",
            PLUGIN / ".claude-plugin" / "plugin.json",
        ):
            self.assertNotIn('"hooks"', read(manifest))
        # The guarantee is about what this repository SHIPS, so it is asserted over
        # tracked files. Local tooling may write an untracked .claude/settings.local.json
        # into a working copy; that is machine state, not a shipped hook, and .gitignore
        # keeps it from ever becoming one.
        tracked = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split("\0")
        settings = [
            name
            for name in tracked
            if Path(name).name in {"settings.json", "settings.local.json"}
        ]
        self.assertEqual(settings, [])

    def test_public_plugin_content_has_no_private_or_operational_browser_artifacts(self) -> None:
        text_files = [
            path
            for path in PLUGIN.rglob("*")
            if path.is_file() and path.suffix in {".md", ".json", ".py", ".sh", ".html"}
        ]
        corpus = "\n".join(path.read_text(encoding="utf-8") for path in text_files)
        lowered = corpus.casefold()
        private_markers = os.environ.get("GENEALOGY_PRIVATE_MARKERS", "")
        if private_markers:
            candidates = run(
                ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
                cwd=ROOT,
            )
            self.assertEqual(candidates.returncode, 0, candidates.stderr)
            tracked_text = []
            for relative in filter(None, candidates.stdout.split("\0")):
                try:
                    tracked_text.append((ROOT / relative).read_text(encoding="utf-8"))
                except UnicodeDecodeError:
                    continue
            public_corpus = "\n".join(tracked_text).casefold()
            for marker in private_markers.splitlines():
                if marker.strip():
                    self.assertNotIn(marker.strip().casefold(), public_corpus)
        self.assertNotIn("/users/", lowered)
        for pattern in (
            r"--user-data-dir",
            r"--storage-state",
            r"document\.cookie",
            r"localStorage\.(?:getItem|setItem)",
            r"Cookie:\s*\S+",
            r"Authorization:\s*Bearer\s+\S+",
            r"cf_clearance",
            r"\bAKIA[0-9A-Z]{16}\b",
            r"\bghp_[A-Za-z0-9]{30,}\b",
        ):
            self.assertIsNone(re.search(pattern, corpus, re.IGNORECASE), pattern)
        forbidden_names = {
            "cookies.sqlite",
            "storage-state.json",
            "playwright-report",
            "browser-profile",
            "user-data-dir",
        }
        self.assertEqual(
            [str(path.relative_to(ROOT)) for path in PLUGIN.rglob("*") if path.name.casefold() in forbidden_names],
            [],
        )


if __name__ == "__main__":
    unittest.main()
