"""Unit tests for pipeline.config: schema validation and defaults merging."""

import unittest

from pipeline.config import (
    SUPPORTED_LOCATIONS,
    ConfigError,
    load_all,
    load_location,
    validate,
)


def minimal_raw(**overrides):
    raw = {
        "name": "Test Location",
        "website": {"url": "https://example.com/menu"},
        "scrape": {
            "type": "scrapy",
            "spider": {"link_xpath": "//a/@href"},
        },
        "extract": {"type": "text"},
    }
    raw.update(overrides)
    return raw


class TestSchemaValidation(unittest.TestCase):
    def test_minimal_valid(self):
        validate(minimal_raw(), "test")

    def test_missing_name(self):
        raw = minimal_raw()
        del raw["name"]
        with self.assertRaisesRegex(ConfigError, "name"):
            validate(raw, "test")

    def test_missing_website_url(self):
        raw = minimal_raw(website={})
        with self.assertRaisesRegex(ConfigError, "url"):
            validate(raw, "test")

    def test_unknown_top_level_key(self):
        with self.assertRaisesRegex(ConfigError, "unknown key.*bogus"):
            validate(minimal_raw(bogus=1), "test")

    def test_unknown_nested_key(self):
        raw = minimal_raw()
        raw["extract"]["bogus"] = True
        with self.assertRaisesRegex(ConfigError, "unknown key.*bogus"):
            validate(raw, "test")

    def test_wrong_schema_version(self):
        with self.assertRaisesRegex(ConfigError, "schema_version"):
            validate(minimal_raw(schema_version=99), "test")

    def test_bad_scrape_type(self):
        raw = minimal_raw()
        raw["scrape"]["type"] = "selenium"
        with self.assertRaisesRegex(ConfigError, "scrape.type"):
            validate(raw, "test")

    def test_cloudflare_middleware_configuration(self):
        raw = minimal_raw(
            scrape={
                "type": "scrapy",
                "middleware": {
                    "cloudflare": {
                        "enabled": True,
                        "wait_until": "networkidle2",
                    }
                },
                "spider": {"link_xpath": "//a/@href"},
            }
        )
        validate(raw, "test")

    def test_zenrows_middleware_configuration(self):
        raw = minimal_raw(
            scrape={
                "type": "scrapy",
                "middleware": {
                    "zenrows": {"enabled": True, "mode": "auto", "js_render": True}
                },
                "spider": {"link_xpath": "//a/@href"},
            }
        )
        validate(raw, "test")

    def test_link_fingerprint_xpath_configuration(self):
        raw = minimal_raw(
            scrape={
                "type": "scrapy",
                "spider": {
                    "link_xpath": "//div[@class='menu']",
                    "inline": True,
                    "link_fingerprint_xpath": ".//span/text()",
                },
            }
        )
        validate(raw, "test")

    def test_link_fingerprint_xpath_requires_inline(self):
        raw = minimal_raw(
            scrape={
                "type": "scrapy",
                "spider": {
                    "link_xpath": "//a/@href",
                    "link_fingerprint_xpath": ".//span/text()",
                },
            }
        )
        with self.assertRaisesRegex(ConfigError, "link_fingerprint_xpath"):
            validate(raw, "test")

    def test_link_fingerprint_period_must_be_week_and_inline(self):
        for spider in (
            {"link_xpath": "//main", "inline": True, "link_fingerprint_period": "day"},
            {"link_xpath": "//a/@href", "link_fingerprint_period": "week"},
        ):
            with self.subTest(spider=spider):
                raw = minimal_raw(scrape={"type": "scrapy", "spider": spider})
                with self.assertRaisesRegex(ConfigError, "link_fingerprint_period"):
                    validate(raw, "test")

    def test_link_fingerprint_content_validation(self):
        valid = minimal_raw(
            scrape={
                "type": "scrapy",
                "spider": {
                    "link_xpath": "//main",
                    "inline": True,
                    "link_fingerprint_content": True,
                },
            }
        )
        validate(valid, "test")

        for spider, pattern in (
            (
                {"link_xpath": "//a/@href", "link_fingerprint_content": True},
                "inline",
            ),
            (
                {
                    "link_xpath": "//main",
                    "inline": True,
                    "link_fingerprint_content": True,
                    "link_fingerprint_period": "week",
                },
                "link_fingerprint_period",
            ),
            (
                {
                    "link_xpath": "//main",
                    "inline": True,
                    "link_fingerprint_content": "yes",
                },
                "link_fingerprint_content",
            ),
        ):
            with self.subTest(spider=spider):
                raw = minimal_raw(scrape={"type": "scrapy", "spider": spider})
                with self.assertRaisesRegex(ConfigError, pattern):
                    validate(raw, "test")

    def test_publish_carry_forward_must_be_bool(self):
        validate(minimal_raw(publish={"carry_forward": True}), "test")
        validate(minimal_raw(publish={"carry_forward": False}), "test")
        with self.assertRaisesRegex(ConfigError, "carry_forward"):
            validate(minimal_raw(publish={"carry_forward": "yes"}), "test")

    def test_zenrows_middleware_rejects_unknown_mode(self):
        raw = minimal_raw(
            scrape={
                "type": "scrapy",
                "middleware": {"zenrows": {"mode": "manual"}},
                "spider": {"link_xpath": "//a/@href"},
            }
        )
        with self.assertRaisesRegex(ConfigError, "mode"):
            validate(raw, "test")

    def test_cloudflare_middleware_rejects_unknown_wait_condition(self):
        raw = minimal_raw(
            scrape={
                "type": "scrapy",
                "middleware": {"cloudflare": {"wait_until": "never"}},
                "spider": {"link_xpath": "//a/@href"},
            }
        )
        with self.assertRaisesRegex(ConfigError, "wait_until"):
            validate(raw, "test")

    def test_scrapy_requires_link_xpath(self):
        raw = minimal_raw()
        raw["scrape"]["spider"] = {}
        with self.assertRaisesRegex(ConfigError, "link_xpath"):
            validate(raw, "test")

    def test_bad_extract_type(self):
        with self.assertRaisesRegex(ConfigError, "extract.type"):
            validate(minimal_raw(extract={"type": "magic"}), "test")

    def test_bad_provider(self):
        raw = minimal_raw(extract={"type": "text", "model": {"provider": "acme"}})
        with self.assertRaisesRegex(ConfigError, "provider"):
            validate(raw, "test")

    def test_bad_ttl(self):
        with self.assertRaisesRegex(ConfigError, "ttl_weeks"):
            validate(minimal_raw(publish={"ttl_weeks": 0}), "test")

    def test_unknown_preparer(self):
        with self.assertRaisesRegex(ConfigError, "unknown preparer"):
            validate(minimal_raw(prepare=[{"frobnicate": {}}]), "test")

    def test_format_variant_requires_name(self):
        with self.assertRaisesRegex(ConfigError, "name"):
            validate(minimal_raw(formats=[{"scrape": {"type": "static"}}]), "test")

    def test_format_variant_duplicate_name(self):
        variants = [{"name": "a"}, {"name": "a"}]
        with self.assertRaisesRegex(ConfigError, "duplicate"):
            validate(minimal_raw(formats=variants), "test")

    def test_format_variant_valid(self):
        variants = [{
            "name": "pdf",
            "scrape": {"type": "scrapy", "spider": {"link_xpath": "//a/@href"}},
            "extract": {"type": "vision"},
        }]
        validate(minimal_raw(formats=variants), "test")


