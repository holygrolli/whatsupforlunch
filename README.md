# whatsupforlunch

Are you also annoyed about the efforts to look up where to go for your (business) lunch? Checking several websites to see what's the menu of the day takes time. And because I hate wasting time (and like to automate things learning new tech) I created this tool.

This is a monorepo containing:

* workflows to scrape restaurants' websites for daily or weekly lunch offers
* configs for each restaurant, how to parse the menu and extract meals and prices
* a small React website which presents you the daily menu

## How it works

Each supported restaurant is described by a single `locations/<name>/location.yaml`
covering the website target, scrape job, extraction pipeline, prompt, model, output
naming, and TTL override. The Python runner in `pipeline/` executes the stages
`scrape -> download -> prepare -> extract -> publish` from that configuration.

Processed-content state is kept in the DynamoDB `lunchdeal` table. A state item has
the source URL in `link` and its Unix expiry in `timestamp`; the default expiry is
eight weeks. The runner writes a temporary `manifest.json` alongside its downloaded
and prepared files, so a CI run can be inspected without adding metadata to the
website data or DynamoDB.

Run the whole pipeline for one location locally:

```bash
python -m pipeline <location> all
```

Individual stages are also available (`scrape`, `download`, `prepare`, `extract`,
and `publish`). Use `--no-state` only for an explicit local smoke test; it bypasses
DynamoDB and must not be used for a production run. The `migrate-state` command is a
dry-run by default and backfills the old `data/<location>/scraped_done.txt` entries
when invoked with `--apply` and working AWS credentials:

```bash
python -m pipeline ratskeller migrate-state
python -m pipeline ratskeller migrate-state --apply
```

The ten scheduled locations are orchestrated by the single
`.github/workflows/location.yaml` workflow. A manual dispatch accepts `all` or one
of `augustiner`, `emilundmoritz`, `galeria`, `lapiazza`, `lecasino`, `leos`,
`maxenk`, `moritzbastei`, `ratskeller`, and `subway`. The workflow keeps a temporary dual-read of legacy
marker files during
the state cutover (`--legacy-state`) but writes processed state only to DynamoDB.
After the migration has been applied and one successful cycle has been observed per
location, remove the legacy marker files and the `--legacy-state` arguments together.

Scheduled location runs check out `main` and open `auto-approve-cron` pull requests
directly against `main` (production), whereas manual `workflow_dispatch` runs check
out and target the dispatched branch (default `develop`, staging). `.github/workflows/downmerge.yaml`
automatically merges pushes on `main` back into `develop` (and can also be dispatched
manually) so staging stays current with menu updates, while `.github/workflows/upmerge.yaml`
remains manual for promoting staging changes to `main`.

## How to contribute

Please raise an issue or even create a pull request with any improvements or even a new location.

To develop and debug a pipeline locally, use the same pinned Docker image as the
location workflow and provide a Requesty.ai API key. AWS credentials are only needed
when you intentionally use the DynamoDB state check or publish state in a non-`act`
run.

```bash
docker run --rm -it \
  -v "$PWD:/data" -w /data \
  -v "$PWD/.aws.config:/root/.aws/config" \
  -e OPENAI_COMPATIBLE_API_KEY="$OPENAI_COMPATIBLE_API_KEY" \
  ghcr.io/holygrolli/whatsupforlunch:sha-9acaed8-2026-08-30 bash
```

The runner needs PyYAML to load `location.yaml`; it is declared in
`docker/Dockerfile`. If your local copy of the pinned image predates this
dependency, rebuild/publish the image with the Docker workflow before enabling a
scheduled run.

### La Piazza

La Piazza publishes its weekly Mittagskarte at a number-suffixed PDF link on its
homepage. The `lapiazza` location follows the `mittagskarte.pdf` link, downloads
the PDF, renders only its first page to an image, and extracts the weekly dishes
with the same vision model used by the other image-based locations. Its
caller workflow runs Sundays at 15:00 UTC (16:00/17:00 Leipzig time).

### Max Enk

Max Enk publishes its weekly Laurentius Mittagsmenü as a date-stamped PDF in a
WordPress file block at `https://max-enk.de/mittagskarte/`. The `maxenk` location
follows the PDF link, renders page 1 to PNG, and extracts the weekly dishes
with the vision model. Its caller workflow runs Mondays at 08:30 UTC (09:30 CET
/ 10:30 CEST).

