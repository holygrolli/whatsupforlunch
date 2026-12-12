import json
import shutil
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.config import load_location
from pipeline.stages.extract import extract
from pipeline.stages.publish import validate_menu_json, week_key_for


class TestMaxEnk(unittest.TestCase):
    def test_process_chatgpt(self):
        cfg = load_location("maxenk")
        variant = cfg.default_variant
        fixture = Path(__file__).resolve().parent / "image.png"

        with TemporaryDirectory() as tmp:
            shutil.copy2(fixture, Path(tmp) / variant["extract"]["input_file"])
            menu = extract(tmp, variant["extract"], cfg.prompts(), cfg.location_dir)

        print(json.dumps(menu, indent=2, ensure_ascii=False))
        validate_menu_json(menu)
        self.assertEqual(
            week_key_for(menu, variant["publish"]["week_key_from"]),
            "2026-W50",
        )
        self.assertEqual(set(menu.keys()), {"2026-W50"})
        meals = menu["2026-W50"]
        self.assertGreaterEqual(len(meals), 9)
        for meal in meals:
            self.assertIsInstance(meal.get("desc"), str)
            self.assertTrue(meal["desc"].strip())
            price = meal.get("price")
            self.assertIsInstance(price, (int, float))
            self.assertNotIsInstance(price, bool)
            self.assertGreater(price, 0)

        joined_desc = " ".join(meal["desc"].lower() for meal in meals)
        for expected in (
            "pulled pork",
            "zwiebelsuppe",
            "rinderroulade",
            "currywurst",
            "mascarpone",
        ):
            self.assertIn(expected, joined_desc)

        prices = {float(meal["price"]) for meal in meals}
        for expected_price in (15.0, 18.0, 7.0):
            self.assertIn(expected_price, prices)