class TestLoadLocations(unittest.TestCase):
    def test_all_ten_locations_validate(self):
        cfgs = load_all()
        self.assertEqual(set(cfgs), set(SUPPORTED_LOCATIONS))
        self.assertEqual(len(cfgs), 10)

    def test_unknown_location(self):
        with self.assertRaisesRegex(ConfigError, "unknown location"):
            load_location("milchbarpinguin")

    def test_defaults_applied(self):
        cfg = load_location("augustiner")
        extract = cfg.default_variant["extract"]
        self.assertTrue(extract["add_current_weekdays"])
        self.assertEqual(extract["max_tokens"], 5000)
        self.assertEqual(
            extract["model"]["text_model"], "azure/gpt-6-luna@swedencentral"
        )
        self.assertEqual(
            extract["model"]["vision_model"], "azure/gpt-6-luna@swedencentral"
        )
        self.assertFalse(extract["add_current_date"])

    def test_all_locations_and_variants_use_gpt6_luna(self):
        expected = "azure/gpt-6-luna@swedencentral"
        for loc in SUPPORTED_LOCATIONS:
            cfg = load_location(loc)
            for variant in cfg.variants:
                model = variant["extract"]["model"]
                self.assertEqual(model["provider"], "openai", loc)
                self.assertEqual(model["text_model"], expected, loc)
                self.assertEqual(model["vision_model"], expected, loc)

    def test_ttl_default_eight_weeks(self):
        for loc in SUPPORTED_LOCATIONS:
            self.assertEqual(load_location(loc).ttl_weeks(), 8, loc)

    def test_lecasino_uses_zenrows_fetch(self):
        cfg = load_location("lecasino")
        self.assertEqual(
            cfg.default_variant["scrape"]["middleware"]["zenrows"]["mode"],
            "auto",
        )

    def test_lecasino_has_pdf_fallback_variant(self):
        cfg = load_location("lecasino")
        self.assertEqual(cfg.variant_names(), ["default", "pdf"])
        pdf = cfg.variants[1]
        self.assertEqual(pdf["extract"]["type"], "vision")
        self.assertEqual(
            [next(iter(s)) for s in pdf["prepare"]], ["pdfseparate", "pdftoppm"]
        )

    def test_variant_inherits_defaults(self):
        cfg = load_location("lecasino")
        pdf = cfg.variants[1]
        self.assertEqual(pdf["publish"]["ttl_weeks"], 8)
        self.assertEqual(pdf["publish"]["week_key_from"], "first_date")