### Subway (Sub des Tages)

Subway Germany publishes a fixed "Sub des Tages" weekday plan on
`https://www.subway.com/de-de/campaigns/suboftheday`. The `subway` location
scrapes the page's `<main>` content inline through the Cloudflare Browser Run
middleware (subway.com rejects plain HTTP clients) and maps the Monday to Friday
subs onto the dates of the target week. Because the plan rarely changes,
`scrape.spider.link_fingerprint_content: true` hashes the cleaned content
together with the latest published ISO week so unchanged weeks skip extraction
while edits and reverts back to an earlier menu are still detected.
`publish.carry_forward: true` compares extracted weekday meals against the
latest stored week file and skips writing duplicate `YYYY-Www.json` files when
they match (while keeping the default 8-week DynamoDB TTL).
`data/subway/details.json` sets `"carryForward": true`, which is preserved in
`data.json` so the frontend projects the most recent stored week forward until
a newer week is published. Its caller workflow runs Sundays at 16:00 UTC
(17:00/18:00 Leipzig time) and therefore targets the following week.

### Inline scraping with content fingerprints

A spider with `inline: true` selects content (HTML) instead of a link. Without a
content identity the state backend would track the page URL itself, so a menu
re-published weekly on the same page would be processed exactly once and then
filtered out forever. Set `scrape.spider.link_fingerprint_xpath` to an XPath
relative to the selected element whose value identifies the content period
(Emil und Moritz uses the week label `Woche 14.09.2026 - 18.09.2026`). Each new
period becomes a new state link and is discovered; unchanged periods stay
filtered. Empty or missing fingerprint results fall back to the page URL.
Set `scrape.spider.link_fingerprint_period: week` to append the target ISO week
(`#2026-W52`; weekend runs target the next week) for content that is static but
must be turned into dated offers every week.
Alternatively, set `scrape.spider.link_fingerprint_content: true` to hash the
cleaned content (or `link_fingerprint_xpath` text when also set) with SHA-256
and scope the link to the latest published ISO week
(`#sha256:<16hex>@2026-W51`), skipping extraction until the content changes or
the state entry expires. Pair it with `publish.carry_forward: true` and
`"carryForward": true` in `data/<location>/details.json` so unchanged menus are
not duplicated in `data.json`.

### Cloudflare Browser Run scraping

Scrape middleware is optional and configured per location. Augustiner enables the
Cloudflare Browser Run `/browser-rendering/content` endpoint because its menu page
blocks GitHub Actions runners; other locations continue to use their normal scraper.
The middleware sends the configured page URL to Cloudflare, parses the returned
rendered HTML with the same XPath, and keeps the downstream menu contract unchanged.

Production runs need the `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` GitHub
secrets. The token needs Cloudflare **Browser Rendering Write** permission. For local
`act` runs, provide non-empty values in a private secrets file (the checked-in example
contains placeholders only). The middleware is not enabled merely because credentials
exist; set `scrape.middleware.cloudflare.enabled: true` in a location YAML to opt in.

### ZenRows Fetch scraping

Le Casino uses the optional ZenRows Fetch middleware as its primary discovery
transport. It sends the configured page URL to `https://api.zenrows.com/v1/`
with `apikey` and `url` query parameters, then feeds the returned HTML through
the same XPath and followed-link logic as the direct scraper. Its configuration
supports the documented Fetch options, including `mode: auto`, JavaScript
rendering, premium proxies, waits, and response formats. The API key is never
stored in YAML; production runs provide the `ZENROWS_API_KEY` GitHub secret
(and local runs should export the same variable). To use the direct scraper or another transport, remove or disable the
`zenrows` middleware block in `locations/lecasino/location.yaml`.

For a normal local Docker shell, `.aws.config` can contain a typical AWS profile:

```ini
[default]
aws_access_key_id =
aws_secret_access_key =
region = eu-central-1
```

`OPENAI_COMPATIBLE_API_KEY` is the secret for the OpenAI-compatible model endpoint:

```bash
export OPENAI_COMPATIBLE_API_KEY=...
# or put OPENAI_COMPATIBLE_API_KEY=... in an ignored .openai file and use --env-file .openai
```

## Manual workflow testing with `act`

