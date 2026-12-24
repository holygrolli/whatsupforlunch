import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const siteDir = path.resolve(__dirname, '..');
const repoRoot = path.resolve(siteDir, '..');
const dataDir = path.join(repoRoot, 'data');
const outFile = path.join(siteDir, 'tests', 'visual', 'fixtures', 'data.json');

const INCLUDED_KEYS = ['2026-10-29', '2026-10-30', '2026-W44'];

const locationDirs = fs
  .readdirSync(dataDir, { withFileTypes: true })
  .filter((entry) => entry.isDirectory())
  .map((entry) => entry.name)
  .sort();

const locations = locationDirs.map((loc) => {
  const locDir = path.join(dataDir, loc);
  const detailsPath = path.join(locDir, 'details.json');
  const details = JSON.parse(fs.readFileSync(detailsPath, 'utf8'));

  const offerFiles = fs
    .readdirSync(locDir)
    .filter((name) => /^2.*\.json$/.test(name))
    .sort();

  const mergedOffers = {};
  for (const file of offerFiles) {
    const raw = fs.readFileSync(path.join(locDir, file), 'utf8');
    if (!INCLUDED_KEYS.some((key) => raw.includes(key))) {
      continue;
    }
    const chunk = JSON.parse(raw);
    Object.assign(mergedOffers, chunk);
  }

  const offers = {};
  for (const key of INCLUDED_KEYS) {
    if (Object.prototype.hasOwnProperty.call(mergedOffers, key)) {
      offers[key] = mergedOffers[key];
    }
  }

  return {
    name: details.name,
    link: details.link,
    offers,
    details: details.details,
    ...(details.carryForward ? { carryForward: true } : {}),
  };
});

fs.mkdirSync(path.dirname(outFile), { recursive: true });
fs.writeFileSync(outFile, `${JSON.stringify({ locations }, null, 2)}\n`, 'utf8');

console.log(`Generated ${outFile} with ${locations.length} locations for keys: ${INCLUDED_KEYS.join(', ')}`);