class TestEffectiveConfigEquivalence(unittest.TestCase):
    """The rendered effective config must equal today's config.py +
    prompt_overrides + workflow shell behavior (phase 1 gate)."""

    def test_augustiner(self):
        cfg = load_location("augustiner").default_variant
        self.assertEqual(
            cfg["extract"]["prompt_prefix"],
            "The input only includes day offers and no week offers! The input is:\n",
        )
        self.assertFalse(cfg["extract"]["add_current_date"])
        self.assertEqual(
            cfg["scrape"]["spider"]["link_xpath"],
            '//a[contains(@href,"pdf") and contains(@href,"Mittag")]/@href',
        )
        self.assertTrue(cfg["scrape"]["middleware"]["cloudflare"]["enabled"])
        self.assertEqual(
            cfg["scrape"]["middleware"]["cloudflare"]["wait_until"],
            "networkidle2",
        )
        self.assertEqual([next(iter(s)) for s in cfg["prepare"]], ["pdftotext"])

    def test_galeria(self):
        cfg = load_location("galeria").default_variant
        model = cfg["extract"]["model"]
        self.assertEqual(model["provider"], "openai")
        self.assertEqual(
            model["vision_model"], "azure/gpt-6-luna@swedencentral"
        )
        self.assertEqual(cfg["extract"]["max_tokens"], 2000)
        self.assertEqual(cfg["scrape"]["type"], "static")
        self.assertEqual(
            cfg["scrape"]["url"],
            "https://galeria-restaurant.de/wp-content/uploads/wochenkarte_lunchdeal.pdf",
        )
        pdftoppm = cfg["prepare"][0]["pdftoppm"]
        self.assertEqual(pdftoppm["resolution"], 100)
        self.assertEqual(pdftoppm["format"], "jpeg")
        # Regression guard: the galeria menu image is a table with one column
        # per week and one meal per weekday row.  The vision prompt must tell
        # the model to expand each column into one date key per weekday;
        # otherwise the whole week's meals collapse onto the week's Monday
        # (seen in data/galeria/2026-W42.json).
        prompt = cfg["extract"]["prompt"]
        self.assertIn("one meal per weekday row", prompt)
        self.assertIn("Never put a whole week", prompt)

    def test_ratskeller(self):
        cfg = load_location("ratskeller").default_variant
        self.assertEqual(cfg["extract"]["model"]["provider"], "openai")
        self.assertEqual(
            cfg["extract"]["model"]["vision_model"],
            "azure/gpt-6-luna@swedencentral",
        )
        self.assertFalse(cfg["extract"]["add_current_date"])
        self.assertEqual(
            [next(iter(s)) for s in cfg["prepare"]], ["pdfseparate", "pdftoppm"]
        )
        self.assertEqual(cfg["extract"]["input_file"], "image.png")

    def test_lapiazza(self):
        cfg = load_location("lapiazza")
        variant = cfg.default_variant
        self.assertEqual(variant["scrape"]["type"], "scrapy")
        spider = variant["scrape"]["spider"]
        self.assertIn('section[@id="lunch_content"]', spider["link_xpath"])
        self.assertIn("mittagskarte.pdf", spider["link_xpath"])
        self.assertEqual(spider["count"], 1)
        self.assertEqual(variant["download"]["formats"], ["pdf"])
        self.assertEqual(variant["prepare"], [
            {"pdftoppm": {"resolution": 150, "format": "png", "singlefile": True}}
        ])
        self.assertEqual(variant["extract"]["type"], "vision")
        self.assertEqual(variant["extract"]["input_file"], "image.png")
        self.assertEqual(
            variant["extract"]["model"]["vision_model"],
            "azure/gpt-6-luna@swedencentral",
        )
        self.assertFalse(variant["extract"]["add_current_date"])
        self.assertEqual(variant["publish"]["week_key_from"], "week_key")
        self.assertEqual(cfg.schedule["cron"], "0 15 * * 0")

    def test_leos(self):
        cfg = load_location("leos").default_variant
        self.assertEqual(cfg["extract"]["type"], "vision")
        self.assertEqual(cfg["publish"]["week_key_from"], "current_week")
        self.assertEqual(cfg["prepare"], [])

    def test_maxenk(self):
        cfg = load_location("maxenk")
        variant = cfg.default_variant
        self.assertEqual(variant["scrape"]["type"], "scrapy")
        spider = variant["scrape"]["spider"]
        self.assertEqual(spider["allowed_domains"], ["max-enk.de", "www.max-enk.de"])
        self.assertIn("wp-block-file", spider["link_xpath"])
        self.assertIn(".pdf", spider["link_xpath"])
        self.assertNotIn("count", spider)
        self.assertEqual(variant["download"]["formats"], ["pdf"])
        self.assertEqual(variant["prepare"], [
            {"pdftoppm": {"resolution": 150, "format": "png", "singlefile": True}}
        ])
        self.assertEqual(variant["extract"]["type"], "vision")
        self.assertEqual(variant["extract"]["input_file"], "image.png")
        self.assertEqual(variant["extract"]["model"]["provider"], "openai")
        self.assertEqual(
            variant["extract"]["model"]["vision_model"],
            "azure/gpt-6-luna@swedencentral",
        )
        self.assertFalse(variant["extract"]["add_current_date"])
        self.assertEqual(variant["publish"]["week_key_from"], "week_key")
        self.assertEqual(cfg.schedule["cron"], "30 8 * * 1")

    def test_subway(self):
        cfg = load_location("subway")
        variant = cfg.default_variant
        spider = variant["scrape"]["spider"]
        self.assertTrue(variant["scrape"]["middleware"]["cloudflare"]["enabled"])
        self.assertEqual(spider["link_xpath"], "//main")
        self.assertTrue(spider["inline"])
        self.assertTrue(spider["link_fingerprint_content"])
        self.assertNotIn("link_fingerprint_period", spider)
        self.assertEqual(variant["prepare"], [{"reduce_to_text": {}}])
        self.assertEqual(variant["extract"]["type"], "text")
        self.assertTrue(variant["extract"]["add_current_date"])
        self.assertEqual(variant["publish"]["week_key_from"], "first_date")
        self.assertTrue(variant["publish"]["carry_forward"])
        self.assertTrue(cfg.carry_forward())
        self.assertEqual(cfg.schedule["cron"], "0 16 * * 0")

    def test_carry_forward_matches_details_json(self):
        import json

        for loc in SUPPORTED_LOCATIONS:
            with self.subTest(location=loc):
                cfg = load_location(loc)
                details_path = cfg.data_dir / "details.json"
                details = json.loads(details_path.read_text(encoding="utf-8"))
                self.assertEqual(
                    bool(details.get("carryForward", False)),
                    cfg.carry_forward(),
                )

    def test_moritzbastei(self):
        cfg = load_location("moritzbastei").default_variant
        self.assertTrue(cfg["extract"]["add_current_weekdays"])
        spider = cfg["scrape"]["spider"]
        self.assertEqual(spider["count"], 1)
        self.assertTrue(spider["clean_html"])

    def test_emilundmoritz(self):
        cfg = load_location("emilundmoritz").default_variant
        spider = cfg["scrape"]["spider"]
        self.assertEqual(spider["count"], 2)
        self.assertEqual(spider["select_index"], 1)
        self.assertTrue(spider["minify"])
        # The menu is re-published weekly on the constant homepage URL; the
        # fingerprint keeps discovery working after the first cycle.
        self.assertEqual(spider["inline"], True)
        self.assertEqual(spider["link_fingerprint_xpath"], ".//span/text()")

    def test_lecasino_default_is_html_follow(self):
        cfg = load_location("lecasino").default_variant
        self.assertTrue(cfg["scrape"]["spider"]["follow"])
        self.assertEqual(cfg["extract"]["input_file"], "chatgpt_user.txt")
        # This is a text variant: the prepared menu must be read as the model
        # input.  lecasino/prompt.txt is an old image prompt and must not
        # replace that file.
        self.assertNotIn("prompt_file", cfg["extract"])
        self.assertEqual(
            cfg["extract"]["prompt_prefix"],
            'The input only includes day offers and no week offers! Each day '
            'contains additional side dishes "Sättigungsbeilage" and '
            '"Gemüsebeilage" which you should not ignore and add each single '
            'of to the particular day. The input is:\n',
        )


if __name__ == "__main__":
    unittest.main()
