"""Static checks for the generalized GitHub Actions orchestration."""

from __future__ import annotations

import json
from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github/workflows"
LOCATION_CRONS = {
    "augustiner": ("augustiner.yaml", "10 10 * * 0"),
    "emilundmoritz": ("emilundmoritz.yaml", "10 5 * * 1"),
    "galeria": ("galeria.yaml", "0 18 * * 0"),
    "lapiazza": ("lapiazza.yaml", "0 19 * * 0"),
    "lecasino": ("lecasino.yaml", "45 7 * * 1"),
    "leos": ("leos.yaml", "30 7 * * 1"),
    "maxenk": ("maxenk.yaml", "30 8 * * 1"),
    "moritzbastei": ("moritzbastai.yaml", "0 9 * * 2"),
    "ratskeller": ("ratskeller.yaml", "0 14 * * 0"),
    "subway": ("subway.yaml", "0 16 * * 0"),
}
OLD_WORKFLOW_MARKERS = (
    "scraped_done",
    "scrapy runspider",
    "process_chatgpt.py",
    "pdfseparate",
    "pdftoppm",
    "pdftotext",
    "::set-output",
    "sed -n",
)


class WorkflowTests(unittest.TestCase):
    def test_location_callers_preserve_schedule_without_stage_logic(self):
        for location, (filename, cron) in LOCATION_CRONS.items():
            with self.subTest(location=location):
                content = (WORKFLOWS / filename).read_text(encoding="utf-8")
                self.assertIn(f"cron: '{cron}'", content)
                self.assertIn(f"location: {location}", content)
                self.assertIn("uses: ./.github/workflows/location.yaml", content)
                self.assertIn("secrets: inherit", content)
                for marker in OLD_WORKFLOW_MARKERS:
                    self.assertNotIn(marker, content)

    def test_common_workflow_owns_stages_state_artifacts_and_api_secret(self):
        content = (WORKFLOWS / "location.yaml").read_text(encoding="utf-8")
        for location in ("all", *LOCATION_CRONS):
            self.assertIn(location, content)
        for stage in ("scrape_download", "process", "publish"):
            self.assertIn(f"  {stage}:", content)
        self.assertIn("python -m pipeline", content)
        self.assertIn("--legacy-state", content)
        self.assertIn("--no-state", content)
        self.assertIn("OPENAI_COMPATIBLE_API_KEY", content)
        self.assertIn("CLOUDFLARE_ACCOUNT_ID", content)
        self.assertIn("CLOUDFLARE_API_TOKEN", content)
        self.assertIn("actions/upload-artifact@v4", content)
        self.assertIn("actions/download-artifact@v4", content)
        self.assertIn(
            "ghcr.io/holygrolli/whatsupforlunch:sha-9acaed8-2026-08-30",
            content,
        )
        for marker in OLD_WORKFLOW_MARKERS:
            self.assertNotIn(marker, content)

    def test_all_workflow_yaml_files_parse(self):
        for path in WORKFLOWS.rglob("*.yaml"):
            with self.subTest(path=path):
                yaml.safe_load(path.read_text(encoding="utf-8"))

    def test_act_event_and_secret_template_are_safe_and_documented(self):
        event = json.loads((ROOT / "event_local.json").read_text(encoding="utf-8"))
        self.assertEqual(event["event_name"], "workflow_dispatch")
        self.assertTrue(event["act"])
        self.assertEqual(event["inputs"]["location"], "ratskeller")
        secrets = (ROOT / "act/secrets.example").read_text(encoding="utf-8")
        for line in secrets.splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                if key != "AWS_DEFAULT_REGION":
                    self.assertEqual(value, "", key)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(".github/workflows/location.yaml", readme)
        self.assertIn("OPENAI_COMPATIBLE_API_KEY", readme)
        self.assertIn("event_local.json", readme)
        self.assertIn("CLOUDFLARE_ACCOUNT_ID", readme)
        self.assertIn("Browser Run", readme)

    def test_scheduled_location_pipeline_targets_main(self):
        workflow = yaml.safe_load(
            (WORKFLOWS / "location.yaml").read_text(encoding="utf-8")
        )
        expected_ref = "${{ github.event_name == 'schedule' && 'main' || '' }}"

        for job_name in ("scrape_download", "process", "publish"):
            with self.subTest(job=job_name):
                steps = workflow["jobs"][job_name]["steps"]
                checkout_steps = [
                    s for s in steps if s.get("uses") == "actions/checkout@v4"
                ]
                self.assertEqual(len(checkout_steps), 1)
                self.assertEqual(
                    checkout_steps[0].get("with", {}).get("ref"),
                    expected_ref,
                )

        publish_steps = workflow["jobs"]["publish"]["steps"]
        pr_steps = [
            s
            for s in publish_steps
            if s.get("uses") == "peter-evans/create-pull-request@v6"
        ]
        self.assertEqual(len(pr_steps), 1)
        pr_with = pr_steps[0]["with"]
        self.assertEqual(pr_with["base"], expected_ref)
        self.assertEqual(pr_with["branch"], "${{ inputs.location }}-cron")
        self.assertEqual(pr_with["title"], "${{ inputs.location }} data updates")

    def test_downmerge_syncs_main_to_develop_safely(self):
        workflow = yaml.safe_load(
            (WORKFLOWS / "downmerge.yaml").read_text(encoding="utf-8")
        )
        triggers = workflow.get("on", workflow.get(True))
        self.assertIn("workflow_dispatch", triggers)
        self.assertEqual(triggers["push"]["branches"], ["main"])
        self.assertEqual(
            workflow["concurrency"],
            {
                "group": "downmerge-main-to-develop",
                "cancel-in-progress": False,
            },
        )
        steps = workflow["jobs"]["merge"]["steps"]
        merge_steps = [s for s in steps if s.get("name") == "merge main to develop"]
        self.assertEqual(len(merge_steps), 1)
        script = merge_steps[0]["run"]
        for expected in (
            "set -Eeuo pipefail",
            "git merge-base --is-ancestor origin/main develop",
            "git merge --no-edit origin/main",
            "git merge --abort",
            "git push origin develop",
        ):
            self.assertIn(expected, script)

    def test_pr_unit_tests_workflow(self):
        workflow_path = WORKFLOWS / "unit-tests.yaml"
        self.assertTrue(workflow_path.is_file())
        content = workflow_path.read_text(encoding="utf-8")
        workflow = yaml.safe_load(content)
        triggers = workflow.get("on", workflow.get(True))
        self.assertIn("pull_request", triggers)
        pr_paths = triggers["pull_request"]["paths"]
        for expected_path in (
            "**/*.py",
            "pipeline/**",
            "locations/**",
            "tests/**",
        ):
            self.assertIn(expected_path, pr_paths)
        self.assertNotIn("data/**", pr_paths)
        self.assertNotIn("site/**", pr_paths)
        self.assertIn("OPENAI_COMPATIBLE_API_KEY", content)
        self.assertIn("tests.test_workflows", content)
        self.assertIn("tests.pipeline.test_config", content)
        self.assertIn("tests.pipeline.test_stages", content)
        self.assertIn("test_chatgpt.py", content)

    def test_ui_visual_tests_workflow(self):
        workflow_path = WORKFLOWS / "ui-visual-tests.yaml"
        self.assertTrue(workflow_path.is_file())
        content = workflow_path.read_text(encoding="utf-8")
        workflow = yaml.safe_load(content)
        triggers = workflow.get("on", workflow.get(True))
        self.assertIn("pull_request", triggers)
        self.assertNotIn("branches-ignore", triggers["pull_request"])
        self.assertIn("site/**", triggers["pull_request"]["paths"])
        self.assertIn("push", triggers)
        self.assertEqual(triggers["push"]["branches"], ["develop", "main"])
        self.assertIn("site/**", triggers["push"]["paths"])
        self.assertIn("workflow_dispatch", triggers)
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        self.assertIn("npm ci", content)
        self.assertIn("npm run build:visual", content)
        self.assertIn("npm run test:visual", content)
        self.assertIn("actions/upload-artifact@v4", content)
        self.assertIn("ui-visual-diff-report", content)

    def test_update_ui_snapshots_workflow(self):
        workflow_path = WORKFLOWS / "update-ui-snapshots.yaml"
        self.assertTrue(workflow_path.is_file())
        content = workflow_path.read_text(encoding="utf-8")
        workflow = yaml.safe_load(content)
        triggers = workflow.get("on", workflow.get(True))
        self.assertEqual(list(triggers.keys()), ["workflow_dispatch"])
        self.assertIn("commit-to-branch", content)
        self.assertIn("github.ref_name == 'main'", content)
        self.assertIn("npm run test:visual:update", content)
        self.assertIn("peter-evans/create-pull-request@v6", content)

    def test_playwright_package_matches_container_and_docker_script(self):
        pkg = json.loads((ROOT / "site/package.json").read_text(encoding="utf-8"))
        pw_version = pkg["devDependencies"]["@playwright/test"]
        self.assertRegex(pw_version, r"^\d+\.\d+\.\d+$")
        expected_image = f"mcr.microsoft.com/playwright:v{pw_version}-noble"

        for rel_path in (
            ".github/workflows/ui-visual-tests.yaml",
            ".github/workflows/update-ui-snapshots.yaml",
        ):
            with self.subTest(file=rel_path):
                workflow = yaml.safe_load((ROOT / rel_path).read_text(encoding="utf-8"))
                job = next(iter(workflow["jobs"].values()))
                self.assertEqual(job["container"]["image"], expected_image)

        docker_script = (ROOT / "site/scripts/run-visual-docker.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn(expected_image, docker_script)
        self.assertIn(f'EXPECTED_PW_VERSION="{pw_version}"', docker_script)

    def test_site_workflow_handles_locations_without_offer_files(self):
        content = (WORKFLOWS / "site.yaml").read_text(encoding="utf-8")
        self.assertIn("shopt -s nullglob", content)
        self.assertIn("jq '.offers = {}'", content)

    def test_site_workflow_jq_preserves_carry_forward(self):
        import subprocess

        site_yaml = (WORKFLOWS / "site.yaml").read_text(encoding="utf-8")
        self.assertIn("jq '.offers = inputs'", site_yaml)
        details = ROOT / "data/subway/details.json"
        week_file = ROOT / "data/subway/2026-W51.json"
        merged_offers = subprocess.run(
            ["jq", "-s", "reduce .[] as $item ({}; . * $item)", str(week_file)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        result = subprocess.run(
            ["jq", ".offers = inputs", str(details), "-"],
            input=merged_offers,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        parsed = json.loads(result)
        self.assertTrue(parsed.get("carryForward"))
        self.assertIn("2026-12-14", parsed["offers"])


if __name__ == "__main__":
    unittest.main()
