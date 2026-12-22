"""Recipe organizer phrases, label reading, and stored links."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from silva.commands.recipe_phrases import match_recipe_speech
from silva.commands.recipe_scan import parse_food_label
from silva.commands.recipe_store import Recipe, get_recipe, upsert_recipe


class SleepHearOnceTests(unittest.TestCase):
    def test_sleep_listen_stays_open(self):
        from silva.background_runner import stt_listen_timeout, wake_listen_timeout

        self.assertGreaterEqual(wake_listen_timeout(), stt_listen_timeout())
        self.assertGreater(wake_listen_timeout(), 2.0)

    def test_a_request_is_not_treated_as_waking_her(self):
        from silva.wake_context import command_without_waking, line_without_wake_word

        self.assertEqual(
            command_without_waking("look up how to make pancakes"),
            "look up how to make pancakes",
        )
        self.assertEqual(command_without_waking("wake up silva"), "")
        self.assertEqual(line_without_wake_word("look up how to make pancakes"), "look up how to make pancakes")
        self.assertEqual(line_without_wake_word("wake up silva"), "")


class RecipePhraseTests(unittest.TestCase):
    def test_view_item_scans_once(self):
        speech = match_recipe_speech("view the item")
        self.assertIsNotNone(speech)
        self.assertEqual(speech.action, "view_item")

    def test_look_up_this_recipe_has_no_extra_query(self):
        speech = match_recipe_speech("look up this recipe")
        self.assertIsNotNone(speech)
        self.assertEqual(speech.action, "lookup_recipe")
        self.assertEqual(speech.query, "")

    def test_named_lookup_keeps_the_food(self):
        speech = match_recipe_speech("look up banana bread recipe")
        self.assertEqual(speech.action, "lookup_recipe")
        self.assertEqual(speech.query, "banana bread")

    def test_reload_silva_is_not_a_recipe(self):
        self.assertIsNone(match_recipe_speech("reload silva"))

    def test_how_to_make_keeps_only_the_food(self):
        speech = match_recipe_speech("look up how to make pancakes")
        self.assertEqual(speech.action, "lookup_recipe")
        self.assertEqual(speech.query, "pancakes")

    def test_a_cut_off_how_to_is_not_saved_as_a_recipe(self):
        from silva.stt import _needs_more_speech

        from silva.stt import join_unfinished

        self.assertIsNone(match_recipe_speech("look up how to"))
        self.assertIsNone(match_recipe_speech("look up how to make"))
        self.assertTrue(_needs_more_speech("look up"))
        self.assertTrue(_needs_more_speech("look up how to"))
        self.assertTrue(_needs_more_speech("look up how to make"))
        self.assertFalse(_needs_more_speech("look up how to make banana bread"))
        ready, pending, pending_at = join_unfinished("", 0, "look up", 100)
        self.assertEqual(ready, "")
        self.assertEqual(pending, "look up")
        ready, pending, _pending_at = join_unfinished(pending, pending_at, "how to make banana bread", 104)
        self.assertEqual(ready, "look up how to make banana bread")
        self.assertEqual(pending, "")
        speech = match_recipe_speech(ready)
        self.assertEqual(speech.query, "banana bread")
        ready, pending, _pending_at = join_unfinished("look up", 100, "what time is it", 106)
        self.assertEqual(ready, "what time is it")
        self.assertEqual(pending, "")
        speech = match_recipe_speech("open the recipe open the")
        self.assertIsNotNone(speech)
        self.assertEqual(speech.action, "open_organizer")

    def test_cut_off_organizer_stays_the_organizer(self):
        speech = match_recipe_speech("open recipe organ")
        self.assertEqual(speech.action, "open_organizer")
        self.assertEqual(speech.heard, "open recipe organ")

    def test_a_cut_off_word_does_not_become_a_system_command(self):
        from silva.commands.recipe_phrases import complete_safe_recipe_phrase

        self.assertEqual(complete_safe_recipe_phrase("organ"), "")
        self.assertEqual(complete_safe_recipe_phrase("reload sil"), "")
        self.assertEqual(complete_safe_recipe_phrase("update sil"), "")
        self.assertIsNone(match_recipe_speech("delete the system"))


class RecipeQueueTests(unittest.TestCase):
    def test_asleep_result_is_held_then_cleared(self):
        from silva.commands.recipe_queue import drop_held, enqueue, held_id, hold, quiet

        class Asleep:
            _asleep = True
            _entering_sleep = False

        class Awake:
            _asleep = False
            _entering_sleep = True

        self.assertTrue(quiet(Asleep()))
        self.assertTrue(quiet(Awake()))
        hold("pancakes", "recipe-1")
        self.assertEqual(held_id("pancakes"), "recipe-1")
        drop_held("pancakes")
        self.assertEqual(held_id("pancakes"), "")
        done: list[str] = []
        enqueue("soup", lambda: done.append("soup"))
        from silva.commands import recipe_queue

        worker = recipe_queue._worker
        if worker is not None:
            worker.join(timeout=2)
        self.assertEqual(done, ["soup"])
        self.assertEqual(len(recipe_queue._jobs), 0)
        self.assertEqual(recipe_queue._pending, set())

    def test_denial_opens_retype_and_does_not_keep_the_guess(self):
        from silva.commands.recipe_phrases import take_recipe_guess_denial

        class Assistant:
            _recipe_guess = "open recipe organ"

            def say(self, text, interruptible=False):
                self.said = text

        assistant = Assistant()
        with patch("silva.conversation.speech_correction.open_type_box") as box:
            taken = take_recipe_guess_denial(assistant, "no I did not say that")
        self.assertTrue(taken)
        self.assertIsNone(assistant._recipe_guess)
        box.assert_called_once()


class RecipeLabelTests(unittest.TestCase):
    def test_label_name_and_health_numbers(self):
        text = """
        Campbell's Chicken Noodle
        Nutrition Facts
        Serving size 1 cup (245g)
        Calories 120
        Total Fat 3.5g
        Sodium 680mg
        Total Carbohydrate 14g
        Protein 5g
        """
        parsed = parse_food_label(text)
        self.assertEqual(parsed["name"], "Campbell's Chicken Noodle")
        self.assertEqual(parsed["label_health"]["calories"], "120")
        self.assertEqual(parsed["label_health"]["fat"], "3.5g")
        self.assertEqual(parsed["label_health"]["sodium"], "680mg")
        self.assertIn("1 cup", parsed["label_health"]["serving"])

    def test_a_package_sheet_keeps_the_name_calories_and_sauce(self):
        text = """
        CHICKEN STRIPS
        -100%
        129 PROTEIN PER SERVING
        GLAZED IN A HONEY BBO SAUCE
        FULLY COOKED READY TO HEAT
        Nutrit on Facts 190
        """
        parsed = parse_food_label(text)
        self.assertEqual(parsed["name"], "Chicken Strips")
        smashed = parse_food_label("C8ÄEKSTRlPS\nNutrit on Facts 190\n")
        self.assertEqual(smashed["name"], "Chicken Strips")
        self.assertEqual(parsed["label_health"]["calories"], "190")
        self.assertEqual(parsed["label_health"]["protein"], "12g")
        self.assertNotIn("-100%", parsed["label_text"])
        from silva.commands.recipe_lookup import sauce_name
        from silva.commands.recipe_panels import meal_kind_from_text

        self.assertEqual(sauce_name(parsed["name"], parsed["label_text"]), "honey bbq sauce")
        self.assertEqual(meal_kind_from_text(parsed["label_text"]), "frozen meal")
        sheet = parse_food_label("Preparation\ncHlCKEN STRIPS FLAVORED\nCHICKEN STRIPS")
        self.assertEqual(sheet["name"], "Chicken Strips")
        self.assertEqual(parse_food_label("Preparation")["name"], "")

    def test_a_different_dish_does_not_replace_the_package(self):
        from silva.commands.recipe_lookup import lookup_recipe_web

        dumplings = (
            "Chicken and dumplings is a Southern dish that consists of chicken boiled in water, "
            "with the broth used to cook dumplings."
        )

        def article(query):
            return "Chicken and dumplings", dumplings

        with patch("silva.commands.recipe_lookup.search_snippets", return_value=[]), patch(
            "silva.commands.knowledge_skim._wiki_article", side_effect=article
        ):
            found = lookup_recipe_web("Chicken Strips", label_text="GLAZED IN A HONEY BBQ SAUCE")
        self.assertIsNotNone(found)
        self.assertNotIn("dumplings", found["from_scratch"].lower())
        self.assertIn("Cut the chicken into strips", found["from_scratch"])


class RecipeStoreTests(unittest.TestCase):
    def test_saved_card_keeps_label_and_clickable_links(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            with patch("silva.commands.recipe_store.RECIPE_DIR", base), patch(
                "silva.commands.recipe_store.INDEX_FILE", base / "index.json"
            ), patch("silva.commands.recipe_store.IMAGE_DIR", base / "images"):
                recipe = Recipe(
                    id="abc12345",
                    name="Chicken Noodle Soup",
                    what_it_is="Chicken Noodle Soup",
                    label_health={"calories": "120", "sodium": "680mg"},
                    health_source="label",
                    from_scratch="Simmer chicken, noodles, and vegetables.",
                    sources=[
                        {"label": "Buy noodles", "url": "https://example.com/noodles", "kind": "buy"},
                        {"label": "From scratch", "url": "https://example.com/recipe", "kind": "recipe"},
                    ],
                )
                upsert_recipe(recipe)
                loaded = get_recipe("abc12345")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.label_health["calories"], "120")
        self.assertEqual(loaded.health_source, "label")
        self.assertEqual(loaded.sources[0]["url"], "https://example.com/noodles")
        self.assertEqual(loaded.sources[0]["kind"], "buy")


class RecipePictureTests(unittest.TestCase):
    def test_a_copied_picture_survives_when_the_original_is_gone(self):
        from PIL import Image

        from silva.commands.recipe_scan import copy_picture_files

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "label.png"
            Image.new("RGB", (20, 10), "white").save(source)
            kept = copy_picture_files([str(source)])
            source.unlink()
        self.assertEqual(len(kept), 1)
        self.assertTrue(Path(kept[0]).is_file())
        Path(kept[0]).unlink(missing_ok=True)

    def test_a_camera_photo_is_shrunk_before_the_label_reader(self):
        from PIL import Image

        from silva.commands.recipe_scan import _reading_copy

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "big.jpg"
            Image.new("RGB", (2400, 1800), "white").save(source, quality=80)
            copy = _reading_copy(source)
            with Image.open(copy) as image:
                self.assertLessEqual(max(image.size), 1600)
            if copy != source:
                copy.unlink(missing_ok=True)

    def test_the_picture_is_stored_when_the_lookup_stalls(self):
        from PIL import Image

        from silva.commands.recipe_handler import ingest_dropped_images
        from silva.commands.recipe_store import get_recipe_by_name

        label = "Campbell's Chicken Noodle\nNutrition Facts\nCalories 120\n"
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            photo = base / "label.png"
            Image.new("RGB", (30, 20), "white").save(photo)
            with patch("silva.commands.recipe_store.RECIPE_DIR", base), patch(
                "silva.commands.recipe_store.INDEX_FILE", base / "index.json"
            ), patch("silva.commands.recipe_store.IMAGE_DIR", base / "images"), patch(
                "silva.commands.recipe_scan.read_image_text", return_value=label
            ), patch("silva.commands.recipe_handler._say_live"), patch(
                "silva.commands.recipe_handler._remember_item"
            ), patch(
                "silva.commands.recipe_handler._store_from_lookup",
                side_effect=RuntimeError("lookup stalled"),
            ):
                saved = ingest_dropped_images([str(photo)])
                loaded = get_recipe_by_name("Campbell's Chicken Noodle")
        self.assertIsNotNone(saved)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.label_health["calories"], "120")
        self.assertTrue(loaded.image_paths)


class RecipePanelTests(unittest.TestCase):
    def test_a_sheet_of_photos_keeps_the_package_front_first(self):
        import numpy as np
        from PIL import Image

        from silva.commands.recipe_panels import split_pictures

        with tempfile.TemporaryDirectory() as folder:
            sheet = Image.new("RGB", (420, 220), "white")
            noise = np.random.default_rng(2).integers(0, 255, (160, 150, 3), dtype=np.uint8)
            sheet.paste(Image.fromarray(noise, "RGB"), (16, 30))
            label = Image.new("RGB", (150, 160), (210, 210, 210))
            sheet.paste(label, (240, 30))
            path = Path(folder) / "sheet.png"
            sheet.save(path)
            parts = split_pictures(str(path))
        self.assertGreaterEqual(len(parts), 2)
        self.assertEqual(parts[0][1], "front")
        self.assertIn("label", [role for _path, role in parts])
        for saved, _role in parts:
            Path(saved).unlink(missing_ok=True)

    def test_one_photo_stays_one_photo(self):
        import numpy as np
        from PIL import Image

        from silva.commands.recipe_panels import split_pictures

        with tempfile.TemporaryDirectory() as folder:
            photo = Image.fromarray(np.random.default_rng(1).integers(0, 255, (80, 80, 3), dtype=np.uint8), "RGB")
            path = Path(folder) / "one.png"
            photo.save(path)
            parts = split_pictures(str(path))
        self.assertEqual(parts, [(str(path), "front")])

    def test_meal_kinds(self):
        from silva.commands.recipe_panels import meal_kind_from_text

        self.assertEqual(
            meal_kind_from_text("Fully cooked chicken strips. Ready to heat and eat. Nutrition Facts."),
            "frozen meal",
        )
        self.assertEqual(meal_kind_from_text("Homemade soup from scratch. Simmer the noodles."), "home cooked")
        self.assertEqual(meal_kind_from_text("A do it yourself meal kit."), "diy")

    def test_the_package_sheet_from_downloads_splits(self):
        from silva.commands.recipe_panels import split_pictures

        sheet = Path(
            r"C:\Users\klevo\.grok\agent-host-daemon\projects\C-Users-klevo-OneDrive-Desktop-silva\assets\86aa5fc9e674ff36b103635bbf1ad627-95f6fa26-977e-4188-b0d7-493fc89cc9d4.png"
        )
        if not sheet.is_file():
            self.skipTest("sample package sheet is not on this machine")
        parts = split_pictures(str(sheet))
        self.assertGreaterEqual(len(parts), 8)
        self.assertEqual(parts[0][1], "front")
        for saved, _role in parts:
            Path(saved).unlink(missing_ok=True)


class KnowledgeLibraryTests(unittest.TestCase):
    def test_a_filed_item_is_in_the_library_memory_and_logs(self):
        from PIL import Image

        from silva.commands.knowledge_library import file_item, lookup_library
        from silva.commands.recipe_store import Recipe
        from silva.conversation.memory_knowledge import relevant_memories

        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            photo = base / "front.png"
            Image.new("RGB", (24, 24), "red").save(photo)
            recipe = Recipe(
                id="item1234",
                name="Tyson Chicken Strips",
                what_it_is="Tyson Chicken Strips",
                meal_kind="frozen meal",
                label_text="Fully cooked. Ready to heat.",
                label_health={"calories": "190", "protein": "12g"},
                image_paths=[str(photo)],
                picture_roles=["front"],
            )
            with patch("silva.commands.knowledge_library.LIBRARY_DIR", base / "library"), patch(
                "silva.commands.knowledge_library.INDEX_FILE", base / "library" / "index.json"
            ), patch("silva.commands.knowledge_store.save_knowledge") as saved, patch(
                "silva.conversation.memory_knowledge.STORE_FILE", base / "memory.json"
            ), patch("silva.logger.log_info"):
                card = file_item(recipe, user_id="kevin")
                found = lookup_library("tyson chicken strips")
                memories = relevant_memories("kevin", "tyson chicken strips")
                self.assertEqual(card["meal_kind"], "frozen meal")
                self.assertTrue(Path(card["pictures"][0]).is_file())
                self.assertEqual(found["name"], "Tyson Chicken Strips")
                self.assertTrue(found["pictures"])
                saved.assert_called_once()
                self.assertTrue(any("frozen meal" in line for line in memories))
                self.assertTrue((base / "memory.json").is_file())


class RecipeCardTests(unittest.TestCase):
    def test_from_scratch_card_includes_the_sauce_and_both_layouts(self):
        from silva.commands.recipe_lookup import classic_card, sauce_name, site_card

        self.assertEqual(sauce_name("Honey BBQ Chicken Strips", "glazed in a honey bbq sauce"), "honey bbq sauce")
        dish = {
            "ingredients": [{"name": "chicken breast", "amount": 1, "unit": "pound"}],
            "steps": ["Cut the chicken into strips."],
        }
        sauce = {
            "ingredients": [{"name": "honey", "amount": 0.5, "unit": "cup"}],
            "steps": ["Stir the honey and barbecue sauce until smooth."],
        }
        classic = classic_card("Honey BBQ Chicken Strips", dish, "honey bbq sauce", sauce, "")
        site = site_card("Honey BBQ Chicken Strips", dish, "honey bbq sauce", sauce, "")
        self.assertIn("HONEY BBQ SAUCE", classic.upper())
        self.assertIn("1. Stir the honey and barbecue sauce until smooth.", classic)
        self.assertIn("Sauce", site)
        self.assertIn("1. Stir the honey and barbecue sauce until smooth.", site)
        self.assertIn("2. Cut the chicken into strips.", site)

    def test_a_small_picture_is_split_into_zoomed_pieces(self):
        from PIL import Image

        from silva.commands.recipe_scan import _needs_zoom, _zoom_crops

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tiny.png"
            Image.new("RGB", (80, 48), "white").save(path)
            self.assertTrue(_needs_zoom(path, "100"))
            crops = _zoom_crops(path)
        self.assertGreaterEqual(len(crops), 3)
        for crop in crops:
            self.assertTrue(crop.is_file())
            crop.unlink(missing_ok=True)

    def test_an_internet_skim_fills_the_card_when_search_is_empty(self):
        from silva.commands.recipe_lookup import lookup_recipe_web

        def article(query):
            if "sauce" in query:
                return "Honey barbecue sauce", "1. Stir the honey and barbecue sauce. 2. Warm it until smooth."
            return "Chicken strips", "Calories 190. Protein 12 g. 1. Cut the chicken into strips. 2. Bake until cooked."

        with patch("silva.commands.recipe_lookup.search_snippets", return_value=[]), patch(
            "silva.commands.knowledge_skim._wiki_article", side_effect=article
        ):
            found = lookup_recipe_web("Chicken Strips", label_text="GLAZED IN A HONEY BBQ SAUCE")
        self.assertIsNotNone(found)
        self.assertIn("Cut the chicken into strips", found["from_scratch"])
        self.assertEqual(found["label_health"].get("calories"), "190")

    def test_chicken_strips_card_is_written_when_the_search_is_empty(self):
        from silva.commands.recipe_lookup import lookup_recipe_web

        with patch("silva.commands.recipe_lookup.search_snippets", return_value=[]), patch(
            "silva.commands.knowledge_skim._wiki_article", return_value=("", "")
        ):
            found = lookup_recipe_web(
                "Chicken Strips",
                label_text="GLAZED IN A HONEY BBQ SAUCE\nFULLY COOKED READY TO HEAT",
            )
        self.assertIsNotNone(found)
        self.assertIn("Cut the chicken into strips.", found["from_scratch"])
        self.assertIn("Honey Bbq Sauce", found["from_scratch"])
        self.assertIn("Sauce", found["instructions"])
        self.assertIn("1. Stir the honey", found["instructions"])


class RecipeLookupTests(unittest.TestCase):
    def test_lookup_keeps_where_to_get_it(self):
        from silva.commands.recipe_lookup import lookup_recipe_web

        def hits(query, max_results=5):
            if "where to buy" in query:
                return [{"title": "Store", "snippet": "Buy the soup here.", "url": "https://shop.example/soup"}]
            return [
                {
                    "title": "Chicken Noodle Soup",
                    "snippet": "Simmer 2 cups broth and 1 cup noodles.",
                    "url": "https://recipes.example/soup",
                }
            ]

        with patch("silva.commands.recipe_lookup.search_snippets", side_effect=hits), patch(
            "silva.commands.recipe_lookup._image_url", return_value=""
        ):
            found = lookup_recipe_web("chicken noodle soup")
        self.assertIsNotNone(found)
        kinds = {item["kind"] for item in found["sources"]}
        self.assertIn("buy", kinds)
        self.assertIn("recipe", kinds)
        self.assertIn("noodles", found["from_scratch"])


class QuietRecipeSaveTests(unittest.TestCase):
    def test_a_dropped_picture_is_saved_and_refreshed_without_speech(self):
        from PIL import Image

        from silva.commands.recipe_handler import ingest_dropped_images
        from silva.commands.recipe_store import get_recipe_by_name

        said: list[str] = []

        class _Assistant:
            def say(self, text, interruptible=True):
                said.append(text)

        label = "CHICKEN STRIPS\nGLAZED IN A HONEY BBQ SAUCE\nCalories 190\nProtein 12g\n"
        card = {
            "name": "Chicken Strips",
            "ingredients": [{"name": "chicken breast", "amount": 1, "unit": "pound"}],
            "instructions": "1. Cut the chicken into strips.",
            "from_scratch": "Cut the chicken into strips.",
            "sources": [],
        }
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            photo = base / "label.png"
            Image.new("RGB", (40, 20), "white").save(photo)
            with patch("silva.commands.recipe_store.RECIPE_DIR", base), patch(
                "silva.commands.recipe_store.INDEX_FILE", base / "index.json"
            ), patch("silva.commands.recipe_store.IMAGE_DIR", base / "images"), patch(
                "silva.commands.recipe_scan.read_image_text", return_value=label
            ), patch("silva.commands.recipe_scan.zoom_text", return_value=label), patch(
                "silva.commands.recipe_handler._remember_item"
            ), patch(
                "silva.conversation.talking_head._registered_assistant", return_value=_Assistant()
            ), patch(
                "silva.commands.recipe_lookup.lookup_recipe_web", return_value=card
            ):
                saved = ingest_dropped_images([str(photo)])
                loaded = get_recipe_by_name("Chicken Strips")
        self.assertEqual(said, [])
        self.assertIsNotNone(saved)
        self.assertIsNotNone(loaded)
        self.assertIn("chicken breast", [item.name for item in loaded.ingredients])


class RecipeFilingTests(unittest.TestCase):
    def test_banana_bread_is_its_own_card_with_a_picture_and_pumpkin_pie_is_fall(self):
        from silva.commands.recipe_handler import _recipe_from_parts
        from silva.commands.recipe_panels import classify_food, organizer_level
        from silva.commands.recipe_store import get_recipe_by_name, upsert_recipe

        self.assertEqual(classify_food("Banana bread", "Mix and bake the loaf."), ("Baked", ""))
        self.assertEqual(classify_food("Pumpkin pie", "A fall dessert."), ("Baked", "Fall"))
        self.assertEqual(classify_food("Chicken Strips", "Fully cooked. Keep frozen."), ("Freezer food", ""))
        self.assertEqual(classify_food("Ice cream", "Keep in the freezer."), ("Freezer food", "Summer"))

        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            picture = base / "banana.jpg"
            picture.write_bytes(b"\xff\xd8\xff" + b"banana-photo")
            with patch("silva.commands.recipe_store.RECIPE_DIR", base), patch(
                "silva.commands.recipe_store.INDEX_FILE", base / "index.json"
            ), patch("silva.commands.recipe_store.IMAGE_DIR", base / "images"), patch(
                "silva.commands.recipe_lookup.finished_picture",
                return_value="https://example.test/banana.jpg",
            ), patch(
                "silva.commands.recipe_lookup.download_reference_image",
                return_value=str(picture),
            ):
                strips = _recipe_from_parts(
                    name="Chicken Strips",
                    result={"name": "Chicken Strips", "from_scratch": "Fully cooked. Keep frozen."},
                    image_paths=[],
                    label_text="FULLY COOKED KEEP FROZEN",
                    label_health={},
                    health_source="",
                )
                bread = _recipe_from_parts(
                    name="Banana bread",
                    result={
                        "name": "Banana bread",
                        "from_scratch": "Mix and bake the loaf.",
                        "instructions": "1. Mix the batter.\n2. Bake the loaf.",
                        "ingredients": [{"name": "banana", "amount": 3, "unit": ""}],
                    },
                    image_paths=[],
                    label_text="",
                    label_health={},
                    health_source="",
                )
                upsert_recipe(strips)
                upsert_recipe(bread)
                loaded = get_recipe_by_name("Banana bread")
                other = get_recipe_by_name("Chicken Strips")
            self.assertIsNotNone(loaded)
            self.assertIsNotNone(other)
            self.assertNotEqual(loaded.id, other.id)
            self.assertEqual(loaded.category, "Baked")
            self.assertEqual(loaded.season, "")
            self.assertTrue(loaded.reference_image)
            self.assertIn(loaded.reference_image, loaded.image_paths)
            rows = [
                {"name": "Chicken Strips", "category": "Frozen meal", "season": ""},
                {"name": "Banana bread", "category": "Baked", "season": ""},
                {"name": "Pumpkin pie", "category": "Baked", "season": "Fall"},
            ]
        self.assertEqual([item["name"] for item in organizer_level(rows)], ["Fall", "Baked", "Freezer food"])
        self.assertEqual([item["name"] for item in organizer_level(rows, ["Fall"])], ["Back", "Baked"])
        self.assertEqual(
            [item["name"] for item in organizer_level(rows, ["Fall", "Baked"])],
            ["Back", "Pumpkin pie"],
        )
        baked = [item["name"] for item in organizer_level(rows, ["Baked"]) if item["kind"] == "recipe"]
        self.assertEqual(baked, ["Banana bread"])
        frozen = [item["name"] for item in organizer_level(rows, ["Freezer food"]) if item["kind"] == "recipe"]
        self.assertEqual(frozen, ["Chicken Strips"])


class RecipeAuditTests(unittest.TestCase):
    def test_audit_files_a_card_and_rejects_a_different_dish(self):
        from silva.commands.recipe_audit import audit_next
        from silva.commands.recipe_store import get_recipe_by_name, upsert_recipe
        import silva.commands.recipe_audit as audit

        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            bread = Recipe(
                id="bread1234",
                name="Banana bread",
                from_scratch="Mix and bake the loaf.",
                reference_image=str(base / "bread.jpg"),
                category="",
                season="",
            )
            strips = Recipe(
                id="strips1234",
                name="Chicken Strips",
                from_scratch="",
                label_text="FULLY COOKED KEEP FROZEN",
                category="",
                season="",
            )
            with patch("silva.commands.recipe_store.RECIPE_DIR", base), patch(
                "silva.commands.recipe_store.INDEX_FILE", base / "index.json"
            ), patch("silva.commands.recipe_store.IMAGE_DIR", base / "images"), patch(
                "silva.commands.knowledge_library.file_item"
            ), patch(
                "silva.commands.recipe_lookup.lookup_recipe_web",
                return_value={
                    "name": "Chicken and dumplings",
                    "from_scratch": "Boil the dumplings in the broth.",
                },
            ) as lookup, patch(
                "silva.commands.recipe_lookup.finished_picture",
                return_value="",
            ):
                upsert_recipe(bread)
                upsert_recipe(strips)
                audit._cursor = 0
                self.assertTrue(audit_next())
                lookup.assert_not_called()
                loaded = get_recipe_by_name("Banana bread")
                self.assertEqual(loaded.category, "Baked")
                audit._cursor = 0
                self.assertTrue(audit_next())
                strips_loaded = get_recipe_by_name("Chicken Strips")
        self.assertEqual(strips_loaded.name, "Chicken Strips")
        self.assertNotIn("dumpling", strips_loaded.from_scratch.lower())
        self.assertEqual(strips_loaded.category, "Freezer food")


class SilentSleepCheckTests(unittest.TestCase):
    def test_the_recipe_check_still_runs_when_called_from_sleep(self):
        import silva.commands.recipe_audit as audit

        audit._last_check = 0.0
        with patch.object(audit, "audit_next", return_value=False) as once:
            audit.run_silent_recipe_check()
            audit.run_silent_recipe_check()
        self.assertEqual(once.call_count, 1)


class WikiSkimTests(unittest.TestCase):
    def test_a_busy_wikipedia_page_still_returns_the_summary(self):
        from requests import HTTPError

        from silva.commands.knowledge_skim import _wiki_article

        error = HTTPError("503 Server Error")
        with patch("silva.commands.knowledge_skim._search_title", return_value="Banana bread"), patch(
            "silva.commands.knowledge_skim._fetch_article", side_effect=error
        ), patch(
            "silva.commands.wikipedia._fetch_summary",
            return_value="Banana bread is a quick bread.",
        ):
            title, article = _wiki_article("banana bread recipe")
        self.assertEqual(title, "Banana bread")
        self.assertIn("quick bread", article)


class UpdateReadoutTests(unittest.TestCase):
    def test_the_live_update_reads_the_current_five_not_the_word_stop(self):
        from silva.dev.whats_new_script import spoken_after_apply

        spoken = spoken_after_apply(
            "0.1.285",
            [
                "stop",
                "sassy replies",
                "recipe handler",
                "recipe lookup",
                "recipe scan",
                "knowledge library",
                "recipe panels",
            ],
        )
        lowered = spoken.lower()
        self.assertIn("the update is live. version 0.1.285.", lowered)
        self.assertIn("recipe handler", lowered)
        self.assertIn("recipe panels", lowered)
        self.assertNotIn("stop", lowered)


if __name__ == "__main__":
    unittest.main()
