"""Jobs she can be given inside the one Factorio world."""

import unittest


class FactorioCoopTests(unittest.TestCase):
    def test_jobs_keep_the_item_she_was_asked_for(self):
        from silva.games.factorio_coop import parse_task

        iron = parse_task("go get me iron")
        self.assertIsNotNone(iron)
        self.assertEqual(iron[0], "mine")
        self.assertEqual(iron[2], "get iron")
        self.assertIn("iron", iron[3].lower())

        plates = parse_task("can you get me iron plates")
        self.assertEqual(plates[0], "smelt")
        self.assertEqual(plates[2], "get iron plates")

        build = parse_task("help me build this")
        self.assertEqual(build[0], "build")
        self.assertEqual(build[2], "build this")

        drill = parse_task("help me build this to get iron")
        self.assertEqual(drill[2], "build drill iron")

        self.assertIsNone(parse_task("what do you think about the newest update"))
        self.assertIsNone(parse_task("iron"))

        tank = parse_task("don't use the tank")
        self.assertEqual(tank[2], "exclude tank")
        shotgun = parse_task("use the shotgun")
        self.assertEqual(shotgun[2], "use shotgun")
        self.assertIn("shotgun", shotgun[3].lower())

    def test_a_factorio_that_started_before_the_mod_is_not_joined(self):
        from silva.games.factorio_coop import mod_loaded_in_log

        running = "Loading mod core 0.0.0\nLoading mod base 2.1.25\n"
        self.assertFalse(mod_loaded_in_log(running))
        self.assertTrue(
            mod_loaded_in_log(running + "Loading mod silva_coop 1.2.0 (control.lua)\n")
        )
        restarted_without_mod = (
            "Loading mod core 0.0.0\nLoading mod silva_coop 1.2.0\n"
            "Loading mod core 0.0.0\nLoading mod base 2.1.25\n"
        )
        self.assertFalse(mod_loaded_in_log(restarted_without_mod))

    def test_she_spawns_beside_the_player(self):
        from silva.games.factorio_coop import _control_lua

        lua = _control_lua("2.1")
        self.assertNotIn("local spots = {\n    owner.position,", lua)
        self.assertIn("owner.position.x + 6", lua)
        self.assertIn("data.joined", lua)
        self.assertIn("spawn_hold", lua)
        self.assertIn("waiting to join", lua)

    def test_update_and_jobs_do_not_join_for_her(self):
        from silva.commands.coop_handler import is_coop_join_phrase
        from silva.games.factorio_coop import _told_to_join, parse_task

        self.assertFalse(is_coop_join_phrase("update"))
        self.assertFalse(is_coop_join_phrase("go get me iron"))
        self.assertTrue(is_coop_join_phrase("join the factorio game"))
        self.assertIsNone(parse_task("update"))
        self.assertIsNone(parse_task("join the factorio game"))
        self.assertFalse(_told_to_join)

    def test_an_open_factorio_with_her_script_counts_as_loaded(self):
        from silva.games.factorio_coop import _console_line, mod_loaded_in_log

        sample = (
            "Loading mod core 0.0.0\n"
            "Checksum of silva_coop: 0\n"
            "Checksum for script __silva_coop__/control.lua: 3309170164\n"
        )
        self.assertTrue(mod_loaded_in_log(sample))
        self.assertEqual(_console_line("join"), "/silva join")
        self.assertEqual(_console_line("get iron"), "/silva get iron")

    def test_a_task_does_not_send_her_back_to_follow(self):
        from silva.games.factorio_coop import _control_lua, parse_task

        lua = _control_lua("2.1")
        self.assertNotIn("keep_clear(owner, body)", lua)
        self.assertIn("on my own", lua)
        self.assertIn("atomic-bomb", lua)
        iron = parse_task("go get me iron")
        self.assertEqual(iron[0], "mine")
        self.assertEqual(iron[2], "get iron")
        own = parse_task("stop following")
        self.assertEqual(own[0], "stay")
        self.assertEqual(own[2], "stop following")
        resources = parse_task("work towards the main resources")
        self.assertEqual(resources[0], "supply")
        self.assertEqual(resources[2], "work towards the main resources")
        reach = parse_task("help me reach this point")
        self.assertEqual(reach[0], "reach")
        nuke = parse_task("use the nuke")
        self.assertEqual(nuke[2], "use nuclear")
        banned = parse_task("no nukes")
        self.assertEqual(banned[2], "exclude nuclear")
        follow = parse_task("follow me")
        self.assertEqual(follow[0], "follow")
        research = parse_task("help me get research going")
        self.assertEqual(research[0], "research")
        self.assertEqual(research[2], "help me research")
        low = parse_task("I am running low on iron")
        self.assertEqual(low[0], "low")
        self.assertEqual(low[2], "running low on iron")
        power = parse_task("help me with power")
        self.assertEqual(power[0], "power")
        weapon = parse_task("get a weapon")
        self.assertEqual(weapon[0], "arm")
        self.assertEqual(weapon[2], "get a weapon")
        spoken_gun = parse_task("all right go get you a gun")
        self.assertEqual(spoken_gun[0], "arm")
        spoken_trees = parse_task("all right clear some trees around you")
        self.assertEqual(spoken_trees[0], "trees")
        self.assertIn("purge_old_bodies", lua)
        self.assertIn("data.kept", lua)
        self.assertIn("cleared a tree", lua)
        self.assertIn("cleared a path for the belts", lua)
        self.assertIn("removed the old body", lua)
        self.assertIn("placed a furnace", lua)
        self.assertIn("placing a burner on the coal", lua)
        self.assertIn("placing a chest", lua)
        self.assertIn("chest is stocked, getting armed", lua)
        self.assertIn("clearing the woods", lua)
        self.assertIn("woods are clear", lua)
        self.assertIn("storing the wood", lua)
        self.assertIn("building a box for the wood", lua)
        self.assertIn("taking wood back to make a chest", lua)
        self.assertIn("putting the extra wood in the burner", lua)
        self.assertIn("using the chest by the coal", lua)
        self.assertIn("adding it to the chest by the coal", lua)
        self.assertIn("the coal chest is full", lua)
        self.assertIn("placing another chest for the wood", lua)
        self.assertIn("coal_chest_id", lua)
        self.assertIn("the starter chest is done, belts carry it from here", lua)
        self.assertIn("using the furnace already there", lua)
        self.assertIn("use furnaces already there", lua)
        self.assertIn("pick up off me", lua)
        from silva.games.factorio_coop import parse_task
        from silva.commands.coop_handler import (
            is_blocked_phrase,
            is_how_long_phrase,
            is_use_furnace_phrase,
        )

        self.assertIsNone(parse_task("why not use the furnaces as already there and why do you place a different one"))
        self.assertTrue(is_use_furnace_phrase("why not use the furnaces as already there and why do you place a different one"))
        self.assertTrue(is_blocked_phrase("you place it on top of me I can't move"))
        self.assertTrue(is_how_long_phrase("how long are is it going to take you to do this"))
        from silva.commands.coop_handler import is_continue_task_phrase, is_frozen_phrase

        self.assertTrue(is_frozen_phrase("why are you not moving when you're just Frozen there"))
        self.assertTrue(is_frozen_phrase("you froze again so unstick yourself"))
        self.assertTrue(is_frozen_phrase("unfreeze yourself in game because you're stuck"))
        self.assertFalse(is_frozen_phrase("how are you"))
        self.assertFalse(is_frozen_phrase("you place it on top of me I can't move"))
        from silva.commands.coop_handler import is_do_weapon_phrase, is_destroy_old_phrase

        self.assertTrue(is_do_weapon_phrase("why are you not making your weapons and ammo"))
        self.assertTrue(is_do_weapon_phrase("hurry up and finish your test of the weapon"))
        self.assertTrue(is_do_weapon_phrase("run your auto test of the crafting of the weapon"))
        self.assertTrue(is_do_weapon_phrase("on your test and game start your auto gun making test"))
        self.assertFalse(is_do_weapon_phrase("what are you doing right now in the game"))
        self.assertFalse(is_do_weapon_phrase("give me a math test"))
        self.assertTrue(is_destroy_old_phrase("delete the old stuff we don't need"))
        self.assertFalse(is_destroy_old_phrase("why are you not moving"))
        plates = parse_task("I said go go collect iron plates")
        self.assertEqual(plates[0], "smelt")
        missed = parse_task("I wasn't saying that for you to follow me")
        self.assertEqual(missed[0], "stay")
        self.assertEqual(parse_task("follow me")[0], "follow")
        self.assertEqual(parse_task("I said don't follow me")[0], "stay")
        from silva.commands.coop_handler import is_threat_phrase

        self.assertTrue(is_threat_phrase("are there any threats around us that you can see on the map"))
        self.assertFalse(is_threat_phrase("what are you doing right now in the game"))
        from silva.commands.coop_handler import is_how_method_phrase

        self.assertTrue(is_how_method_phrase("and can you tell me how are you doing that"))
        self.assertFalse(is_how_method_phrase("how are you"))
        self.assertFalse(is_how_method_phrase("how are you doing"))
        self.assertIn("taking what I need from the line", lua)
        self.assertIn("loading the ammo slot", lua)
        self.assertIn("keeping extra ammo", lua)
        self.assertIn("automating from the extractor to the furnace", lua)
        self.assertIn("the plates go into the chest at the end of the belt", lua)
        self.assertIn("running the belt to the chest", lua)
        self.assertIn("I'll bring them when the chest has enough", lua)
        self.assertIn("automate_line", lua)
        self.assertIn("ammo_size * 2", lua)
        self.assertIn("pull_supply", lua)
        self.assertIn("check threats", lua)
        self.assertIn("no threats nearby", lua)
        self.assertIn("trying again", lua)
        self.assertIn("keep_trying", lua)
        self.assertIn("destroy old stuff", lua)
        self.assertIn("allow_destroy", lua)
        from silva.commands.coop_handler import is_equip_phrase

        self.assertTrue(is_equip_phrase("when you're done make sure you equip it all"))
        self.assertIn("equipping the pistol", lua)
        self.assertIn("equipping the vehicle", lua)
        self.assertIn("selected_gun_index", lua)
        self.assertIn("equip gun", lua)
        self.assertTrue(is_continue_task_phrase("continue your auto task of the gun"))
        self.assertIn("moving again", lua)
        self.assertIn("unstick", lua)
        self.assertIn("furnaces for", lua)
        self.assertIn("these furnaces are for", lua)
        self.assertIn("don't know how to make", lua)
        self.assertIn("hand craft: her craft queue does not finish", lua)
        self.assertIn("cancel_crafting", lua)
        self.assertNotIn("begin_crafting", lua)
        from silva.commands.coop_handler import assigned_ore
        from silva.commands.game_lessons import skim_queries

        self.assertEqual(assigned_ore("these are for iron"), "iron-ore")
        self.assertEqual(assigned_ore("these furnaces are for copper ore"), "copper-ore")
        self.assertEqual(assigned_ore("these are for this type of ore"), "nearest")
        self.assertIsNone(assigned_ore("why not use the furnaces as already there"))
        queries = " ".join(skim_queries())
        self.assertIn("reddit", queries)
        self.assertIn("site:reddit.com", queries)
        self.assertEqual(parse_task("build a furnace")[0], "build")
        self.assertIn("starter_chest_done", lua)
        self.assertIn("saving some for crafting", lua)
        self.assertIn("using some to craft", lua)
        self.assertIn("leaving what you placed", lua)
        self.assertIn("player_built", lua)
        self.assertIn("last_user", lua)
        self.assertIn("clear_lock", lua)
        self.assertIn("walling the starter patch", lua)
        self.assertIn("that spot is blocked", lua)
        self.assertIn("changing the line", lua)
        self.assertIn("upgrading the burner", lua)
        self.assertIn("staying on the coal line", lua)
        self.assertIn("clearing the resource", lua)
        self.assertIn("minx - margin", lua)
        self.assertIn("getting iron for the drill", lua)
        self.assertIn("resource patch is open", lua)
        self.assertIn("taking coal from the extractor", lua)
        self.assertIn("placing an extractor on the ore", lua)
        self.assertIn("placing extractors the way the videos showed", lua)
        self.assertIn("uranium-processing", lua)
        self.assertIn("checking the line", lua)
        self.assertIn("grabbing what the line needs", lua)
        self.assertIn('note("need " .. ing.name .. " for " .. name)', lua)
        self.assertIn("waiting for you to move", lua)
        self.assertIn("picking it up so you can move", lua)
        self.assertIn("furnace is off the coal", lua)
        self.assertIn("bugs near the build", lua)
        self.assertIn("pollution is building", lua)
        self.assertIn("moving this back to the middle", lua)
        self.assertIn("keeping the build in the middle", lua)
        self.assertIn("silva_live_ok.txt", lua)
        self.assertIn("checking my health", lua)
        self.assertIn("robots are repairing the vehicle", lua)
        self.assertIn("using a repair pack", lua)
        self.assertIn("waiting until the vehicle stops to repair", lua)
        self.assertIn("shields are low", lua)
        self.assertIn("using the wood I have", lua)
        self.assertIn("making the pistol", lua)
        self.assertIn("no coal nearby, staying on the task", lua)
        self.assertIn("feeding ", lua)
        self.assertIn("using wood to start the furnace", lua)
        self.assertIn("script is live", lua)
        self.assertIn("placing the line", lua)
        self.assertIn("using coal, not wood", lua)
        self.assertIn("on_nth_tick(3,", lua)
        self.assertIn("silva_loader.txt", lua)
        self.assertIn("live-go", lua)
        self.assertIn("coal is on the belt", lua)
        self.assertIn("building the craft line", lua)
        self.assertIn("connecting power", lua)
        self.assertIn("going back for my items", lua)
        self.assertIn("left the world", lua)
        self.assertIn("death_pos", lua)
        from silva.commands.coop_handler import is_quit_world_phrase

        self.assertTrue(is_quit_world_phrase("quit the world"))
        self.assertFalse(is_quit_world_phrase("go get me iron"))
        self.assertIn("body.teleport(dest)", lua)
        self.assertIn("game.tick_paused", lua)
        self.assertIn("add_chart_tag", lua)
        self.assertIn('open_inv(furnace, "fuel")', lua)
        self.assertNotIn("get_inventory(defines.inventory.furnace_fuel)", lua)
        self.assertIn("left - 1", lua)
        bags = parse_task("what do you have")
        self.assertEqual(bags[0], "inv")
        ask = parse_task("check my inventory")
        self.assertEqual(ask[0], "trade")
        power_check = parse_task("check the power systems")
        self.assertEqual(power_check[0], "power")
        self.assertIn("watching how you place it", lua)
        self.assertIn("copying your fuel line", lua)
        self.assertIn("waiting for your fuel line", lua)
        self.assertIn("on_built_entity", lua)
        self.assertIn("local session_open = false", lua)
        self.assertIn("dismiss_saved_body", lua)
        from silva.commands.coop_handler import is_refresh_phrase
        from silva.games.factorio_coop import game_is_paused

        self.assertTrue(is_refresh_phrase("refresh your character"))
        self.assertTrue(is_refresh_phrase("reload your player"))
        self.assertTrue(is_refresh_phrase("rejoin"))
        self.assertFalse(is_refresh_phrase("go get me iron"))
        self.assertFalse(is_refresh_phrase("refresh the task"))
        from silva.commands.coop_handler import is_task_ask_phrase, is_task_refresh_phrase

        self.assertFalse(is_task_ask_phrase("can you tell me what tests are you doing"))
        self.assertFalse(is_task_ask_phrase("what is your current test"))
        self.assertTrue(is_task_ask_phrase("what is your current test in the game"))
        self.assertTrue(is_task_ask_phrase("can you tell me what your recent task is"))
        self.assertTrue(is_task_ask_phrase("tell me what tests and game are you on"))
        self.assertFalse(is_task_ask_phrase("test test test"))
        self.assertFalse(is_task_ask_phrase("can you test me"))
        self.assertFalse(is_task_ask_phrase("I'm testing you"))
        self.assertFalse(is_task_ask_phrase("give me a math test"))
        from silva.commands.coop_handler import is_game_doing_phrase
        from silva.commands.game_lessons import is_learn_phrase

        self.assertTrue(is_game_doing_phrase("what are you doing in game"))
        self.assertTrue(is_game_doing_phrase("what are you doing in the game"))
        from silva.commands.coop_handler import is_watch_me_phrase

        self.assertTrue(is_watch_me_phrase("watch him doing things in the game"))
        self.assertTrue(is_watch_me_phrase("what him doing things in game"))
        self.assertTrue(is_watch_me_phrase("watch me do things in the game"))
        self.assertFalse(is_watch_me_phrase("what are you doing in the game"))
        self.assertFalse(is_game_doing_phrase("watch him doing things in the game"))
        self.assertFalse(is_game_doing_phrase("what him doing things in game"))
        self.assertTrue(
            is_game_doing_phrase(
                "I'm good but I was asking about the game that you currently working on can you tell me about what you doing in it"
            )
        )
        self.assertTrue(is_game_doing_phrase("I paused the game so what are you going to do now"))
        self.assertFalse(is_game_doing_phrase("what are you doing right now"))
        from silva.commands.coop_handler import is_doing_now_phrase

        self.assertTrue(is_doing_now_phrase("what are you doing right now"))
        self.assertTrue(is_doing_now_phrase("can you tell me what are you doing right now"))
        self.assertTrue(is_doing_now_phrase("what are you doing in the game"))
        self.assertFalse(is_doing_now_phrase("and can you tell me how are you doing that"))
        self.assertFalse(is_doing_now_phrase("how are you"))
        from silva.commands import coop_handler

        coop_handler._LAST_ACTIVE = [
            {
                "name": "using the dropoff",
                "aliases": ("dropoff", "using the dropoff"),
                "detail": "In the game, I'm putting this in the dropoff area you marked.",
            },
            {
                "name": "screen watching",
                "aliases": ("screen watching", "the screen"),
                "detail": "Screen watching is on.",
            },
        ]
        self.assertIn("using the dropoff", coop_handler._speak_active(coop_handler._LAST_ACTIVE))
        self.assertIn("screen watching", coop_handler._speak_active(coop_handler._LAST_ACTIVE))
        self.assertTrue(coop_handler.is_active_detail_phrase("tell me more about the dropoff"))
        self.assertTrue(coop_handler.is_active_detail_phrase("the dropoff"))
        self.assertTrue(coop_handler.is_active_detail_phrase("know more about those active things"))
        self.assertIn("dropoff area", coop_handler.active_detail_speech("the dropoff").lower())
        self.assertIn("screen watching", coop_handler.active_detail_speech("tell me more about those").lower())
        self.assertFalse(coop_handler.is_active_detail_phrase("what are you doing right now"))
        self.assertFalse(coop_handler.is_active_detail_phrase("go get me iron"))
        self.assertFalse(coop_handler.is_active_detail_phrase("how are you"))
        coop_handler._LAST_ACTIVE = []
        from silva.commands.coop_handler import (
            is_continue_task_phrase,
            is_done_notice_phrase,
            is_give_phrase,
            is_needed_task_phrase,
        )

        self.assertTrue(is_done_notice_phrase("let me know when you are armed and all that so I can give you a new test to do"))
        self.assertFalse(is_done_notice_phrase("let me know when my math test is done"))
        self.assertFalse(is_needed_task_phrase("start a new test"))
        self.assertTrue(is_needed_task_phrase("start a new test in the game"))
        self.assertTrue(is_continue_task_phrase("continue your current tasks right now in the game"))
        self.assertTrue(is_give_phrase("give me some cold"))
        self.assertIn("the auto task is done", lua)
        from silva.commands.playback_phrases import match_playback_speech
        from silva.commands.coop_handler import (
            is_already_took_phrase,
            is_continue_task_phrase,
            is_give_phrase,
            is_keep_clearing_phrase,
            is_needed_task_phrase,
        )

        self.assertIsNone(match_playback_speech("keep playing stuff around the resources"))
        self.assertIsNone(match_playback_speech("continue on this task"))
        self.assertIsNone(match_playback_speech("start a new task one you think we need right now"))
        self.assertIsNone(match_playback_speech("what are you doing in the game"))
        self.assertEqual(match_playback_speech("play the video").action, "play")
        self.assertTrue(is_keep_clearing_phrase("keep playing stuff around the resources"))
        self.assertTrue(is_keep_clearing_phrase("keep clearing stuff around the resources in the game"))
        self.assertTrue(is_continue_task_phrase("continue on this task"))
        self.assertTrue(is_needed_task_phrase("start a new task one you think we need right now"))
        self.assertTrue(is_give_phrase("can you give me some stone or"))
        self.assertTrue(is_already_took_phrase("I took it from you so I'm good now"))
        self.assertIn("I put it in your inventory for you", lua)
        self.assertIn("digging up what you asked for", lua)
        self.assertIn("getting it from the chest", lua)
        self.assertIn("bringing it to you", lua)
        from silva.commands.coop_handler import describe_game_work

        wood = describe_game_work("storing the wood")
        self.assertIn("storing the wood", wood.lower())
        self.assertNotIn("not on a task", wood.lower())
        self.assertIn("pistol", describe_game_work("making the pistol").lower())
        self.assertEqual(describe_game_work("waiting to join"), "")
        self.assertTrue(is_learn_phrase("learn from this about this game"))
        self.assertFalse(is_learn_phrase("what are you doing in game"))
        self.assertTrue(is_task_refresh_phrase("refresh the task"))
        self.assertFalse(is_task_refresh_phrase("refresh the test"))
        self.assertTrue(is_task_refresh_phrase("refresh the test in the game"))
        self.assertFalse(is_task_refresh_phrase("refresh your player"))
        self.assertIn("crafter_input", lua)
        self.assertIn("putting ore in the furnace", lua)
        self.assertIn("the ore did not go in", lua)
        self.assertIn("taking plates from the line", lua)
        self.assertIn("smelting", lua)
        self.assertIn("taking plates out", lua)
        self.assertIn("placing an input inserter", lua)
        self.assertIn("placing an output inserter", lua)
        self.assertIn("fueled the burner", lua)
        self.assertIn("silva_task.txt", lua)
        self.assertFalse(game_is_paused())
        import inspect

        from silva.games.factorio_coop import push_live_script

        update_source = inspect.getsource(push_live_script)
        self.assertIn("_write_mod", update_source)
        self.assertNotIn("tell_game", update_source)
        self.assertNotIn("_paste_line", update_source)
        from silva.games.factorio_coop import _send_live_source, join_local_world

        live_source = inspect.getsource(_send_live_source)
        self.assertIn('send_task("live-clear")', live_source)
        self.assertIn('send_task("live "', live_source)
        self.assertIn('send_task("live-go")', live_source)
        self.assertIn("_udp_on_command_line", live_source)
        self.assertIn('return "no-udp"', live_source)
        self.assertIn('return "ok"', live_source)
        join_source = inspect.getsource(join_local_world)
        self.assertIn("_send_live_source()", join_source)
        self.assertIn("without the live-code flag", join_source)
        self.assertIn('live == "ok"', join_source)
        from silva.commands.link_box import comment_on, is_link_box_phrase

        self.assertTrue(is_link_box_phrase("open a text box"))
        self.assertFalse(is_link_box_phrase("join the game"))
        import inspect

        import silva.commands.link_box as link_box
        from silva.commands.link_box import (
            _description_from_blob,
            follows_saved_record,
            is_saved_link_question,
        )

        self.assertNotIn("webbrowser", inspect.getsource(link_box))

        self.assertTrue(is_saved_link_question("can you tell me what that link is"))
        self.assertFalse(is_saved_link_question("what is the weather"))
        saved = {"title": "Every Type of Battery Explained", "kind": "video", "about": "lithium-ion and alkaline"}
        self.assertTrue(follows_saved_record("can you explain each battery", saved))
        self.assertTrue(follows_saved_record("can you just dive in detail which of them are the best", saved))
        self.assertFalse(follows_saved_record("what is the weather", saved))
        about = _description_from_blob(
            '"content":"Every type of battery explained, in one video. From the lithium-ion in your phone."'
        )
        self.assertIn("lithium-ion", about)
        note = comment_on(
            {"title": "A talk - YouTube", "about": "The first point is iron. The second point is coal."},
            "what did you think",
        )
        self.assertIn("A talk", note)
        self.assertNotIn("YouTube", note)
        self.assertIn("iron", note)
        self.assertIn('text = "Silva"', lua)
        self.assertIn("local STEP_IN_ON_LOAD = false", lua)

    def test_plates_monitor_and_the_move_back(self):
        from silva.commands.coop_handler import (
            is_meaning_detail_phrase,
            is_repeat_asked_phrase,
        )
        from silva.commands.measurement_phrases import (
            is_monitor_look_phrase,
            match_measurement_speech,
        )
        from silva.commands.planner_phrases import planner_screen_watch_action
        from silva.dev.code_assist import _is_game_build, wants_last_report
        from silva.games.factorio_coop import _control_lua, parse_task

        plates = parse_task("all right then help me build a bunch of iron plates")
        self.assertIsNotNone(plates)
        self.assertEqual(plates[0], "line")
        self.assertEqual(plates[2], "build a bunch of iron plates")
        self.assertIn("bunch", plates[3].lower())
        self.assertEqual(parse_task("can you get me iron plates")[0], "smelt")
        self.assertEqual(parse_task("help me build this")[2], "build this")

        self.assertTrue(is_meaning_detail_phrase("what do you mean by that can you tell me"))
        self.assertTrue(is_meaning_detail_phrase("can you try to tell me in detail what do you mean"))
        self.assertFalse(is_meaning_detail_phrase("what do you mean by weather"))
        self.assertFalse(is_meaning_detail_phrase("how are you"))
        self.assertTrue(is_repeat_asked_phrase("the future is right I just asked of you to add"))
        self.assertTrue(is_repeat_asked_phrase("the feature is right I just asked you to add"))
        self.assertFalse(is_repeat_asked_phrase("what are you doing right now in the game"))

        self.assertTrue(_is_game_build("all right then help me build a bunch of iron plates"))
        self.assertFalse(_is_game_build("help me code a weather tile"))
        self.assertTrue(wants_last_report("can you open that so I can see it"))
        self.assertFalse(wants_last_report("open the text box so i can"))

        self.assertTrue(is_monitor_look_phrase("what do you see on my main monitor"))
        self.assertTrue(is_monitor_look_phrase("can you tell me what I am seeing on the main monitor"))
        self.assertTrue(
            is_monitor_look_phrase("describe it in any way you can of any image that you see your words")
        )
        self.assertTrue(is_monitor_look_phrase("I'm talking about on my main monitor"))
        self.assertEqual(planner_screen_watch_action("I'm talking about on my main monitor"), "")
        self.assertTrue(is_monitor_look_phrase("tell me what do you see on the screen"))
        self.assertTrue(
            is_monitor_look_phrase(
                "I didn't say what was on the camera I said what do you see on the monitor screen"
            )
        )
        self.assertFalse(is_monitor_look_phrase("tell me what do you see"))
        self.assertEqual(planner_screen_watch_action("what do you see on my main monitor"), "")
        self.assertEqual(planner_screen_watch_action("watch my screen for furniture"), "furniture")
        seen = match_measurement_speech("tell me what do you see on the screen")
        self.assertIsNotNone(seen)
        self.assertEqual(seen.action, "monitor")
        camera = match_measurement_speech("tell me what do you see")
        self.assertEqual(camera.focus, "looking")
        from silva.commands.update_phrases import is_update_expand_phrase

        self.assertFalse(
            is_update_expand_phrase("describe it in any way you can of any image that you see your words")
        )
        import numpy as np

        from silva.commands.scene_look import describe_monitor_frame

        frame = np.zeros((90, 160, 3), dtype=np.uint8)
        frame[60:80, 40:120] = (0, 220, 220)
        spoken = describe_monitor_frame(frame, label="main monitor")
        self.assertIn("yellow", spoken.lower())
        self.assertIn("main monitor", spoken.lower())
        from silva.commands.measurement_phrases import monitor_look_which
        from silva.media.screen_words import readable_words

        self.assertEqual(monitor_look_which("describe any image on any monitor"), "both")
        self.assertEqual(monitor_look_which("what am I seeing on the other monitor"), "other")
        words = readable_words("Following For You Events Bondage Erotica Power Exchange")
        self.assertIn("Erotica", words)
        self.assertIn("Bondage", words)

        lua = _control_lua("2.1")
        self.assertIn("placing it back in the middle", lua)
        self.assertIn("haul_back", lua)
        self.assertIn("outside_skip", lua)
        self.assertIn('task.kind == "line"', lua)
        self.assertNotIn("pcall(function() ent.destroy() end)", lua.split("local function pull_outside", 1)[1].split("local function wood_box_spot", 1)[0])

    def test_she_can_stock_defend_expand_and_work_toward_space(self):
        from silva.games.factorio_coop import _control_lua, parse_task

        stock = parse_task("please stock the buffer chests for me")
        self.assertIsNotNone(stock)
        self.assertEqual(stock[0], "stock")
        self.assertEqual(stock[2], "stock the buffer chests")

        defend = parse_task("defend the base while I build")
        self.assertEqual(defend[0], "defend")
        self.assertEqual(defend[2], "defend the checkpoint")

        outpost = parse_task("go defend the outpost")
        self.assertEqual(outpost[0], "outpost")
        self.assertEqual(outpost[2], "defend the outpost")

        expand = parse_task("build an outpost on the next patch")
        self.assertEqual(expand[0], "expand")
        self.assertEqual(expand[2], "expand the base")

        space = parse_task("help me get to space")
        self.assertEqual(space[0], "space")
        self.assertEqual(space[2], "go to space")

        auto = parse_task("take over the base and run it")
        self.assertEqual(auto[0], "auto")
        self.assertEqual(auto[2], "run the base")

        down = parse_task("stand down for now")
        self.assertEqual(down[0], "standdown")
        self.assertEqual(down[2], "stand down")

        self.assertEqual(parse_task("keep the chests full")[0], "stock")
        self.assertEqual(parse_task("protect us")[0], "defend")
        self.assertEqual(parse_task("stay put")[0], "standdown")
        self.assertEqual(parse_task("take over")[0], "auto")

        lua = _control_lua("2.1")
        self.assertIn("auto_plan", lua)
        self.assertIn('task.kind == "stock"', lua)
        self.assertIn('task.kind == "defend"', lua)
        self.assertIn('task.kind == "outpost"', lua)
        self.assertIn('task.kind == "expand"', lua)
        self.assertIn('task.kind == "space"', lua)
        self.assertIn('task.kind == "auto"', lua)
        self.assertIn("work_stock", lua)
        self.assertIn("work_defend", lua)
        self.assertIn("work_outpost", lua)
        self.assertIn("arm_for_outpost", lua)
        self.assertIn("work_expand", lua)
        self.assertIn("work_space", lua)
        self.assertIn("remember_outpost", lua)
        self.assertIn("outpost_danger", lua)
        self.assertIn("mark_outpost_hit", lua)
        self.assertIn("on_entity_damaged", lua)
        self.assertIn("repairing the outpost", lua)
        self.assertIn("replacing the outpost", lua)
        self.assertIn("defending the outpost", lua)
        self.assertIn("the outpost is repaired and holding", lua)
        self.assertIn("adding a drill to the patch", lua)
        self.assertIn("the patch is as full as I can make it", lua)
        self.assertIn("low_resource", lua)
        self.assertIn("ore_drills", lua)
        self.assertIn("feed_production", lua)
        self.assertIn("clearing a full production output", lua)
        self.assertIn("feeding the production line", lua)
        self.assertIn("stocking the buffer with", lua)
        self.assertIn("holding the checkpoint", lua)
        self.assertIn("falling back to the turrets", lua)
        self.assertIn("loading the turrets", lua)
        self.assertIn("placing a turret", lua)
        self.assertIn("expanding to ", lua)
        self.assertIn("placing an extractor on the new patch edge", lua)
        self.assertIn("function ai.edge_drill_spot", lua)
        self.assertIn("function ai.drill_face", lua)
        self.assertIn("the belts have to follow the drill", lua)
        self.assertIn("gathering iron for the drill", lua)
        self.assertIn("mining the new patch by hand", lua)
        self.assertIn("going back to look for ", lua)
        self.assertIn("I'm stuck on this step, I'll keep the base running instead", lua)
        self.assertIn("function ai.progress_check", lua)
        self.assertIn("function ai.held_fingerprint", lua)
        self.assertIn("ai.idle_kinds", lua)
        self.assertIn("local function mine_name(body, owner, name, goal, at)", lua)
        self.assertIn("the new outpost is running", lua)
        self.assertIn("placing the rocket silo", lua)
        self.assertIn("loading the rocket silo", lua)
        self.assertIn("the rocket is going up", lua)
        self.assertIn("researching toward the rocket", lua)
        self.assertIn("the checkpoint is holding", lua)
        self.assertIn("the buffer chests are full", lua)
        self.assertIn("coming back to the base", lua)
        # Her own work must be anchored to her base, not to the host.  The old
        # leash marched her back to the host whenever they walked away, which
        # cancelled a chest run and made her pace in circles.
        self.assertNotIn("coming back to you", lua)
        self.assertNotIn("dist(body.position, owner.position) > 60", lua)
        from silva.commands.coop_handler import (
            _GAME_COMMAND_LIST,
            game_command_detail_speech,
            is_dropoff_phrase,
            is_game_command_detail_phrase,
            is_game_commands_phrase,
        )

        self.assertTrue(is_dropoff_phrase("use this area as your dropoff"))
        self.assertTrue(is_dropoff_phrase("use this spot as your drop off"))
        self.assertFalse(is_dropoff_phrase("what does the dropoff do"))
        asked = "what are the commands for the game i can give you"
        self.assertTrue(is_game_commands_phrase(asked))
        self.assertFalse(is_game_commands_phrase("what can you do"))
        self.assertTrue(is_game_command_detail_phrase("what each one does"))
        self.assertIn("rocket", game_command_detail_speech("what does go to space do").lower())
        self.assertIn("dropoff", game_command_detail_speech("what each one does").lower())
        self.assertIn("max out this spot", _GAME_COMMAND_LIST)
        self.assertIn("dropoff here", lua)
        self.assertIn("thinking about this area", lua)
        self.assertIn("ok I'll use this area from now on", lua)
        self.assertIn("data.dropoff_chest", lua)
        self.assertIn("using the dropoff", lua)
        self.assertIn("function store_at_dropoff", lua)
        self.assertIn("making another chest for the dropoff", lua)
        self.assertIn("placing another chest at the dropoff", lua)
        self.assertIn("the dropoff area is full", lua)
        self.assertIn("silva_recent.txt", lua)
        self.assertIn("data.dropoff = saved_drop", lua)
        self.assertIn("saved_auto", lua)
        self.assertIn("data.weapon_job", lua)
        self.assertIn("saved_posts", lua)
        self.assertIn("not leave_coal", lua)
        self.assertIn("coal_store_off", lua)
        self.assertIn("function haul_old_stores", lua)
        self.assertIn("emptying the old chest", lua)
        self.assertIn("picking up the old chest", lua)
        self.assertIn("leaving the extractor chest", lua)
        self.assertIn("the coal store is off", lua)
        self.assertIn("looking up the way to space", lua)
        self.assertIn("crafting by hand until automation is unlocked", lua)
        self.assertIn("function ai.lay_space_line", lua)
        self.assertIn("laying the automation line", lua)
        haul = lua.split("local function haul_old_stores", 1)[1].split("local function store_wood", 1)[0]
        self.assertNotIn(".destroy", haul)
        self.assertIn("mine_entity", haul)
        self.assertNotIn("math.min(count, 50)", lua)
        self.assertIn("the dropoff chest is full", lua)
        self.assertIn("data.dropoff_override or (data.dropoff and data.dropoff.x)", lua)
        self.assertEqual(parse_task("lets get to space")[0], "space")
        self.assertEqual(parse_task("let's get to space")[0], "space")
        self.assertEqual(parse_task("help me build this")[0], "build")
        self.assertEqual(parse_task("i want to build this")[0], "help")
        self.assertEqual(parse_task("lets say i want to build this")[0], "help")
        self.assertEqual(parse_task("lets build this")[2], "want to build this")
        self.assertIn("function ai.merge_science", lua)
        self.assertIn("function ai.prep_patch", lua)
        self.assertIn("merging science onto the belt", lua)
        self.assertIn("clearing the patch before the extractors", lua)
        self.assertIn("paused_task", lua)
        self.assertIn("back to my task", lua)
        self.assertIn("ok lets build it", lua)
        self.assertIn("promethium-science-pack", lua)
        self.assertIn("function ai.player_is_here", lua)
        self.assertIn('kind ~= "" and kind ~= "stay" and kind ~= "follow"', lua)
        self.assertIn("body.surface.index == owner.surface.index", lua)
        self.assertIn("coal_chest_id", lua)
        self.assertIn('dropoff_phase = "boxes"', lua)
        self.assertIn("making chests for the dropoff", lua)
        self.assertIn("placing chests at the dropoff", lua)
        self.assertIn("going around the chest", lua)
        self.assertIn("going under the chest", lua)
        self.assertIn("straight-rail", lua)
        self.assertIn("function watch_circle", lua)
        self.assertIn("stopping the circle", lua)
        self.assertIn("circle_pts", lua)
        from silva.games.factorio_coop import hear_game_line
        from silva.conversation.speech_correction import settle_heard_line

        self.assertEqual(parse_task("go on your own")[0], "stay")
        self.assertEqual(parse_task("all right now go on your own")[0], "stay")
        for heard in (
            "match up this spot",
            "Matt's out this spot",
            "maps at this spot",
            "fill this resource area up to the max",
            "max out this area",
        ):
            job = parse_task(heard)
            self.assertIsNotNone(job, heard)
            self.assertEqual(job[0], "gather", heard)
        self.assertIn("max out", hear_game_line("macs out this spot"))
        self.assertEqual(parse_task(hear_game_line("super fill up this resource"))[0], "gather")
        self.assertEqual(parse_task(hear_game_line("feel this resource to max"))[0], "gather")
        self.assertIn("output is off the ore", lua)
        self.assertIn("joining the output into one line", lua)
        self.assertIn("leaving your layout", lua)
        self.assertIn("watch my layout", lua)
        self.assertIn("FILE_DROPOFF", lua)
        self.assertIn("data.coal_stall", lua)
        self.assertIn('kind_now == "follow"', lua)
        self.assertIn("layout is this", lua)
        self.assertIn("leave the layout", lua)
        settled, question = settle_heard_line("maps at this spot")
        self.assertEqual(question, "")
        self.assertEqual(parse_task(settled)[0], "gather")
        self.assertTrue(is_game_commands_phrase("what do you do in the game"))
        self.assertTrue(is_game_commands_phrase("in factorio can you tell me the commands that are you able to use"))
        self.assertFalse(is_game_commands_phrase("what can you do"))
        lane = lua.split("local function lay_lane", 1)[1].split("local function lay_rail", 1)[0]
        self.assertNotIn("chest.destroy", lane)
        self.assertNotIn("container.destroy", lane)
        from silva.commands.coop_handler import _amount_in, _give_item, is_give_phrase, is_how_method_phrase

        belts = "some of the bills are running so why aren't you actually doing that and work towards the goal of me helping I get to space"
        self.assertFalse(is_how_method_phrase(belts))
        self.assertEqual(parse_task(belts)[0], "space")
        self.assertTrue(is_how_method_phrase("and can you tell me how are you doing that"))
        drills = "can you bring me 20 burning mining drills"
        self.assertTrue(is_give_phrase(drills))
        self.assertEqual(_give_item(drills)[0], "burner-mining-drill")
        self.assertEqual(_amount_in(drills), 20)
        correction = "I never told you to put a drill down I said give me the 20 girls when I asked for"
        self.assertTrue(is_give_phrase(correction))
        self.assertEqual(_give_item(correction)[0], "burner-mining-drill")
        self.assertEqual(_amount_in(correction), 20)
        spot = "this spot is where I want you to max out the gathering of ore"
        gathered = parse_task(spot)
        self.assertEqual(gathered[0], "gather")
        self.assertEqual(gathered[2], "max out this spot")
        self.assertEqual(parse_task("set up a good resource gathering spot")[0], "gather")
        self.assertIn("making the drills you asked for", lua)
        self.assertIn("function ai.work_gather", lua)
        self.assertIn("scanning the patch again", lua)
        self.assertIn("the gathering spot is maxed", lua)
        self.assertIn('task.kind == "gather"', lua)
        gather_lua = lua.split("function ai.work_gather", 1)[1].split("function ai.silo_inventory", 1)[0]
        self.assertIn('ore ~= "iron-ore" and ore ~= "copper-ore"', gather_lua)
        self.assertNotIn("uranium-ore", gather_lua.split('recipe_on(owner, "uranium-processing")', 1)[0])
        self.assertIn("heading to the undefended outpost", lua)
        self.assertIn("function ai.answer_attack", lua)
        self.assertIn("function ai.note_resource_hit", lua)
        self.assertIn("function ai.tend_shortage", lua)
        self.assertIn("function ai.revive_outpost", lua)
        self.assertIn("function ai.clear_ground", lua)
        self.assertIn("function ai.join_line", lua)
        self.assertIn("resume_task", lua)
        self.assertIn("bringing you the short material", lua)
        self.assertIn("looking for a new patch", lua)
        self.assertIn("clearing the new patch", lua)
        self.assertIn("making more so the belt stays full", lua)
        self.assertIn("feeding the belt", lua)
        self.assertIn('kind_now ~= "follow"', lua)
        self.assertNotIn("uranium-ore", lua.split("function ai.tend_shortage", 1)[1].split("function ai.feed_production", 1)[0])
        self.assertNotIn(".destroy()", lua.split("function ai.clear_ground", 1)[1].split("function ai.join_line", 1)[0])

    def test_update_is_not_a_command_she_is_still_running(self):
        from silva.commands.coop_handler import is_active_detail_phrase
        from silva.commands.update_phrases import is_update_confirm_phrase
        from silva.conversation.conversation_speech import note_background_task, reset_for_tests

        reset_for_tests()
        note_background_task("kevin", "your command", detail="update")
        self.assertFalse(is_active_detail_phrase("update"))
        self.assertFalse(is_active_detail_phrase("I told you to update"))
        self.assertTrue(is_update_confirm_phrase("update"))
        self.assertTrue(is_update_confirm_phrase("I told you to update"))
        self.assertFalse(is_update_confirm_phrase("I tell you to update"))
        reset_for_tests()

    def test_live_reload_reports_when_the_world_cannot_take_it(self):
        from unittest.mock import patch

        from silva.games import factorio_coop

        with patch.object(factorio_coop, "world_is_running", return_value=True):
            with patch.object(factorio_coop, "_udp_on_command_line", return_value=False):
                with patch.object(factorio_coop, "store_issue"):
                    with patch.object(factorio_coop, "_arm_voice_port"):
                        self.assertEqual(factorio_coop._send_live_source(), "no-udp")
        with patch.object(factorio_coop, "world_is_running", return_value=False):
            self.assertEqual(factorio_coop._send_live_source(), "no-world")