`event_local.json` is a safe checked-in event template selecting `ratskeller` and
setting the `act` marker. In that mode the workflow uses `--no-state` and skips PR
creation, while still exercising live discovery, preparation, and the Requesty model
call. `act/secrets.example` contains empty placeholders only; never put credentials
in it.

First validate the action graph without starting containers or contacting a website:

```bash
act --pull=false \
  -W .github/workflows/location.yaml \
  -e event_local.json \
  -n workflow_dispatch
```

To run the selected location for real, export the provided key and pass it as an
`act` secret. The empty example file remains useful for the non-API values:

```bash
: "${OPENAI_COMPATIBLE_API_KEY:?export OPENAI_COMPATIBLE_API_KEY first}"
act --pull=false \
  -W .github/workflows/location.yaml \
  --artifact-server-path artifacts \
  --secret-file act/secrets.example \
  --secret OPENAI_COMPATIBLE_API_KEY="$OPENAI_COMPATIBLE_API_KEY" \
  -e event_local.json \
  workflow_dispatch
```

Change `event_local.json`'s `inputs.location` to another supported location for a
second run. Use one location at a time when testing with a real model; `all` can
make ten live discovery/model runs. The run artifacts include the pipeline manifest
and are written below `artifacts/`. The `act` event intentionally bypasses AWS and
PR creation; a GitHub scheduled/manual run without that marker uses DynamoDB and the
normal app-token/create-pull-request publication path.

For a production-like `act` run with AWS state enabled, use a private secret file
containing `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and
`OPENAI_COMPATIBLE_API_KEY`, and remove the `act` field from the event. Do not commit that
file.

## Testing

The offline unit tests do not contact AWS, restaurant websites, or the model:

```bash
python3 -m unittest tests.pipeline.test_config tests.pipeline.test_stages -v
```

The location prompt regression tests are credentialed tests. Run only the location
you want to check, from its test directory, with the provided Requesty key:

```bash
(cd tests/ratskeller && OPENAI_COMPATIBLE_API_KEY="$OPENAI_COMPATIBLE_API_KEY" python -m unittest -v)
```

The same command can be used for the other location directories. These tests write
only their response/usage files under `tests/<location>/`; do not run them as part of
the default credential-free test suite. A configuration error exits with code `2`,
a processing failure with `1`, and an unavailable DynamoDB backend with `3`.

### UI visual regression tests

Layout stability for the React site in `site/` is checked with Playwright visual
snapshots (`site/tests/visual/layout.spec.mjs`) against the production bundle built
via `npm run build:visual` and a frozen menu fixture (`site/tests/visual/fixtures/data.json`)
extracted from real `data/` menus for `2026-10-29`, `2026-10-30`, and `2026-W44`:

- Desktop (`1280x720`) full-page menu layout (`desktop-menus.png`)
- Desktop (`1280x720`) viewport with the native date picker popup opened (`desktop-datepicker-open.png`), followed by switching to `2026-10-30`
- Mobile (`390x844`) responsive full-page menu layout (`mobile-menus.png`)

`2026-10-29` (`2026-W44`) is used so the calendar popup never renders a moving OS "today"
highlight box and every branch of `site/src/App.jsx` (daily + weekly, daily only,
weekly only, empty with and without details) is covered.

Run visual regression checks locally inside the exact same pinned Playwright Docker
image used by CI:

```bash
cd site
npm run test:visual:docker
```

When intentionally changing the UI, update the reference PNGs in
`site/tests/visual/__screenshots__/` either locally in Docker or via the manual
**Update UI visual snapshots** (`.github/workflows/update-ui-snapshots.yaml`)
GitHub Actions workflow (`workflow_dispatch`):

```bash
cd site
npm run test:visual:update:docker
```

`.github/workflows/ui-visual-tests.yaml` automatically runs on every push/PR touching
`site/**` (including Dependabot dependency PRs targeting `develop`). On mismatch,
download the `ui-visual-diff-report` workflow artifact to inspect the HTML report and
`*-expected.png` / `*-actual.png` / `*-diff.png` images. Keep `@playwright/test` in
`site/package.json` pinned to the exact same version as the `mcr.microsoft.com/playwright`
tag in `site/scripts/run-visual-docker.sh`, `.github/workflows/ui-visual-tests.yaml`, and
`.github/workflows/update-ui-snapshots.yaml`.

