"""Silva works inside the one Factorio copy the player already has open.

She is a second body in that save, not a second Steam login. Jobs arrive
from the game chat, from /silva, or from a spoken ask sent to the local
port the game listens on.
"""

from __future__ import annotations

import json
import os
import re
import socket
from pathlib import Path

_MOD_NAME = "silva_coop"
_MOD_VERSION = "1.3.0"
_STATUS_NAME = "silva_status.txt"
_UDP_PORT = 34199
_APP_ID = "427520"

# Longer phrases first. all_of must all appear. any_of needs one, unless empty.
_RULES: tuple[tuple[tuple[str, ...], tuple[str, ...], str, str, str, str], ...] = (
    ((), ("don't use nuclear", "do not use nuclear", "no nukes", "exclude nuclear", "exclude the nuke"), "order", "skip:nuclear", "", "I will not use nuclear weapons."),
    ((), ("use nuclear", "use the nuke", "nuclear is allowed"), "order", "use:nuclear", "", "I will not fire a nuclear weapon unless you tell me to."),
    ((), ("get you a gun", "get your gun", "go get a gun", "get a gun", "get a weapon", "get the pistol", "arm yourself", "get me a weapon"), "arm", "", "", "I'll get a weapon and ammo, then I'll move."),
    ((), ("check my inventory", "do you need anything", "what do you need from me", "what do you need"), "trade", "", "", "I'll check what you're carrying."),
    ((), ("what's in your inventory", "what is in your inventory", "what do you have", "check your inventory", "what have you got"), "inv", "", "", "I'll tell you what I'm carrying."),
    ((), ("check the power", "check on the power", "power systems", "power system", "check the boilers"), "power", "", "", "I'll find the power and fill whatever is empty."),
    ((), ("work on the suits", "upgraded suit", "upgrade the armor", "get the armor"), "suit", "", "", "I'll work toward the armor and the materials for it."),
    ((), ("stop following", "don't follow", "do not follow", "on your own", "work on your own"), "stay", "", "", "I'll stay on my own work."),
    ((), ("research going", "get research", "help me research", "start research"), "research", "", "", "I'll get research going and keep a lab fed."),
    ((), ("stable power", "watch the power", "help me with power", "power running"), "power", "", "", "I'll watch the power and build enough to keep it up."),
    ((), ("running low on red science", "low on red science", "low on automation science"), "low", "automation-science-pack", "", "I'll work on automation science and keep extra moving."),
    ((), ("running low on green science", "low on green science", "low on logistic science"), "low", "logistic-science-pack", "", "I'll work on logistic science."),
    ((), ("running low on blue science", "low on chemical science"), "low", "chemical-science-pack", "", "I'll work on chemical science."),
    ((), ("running low on space science", "low on space science"), "low", "space-science-pack", "", "I'll look for space science."),
    ((), ("running low on iron", "low on iron"), "low", "iron-ore", "", "I'll work iron and put extra on the belts."),
    ((), ("running low on copper", "low on copper"), "low", "copper-ore", "", "I'll work copper and put extra on the belts."),
    ((), ("running low on coal", "low on coal"), "low", "coal", "", "I'll work coal and put extra on the belts."),
    ((), ("work towards the main resources", "work toward the main resources", "main resources"), "supply", "", "", "I'll work the main resources near the base and stay on that."),
    ((), ("auto craft", "craft the basic", "basic things"), "basics", "", "", "I'll craft the basic things and stay with that work."),
    ((), ("wall off", "wall the area", "put up walls"), "wall", "", "", "I'll wall off this area."),
    ((), ("clear some trees", "clear the trees", "trees around", "clear trees", "trees on the resources", "trees on top"), "trees", "", "", "I'll clear the trees around me."),
    ((), ("give me the extra", "give me extra", "hand me the extra"), "share", "", "", "I'll give you the extra."),
    ((), ("reach this point", "reach the point", "help me reach"), "reach", "", "", "I'll go to that point and stop."),
    ((), ("don't use the tank", "don't use tank", "do not use the tank", "exclude the tank", "exclude tank"), "order", "skip:tank", "", "I won't use the tank."),
    ((), ("don't use the car", "don't use car", "do not use the car", "exclude the car", "exclude car"), "order", "skip:car", "", "I won't use the car."),
    ((), ("don't use the rocket", "do not use the rocket", "exclude the rocket", "exclude rocket"), "order", "skip:rocket-launcher", "", "I won't use the rocket launcher."),
    ((), ("don't use the flame", "do not use the flame", "exclude the flame", "exclude flame"), "order", "skip:flamethrower", "", "I won't use the flamethrower."),
    ((), ("don't use the shotgun", "do not use the shotgun", "exclude the shotgun", "exclude shotgun"), "order", "skip:shotgun", "", "I won't use the shotgun."),
    ((), ("don't use the pistol", "do not use the pistol", "exclude the pistol", "exclude pistol"), "order", "skip:pistol", "", "I won't use the pistol."),
    ((), ("don't use the submachine", "don't use the smg", "exclude the submachine", "exclude smg"), "order", "skip:submachine-gun", "", "I won't use the submachine gun."),
    (("use",), ("tank",), "order", "use:tank", "", "I'll use the tank."),
    (("use",), ("car",), "order", "use:car", "", "I'll use the car."),
    (("use",), ("shotgun",), "order", "use:shotgun", "", "I'll use the shotgun."),
    (("use",), ("rocket",), "order", "use:rocket-launcher", "", "I'll use the rocket launcher."),
    (("use",), ("flame",), "order", "use:flamethrower", "", "I'll use the flamethrower."),
    (("use",), ("pistol",), "order", "use:pistol", "", "I'll use the pistol."),
    (("use",), ("submachine", "smg"), "order", "use:submachine-gun", "", "I'll use the submachine gun."),
    ((), ("stock the buffer chests", "stock the buffer chest", "stock the chests", "fill the buffer chests", "fill the chests", "resupply the buffers", "buffer chests full", "keep the chests full", "keep the buffer full", "stock up the chests"), "stock", "", "", "I'll keep the buffer chests full."),
    ((), ("defend the checkpoint", "defend the base", "hold the checkpoint", "hold this area", "guard the base", "protect the base", "protect us", "defend us", "guard the area", "keep the bugs off"), "defend", "", "", "I'll hold the checkpoint and keep the turrets fed."),
    ((), ("defend the outpost", "defend the outposts", "protect the outpost", "protect the outposts", "help the outpost", "help the outposts", "check the outpost", "check the outposts", "repair the outpost", "repair the outposts"), "outpost", "", "", "I'll check the outposts and repair anything damaged."),
    ((), ("expand the base", "expand to the next patch", "build an outpost", "new resource patch", "claim the area", "claim more resources", "claim a new patch", "get more resources", "expand for resources"), "expand", "", "", "I'll push out to the next resource patch."),
    ((), ("go to space", "reach space", "get to space", "get us to space", "help me get to space", "lets get to space", "let's get to space", "let us get to space", "launch the rocket", "build the rocket", "work on the rocket", "work toward the rocket", "start the rocket"), "space", "", "", "I'll look up what it takes to get to space and automate it from the start."),
    ((), ("max out the gathering", "max out this spot", "max out the ore", "max out this area", "max out the area", "resource gathering spot", "gathering spot", "max out gathering", "fill this resource", "fill this spot", "fill this area", "fill the patch"), "gather", "", "", "I'll max out the gathering on this spot."),
    ((), ("run the base", "take over the base", "take over", "automate everything", "do everything", "do your thing", "handle the base", "keep the base running", "you decide what to do", "plan the base"), "auto", "", "", "I'll run the base and keep everything moving."),
    ((), ("stand down", "stop working", "hold position", "hold what you have", "stay put", "relax for now"), "standdown", "", "", "I'll hold position until you need me."),
    (("bunch",), ("iron plates", "iron plate"), "line", "iron-plate", "iron-ore", "I'll build a bunch of iron plates."),
    (("lot",), ("iron plates", "iron plate"), "line", "iron-plate", "iron-ore", "I'll build a bunch of iron plates."),
    (("bunch",), ("copper plates", "copper plate"), "line", "copper-plate", "copper-ore", "I'll build a bunch of copper plates."),
    (("lot",), ("copper plates", "copper plate"), "line", "copper-plate", "copper-ore", "I'll build a bunch of copper plates."),
    (("build",), ("iron plate", "iron plates"), "build", "stone-furnace", "", "I'll put a furnace down for the plates."),
    (("build",), ("copper plate", "copper plates"), "build", "stone-furnace", "", "I'll put a furnace down for the plates."),
    (("build",), ("iron",), "build", "burner-mining-drill", "iron-ore", "I'll put a drill on the iron."),
    (("build",), ("copper",), "build", "burner-mining-drill", "copper-ore", "I'll put a drill on the copper."),
    ((), ("iron plate", "iron plates"), "smelt", "iron-plate", "iron-ore", "I'll get iron plates."),
    ((), ("copper plate", "copper plates"), "smelt", "copper-plate", "copper-ore", "I'll get copper plates."),
    ((), ("gear",), "craft", "iron-gear-wheel", "", "I'll make gears."),
    ((), ("belt",), "craft", "transport-belt", "", "I'll make belts."),
    ((), ("inserter",), "craft", "inserter", "", "I'll make inserters."),
    ((), ("furnace",), "build", "stone-furnace", "", "I'll put a furnace down."),
    ((), ("drill", "miner"), "build", "burner-mining-drill", "iron-ore", "I'll put a drill down."),
    ((), ("assembler",), "build", "assembling-machine-1", "", "I'll put an assembler down."),
    ((), ("want to build this", "lets build this", "let's build this", "let us build this"), "help", "", "", "Ok. Let's build it."),
    ((), ("build", "place this", "blueprint", "ghost"), "build", "", "", "I'll build that."),
    ((), ("coal",), "mine", "coal", "coal", "I'll get coal."),
    ((), ("stone",), "mine", "stone", "stone", "I'll get stone."),
    ((), ("copper",), "mine", "copper-ore", "copper-ore", "I'll get the copper."),
    ((), ("iron",), "mine", "iron-ore", "iron-ore", "I'll get the iron."),
    ((), ("get this thing", "help me get this", "get this"), "mine", "", "", "I'll get what's closest and stay with it."),
    ((), ("follow me", "come here", "stay with me"), "follow", "", "", "I'll stay with you."),
)

_ASK_RE = re.compile(
    r"\b(?:get|grab|mine|fetch|bring|collect|smelt|make|craft|build|place|gather|gathering|need|want|use|exclude|reach|wall|clear|work|follow|give|research|power|low|inventory|suit|armor|have|stock|buffer|defend|checkpoint|guard|protect|secure|expand|outpost|claim|space|rocket|launch|automate|plan|relax|keep|handle|stay|bugs)\b|\bhelp me\b|\bdon't use\b|\bdo not use\b|\bdon't follow\b|\bstop following\b|\bno nukes\b|\btake over\b|\brun the base\b|\bstand down\b|\bhold position\b|\bmax out\b|\bon your own\b|\bfill this\b",
    re.I,
)

_CONTROL_HEAD = r"""
local STEP_IN_ON_LOAD = false
local PENDING_TASK = ""
local FILE_DROPOFF = nil
local store = storage
pcall(helpers.write_file, "silva_loader.txt", "ready\n", false)

local function bucket()
  if store == nil then
    return global
  end
  return store
end

local function face(dx, dy)
  if math.abs(dx) > math.abs(dy) then
    if dx >= 0 then return defines.direction.east end
    return defines.direction.west
  end
  if dy >= 0 then return defines.direction.south end
  return defines.direction.north
end

local function note(line)
  pcall(helpers.write_file, "silva_status.txt", line .. "\n", false)
  local ok, data = pcall(bucket)
  if not ok or type(data) ~= "table" then
    return
  end
  data.recent = data.recent or {}
  if data.recent[#data.recent] ~= line then
    table.insert(data.recent, line)
  end
  while #data.recent > 4 do
    table.remove(data.recent, 1)
  end
  pcall(helpers.write_file, "silva_recent.txt", table.concat(data.recent, "\n") .. "\n", false)
end

local function inv_index(name)
  local inventory = defines.inventory
  if type(inventory) ~= "table" then
    return nil
  end
  local aliases = {
    fuel = {"fuel", "furnace_fuel"},
    furnace_fuel = {"fuel", "furnace_fuel"},
    furnace_source = {"crafter_input", "furnace_source", "assembling_machine_input"},
    furnace_result = {"crafter_output", "furnace_result", "assembling_machine_output"},
    crafter_input = {"crafter_input", "furnace_source", "assembling_machine_input"},
    crafter_output = {"crafter_output", "furnace_result", "assembling_machine_output"},
  }
  local names = aliases[name] or {name}
  for _, key in pairs(names) do
    local index = inventory[key]
    if type(index) == "number" then
      return index
    end
  end
  return nil
end

local function open_inv(entity, name)
  if not entity or not entity.valid then
    return nil
  end
  local index = inv_index(name)
  if not index then
    return nil
  end
  local ok, inv = pcall(function()
    return entity.get_inventory(index)
  end)
  if ok then
    return inv
  end
  return nil
end

local function furnace_boxes(entity)
  local fuel, source, result = nil, nil, nil
  if not entity or not entity.valid then
    return fuel, source, result
  end
  pcall(function()
    if entity.get_fuel_inventory then
      fuel = entity.get_fuel_inventory()
    end
  end)
  if not fuel then
    fuel = open_inv(entity, "fuel")
  end
  source = open_inv(entity, "crafter_input")
  pcall(function()
    if entity.get_output_inventory then
      result = entity.get_output_inventory()
    end
  end)
  if not result then
    result = open_inv(entity, "crafter_output")
  end
  return fuel, source, result
end

local function move_items(from_inv, to_inv, name, limit)
  if not from_inv or not to_inv or not name or name == "" then
    return 0
  end
  local have = from_inv.get_item_count(name) or 0
  if have < 1 then
    return 0
  end
  local give = math.min(have, limit or have)
  local moved = to_inv.insert({name = name, count = give})
  if type(moved) ~= "number" or moved < 1 then
    return 0
  end
  from_inv.remove({name = name, count = moved})
  return moved
end

local function load_ore(body, furnace, ore_name)
  local main = open_inv(body, "character_main")
  if not main or (main.get_item_count(ore_name) or 0) < 1 then
    return 0
  end
  local give = math.min(main.get_item_count(ore_name), 8)
  local _, source = furnace_boxes(furnace)
  local loaded = move_items(main, source, ore_name, give)
  if loaded > 0 then
    return loaded
  end
  local moved = 0
  pcall(function()
    moved = furnace.insert({name = ore_name, count = give})
  end)
  if type(moved) == "number" and moved > 0 then
    main.remove({name = ore_name, count = moved})
    return moved
  end
  local fuel = open_inv(furnace, "fuel")
  for index = 1, 12 do
    local ok, inv = pcall(function()
      return furnace.get_inventory(index)
    end)
    if ok and inv and inv ~= fuel then
      loaded = move_items(main, inv, ore_name, give)
      if loaded > 0 then
        return loaded
      end
    end
  end
  return 0
end

local function take_product(body, furnace, plate_name)
  if player_placed(furnace) then
    note_leave()
    return 0
  end
  local taken = 0
  local _, _, result = furnace_boxes(furnace)
  if result and (result.get_item_count(plate_name) or 0) > 0 then
    local got = math.min(10, result.get_item_count(plate_name))
    local moved = body.insert({name = plate_name, count = got})
    if type(moved) == "number" and moved > 0 then
      result.remove({name = plate_name, count = moved})
      taken = taken + moved
    end
  end
  if taken > 0 then
    note("taking plates out")
    return taken
  end
  local origin = furnace.position
  local chests = body.surface.find_entities_filtered({position = origin, radius = 8, type = "container"})
  for _, chest in pairs(chests) do
    if chest.valid and not player_placed(chest) then
      local box = open_inv(chest, "chest")
      if box and (box.get_item_count(plate_name) or 0) > 0 then
        local got = math.min(10, box.get_item_count(plate_name))
        local moved = body.insert({name = plate_name, count = got})
        if type(moved) == "number" and moved > 0 then
          box.remove({name = plate_name, count = moved})
          taken = taken + moved
        end
      end
    end
  end
  local arms = body.surface.find_entities_filtered({position = origin, radius = 8, type = "inserter"})
  for _, arm in pairs(arms) do
    if arm.valid and not player_placed(arm) then
      pcall(function()
        local stack = arm.held_stack
        if stack and stack.valid_for_read and stack.name == plate_name and stack.count > 0 then
          local got = stack.count
          local moved = body.insert({name = plate_name, count = got})
          if type(moved) == "number" and moved > 0 then
            stack.count = math.max(0, stack.count - moved)
            taken = taken + moved
          end
        end
      end)
    end
  end
  if taken > 0 then
    note("taking plates from the line")
  end
  return taken
end

local function fuel_machine(body, ent)
  if not ent or not ent.valid then
    return
  end
  if ent.name ~= "burner-inserter" and ent.name ~= "burner-mining-drill" and ent.name ~= "stone-furnace" and ent.name ~= "boiler" then
    return
  end
  local fuel = nil
  pcall(function()
    if ent.get_fuel_inventory then
      fuel = ent.get_fuel_inventory()
    end
  end)
  if not fuel then
    fuel = open_inv(ent, "fuel")
  end
  if not fuel then
    return
  end
  if (fuel.get_item_count("coal") or 0) >= 1 or (fuel.get_item_count("wood") or 0) >= 1 then
    return
  end
  local main = open_inv(body, "character_main")
  if not main then
    return
  end
  local name = "coal"
  if main.get_item_count("coal") < 1 and main.get_item_count("wood") > 0 then
    name = "wood"
  end
  if main.get_item_count(name) < 1 then
    return
  end
  local moved = fuel.insert({name = name, count = 1})
  if moved and moved > 0 then
    main.remove({name = name, count = moved})
    note("fueled the burner")
  end
end

local function take_resource(spot, body, want)
  if not spot or not spot.valid or spot.type ~= "resource" then
    return 0
  end
  local left = spot.amount
  if type(left) ~= "number" or left <= 0 then
    pcall(function()
      if spot.valid then
        spot.destroy()
      end
    end)
    return 0
  end
  local name = spot.name
  local inv = open_inv(body, "character_main")
  if left <= 1 then
    pcall(function()
      if spot.valid then
        spot.destroy()
      end
    end)
    if inv then
      pcall(function() inv.insert({name = name, count = 1}) end)
    end
    return 1
  end
  local take = math.min(want, left - 1)
  if take < 1 then
    return 0
  end
  local ok = pcall(function()
    spot.amount = left - take
  end)
  if not ok then
    return 0
  end
  if inv then
    pcall(function() inv.insert({name = name, count = take}) end)
  end
  return take
end

local function player()
  if game.connected_players and game.connected_players[1] and game.connected_players[1].character then
    return game.connected_players[1]
  end
  if game.players and game.players[1] and game.players[1].character then
    return game.players[1]
  end
  return nil
end

function note_leave()
  local data = bucket()
  if game.tick < (data.leave_tick or 0) + 180 then
    return
  end
  data.leave_tick = game.tick
  note("leaving what you placed")
end

function player_placed(ent)
  if not ent or not ent.valid then
    return false
  end
  local owner = player()
  local data = bucket()
  local id = ent.unit_number
  if id and type(data.player_built) == "table" and data.player_built[id] then
    return true
  end
  local who = nil
  pcall(function() who = ent.last_user end)
  if who and who.valid and owner and who.index == owner.index then
    return true
  end
  return false
end

local function helper_for(owner)
  local data = bucket()
  if not data.joined or data.spawn_hold then
    return nil
  end
  local body = data.helper
  if body and body.valid then
    return body
  end
  local spots = {
    {x = owner.position.x + 6, y = owner.position.y},
    {x = owner.position.x - 6, y = owner.position.y},
    {x = owner.position.x, y = owner.position.y + 6},
    {x = owner.position.x, y = owner.position.y - 6},
    {x = owner.position.x + 8, y = owner.position.y + 4},
  }
  for _, spot in pairs(spots) do
    local ok, created = pcall(function()
      return owner.surface.create_entity({
        name = "character",
        position = spot,
        force = owner.force,
      })
    end)
    if ok and created then
      local dx = created.position.x - owner.position.x
      local dy = created.position.y - owner.position.y
      if math.sqrt(dx * dx + dy * dy) < 3 then
        pcall(function() created.destroy() end)
      else
        data.helper = created
        note("with you")
        return created
      end
    end
  end
  note("could not step in")
  return nil
end

local function dist(a, b)
  local dx = a.x - b.x
  local dy = a.y - b.y
  return math.sqrt(dx * dx + dy * dy)
end

local function mover(body)
  if body.vehicle and body.vehicle.valid then
    return body.vehicle
  end
  return body
end

local function blocked(surface, pos, tank)
  local hits = surface.find_entities_filtered({position = pos, radius = tank and 1.5 or 0.9})
  for _, ent in pairs(hits) do
    if ent.valid then
      local t = ent.type
      if t == "tree" or t == "simple-entity" or t == "cliff" then
        return true
      end
      if t == "assembling-machine" or t == "furnace" or t == "container" or t == "logistic-container" or t == "transport-belt" or t == "underground-belt" or t == "splitter" or t == "inserter" or t == "wall" or t == "gate" or t == "electric-pole" or t == "radar" or t == "lab" or t == "boiler" or t == "generator" or t == "pipe" or t == "pipe-to-ground" or t == "mining-drill" or t == "solar-panel" or t == "accumulator" or t == "roboport" or t == "straight-rail" or t == "curved-rail" or t == "train-stop" or t == "lamp" then
        return true
      end
    end
  end
  local tile = surface.get_tile(pos)
  if tile and tile.valid and tile.name then
    if string.find(tile.name, "cliff", 1, true) or string.find(tile.name, "water", 1, true) or string.find(tile.name, "out-of-map", 1, true) then
      return true
    end
  end
  return false
end

local craft_one
local hold_for_player
local stock_line
local bugs_near

local function step_toward(body, pos)
  local rig = mover(body)
  if dist(rig.position, pos) < 1.8 then
    bucket().walk = nil
    if rig == body then
      body.walking_state = {walking = false, direction = body.direction}
    else
      rig.speed = 0
    end
    return true
  end
  local dx = pos.x - rig.position.x
  local dy = pos.y - rig.position.y
  local data = bucket()
  data.walk = {x = pos.x, y = pos.y}
  data.aim = math.atan2(dx, -dy)
  return false
end

local function nearest(surface, pos, name, radius)
  local found = surface.find_entities_filtered({position = pos, radius = radius, name = name})
  local best = nil
  local best_d = 1e12
  for _, ent in pairs(found) do
    if ent.valid then
      local d = dist(pos, ent.position)
      if d < best_d then
        best = ent
        best_d = d
      end
    end
  end
  return best
end

local function count_of(body, name)
  local inv = body.get_inventory(defines.inventory.character_main)
  if not inv then return 0 end
  return inv.get_item_count(name)
end

local function take_from(owner, body, name, count)
  if not owner.remove_item then return 0 end
  local have = owner.get_item_count(name)
  local moving = math.min(have, count)
  if moving <= 0 then return 0 end
  local removed = owner.remove_item({name = name, count = moving})
  if removed > 0 then
    body.insert({name = name, count = removed})
  end
  return removed
end

local function hand(owner, body, name)
  local inv = body.get_inventory(defines.inventory.character_main)
  if not inv or name == "" then return end
  local have = inv.get_item_count(name)
  if have <= 0 then return end
  local moved = owner.insert({name = name, count = have})
  if moved > 0 then
    inv.remove({name = name, count = moved})
  end
end

"""

_CONTROL_TAIL = r"""
local function set_task(owner, task, said)
  local data = bucket()
  if task.kind == "help" then
    local cur = data.task
    local kind = cur and cur.kind or ""
    if kind ~= "" and kind ~= "stay" and kind ~= "help" and kind ~= "follow" then
      data.paused_task = {kind = kind, item = cur.item or "", ore = cur.ore or ""}
    end
    data.help_seen = nil
    note("ok lets build it")
  end
  data.task = task
  data.watch = nil
  data.step = "go"
  data.fuel_job = nil
  data.ore_job = nil
  data.section = nil
  data.hold_position = nil
  data.outpost_target = nil
  data.build_at = nil
  data.manual_outpost = task.kind == "outpost"
  data.outpost_cache = nil
  if owner and (task.kind == "help" or task.kind == "build") then
    data.build_at = {x = owner.position.x, y = owner.position.y}
  end
  if owner and (task.kind == "defend" or task.kind == "stock" or task.kind == "space" or task.kind == "expand" or task.kind == "outpost" or task.kind == "gather") then
    local body = data.helper
    local here = body and body.valid and owner.surface and body.surface and body.surface.index == owner.surface.index and dist(body.position, owner.position) < 80
    if here then
      data.base = {x = owner.position.x, y = owner.position.y}
    end
  end
  if owner and task.kind == "gather" then
    data.gather_at = {x = owner.position.x, y = owner.position.y}
    data.gather_phase = "stock"
    data.gather_spots = nil
    data.gather_ore = nil
    data.gather_i = 1
    data.gather_belt_n = 1
    data.gather_chain_i = 1
    data.gather_sink = nil
    data.gather_smelt = false
  end
  if owner and task.kind == "outpost" then
    data.outposts_seeded = nil
    ai.seed_outposts(owner, data.base)
  end
  if owner and task.kind == "auto" then
    data.base = {x = owner.position.x, y = owner.position.y}
    data.auto_mode = true
  end
  if owner and task.kind == "standdown" then
    data.auto_mode = false
    data.hold_position = true
    data.task = {kind = "stay", item = "", ore = ""}
  end
  if owner and said and said ~= "" then
    pcall(function() owner.print(said) end)
  end
  note((task.kind or "follow") .. " " .. (task.item or ""))
end

local function mine_name(body, owner, name, goal, at)
  local data = bucket()
  local cap = data.reach or 40
  local spot = nil
  if at then
    spot = nearest(body.surface, at, name, 60)
  end
  spot = spot or nearest(body.surface, body.position, name, cap)
  if not spot then
    -- Search around her own work area, not around the host.  The old check
    -- abandoned the ore patch the moment the host walked away from it.
    local home = data.home or data.base or data.gather_at or data.dropoff
    if home then
      spot = nearest(body.surface, home, name, 200)
    end
  end
  if not spot then
    -- Search around the patch she is already working on before giving up.
    local hint = data.expand_target or data.gather_at or data.dropoff
    if hint and hint.x then
      spot = nearest(body.surface, hint, name, 260)
    end
  end
  if not spot then
    pcall(function() body.mining_state = {mining = false} end)
    -- Do not stand still with "no ore close by".  Walk back toward her own
    -- work area and look from there, so the job keeps making progress.
    local back = data.base or data.home or data.dropoff
    if back and back.x and dist(body.position, back) > 12 then
      step_toward(body, back)
      note("going back to look for " .. name)
      return false
    end
    data.walk = nil
    pcall(function() body.walking_state = {walking = false, direction = body.direction} end)
    note("no " .. name .. " close by")
    return false
  end
  if dist(body.position, spot.position) > 2.2 then
    pcall(function() body.mining_state = {mining = false} end)
    step_toward(body, spot.position)
    return false
  end
  body.walking_state = {walking = false, direction = body.direction}
  pcall(function() body.mining_state = {mining = false} end)
  take_resource(spot, body, 4)
  return count_of(body, name) >= goal
end

local function coal_flowing(body)
  if count_of(body, "coal") >= 20 then
    return true
  end
  local drills = body.surface.find_entities_filtered({position = body.position, radius = 48, type = "mining-drill", limit = 10})
  for _, drill in pairs(drills) do
    if drill.valid and drill.mining_target and drill.mining_target.valid and drill.mining_target.name == "coal" then
      return true
    end
  end
  return false
end

local function line_step(data)
  if data.clean_layout then
    return 1, 0
  end
  local steps = data.host_steps
  if type(steps) == "table" and #steps >= 2 then
    local a = steps[#steps - 1]
    local b = steps[#steps]
    local dx = (b.x or 0) - (a.x or 0)
    local dy = (b.y or 0) - (a.y or 0)
    if math.abs(dx) >= math.abs(dy) and math.abs(dx) > 0.2 then
      if dx >= 0 then return 1, 0 end
      return -1, 0
    end
    if math.abs(dy) > 0.2 then
      if dy >= 0 then return 0, 1 end
      return 0, -1
    end
  end
  return 1, 0
end

local function open_resource(body, ore)
  if not ore or not ore.valid then
    return true
  end
  local data = bucket()
  data.patch_open = data.patch_open or {}
  local resources = body.surface.find_entities_filtered({position = ore.position, radius = 56, name = ore.name, limit = 240})
  local minx, miny, maxx, maxy = ore.position.x, ore.position.y, ore.position.x, ore.position.y
  for _, res in pairs(resources) do
    if res.valid then
      local x, y = res.position.x, res.position.y
      if x < minx then minx = x end
      if y < miny then miny = y end
      if x > maxx then maxx = x end
      if y > maxy then maxy = y end
    end
  end
  local key = ore.name .. ":" .. tostring(math.floor(minx)) .. ":" .. tostring(math.floor(miny))
  if data.patch_open[key] then
    return true
  end
  -- Clear the whole patch and a ring around it, not one chunk and not only the tiles the ore sits on.
  local margin = 5
  local cx = (minx + maxx) / 2
  local cy = (miny + maxy) / 2
  local reach = math.max(maxx - minx, maxy - miny) / 2 + margin + 4
  local function in_area(pos)
    return pos.x >= minx - margin and pos.x <= maxx + margin and pos.y >= miny - margin and pos.y <= maxy + margin
  end
  local target = nil
  local best = 1e9
  local function consider(ent)
    if not ent or not ent.valid or not in_area(ent.position) then
      return
    end
    local skip_key = tostring(math.floor(ent.position.x)) .. ":" .. tostring(math.floor(ent.position.y))
    if data.clear_skip and data.clear_skip[skip_key] then
      return
    end
    local away = dist(body.position, ent.position)
    if away < best then
      target = ent
      best = away
    end
  end
  for _, kind in pairs({"tree", "simple-entity"}) do
    local found = body.surface.find_entities_filtered({position = {x = cx, y = cy}, radius = reach, type = kind, limit = 200})
    for _, ent in pairs(found) do
      consider(ent)
    end
  end
  for _, rock_name in pairs({"big-rock", "huge-rock", "big-sand-rock", "big-volcanic-rock"}) do
    local rocks = body.surface.find_entities_filtered({position = {x = cx, y = cy}, radius = reach, name = rock_name, limit = 40})
    for _, ent in pairs(rocks) do
      consider(ent)
    end
  end
  if not target then
    data.patch_open[key] = true
    note("resource patch is open")
    return true
  end
  local beside_drill = nearest(body.surface, target.position, "burner-mining-drill", 2.4) or nearest(body.surface, target.position, "electric-mining-drill", 2.4)
  local away = dist(body.position, target.position)
  data.clear_try = data.clear_try or {}
  local tkey = tostring(math.floor(target.position.x)) .. ":" .. tostring(math.floor(target.position.y))
  if away > 2.2 and not beside_drill then
    data.clear_try[tkey] = (data.clear_try[tkey] or 0) + 1
    if data.clear_try[tkey] < 6 or away > 6 then
      step_toward(body, target.position)
      note("clearing the resource")
      return false
    end
  end
  local kind = target.type
  pcall(function() body.mine_entity(target) end)
  if target.valid then
    data.clear_skip = data.clear_skip or {}
    data.clear_skip[tkey] = true
    data.keep_trying = true
    step_toward(body, {x = target.position.x + 3, y = target.position.y + 2})
    note("trying another way")
    return false
  end
  if kind == "tree" then
    note("cleared a tree")
  else
    note("cleared a rock")
  end
  note("clearing the resource")
  return false
end

local function recipe_on(owner, name)
  local on = false
  pcall(function()
    local recipe = owner.force.recipes[name]
    on = recipe and recipe.enabled or false
  end)
  return on
end

local function extend_smelt_line(body, owner, furnace, plate_name)
  local data = bucket()
  if data.layout_hands_off then
    note("leaving your layout")
    return true
  end
  local dx, dy = line_step(data)
  local flow = face(dx, dy)
  local chain = {}
  local function push(name, pos, dir, role)
    table.insert(chain, {name = name, pos = pos, dir = dir or flow, role = role})
  end
  local function machine_name(name)
    if name == "burner-mining-drill" or name == "electric-mining-drill" then
      if recipe_on(owner, "electric-mining-drill") then
        return "electric-mining-drill"
      end
      return "burner-mining-drill"
    end
    if name == "stone-furnace" or name == "electric-furnace" then
      if recipe_on(owner, "electric-furnace") then
        return "electric-furnace"
      end
      return "stone-furnace"
    end
    return name
  end
  local ore_name = data.line_ore or "iron-ore"
  local ore = nearest(furnace.surface, furnace.position, ore_name, 24)
  local nudge = data.row_nudge or 0
  local origin = ore and ore.position or {x = furnace.position.x - dx * 8, y = furnace.position.y - dy * 8}
  local function ahead(at)
    return {
      x = origin.x + dx * at + dy * nudge,
      y = origin.y + dy * at + dx * nudge,
    }
  end
  local coal = nearest(furnace.surface, origin, "coal", 36)
  if coal and ore_name ~= "coal" then
    local ax = origin.x - coal.position.x
    local ay = origin.y - coal.position.y
    if math.abs(ax) >= math.abs(ay) then
      if ax >= 0 then dx, dy = 1, 0 else dx, dy = -1, 0 end
    else
      if ay >= 0 then dx, dy = 0, 1 else dx, dy = 0, -1 end
    end
    flow = face(dx, dy)
    note("furnace is off the coal")
  end
  push(machine_name("burner-mining-drill"), ahead(0), flow, nil)
  for at = 1, 5 do
    push("transport-belt", ahead(at), flow, nil)
  end
  push("burner-inserter", ahead(6), flow, "input")
  push("wooden-chest", ahead(7), flow, nil)
  push("burner-inserter", ahead(8), flow, "input")
  push("wooden-chest", ahead(9), flow, nil)
  if ore_name ~= "coal" then
    push("burner-inserter", ahead(10), flow, "input")
    push(machine_name("stone-furnace"), ahead(11), flow, nil)
  end
  if bucket().in_craft then
    return true
  end
  if ore and not open_resource(body, ore) then
    return false
  end
  if not stock_line(body) then
    return false
  end
  note("checking the line")
  for _, step in ipairs(chain) do
    if step.name == "assembling-machine-1" then
      local enabled = true
      pcall(function()
        local recipe = owner.force.recipes["assembling-machine-1"]
        if recipe and not recipe.enabled then
          enabled = false
        end
      end)
      if not enabled then
        note("line is waiting on the assembler")
        return true
      end
    end
    local pos = step.pos
    local old_drill = nil
    local old_furnace = nil
    if step.name == "electric-mining-drill" then
      old_drill = nearest(body.surface, pos, "burner-mining-drill", 0.8)
    elseif step.name == "electric-furnace" then
      old_furnace = nearest(body.surface, pos, "stone-furnace", 0.8)
    end
    if (old_drill or old_furnace) and count_of(body, step.name) < 1 then
      craft_one(body, step.name)
      if old_drill then
        note("upgrading the burner")
      else
        note("upgrading the furnace")
      end
      return false
    end
    if old_drill or old_furnace then
      if data.allow_destroy then
        pcall(function()
          if old_drill then old_drill.destroy() end
          if old_furnace then old_furnace.destroy() end
        end)
        if old_drill then
          note("upgrading the burner")
        else
          note("upgrading the furnace")
        end
      else
        data.row_nudge = (data.row_nudge or 0) + 1
        if data.row_nudge > 6 then
          data.row_nudge = 0
        end
        note("trying another spot")
        return false
      end
    end
    local sitting = body.surface.find_entities_filtered({position = pos, radius = 0.45})
    for _, ent in pairs(sitting) do
      if ent.valid and ent.name ~= step.name and ent.type ~= "resource" and ent.type ~= "character" and ent.type ~= "tree" then
        local kind = ent.type
        if kind == "transport-belt" or kind == "inserter" or kind == "container" or kind == "furnace" or kind == "mining-drill" or kind == "assembling-machine" then
          if data.allow_destroy then
            pcall(function() ent.destroy() end)
            note("changing the line")
          else
            data.row_nudge = (data.row_nudge or 0) + 1
            if data.row_nudge > 6 then
              data.row_nudge = 0
            end
            note("trying another spot")
            return false
          end
        end
      end
    end
    if hold_for_player(body, pos) then
      return false
    end
    if bugs_near(body, pos) then
      return false
    end
    if not nearest(body.surface, pos, step.name, 0.8) then
      if count_of(body, step.name) < 1 then
        note("making one " .. step.name .. " for the line")
        craft_one(body, step.name)
        return false
      end
      if dist(body.position, pos) > 3.4 then
        step_toward(body, pos)
        note("placing the line")
        return false
      end
      pcall(function()
        local created = body.surface.create_entity({
          name = step.name,
          position = pos,
          force = owner.force,
          direction = step.dir,
        })
        if created then
          local main = open_inv(body, "character_main")
          if main then
            main.remove({name = step.name, count = 1})
          end
          fuel_machine(body, created)
        end
      end)
      if step.role == "input" then
        note("placing an input inserter")
      elseif step.role == "output" then
        note("placing an output inserter")
      elseif step.name == "wooden-chest" or step.name == "iron-chest" then
        note("placing a chest")
      else
        note("placing the line")
      end
      if not nearest(body.surface, pos, step.name, 0.8) then
        local key = tostring(math.floor(pos.x)) .. ":" .. tostring(math.floor(pos.y))
        data.miss = data.miss or {}
        data.miss[key] = (data.miss[key] or 0) + 1
        if data.miss[key] >= 3 then
          data.walk = nil
          data.row_nudge = (data.row_nudge or 0) + 1
          data.miss[key] = 0
          note("that spot is blocked")
        end
      end
      return false
    end
  end
  local chest = nearest(body.surface, ahead(7), "wooden-chest", 1.2)
  if chest and chest.valid then
    local inv = open_inv(chest, "chest")
    if inv then
      local stored = inv.get_item_count(plate_name)
      if stored >= 1 then
        local take = math.min(10, stored)
        if take > 0 then
          local moved = body.insert({name = plate_name, count = take})
          if moved > 0 then
            inv.remove({name = plate_name, count = moved})
            note("took plates from the chest")
          end
        end
      end
    end
  end
  return true
end

local function pos_key(pos)
  return tostring(math.floor(pos.x * 2)) .. ":" .. tostring(math.floor(pos.y * 2))
end

local function ore_inside(furnace)
  local _, source = furnace_boxes(furnace)
  if not source then
    return nil
  end
  for _, name in pairs({"iron-ore", "copper-ore", "stone", "coal", "iron-plate"}) do
    if (source.get_item_count(name) or 0) > 0 then
      return name
    end
  end
  return nil
end

local function furnace_for_ore(owner, ore_name)
  local data = bucket()
  data.furnace_ore = data.furnace_ore or {}
  -- Search around her base, not around the host, so walking away does not
  -- change which furnaces count as "nearby".
  local home = data.base or data.home or data.dropoff
  if not (home and home.x) then
    home = owner.position
  end
  local list = owner.surface.find_entities_filtered({position = home, radius = 90, type = "furnace", limit = 24})
  local free = nil
  local tagged, tagged_d = nil, 1e9
  local ore = nearest(owner.surface, home, ore_name, 90)
  local anchor = ore and ore.position or home
  for _, ent in pairs(list) do
    if ent.valid then
      local key = pos_key(ent.position)
      local using = ore_inside(ent) or data.furnace_ore[key]
      if using == ore_name then
        data.furnace_ore[key] = ore_name
        local away = dist(ent.position, anchor)
        if away < tagged_d then
          tagged = ent
          tagged_d = away
        end
      end
      if not using and not free then
        local close_ore = nearest(owner.surface, home, ore_name, 90)
        if not close_ore or dist(ent.position, close_ore.position) <= 40 then
          free = ent
        end
      end
    end
  end
  if tagged then
    return tagged
  end
  if free then
    data.furnace_ore[pos_key(free.position)] = ore_name
    return free
  end
  return nil
end

local function chest_stocked(body)
  local chests = body.surface.find_entities_filtered({position = body.position, radius = 50, type = "container", limit = 16})
  for _, chest in pairs(chests) do
    if chest.valid then
      local box = open_inv(chest, "chest")
      if box and ((box.get_item_count("coal") or 0) >= 40 or (box.get_item_count("iron-plate") or 0) >= 20) then
        return true
      end
    end
  end
  return false
end

local function tend_burners(body)
  local found = body.surface.find_entities_filtered({
    position = body.position,
    radius = 40,
    name = {"burner-inserter", "burner-mining-drill"},
    limit = 20,
  })
  for _, ent in pairs(found) do
    fuel_machine(body, ent)
  end
end

local function tend_poles(body, owner)
  local electric = body.surface.find_entities_filtered({position = body.position, radius = 18, name = "inserter", limit = 8})
  if not electric[1] then
    return
  end
  local near_pole = body.surface.find_entities_filtered({position = electric[1].position, radius = 8, type = "electric-pole", limit = 1})
  if near_pole[1] then
    return
  end
  local pole = "small-electric-pole"
  if count_of(body, "substation") > 0 then
    pole = "substation"
  elseif count_of(body, "big-electric-pole") > 0 then
    pole = "big-electric-pole"
  elseif count_of(body, "medium-electric-pole") > 0 then
    pole = "medium-electric-pole"
  elseif count_of(body, pole) < 1 then
    craft_one(body, pole)
    note("placing a power pole")
    return
  end
  local spot = {x = electric[1].position.x + 2, y = electric[1].position.y}
  if dist(body.position, spot) > 3.4 then
    step_toward(body, spot)
    note("placing a power pole")
    return
  end
  pcall(function()
    local created = body.surface.create_entity({name = pole, position = spot, force = owner.force})
    if created then
      local main = open_inv(body, "character_main")
      if main then
        main.remove({name = pole, count = 1})
      end
    end
  end)
  note("placing a power pole")
end

local function player_on(surface, pos)
  local people = surface.find_entities_filtered({position = pos, radius = 1.1, type = "character", limit = 4})
  for _, person in pairs(people) do
    if person.valid and person.player then
      return person
    end
  end
  return nil
end

local function he_built(ent)
  if not ent or not ent.valid or not ent.unit_number then
    return false
  end
  local built = bucket().player_built
  return type(built) == "table" and built[ent.unit_number] == true
end

local function free_player(body, owner)
  local pos = owner.position
  local found = body.surface.find_entities_filtered({position = pos, radius = 1.4, limit = 8})
  for _, ent in pairs(found) do
    if ent.valid and ent ~= body and ent.type ~= "character" and ent.type ~= "resource" and ent.type ~= "tree" and not he_built(ent) then
      if dist(body.position, ent.position) > 3.4 then
        step_toward(body, ent.position)
        note("picking it up so you can move")
        return false
      end
      local name = ent.name
      pcall(function() body.mine_entity(ent) end)
      if ent.valid then
        step_toward(body, {x = ent.position.x + 4, y = ent.position.y + 2})
        note("trying another spot")
        return false
      end
      local main = open_inv(body, "character_main")
      if main then
        pcall(function() main.insert({name = name, count = 1}) end)
      end
      note("picking it up so you can move")
      return false
    end
  end
  note("you can move")
  return true
end

function hold_for_player(body, pos)
  local person = player_on(body.surface, pos)
  if not person then
    return false
  end
  local found = body.surface.find_entities_filtered({position = pos, radius = 0.9, limit = 6})
  for _, ent in pairs(found) do
    if ent.valid and ent ~= person and ent.type ~= "character" and ent.type ~= "resource" and ent.type ~= "tree" then
      local name = ent.name
      pcall(function() body.mine_entity(ent) end)
      if ent.valid then
        step_toward(body, {x = pos.x + 4, y = pos.y + 2})
        note("trying another spot")
        return true
      end
      local main = open_inv(body, "character_main")
      if main then
        pcall(function() main.insert({name = name, count = 1}) end)
      end
      note("picking it up so you can move")
      return true
    end
  end
  local data = bucket()
  data.hold_n = (data.hold_n or 0) + 1
  if data.hold_n > 3 then
    data.hold_n = 0
    step_toward(body, {x = pos.x + 4, y = pos.y + 2})
    note("moving around you")
    return true
  end
  note("waiting for you to move")
  return true
end

function stock_line(body)
  if bucket().in_craft then
    return true
  end
  for _, name in ipairs({"wooden-chest", "burner-inserter", "transport-belt"}) do
    if count_of(body, name) < 1 then
      if craft_one(body, name) then
        note("grabbing what the line needs")
      end
      return false
    end
  end
  return true
end

local function starter_home(owner)
  local data = bucket()
  if data.home and data.home.x then
    return data.home
  end
  local acc_x, acc_y, count = 0, 0, 0
  for _, name in pairs({"iron-ore", "copper-ore", "coal", "stone"}) do
    local ore = nearest(owner.surface, owner.position, name, 80)
    if ore then
      acc_x = acc_x + ore.position.x
      acc_y = acc_y + ore.position.y
      count = count + 1
    end
  end
  if count < 1 then
    data.home = {x = owner.position.x, y = owner.position.y}
  else
    data.home = {x = acc_x / count, y = acc_y / count}
  end
  return data.home
end

function bugs_near(body, pos)
  local found = body.surface.find_entities_filtered({position = pos, radius = 16, force = "enemy", limit = 3})
  if found[1] and found[1].valid then
    note("bugs near the build")
    pcall(function()
      body.shooting_state = {state = defines.shooting.shooting_enemies, position = found[1].position}
    end)
    return true
  end
  return false
end

local function middle_spot(body, owner)
  local home = starter_home(owner)
  local offsets = {{6, 2}, {-6, 2}, {6, -2}, {-6, -2}, {0, 8}, {8, 0}}
  for _, off in ipairs(offsets) do
    local pos = {x = home.x + off[1], y = home.y + off[2]}
    local ore = body.surface.find_entities_filtered({position = pos, radius = 1.2, type = "resource", limit = 1})
    local busy = body.surface.find_entities_filtered({position = pos, radius = 0.8, limit = 1})
    if not ore[1] and not busy[1] then
      return pos
    end
  end
  return {x = home.x + 6, y = home.y + 2}
end

local function pull_outside(body, owner)
  local data = bucket()
  local haul = data.haul_back
  if haul and haul ~= "" then
    local spot = middle_spot(body, owner)
    if dist(body.position, spot) > 3.2 then
      step_toward(body, spot)
      note("moving this back to the middle")
      return true
    end
    local main = open_inv(body, "character_main")
    if not main or main.get_item_count(haul) < 1 then
      data.haul_back = nil
      return false
    end
    local created = nil
    pcall(function()
      created = body.surface.create_entity({name = haul, position = spot, force = owner.force})
    end)
    data.haul_back = nil
    if created and created.valid then
      pcall(function() main.remove({name = haul, count = 1}) end)
      note("placing it back in the middle")
      return true
    end
    note("trying another spot")
    return false
  end
  local home = starter_home(owner)
  data.outside_skip = data.outside_skip or {}
  local list = body.surface.find_entities_filtered({position = home, radius = 110, force = owner.force, limit = 30})
  for _, ent in pairs(list) do
    if ent.valid and dist(ent.position, home) > 48 then
      local kind = ent.type
      local skipped = ent.unit_number and data.outside_skip[ent.unit_number]
      if not skipped and (kind == "mining-drill" or kind == "furnace" or kind == "container") and not player_placed(ent) then
        if dist(body.position, ent.position) > 3.4 then
          step_toward(body, ent.position)
          note("moving this back to the middle")
          return true
        end
        local name = ent.name
        pcall(function() body.mine_entity(ent) end)
        if ent.valid then
          if ent.unit_number then
            data.outside_skip[ent.unit_number] = true
          end
          note("trying another spot")
          return false
        end
        data.haul_back = name
        note("moving this back to the middle")
        return true
      end
    end
  end
  return false
end

local function wood_box_spot(body, owner)
  local home = starter_home(owner)
  local offsets = {
    {10, 0}, {-10, 0}, {0, 10}, {0, -10},
    {8, 8}, {-8, 8}, {8, -8}, {-8, -8},
    {12, 4}, {-12, 4},
  }
  for _, off in ipairs(offsets) do
    local pos = {x = home.x + off[1], y = home.y + off[2]}
    local ore = body.surface.find_entities_filtered({position = pos, radius = 3, type = "resource", limit = 1})
    local tree = body.surface.find_entities_filtered({position = pos, radius = 1.4, type = "tree", limit = 1})
    if not ore[1] and not tree[1] then
      return pos
    end
  end
  return {x = home.x + 12, y = home.y + 4}
end

local function fuel_extra_wood(body, owner)
  local main = open_inv(body, "character_main")
  if not main or main.get_item_count("wood") < 1 then
    return true
  end
  local list = body.surface.find_entities_filtered({position = body.position, radius = 30, limit = 24})
  for _, ent in pairs(list) do
    if ent.valid and not player_placed(ent) and (ent.type == "furnace" or ent.type == "mining-drill" or ent.type == "inserter") then
      local fuel = open_inv(ent, "fuel")
      if fuel and fuel.can_insert({name = "wood", count = 1}) then
        if dist(body.position, ent.position) > 3.4 then
          step_toward(body, ent.position)
          note("putting the extra wood in the burner")
          return false
        end
        local give = main.get_item_count("wood")
        local moved = fuel.insert({name = "wood", count = give})
        if type(moved) == "number" and moved > 0 then
          main.remove({name = "wood", count = moved})
        end
        note("putting the extra wood in the burner")
        return count_of(body, "wood") < 1
      end
    end
  end
  return true
end

local function coal_anchor(owner)
  local home = starter_home(owner)
  local coal = nearest(owner.surface, home, "coal", 80)
  if coal then
    return coal.position
  end
  return home
end

local function chest_can_take(ent, name)
  if not ent or not ent.valid then
    return false
  end
  local box = open_inv(ent, "chest")
  return box and box.can_insert({name = name or "wood", count = 1})
end

local function first_chest_stack(box)
  local ok, contents = pcall(function() return box.get_contents() end)
  if not ok or type(contents) ~= "table" then
    return nil, 0
  end
  if contents[1] and contents[1].name then
    for _, stack in pairs(contents) do
      if stack.name and (stack.count or 0) > 0 then
        return stack.name, stack.count
      end
    end
    return nil, 0
  end
  for name, count in pairs(contents) do
    if type(count) == "number" and count > 0 then
      return name, count
    end
  end
  return nil, 0
end

local function chest_has_items(ent)
  local box = open_inv(ent, "chest")
  if not box then
    return false
  end
  local name = first_chest_stack(box)
  return name ~= nil
end

local function is_wood_store(body, ent)
  if not ent or not ent.valid or player_placed(ent) then
    return false
  end
  local data = bucket()
  if ent.unit_number and type(data.wood_ids) == "table" and data.wood_ids[ent.unit_number] then
    return true
  end
  if ent.unit_number and data.coal_chest_id == ent.unit_number then
    return true
  end
  local near = body.surface.find_entities_filtered({position = ent.position, radius = 2.2, limit = 10})
  for _, other in pairs(near) do
    if other.valid and other.unit_number ~= ent.unit_number then
      local kind = other.type
      if kind == "inserter" or kind == "transport-belt" or kind == "mining-drill" or kind == "furnace" or kind == "assembling-machine" then
        return false
      end
    end
  end
  local under = body.surface.find_entities_filtered({position = ent.position, radius = 1.4, type = "resource", limit = 1})
  return not under[1]
end

local function remember_wood_chest(ent, as_coal)
  if not ent or not ent.valid or not ent.unit_number then
    return
  end
  local data = bucket()
  data.wood_ids = data.wood_ids or {}
  data.wood_ids[ent.unit_number] = true
  data.store_log = data.store_log or {}
  table.insert(data.store_log, {x = ent.position.x, y = ent.position.y})
  while #data.store_log > 40 do
    table.remove(data.store_log, 1)
  end
  if as_coal or not data.coal_chest_id then
    data.coal_chest_id = ent.unit_number
  end
end

local function her_wood_chests(body, owner)
  local data = bucket()
  if data.dropoff and data.dropoff.x then
    local anchor = data.dropoff
    local found = {}
    for _, kind in ipairs({"container", "logistic-container"}) do
      local batch = body.surface.find_entities_filtered({
        position = anchor,
        radius = 28,
        type = kind,
        limit = 16,
      })
      for _, ent in pairs(batch) do
        table.insert(found, ent)
      end
    end
    if data.dropoff_chest and game.get_entity_by_unit_number then
      local pinned = game.get_entity_by_unit_number(data.dropoff_chest)
      if pinned and pinned.valid then
        local seen = false
        for _, ent in pairs(found) do
          if ent.unit_number == pinned.unit_number then
            seen = true
            break
          end
        end
        if not seen then
          table.insert(found, pinned)
        end
      end
    end
    local list = {}
    for _, ent in pairs(found) do
      if ent.valid then
        table.insert(list, ent)
      end
    end
    local primary = nil
    if data.dropoff_chest then
      for _, ent in pairs(list) do
        if ent.unit_number == data.dropoff_chest then
          primary = ent
          break
        end
      end
    end
    if not primary then
      local best_d = 1e9
      for _, ent in pairs(list) do
        local away = dist(ent.position, anchor)
        if away < best_d then
          primary = ent
          best_d = away
        end
      end
      if primary and primary.unit_number then
        data.dropoff_chest = primary.unit_number
      end
    end
    table.sort(list, function(a, b)
      if primary and a.unit_number == primary.unit_number then
        return true
      end
      if primary and b.unit_number == primary.unit_number then
        return false
      end
      return dist(a.position, anchor) < dist(b.position, anchor)
    end)
    return list, anchor
  end
  local anchor = coal_anchor(owner)
  local found = body.surface.find_entities_filtered({
    position = anchor,
    radius = 40,
    name = "wooden-chest",
    limit = 20,
  })
  local list = {}
  for _, ent in pairs(found) do
    if is_wood_store(body, ent) then
      table.insert(list, ent)
    end
  end
  local coal_ent = nil
  for _, ent in pairs(list) do
    if ent.unit_number and ent.unit_number == data.coal_chest_id then
      coal_ent = ent
      break
    end
  end
  if not coal_ent then
    local best, best_d = nil, 1e9
    for _, ent in pairs(list) do
      local away = dist(ent.position, anchor)
      if away < best_d then
        best = ent
        best_d = away
      end
    end
    if best then
      remember_wood_chest(best, true)
      coal_ent = best
    else
      data.coal_chest_id = nil
    end
  end
  table.sort(list, function(a, b)
    if coal_ent and a.unit_number == coal_ent.unit_number then
      return true
    end
    if coal_ent and b.unit_number == coal_ent.unit_number then
      return false
    end
    return dist(a.position, anchor) < dist(b.position, anchor)
  end)
  return list, anchor
end

local function next_chest_spot(body, owner, anchor)
  local base = anchor or coal_anchor(owner)
  local offsets = {
    {4, 0}, {-4, 0}, {0, 4}, {0, -4},
    {6, 2}, {-6, 2}, {6, -2}, {-6, -2},
    {8, 0}, {0, 8}, {-8, 0}, {0, -8},
    {10, 4}, {-10, 4},
  }
  for _, off in ipairs(offsets) do
    local pos = {x = base.x + off[1], y = base.y + off[2]}
    local ore = body.surface.find_entities_filtered({position = pos, radius = 2.2, type = "resource", limit = 1})
    local tree = body.surface.find_entities_filtered({position = pos, radius = 1.2, type = "tree", limit = 1})
    local box = nearest(body.surface, pos, "wooden-chest", 1.4)
    if not ore[1] and not tree[1] and not box then
      return pos
    end
  end
  return wood_box_spot(body, owner)
end

local function dropoff_spot(body, anchor)
  local offsets = {
    {3, 0}, {-3, 0}, {0, 3}, {0, -3},
    {4, 2}, {-4, 2}, {4, -2}, {-4, -2},
    {6, 0}, {-6, 0}, {0, 6}, {0, -6},
    {6, 3}, {-6, 3}, {6, -3}, {-6, -3},
    {8, 0}, {0, 8}, {-8, 0}, {0, -8},
    {8, 4}, {-8, 4}, {8, -4}, {-8, -4},
  }
  for _, off in ipairs(offsets) do
    local pos = {x = anchor.x + off[1], y = anchor.y + off[2]}
    local ore = body.surface.find_entities_filtered({position = pos, radius = 1.2, type = "resource", limit = 1})
    local tree = body.surface.find_entities_filtered({position = pos, radius = 0.8, type = "tree", limit = 1})
    local box = body.surface.find_entities_filtered({position = pos, radius = 1.2, type = "container", limit = 1})
    if not ore[1] and not tree[1] and not box[1] and dist(pos, anchor) > 0.5 then
      return pos
    end
  end
  return nil
end

local function carried_supply(body)
  local main = open_inv(body, "character_main")
  if not main then
    return nil, 0
  end
  local ok, contents = pcall(function() return main.get_contents() end)
  if not ok or type(contents) ~= "table" then
    return nil, 0
  end
  local keep = {
    wood = true, coal = true, stone = true,
    ["iron-ore"] = true, ["copper-ore"] = true,
    ["iron-plate"] = true, ["copper-plate"] = true, ["steel-plate"] = true,
    ["iron-gear-wheel"] = true, ["copper-cable"] = true,
    ["electronic-circuit"] = true, ["stone-brick"] = true,
  }
  local best, best_n = nil, 0
  local function consider(name, count)
    if type(name) == "string" and type(count) == "number" and keep[name] and count > best_n then
      best = name
      best_n = count
    end
  end
  if contents[1] and contents[1].name then
    for _, stack in pairs(contents) do
      consider(stack.name, stack.count or 0)
    end
  else
    for name, count in pairs(contents) do
      consider(name, count)
    end
  end
  return best, best_n
end

local function store_at_dropoff(body, owner, dump)
  local data = bucket()
  local anchor = data.dropoff
  if not anchor or not anchor.x then
    return true
  end
  local chests = her_wood_chests(body, owner)
  local name, count = carried_supply(body)
  local give = 0
  if name == "wood" and (dump or count >= 10) then
    give = count
  elseif name and count > 16 then
    give = count - 16
  end
  if give < 1 then
    return true
  end
  local active = nil
  for _, ent in ipairs(chests) do
    if chest_can_take(ent, name) then
      active = ent
      break
    end
  end
  if active then
    if dist(body.position, active.position) > 3.4 then
      step_toward(body, active.position)
      note("using the dropoff")
      return false
    end
    local box = open_inv(active, "chest")
    local main = open_inv(body, "character_main")
    if box and main and name then
      local moved = box.insert({name = name, count = give})
      if type(moved) == "number" and moved > 0 then
        main.remove({name = name, count = moved})
      end
    end
    if active.unit_number then
      data.dropoff_chest = active.unit_number
    end
    note("using the dropoff")
    return false
  end
  if give < 1 then
    return true
  end
  local spot = dropoff_spot(body, anchor)
  if not spot then
    note("the dropoff area is full")
    return true
  end
  if count_of(body, "wooden-chest") < 1 then
    ensure_item(body, owner, "wooden-chest", 1, 0)
    note("making another chest for the dropoff")
    return false
  end
  if dist(body.position, spot) > 3.4 then
    step_toward(body, spot)
    note("placing another chest at the dropoff")
    return false
  end
  pcall(function()
    local created = body.surface.create_entity({
      name = "wooden-chest",
      position = spot,
      force = owner.force,
    })
    if created and created.unit_number then
      data.dropoff_chest = created.unit_number
      data.dropoff_ids = data.dropoff_ids or {}
      data.dropoff_ids[created.unit_number] = true
      remember_wood_chest(created, false)
      local main = open_inv(body, "character_main")
      if main then
        main.remove({name = "wooden-chest", count = 1})
      end
    end
  end)
  note("placing another chest at the dropoff")
  return false
end

local function place_wood_chest(body, owner, anchor, another)
  local data = bucket()
  if count_of(body, "wooden-chest") < 1 then
    if count_of(body, "wood") < 2 then
      local chests = her_wood_chests(body, owner)
      for index = #chests, 1, -1 do
        local box = open_inv(chests[index], "chest")
        if box and box.get_item_count("wood") > 0 then
          if dist(body.position, chests[index].position) > 3.4 then
            step_toward(body, chests[index].position)
            note("taking wood back to make a chest")
            return false
          end
          local main = open_inv(body, "character_main")
          local take = math.min(box.get_item_count("wood"), 8)
          if main and take > 0 then
            local moved = main.insert({name = "wood", count = take})
            if type(moved) == "number" and moved > 0 then
              box.remove({name = "wood", count = moved})
            end
          end
          note("taking wood back to make a chest")
          craft_one(body, "wooden-chest")
          return false
        end
      end
      return true
    end
    craft_one(body, "wooden-chest")
    note("building a box for the wood")
    return false
  end
  local spot = next_chest_spot(body, owner, anchor)
  if hold_for_player(body, spot) then
    return false
  end
  if bugs_near(body, spot) then
    return false
  end
  if dist(body.position, spot) > 3.4 then
    step_toward(body, spot)
    if another then
      note("placing another chest for the wood")
    else
      note("placing a chest for the wood")
    end
    return false
  end
  pcall(function()
    local created = body.surface.create_entity({
      name = "wooden-chest",
      position = spot,
      force = owner.force,
    })
    if created then
      remember_wood_chest(created, not another)
      local main = open_inv(body, "character_main")
      if main then
        main.remove({name = "wooden-chest", count = 1})
      end
    end
  end)
  if another then
    note("placing another chest for the wood")
  else
    note("placing a chest for the wood")
  end
  return false
end

local function belts_take_over(body, owner)
  local data = bucket()
  if data.coal_line_done or data.starter_chest_done then
    return true
  end
  local home = starter_home(owner)
  local belts = body.surface.find_entities_filtered({
    position = home,
    radius = 36,
    type = "transport-belt",
    limit = 8,
  })
  local count = 0
  for _, belt in pairs(belts) do
    if belt.valid and not player_placed(belt) then
      count = count + 1
    end
  end
  return count >= 4
end

local function deposit_note(line)
  if bucket().dropoff then
    note("using the dropoff")
  else
    note(line)
  end
end

local function layout_chest(body, ent)
  if not ent or not ent.valid then
    return true
  end
  local data = bucket()
  if data.layout_ids and ent.unit_number and data.layout_ids[ent.unit_number] then
    return true
  end
  if data.dropoff_ids and ent.unit_number and data.dropoff_ids[ent.unit_number] then
    return true
  end
  if data.dropoff and data.dropoff.x and dist(ent.position, data.dropoff) < 20 then
    return true
  end
  local near = body.surface.find_entities_filtered({position = ent.position, radius = 2.2, limit = 12})
  for _, other in pairs(near) do
    if other.valid and other.unit_number ~= ent.unit_number then
      local kind = other.type
      if kind == "inserter" or kind == "transport-belt" or kind == "underground-belt" or kind == "splitter" or kind == "mining-drill" or kind == "furnace" or kind == "assembling-machine" then
        return true
      end
    end
  end
  return false
end

local function old_store_chests(body)
  local data = bucket()
  local list = {}
  local seen = {}
  local function add(ent)
    if not ent or not ent.valid or not ent.unit_number then
      return
    end
    if data.store_skip and (data.store_skip[ent.unit_number] or 0) > 8 then
      return
    end
    if not seen[ent.unit_number] and not layout_chest(body, ent) then
      if ent.type == "container" or ent.type == "logistic-container" then
        seen[ent.unit_number] = true
        table.insert(list, ent)
      end
    end
  end
  if game.get_entity_by_unit_number then
    if data.coal_chest_id then
      add(game.get_entity_by_unit_number(data.coal_chest_id))
    end
    if type(data.wood_ids) == "table" then
      for id, _flag in pairs(data.wood_ids) do
        add(game.get_entity_by_unit_number(id))
      end
    end
  end
  if type(data.store_log) == "table" then
    for _, pos in pairs(data.store_log) do
      if pos and pos.x then
        local found = body.surface.find_entities_filtered({position = pos, radius = 1.2, type = "container", limit = 4})
        for _, ent in pairs(found) do
          add(ent)
        end
      end
    end
  end
  return list
end

local function haul_old_stores(body, owner)
  local data = bucket()
  if not data.coal_store_off and not data.dropoff_override then
    return true
  end
  local haul = data.store_haul
  if type(haul) == "table" and haul.name and data.dropoff and data.dropoff.x then
    local chests = her_wood_chests(body, owner)
    local dest = chests[1]
    if not dest or not dest.valid then
      data.store_haul = nil
    else
      if dist(body.position, dest.position) > 3.4 then
        step_toward(body, dest.position)
        note("emptying the old chest")
        return false
      end
      local box = open_inv(dest, "chest")
      local main = open_inv(body, "character_main")
      local held = main and main.get_item_count(haul.name) or 0
      if box and main and held > 0 and box.can_insert({name = haul.name, count = 1}) then
        local moved = box.insert({name = haul.name, count = held})
        if type(moved) == "number" and moved > 0 then
          main.remove({name = haul.name, count = moved})
        end
        note("using the dropoff")
        data.store_haul = nil
        return false
      end
      data.store_haul = nil
      note("the dropoff chest is full")
      return true
    end
  end
  local old = old_store_chests(body)
  local target = old[1]
  if not target then
    return true
  end
  if layout_chest(body, target) then
    note("leaving the extractor chest")
    return true
  end
  if dist(body.position, target.position) > 3.4 then
    step_toward(body, target.position)
    note("emptying the old chest")
    return false
  end
  if chest_has_items(target) then
    local from = open_inv(target, "chest")
    local main = open_inv(body, "character_main")
    local name, count = nil, 0
    if from then
      name, count = first_chest_stack(from)
    end
    if name and main and count > 0 then
      local have = from.get_item_count(name) or count
      local got = main.insert({name = name, count = have})
      if type(got) == "number" and got > 0 then
        from.remove({name = name, count = got})
        data.store_haul = {name = name, count = got}
      end
    end
    note("emptying the old chest")
    return false
  end
  local picked = target.unit_number
  pcall(function() body.mine_entity(target) end)
  if target.valid then
    data.store_skip = data.store_skip or {}
    local key = picked
    data.store_skip[key] = (data.store_skip[key] or 0) + 1
    if data.store_skip[key] > 8 then
      if data.wood_ids then
        data.wood_ids[key] = nil
      end
      if data.coal_chest_id == key then
        data.coal_chest_id = nil
      end
    end
    note("picking up the old chest")
    return false
  end
  if data.wood_ids and picked then
    data.wood_ids[picked] = nil
  end
  if data.coal_chest_id == picked then
    data.coal_chest_id = nil
  end
  note("picking up the old chest")
  return false
end

local function store_wood(body, owner, dump)
  local data = bucket()
  if data.dropoff and data.dropoff.x then
    data.coal_store_off = true
    data.dropoff_override = true
  end
  if data.coal_store_off or data.dropoff_override or (data.dropoff and data.dropoff.x) then
    if not haul_old_stores(body, owner) then
      return false
    end
    if data.dropoff and data.dropoff.x then
      return store_at_dropoff(body, owner, dump)
    end
    return true
  end
  if belts_take_over(body, owner) then
    data.wood_haul = nil
    if not data.starter_chest_done then
      data.starter_chest_done = true
      note("the starter chest is done, belts carry it from here")
    end
    return true
  end
  local chests, anchor = her_wood_chests(body, owner)
  local primary = chests[1]
  local haul = data.wood_haul
  if type(haul) == "table" and haul.name and haul.dest then
    local dest = nil
    for _, ent in pairs(chests) do
      if ent.unit_number == haul.dest then
        dest = ent
        break
      end
    end
    if not dest or not dest.valid then
      data.wood_haul = nil
    else
      if dist(body.position, dest.position) > 3.4 then
        step_toward(body, dest.position)
        deposit_note("adding it to the chest by the coal")
        return false
      end
      local box = open_inv(dest, "chest")
      local main = open_inv(body, "character_main")
      local held = main and main.get_item_count(haul.name) or 0
      if box and main and held > 0 and box.can_insert({name = haul.name, count = 1}) then
        local give = math.min(held, haul.count or held)
        local moved = box.insert({name = haul.name, count = give})
        if type(moved) == "number" and moved > 0 then
          main.remove({name = haul.name, count = moved})
        end
        deposit_note("adding it to the chest by the coal")
        data.wood_haul = nil
        return false
      end
      note("the coal chest is full")
      data.wood_haul = nil
    end
  end
  if primary and chest_can_take(primary, "wood") then
    for index = 2, #chests do
      local extra = chests[index]
      if extra and extra.valid and chest_has_items(extra) then
        if dist(body.position, extra.position) > 3.4 then
          step_toward(body, extra.position)
          note("picking up the other chest")
          return false
        end
        local from = open_inv(extra, "chest")
        local main = open_inv(body, "character_main")
        local name, count = nil, 0
        if from then
          name, count = first_chest_stack(from)
        end
        if name and main then
          local take = from.get_item_count(name) or count
          local got = main.insert({name = name, count = take})
          if type(got) == "number" and got > 0 then
            from.remove({name = name, count = got})
            data.wood_haul = {name = name, count = got, dest = primary.unit_number}
          end
        end
        deposit_note("adding it to the chest by the coal")
        return false
      end
    end
  end
  local active = nil
  for _, ent in ipairs(chests) do
    if chest_can_take(ent, "wood") then
      active = ent
      break
    end
  end
  local wood = count_of(body, "wood")
  if not active then
    local holding_box = count_of(body, "wooden-chest") > 0
    if not dump and not holding_box and wood < 10 then
      return true
    end
    if wood < 1 and not holding_box then
      return true
    end
    if #chests > 0 then
      note("the coal chest is full")
    end
    return place_wood_chest(body, owner, anchor, #chests > 0)
  end
  if not dump and wood < 10 then
    return true
  end
  if wood < 1 then
    return true
  end
  if dist(body.position, active.position) > 3.4 then
    step_toward(body, active.position)
    if active == primary then
      deposit_note("using the chest by the coal")
    else
      note("storing the wood")
    end
    return false
  end
  local box = open_inv(active, "chest")
  local main = open_inv(body, "character_main")
  if box and main then
    local give = main.get_item_count("wood")
    if give > 0 then
      local moved = box.insert({name = "wood", count = give})
      if type(moved) == "number" and moved > 0 then
        main.remove({name = "wood", count = moved})
      end
      if type(moved) == "number" and moved < give then
        note("the coal chest is full")
        return false
      end
    end
  end
  if active == primary then
    deposit_note("using the chest by the coal")
  else
    note("storing the wood")
  end
  return true
end

local function clear_starter_woods(body, owner)
  local data = bucket()
  local dump = data.woods_clear or count_of(body, "wood") >= 10
  if not store_wood(body, owner, dump) then
    return false
  end
  if data.woods_clear then
    return true
  end
  local home = starter_home(owner)
  local target = nil
  local best = 1e9
  if data.clear_lock then
    local held = body.surface.find_entities_filtered({position = data.clear_lock, radius = 1.2, limit = 6})
    for _, ent in pairs(held) do
      if ent.valid and (ent.type == "tree" or ent.type == "simple-entity") then
        target = ent
        break
      end
    end
    if not target then
      data.clear_lock = nil
    end
  end
  if not target then
    local from = data.clear_from or body.position
    local function consider(ent)
      if ent and ent.valid and (ent.type == "tree" or ent.type == "simple-entity") then
        local skip_key = tostring(math.floor(ent.position.x)) .. ":" .. tostring(math.floor(ent.position.y))
        if data.clear_skip and data.clear_skip[skip_key] then
          return
        end
        local away = dist(from, ent.position)
        if away < best then
          target = ent
          best = away
        end
      end
    end
    for _, name in ipairs({"iron-ore", "copper-ore", "coal", "stone"}) do
      local ore = nearest(owner.surface, home, name, 50)
      if ore then
        for _, kind in ipairs({"tree", "simple-entity"}) do
          local found = body.surface.find_entities_filtered({
            position = ore.position,
            radius = 16,
            type = kind,
            limit = 40,
          })
          for _, ent in pairs(found) do
            consider(ent)
          end
        end
        for _, rock_name in ipairs({"big-rock", "huge-rock", "big-sand-rock", "big-volcanic-rock"}) do
          local rocks = body.surface.find_entities_filtered({
            position = ore.position,
            radius = 16,
            name = rock_name,
            limit = 12,
          })
          for _, ent in pairs(rocks) do
            consider(ent)
          end
        end
      end
    end
  end
  if target then
    data.clear_lock = {x = target.position.x, y = target.position.y}
    data.clear_from = {x = target.position.x, y = target.position.y}
  end
  if not target then
    data.woods_clear = true
    note("woods are clear")
    return store_wood(body, owner, true)
  end
  local kind = target.type
  if dist(body.position, target.position) > 2.2 then
    step_toward(body, target.position)
    note("clearing the woods")
    return false
  end
  pcall(function() body.mine_entity(target) end)
  if target.valid then
    local tkey = tostring(math.floor(target.position.x)) .. ":" .. tostring(math.floor(target.position.y))
    data.clear_try = data.clear_try or {}
    data.clear_try[tkey] = (data.clear_try[tkey] or 0) + 1
    if data.clear_try[tkey] >= 8 then
      data.clear_skip = data.clear_skip or {}
      data.clear_skip[tkey] = true
      data.clear_lock = nil
      data.keep_trying = true
      step_toward(body, {x = target.position.x + 3, y = target.position.y + 2})
      note("trying another way")
    end
  end
  if kind == "tree" then
    note("cleared a tree")
  else
    note("cleared a rock")
  end
  note("clearing the woods")
  return false
end

local function place_step(body, owner, name, pos, dir, role)
  if hold_for_player(body, pos) then
    return false
  end
  if bugs_near(body, pos) then
    return false
  end
  if nearest(body.surface, pos, name, 0.6) then
    local found = nearest(body.surface, pos, name, 0.6)
    fuel_machine(body, found)
    return true
  end
  if count_of(body, name) < 1 then
    if craft_one(body, name) then
      note("making one " .. name .. " for the line")
    end
    return false
  end
  if dist(body.position, pos) > 3.4 then
    step_toward(body, pos)
    note("placing the line")
    return false
  end
  pcall(function()
    local created = body.surface.create_entity({
      name = name,
      position = pos,
      force = owner.force,
      direction = dir,
    })
    if created then
      local main = open_inv(body, "character_main")
      if main then
        main.remove({name = name, count = 1})
      end
      fuel_machine(body, created)
    end
  end)
  if role == "input" then
    note("placing an input inserter")
  elseif role == "output" then
    note("placing an output inserter")
  elseif name == "wooden-chest" then
    note("placing a chest")
  else
    note("placing the line")
  end
  return false
end

local function chest_on(surface, pos)
  if not surface or not pos then
    return nil
  end
  local boxes = surface.find_entities_filtered({position = pos, radius = 0.5, type = "container", limit = 1})
  if boxes[1] and boxes[1].valid then
    return boxes[1]
  end
  local logistic = surface.find_entities_filtered({position = pos, radius = 0.5, type = "logistic-container", limit = 1})
  if logistic[1] and logistic[1].valid then
    return logistic[1]
  end
  return nil
end

local function side_clear(surface, pos, sx, sy, stepx, stepy)
  local bad = 0
  for i = 0, 2 do
    local spot = {x = pos.x + sx + stepx * i, y = pos.y + sy + stepy * i}
    if chest_on(surface, spot) then
      bad = bad + 1
    end
  end
  return bad
end

local function place_underground(body, owner, pos, dir, kind)
  if nearest(body.surface, pos, "underground-belt", 0.5) then
    return true
  end
  if chest_on(body.surface, pos) then
    return false
  end
  if count_of(body, "underground-belt") < 1 then
    ensure_item(body, owner, "underground-belt", 1, 0)
    return false
  end
  if dist(body.position, pos) > 3.4 then
    step_toward(body, pos)
    return false
  end
  local created = false
  pcall(function()
    local ent = body.surface.create_entity({
      name = "underground-belt",
      position = pos,
      force = owner.force,
      direction = dir,
      type = kind,
    })
    if ent then
      created = true
      local main = open_inv(body, "character_main")
      if main then
        main.remove({name = "underground-belt", count = 1})
      end
    end
  end)
  return created
end

local function lay_lane(body, owner, name, pos, stepx, stepy)
  local data = bucket()
  local surface = body.surface
  if data.lane_hop and data.lane_hop.x then
    local along = (pos.x - data.lane_hop.x) * stepx + (pos.y - data.lane_hop.y) * stepy
    if along >= 0 and along < (data.lane_hop_n or 1) then
      return true, 1
    end
    if along >= (data.lane_hop_n or 1) then
      data.lane_hop = nil
      data.lane_hop_n = nil
    end
  end
  local blocked = chest_on(surface, pos)
  if not blocked then
    if data.lane_at and dist(pos, data.lane_at) > 0.6 then
      data.lane_stage = nil
      data.lane_at = nil
    end
    if nearest(surface, pos, name, 0.5) or (name == "transport-belt" and nearest(surface, pos, "underground-belt", 0.5)) then
      return true, 1
    end
    if not place_step(body, owner, name, pos, face(stepx, stepy), nil) then
      return false, 0
    end
    return true, 1
  end
  local left_x, left_y = -stepy, stepx
  local right_x, right_y = stepy, -stepx
  local left_bad = side_clear(surface, pos, left_x, left_y, stepx, stepy)
  local right_bad = side_clear(surface, pos, right_x, right_y, stepx, stepy)
  local gap = 0
  for i = 0, 3 do
    local ahead = {x = pos.x + stepx * i, y = pos.y + stepy * i}
    if chest_on(surface, ahead) then
      gap = i + 1
    else
      break
    end
  end
  local can_under = name == "transport-belt" and gap > 0 and gap <= 3 and recipe_on(owner, "underground-belt") and (left_bad > 0 and right_bad > 0)
  if can_under and (data.lane_under_miss or 0) < 6 then
    local entrance = {x = pos.x - stepx, y = pos.y - stepy}
    local exit_at = {x = pos.x + stepx * gap, y = pos.y + stepy * gap}
    local old = nearest(surface, entrance, "transport-belt", 0.4)
    if old and old.valid and not chest_on(surface, entrance) and not player_placed(old) then
      pcall(function() body.mine_entity(old) end)
    end
    local facing = face(stepx, stepy)
    if not place_underground(body, owner, entrance, facing, "input") then
      data.lane_under_miss = (data.lane_under_miss or 0) + 1
      note("going under the chest")
      return false, 0
    end
    if not place_underground(body, owner, exit_at, facing, "output") then
      data.lane_under_miss = (data.lane_under_miss or 0) + 1
      note("going under the chest")
      return false, 0
    end
    data.lane_under_miss = nil
    data.lane_hop = {x = pos.x, y = pos.y}
    data.lane_hop_n = gap
    note("going under the chest")
    return true, gap
  end
  local sx, sy = left_x, left_y
  if right_bad < left_bad then
    sx, sy = right_x, right_y
  end
  if not data.lane_at or dist(pos, data.lane_at) > 0.6 then
    data.lane_at = {x = pos.x, y = pos.y}
    data.lane_stage = 1
  end
  local stage = data.lane_stage or 1
  local spots = {
    {x = pos.x - stepx + sx, y = pos.y - stepy + sy},
    {x = pos.x + sx, y = pos.y + sy},
    {x = pos.x + stepx + sx, y = pos.y + stepy + sy},
    {x = pos.x + stepx, y = pos.y + stepy},
  }
  if stage > #spots then
    data.lane_stage = nil
    data.lane_at = nil
    note("going around the chest")
    return true, 1
  end
  local target = spots[stage]
  if chest_on(surface, target) then
    data.lane_stage = stage + 1
    note("going around the chest")
    return false, 0
  end
  if not place_step(body, owner, name, target, face(stepx, stepy), nil) then
    note("going around the chest")
    return false, 0
  end
  data.lane_stage = stage + 1
  note("going around the chest")
  if data.lane_stage > #spots then
    data.lane_stage = nil
    data.lane_at = nil
    return true, 1
  end
  return false, 0
end

local function lay_rail(body, owner, pos, stepx, stepy)
  return lay_lane(body, owner, "straight-rail", pos, stepx, stepy)
end

local function resource_here(surface, pos, name)
  if not surface or not pos then
    return false
  end
  local found = surface.find_entities_filtered({position = pos, radius = 0.4, name = name, limit = 1})
  return found[1] ~= nil
end

local function outward_of(surface, origin, name)
  local drills = surface.find_entities_filtered({position = origin, radius = 18, type = "mining-drill", limit = 20})
  for _, drill in pairs(drills) do
    if drill.valid and drill.drop_position and not resource_here(surface, drill.drop_position, name) then
      local ddx = drill.drop_position.x - drill.position.x
      local ddy = drill.drop_position.y - drill.position.y
      if math.abs(ddx) >= math.abs(ddy) then
        return ddx >= 0 and 1 or -1, 0
      end
      return 0, ddy >= 0 and 1 or -1
    end
  end
  local tiles = surface.find_entities_filtered({position = origin, radius = 16, name = name, limit = 50})
  for _, tile in pairs(tiles) do
    if tile.valid then
      for _, step in ipairs({{1, 0}, {-1, 0}, {0, 1}, {0, -1}}) do
        local out = {x = tile.position.x + step[1], y = tile.position.y + step[2]}
        if not resource_here(surface, out, name) then
          return step[1], step[2]
        end
      end
    end
  end
  return 1, 0
end

local function off_ore_start(surface, origin, dx, dy, name)
  local pos = {x = origin.x, y = origin.y}
  for _ = 1, 8 do
    pos = {x = pos.x + dx, y = pos.y + dy}
    if not resource_here(surface, pos, name) then
      return pos
    end
  end
  return pos
end

local function coal_line(body, owner)
  local data = bucket()
  if data.layout_hands_off then
    note("leaving your layout")
    return true
  end
  -- Anchor the coal patch to her base so the target does not move with the host.
  local ore = nearest(owner.surface, starter_home(owner), "coal", data.reach or 70)
  if not ore then
    note("no coal nearby, staying on the task")
    return false
  end
  local dx, dy = line_step(data)
  local feed = nil
  local feed_d = 1e9
  local furnaces = owner.surface.find_entities_filtered({position = ore.position, radius = 40, type = "furnace", limit = 8})
  for _, ent in pairs(furnaces) do
    if ent.valid then
      local away = dist(ent.position, ore.position)
      if away < feed_d then
        feed = ent
        feed_d = away
      end
    end
  end
  if feed then
    local fx = feed.position.x - ore.position.x
    local fy = feed.position.y - ore.position.y
    if math.abs(fx) >= math.abs(fy) then
      if fx >= 0 then dx, dy = 1, 0 else dx, dy = -1, 0 end
    else
      if fy >= 0 then dx, dy = 0, 1 else dx, dy = 0, -1 end
    end
  end
  local ox, oy = outward_of(owner.surface, ore.position, "coal")
  dx, dy = ox, oy
  if not open_resource(body, ore) then
    return false
  end
  local covered = 0
  local open_spot = nil
  local patch = body.surface.find_entities_filtered({position = ore.position, radius = 16, name = "coal", limit = 36})
  for _, res in pairs(patch) do
    if res.valid then
      local spot_key = tostring(math.floor(res.position.x)) .. ":" .. tostring(math.floor(res.position.y))
      local has = nearest(body.surface, res.position, "burner-mining-drill", 2.2) or nearest(body.surface, res.position, "electric-mining-drill", 2.2)
      if has then
        covered = covered + 1
      elseif not (data.skip_coal and data.skip_coal[spot_key]) and not open_spot then
        open_spot = res.position
      end
    end
  end
  if covered < 3 and open_spot then
    if count_of(body, "burner-mining-drill") < 1 then
      craft_one(body, "burner-mining-drill")
      note("making a burner for the coal")
      return false
    end
    if dist(body.position, open_spot) > 3.4 then
      step_toward(body, open_spot)
      note("placing a burner on the coal")
      return false
    end
    if hold_for_player(body, open_spot) then
      return false
    end
    local placed_drill = false
    pcall(function()
      local created = body.surface.create_entity({
        name = "burner-mining-drill",
        position = open_spot,
        force = owner.force,
        direction = face(dx, dy),
      })
      if created then
        placed_drill = true
        local main = open_inv(body, "character_main")
        if main then
          main.remove({name = "burner-mining-drill", count = 1})
        end
        fuel_machine(body, created)
      end
    end)
    if not placed_drill then
      data.skip_coal = data.skip_coal or {}
      data.skip_coal[tostring(math.floor(open_spot.x)) .. ":" .. tostring(math.floor(open_spot.y))] = true
    end
    note("placing a burner on the coal")
    return false
  end
  local drill = nearest(body.surface, ore.position, "burner-mining-drill", 2.5)
  if not drill then
    if count_of(body, "burner-mining-drill") < 1 then
      craft_one(body, "burner-mining-drill")
      note("making a burner for the coal")
      return false
    end
    if dist(body.position, ore.position) > 3.4 then
      step_toward(body, ore.position)
      note("placing a burner on the coal")
      return false
    end
    pcall(function()
      local created = body.surface.create_entity({
        name = "burner-mining-drill",
        position = ore.position,
        force = owner.force,
        direction = face(dx, dy),
      })
      if created then
        local main = open_inv(body, "character_main")
        if main then
          main.remove({name = "burner-mining-drill", count = 1})
        end
        fuel_machine(body, created)
      end
    end)
    note("placing a burner on the coal")
    return false
  end
  fuel_machine(body, drill)
  if not stock_line(body) then
    return false
  end
  note("checking the line")
  local mouth = off_ore_start(body.surface, drill.position, dx, dy, "coal")
  note("output is off the ore")
  local steps = {
    {name = "burner-inserter", at = 0, role = "output"},
  }
  for index = 1, 4 do
    table.insert(steps, {name = "transport-belt", at = index})
  end
  for _, step in ipairs(steps) do
    local pos = {x = mouth.x + dx * step.at, y = mouth.y + dy * step.at}
    if resource_here(body.surface, pos, "coal") then
      pos = off_ore_start(body.surface, pos, dx, dy, "coal")
    end
    if not place_step(body, owner, step.name, pos, face(dx, dy), step.role) then
      return false
    end
  end
  note("joining the output into one line")
  local trunk = {x = mouth.x + dx * 4, y = mouth.y + dy * 4}
  for index = -2, 2 do
    local pos = {x = trunk.x - dy * index, y = trunk.y + dx * index}
    if not resource_here(body.surface, pos, "coal") then
      if not place_step(body, owner, "transport-belt", pos, face(-dy, dx), nil) then
        return false
      end
    end
  end
  local chest_at = {x = trunk.x + dx, y = trunk.y + dy}
  if resource_here(body.surface, chest_at, "coal") then
    chest_at = off_ore_start(body.surface, chest_at, dx, dy, "coal")
  end
  if not place_step(body, owner, "wooden-chest", chest_at, face(dx, dy), nil) then
    return false
  end
  note("coal is on the belt")
  data.coal_line_done = true
  return true
end

local function wall_starter(body, owner)
  local data = bucket()
  if data.walled then
    return true
  end
  local spots = {}
  local home = starter_home(owner)
  for _, name in pairs({"iron-ore", "copper-ore", "coal", "stone"}) do
    local ore = nearest(owner.surface, home, name, 90)
    if ore then
      table.insert(spots, ore.position)
    end
  end
  if #spots < 1 then
    return true
  end
  local minx, miny = spots[1].x, spots[1].y
  local maxx, maxy = minx, miny
  for _, pos in pairs(spots) do
    minx = math.min(minx, pos.x)
    miny = math.min(miny, pos.y)
    maxx = math.max(maxx, pos.x)
    maxy = math.max(maxy, pos.y)
  end
  minx, miny, maxx, maxy = math.floor(minx - 6), math.floor(miny - 6), math.floor(maxx + 6), math.floor(maxy + 6)
  local gate = math.floor((minx + maxx) / 2)
  local function wanted(x, y)
    if y == maxy and math.abs(x - gate) <= 1 then
      return false
    end
    if nearest(body.surface, {x = x, y = y}, "stone-wall", 0.4) then
      return false
    end
    return true
  end
  local spot = nil
  for x = minx, maxx do
    if wanted(x, miny) then
      spot = {x = x, y = miny}
      break
    end
    if wanted(x, maxy) then
      spot = {x = x, y = maxy}
      break
    end
  end
  if not spot then
    for y = miny, maxy do
      if wanted(minx, y) then
        spot = {x = minx, y = y}
        break
      end
      if wanted(maxx, y) then
        spot = {x = maxx, y = y}
        break
      end
    end
  end
  if not spot then
    data.walled = true
    note("starter patch is walled")
    return true
  end
  if count_of(body, "stone-wall") < 1 then
    craft_one(body, "stone-wall")
    note("making walls")
    return false
  end
  if dist(body.position, spot) > 3.4 then
    step_toward(body, spot)
    note("walling the starter patch")
    return false
  end
  pcall(function()
    local created = body.surface.create_entity({name = "stone-wall", position = spot, force = owner.force})
    if created then
      local main = open_inv(body, "character_main")
      if main then
        main.remove({name = "stone-wall", count = 1})
      end
    end
  end)
  note("walling the starter patch")
  return false
end

local function take_drill_coal(body)
  local drills = body.surface.find_entities_filtered({position = body.position, radius = 40, type = "mining-drill", limit = 12})
  local source = nil
  local source_d = 1e9
  for _, drill in pairs(drills) do
    if drill.valid and drill.mining_target and drill.mining_target.valid and drill.mining_target.name == "coal" then
      local away = dist(body.position, drill.position)
      if away < source_d then
        source = drill
        source_d = away
      end
    end
  end
  if not source then
    return 0
  end
  local chest = nil
  local waiting = false
  pcall(function()
    local out = source.get_output_inventory()
    if out and (out.get_item_count("coal") or 0) > 0 then
      waiting = true
    end
  end)
  local boxes = body.surface.find_entities_filtered({position = source.position, radius = 10, type = "container", limit = 6})
  for _, box in pairs(boxes) do
    if box.valid then
      local inv = open_inv(box, "chest")
      if inv and (inv.get_item_count("coal") or 0) > 0 then
        chest = box
        waiting = true
        break
      end
    end
  end
  local drops = body.surface.find_entities_filtered({position = source.position, radius = 6, name = "item-on-ground", limit = 8})
  for _, drop in pairs(drops) do
    if drop.valid and drop.stack and drop.stack.name == "coal" then
      waiting = true
    end
  end
  if not waiting then
    return 0
  end
  local goal = chest or source
  if dist(body.position, goal.position) > 3.4 then
    step_toward(body, goal.position)
    note("taking coal from the extractor")
    return -1
  end
  local got = 0
  local function pull(inv)
    if not inv then
      return
    end
    local have = inv.get_item_count("coal") or 0
    if have < 1 then
      return
    end
    local moved = body.insert({name = "coal", count = math.min(10, have)})
    if moved > 0 then
      inv.remove({name = "coal", count = moved})
      got = got + moved
    end
  end
  pcall(function() pull(source.get_output_inventory()) end)
  if chest then
    pull(open_inv(chest, "chest"))
  end
  for _, drop in pairs(drops) do
    if drop.valid and drop.stack and drop.stack.name == "coal" and drop.stack.count and drop.stack.count > 0 then
      local moved = body.insert({name = "coal", count = math.min(10, drop.stack.count)})
      if moved > 0 then
        got = got + moved
        pcall(function() drop.destroy() end)
      end
    end
  end
  if got > 0 then
    note("taking coal from the extractor")
  end
  return got
end

local function smelt(body, owner, ore_name, plate_name)
  local data = bucket()
  local furnace = furnace_for_ore(owner, ore_name)
  if furnace then
    data.yard = {x = furnace.position.x, y = furnace.position.y}
  end
  if not furnace then
    local home = starter_home(owner)
    local near = owner.surface.find_entities_filtered({position = home, radius = 48, type = "furnace", limit = 12})
    local best, best_d = nil, 1e9
    local ore = nearest(owner.surface, home, ore_name, 90)
    local anchor = ore and ore.position or home
    for _, ent in pairs(near) do
      if ent.valid then
        local away = dist(ent.position, anchor)
        if away < best_d then
          best = ent
          best_d = away
        end
      end
    end
    if best then
      furnace = best
      data.furnace_ore = data.furnace_ore or {}
      data.furnace_ore[pos_key(best.position)] = ore_name
      data.yard = {x = best.position.x, y = best.position.y}
      note("using the furnace already there")
    end
  end
  if not furnace then
    if count_of(body, "stone-furnace") < 1 then
      if count_of(body, "stone") < 5 then
        mine_name(body, owner, "stone", 5)
        note("getting stone for a furnace")
        return false
      end
      craft_one(body, "stone-furnace")
      note("making a furnace")
      return false
    end
    local flow_x, flow_y = line_step(data)
    local side_x, side_y = flow_y, flow_x
    local work_home = starter_home(owner)
    local ore_ent = nearest(owner.surface, work_home, ore_name, 90)
    local row = 0
    if ore_ent then
      local near = owner.surface.find_entities_filtered({position = ore_ent.position, radius = 16, type = "furnace", limit = 12})
      for _, ent in pairs(near) do
        if ent.valid then
          row = row + 1
        end
      end
    end
    local base = ore_ent and ore_ent.position or {x = work_home.x + 4, y = work_home.y + 2}
    local coal_patch = nearest(owner.surface, base, "coal", 40)
    if coal_patch and ore_name ~= "coal" then
      local ax = base.x - coal_patch.position.x
      local ay = base.y - coal_patch.position.y
      if math.abs(ax) >= math.abs(ay) then
        flow_x = ax >= 0 and 1 or -1
        flow_y = 0
      else
        flow_x = 0
        flow_y = ay >= 0 and 1 or -1
      end
    end
    local nudge = data.row_nudge or 0
    local spot = {
      x = base.x + flow_x * 12 + side_x * (row * 4 + nudge),
      y = base.y + flow_y * 12 + side_y * (row * 4 + nudge),
    }
    if coal_patch and dist(spot, coal_patch.position) < 10 then
      spot = {x = spot.x + flow_x * 8, y = spot.y + flow_y * 8}
      note("furnace is off the coal")
    end
    data.yard = {x = spot.x, y = spot.y}
    if dist(spot, owner.position) < 1.6 then
      spot = {x = owner.position.x + 4, y = owner.position.y + 2}
      data.yard = {x = spot.x, y = spot.y}
    end
    if dist(body.position, spot) > 3.4 then
      step_toward(body, spot)
      note("placing a furnace")
      return false
    end
    if dist(spot, owner.position) < 1.6 then
      spot = {x = owner.position.x + 4, y = owner.position.y + 2}
      data.yard = {x = spot.x, y = spot.y}
    end
    if hold_for_player(body, spot) then
      return false
    end
    local placed_furnace = false
    pcall(function()
      local created = body.surface.create_entity({
        name = "stone-furnace",
        position = spot,
        force = owner.force,
      })
      if created then
        placed_furnace = true
        local main = open_inv(body, "character_main")
        if main then
          main.remove({name = "stone-furnace", count = 1})
        end
        data.furnace_ore = data.furnace_ore or {}
        data.furnace_ore[pos_key(created.position)] = ore_name
      end
    end)
    if not placed_furnace then
      data.row_nudge = (data.row_nudge or 0) + 1
      note("trying another spot")
      return false
    end
    note("placed a furnace")
    return false
  end
  local coal_stack = 50
  pcall(function()
    local proto = prototypes.item["coal"]
    if proto and proto.stack_size then
      coal_stack = proto.stack_size
    end
  end)
  if data.fuel_job == "coal" then
    data.fuel_job = nil
    if not data.coal_line_done then
      coal_line(body, owner)
      note("placing a burner on the coal")
      return false
    end
  end
  if data.ore_job == ore_name then
    if count_of(body, ore_name) < 8 then
      mine_name(body, owner, ore_name, 8)
      note("getting ore for the furnace")
      return false
    end
    data.ore_job = nil
  end
  local fuel_box, source_box, result_box = furnace_boxes(furnace)
  local coal_in = fuel_box and fuel_box.get_item_count("coal") or 0
  local wood_in = fuel_box and fuel_box.get_item_count("wood") or 0
  local electric = furnace.name == "electric-furnace"
  local mass_coal = coal_flowing(body)
  local need_fuel = (not electric) and coal_in < 2 and wood_in < 1 and not mass_coal
  local need_ore = not source_box or source_box.get_item_count(ore_name) < 5
  if (not electric) and coal_in < 4 and count_of(body, "coal") < 8 then
    local taken = take_drill_coal(body)
    if taken < 0 then
      return false
    end
    if taken == 0 and count_of(body, "coal") < 4 and not data.coal_line_done then
      mine_name(body, owner, "coal", 8)
      return false
    end
    if taken > 0 then
      note("taking coal from the extractor")
    end
  end
  if (not electric) and (not mass_coal) and need_fuel and count_of(body, "wood") > 0 and count_of(body, "coal") < 1 and not data.coal_line_done then
    if dist(body.position, furnace.position) > 2.2 then
      step_toward(body, furnace.position)
      note("using the wood I have")
      return false
    end
    pcall(function()
      local fuel = open_inv(furnace, "fuel")
      local main = open_inv(body, "character_main")
      if fuel and main and main.get_item_count("wood") > 0 then
        local give = math.min(8, main.get_item_count("wood"))
        local moved = fuel.insert({name = "wood", count = give})
        if moved > 0 then
          main.remove({name = "wood", count = moved})
        end
      end
    end)
    note("using wood to start the furnace")
    return false
  end
  if (not electric) and (not mass_coal) and need_fuel and count_of(body, "wood") < 1 and not data.coal_line_done then
    coal_line(body, owner)
    note("placing a burner on the coal")
    return false
  end
  if (not electric) and mass_coal and coal_in < 2 and count_of(body, "coal") > 0 then
    note("using coal, not wood")
  end
  if need_ore and count_of(body, ore_name) < 5 then
    data.ore_job = ore_name
    mine_name(body, owner, ore_name, 8)
    note("getting ore for the furnace")
    return false
  end
  if dist(body.position, furnace.position) > 3.4 then
    step_toward(body, furnace.position)
    note("going to the furnace")
    return false
  end
  if ore_name == "iron-ore" or ore_name == "copper-ore" or ore_name == "stone" or ore_name == "coal" then
    data.line_ore = ore_name
  end
  pcall(function()
    local fuel = open_inv(furnace, "fuel")
    local main = open_inv(body, "character_main")
    if fuel and main and (fuel.get_item_count("coal") or 0) < 2 then
      move_items(main, fuel, "coal", 5)
    end
  end)
  local loaded = load_ore(body, furnace, ore_name)
  if loaded > 0 then
    data.ore_job = nil
    note("putting ore in the furnace")
  elseif count_of(body, ore_name) > 0 and (not source_box or (source_box.get_item_count(ore_name) or 0) < 1) then
    note("the ore did not go in")
  end
  local took = take_product(body, furnace, plate_name)
  if took < 1 and loaded > 0 and count_of(body, plate_name) < 1 then
    note("smelting")
  end
  local enough = count_of(body, plate_name) >= 5
  if count_of(body, plate_name) >= 2 then
    extend_smelt_line(body, owner, furnace, plate_name)
  end
  if enough then
    return true
  end
  if not result_box then
    local _, _, fresh_result = furnace_boxes(furnace)
    result_box = fresh_result
  end
  local backed = result_box and result_box.get_item_count(plate_name) >= 20
  if backed and data.yard and count_of(body, "stone-furnace") > 0 then
    local list = owner.surface.find_entities_filtered({position = data.yard, radius = 6, type = "furnace", limit = 6})
    local n = 0
    for _, ent in pairs(list) do
      if ent.valid then
        n = n + 1
      end
    end
    if n < 3 then
      local sx, sy = line_step(data)
      local side = {x = data.yard.x + sy * (n * 2), y = data.yard.y + sx * (n * 2)}
      if dist(body.position, side) > 2.2 then
        step_toward(body, side)
        note("placing another furnace beside the first")
        return false
      end
      pcall(function()
        local created = body.surface.create_entity({name = "stone-furnace", position = side, force = owner.force})
        if created then
          local main = open_inv(body, "character_main")
          if main then
            main.remove({name = "stone-furnace", count = 1})
          end
        end
      end)
      note("placing another furnace beside the first")
      return false
    end
  end
  return count_of(body, plate_name) >= 10
end

local ensure_item

local function ingredient_list(name)
  local rows = {}
  pcall(function()
    local recipe = prototypes.recipe[name]
    if not recipe or not recipe.ingredients then
      return
    end
    for _, ing in pairs(recipe.ingredients) do
      local iname = ing.name
      local amount = ing.amount or 1
      local kind = ing.type
      if not iname and type(ing[1]) == "string" then
        iname = ing[1]
        amount = ing[2] or 1
      end
      if type(iname) == "string" and (kind == nil or kind == "item") then
        table.insert(rows, {name = iname, amount = amount})
      end
    end
  end)
  return rows
end

local function build_craft_line(body, owner, product)
  if bucket().yard then
    return true
  end
  local data = bucket()
  local category = "crafting"
  pcall(function()
    local recipe = prototypes.recipe[product]
    if recipe and recipe.category then
      category = recipe.category
    end
  end)
  local machine = "stone-furnace"
  local electric = false
  if category == "smelting" then
    if count_of(body, "electric-furnace") > 0 then
      machine = "electric-furnace"
      electric = true
    elseif count_of(body, "steel-furnace") > 0 then
      machine = "steel-furnace"
    elseif nearest(body.surface, owner.position, "stone-furnace", 24) then
      return true
    end
  elseif count_of(body, "assembling-machine-3") > 0 then
    machine = "assembling-machine-3"
    electric = true
  elseif count_of(body, "assembling-machine-2") > 0 then
    machine = "assembling-machine-2"
    electric = true
  elseif count_of(body, "assembling-machine-1") > 0 then
    machine = "assembling-machine-1"
    electric = true
  else
    note("crafting by hand until an assembler is ready")
    return true
  end
  local spot = data.line_at or {x = owner.position.x + 5, y = owner.position.y}
  data.line_at = spot
  local steps = {
    {name = machine, pos = spot},
    {name = "wooden-chest", pos = {x = spot.x - 2, y = spot.y}},
    {name = "inserter", pos = {x = spot.x - 1, y = spot.y}, dir = defines.direction.east},
    {name = "inserter", pos = {x = spot.x - 3, y = spot.y}, dir = defines.direction.east},
    {name = "transport-belt", pos = {x = spot.x - 4, y = spot.y}, dir = defines.direction.east},
  }
  if electric then
    table.insert(steps, {name = "small-electric-pole", pos = {x = spot.x + 2, y = spot.y}})
  end
  for _, step in pairs(steps) do
    if not nearest(body.surface, step.pos, step.name, 0.8) then
      if count_of(body, step.name) < 1 then
        note("need " .. step.name .. " for the craft line")
        data.building_line = true
        ensure_item(body, owner, step.name, 1, 0)
        data.building_line = nil
        return false
      end
      if dist(body.position, step.pos) > 2.2 then
        step_toward(body, step.pos)
        note("building the craft line")
        return false
      end
      pcall(function()
        local created = body.surface.create_entity({
          name = step.name,
          position = step.pos,
          force = owner.force,
          direction = step.dir,
        })
        if created then
          local main = open_inv(body, "character_main")
          if main then
            main.remove({name = step.name, count = 1})
          end
        end
      end)
      if step.name == "small-electric-pole" then
        note("connecting power")
      else
        note("building the craft line")
      end
      return false
    end
  end
  note("craft line is in")
  return true
end

local function serve_recipe(body, owner, product)
  local ings = ingredient_list(product)
  local n = #ings
  if n < 1 or n > 3 then
    return true
  end
  local enabled = false
  pcall(function()
    local recipe = owner.force.recipes["assembling-machine-1"]
    if recipe and recipe.enabled then
      enabled = true
    end
  end)
  if not enabled then
    note("crafting by hand until an assembler is ready")
    return true
  end
  local data = bucket()
  local origin = data.yard or {x = owner.position.x + 4, y = owner.position.y + 2}
  local dx, dy = line_step(data)
  local sx, sy = dy, dx
  local slot = 0
  if product == "firearm-magazine" then
    slot = 1
  elseif product == "automation-science-pack" then
    slot = 2
  end
  local base = {
    x = origin.x + dx * 10 + sx * slot * 4,
    y = origin.y + dy * 10 + sy * slot * 4,
  }
  local function put(name, pos, dir)
    if nearest(body.surface, pos, name, 0.7) then
      return true
    end
    if count_of(body, name) < 1 then
      return nil
    end
    if dist(body.position, pos) > 2.2 then
      step_toward(body, pos)
      note("placing the craft")
      return false
    end
    pcall(function()
      local created = body.surface.create_entity({
        name = name,
        position = pos,
        force = owner.force,
        direction = dir,
      })
      if created then
        local main = open_inv(body, "character_main")
        if main then
          main.remove({name = name, count = 1})
        end
      end
    end)
    note("placing the craft")
    return false
  end
  local face = defines.direction.east
  if dx < 0 then
    face = defines.direction.west
  elseif dy > 0 then
    face = defines.direction.south
  elseif dy < 0 then
    face = defines.direction.north
  end
  local function step_put(name, pos, dir)
    local placed = put(name, pos, dir)
    if placed == nil then
      note("crafting by hand until an assembler is ready")
      return "hand"
    end
    if not placed then
      return "wait"
    end
    return "ok"
  end
  local first = step_put("assembling-machine-1", base, face)
  if first == "hand" then
    return true
  end
  if first == "wait" then
    return false
  end
  local out_chest = {x = base.x + dx * 2, y = base.y + dy * 2}
  local out_arm = {x = base.x + dx, y = base.y + dy}
  local out_dir = face(out_chest.x - out_arm.x, out_chest.y - out_arm.y)
  note("placing an output inserter")
  if step_put("burner-inserter", out_arm, out_dir) == "wait" then
    return false
  end
  if step_put("wooden-chest", out_chest, face) == "wait" then
    return false
  end
  for index, ing in pairs(ings) do
    local row = index - 1
    local chest_pos = {x = base.x - dx * 3 + sx * row * 2, y = base.y - dy * 3 + sy * row * 2}
    local belt_pos = {x = base.x - dx * 2 + sx * row * 2, y = base.y - dy * 2 + sy * row * 2}
    local arm_pos = {x = base.x - dx + sx * row * 2, y = base.y - dy + sy * row * 2}
    if step_put("wooden-chest", chest_pos, face) == "wait" then
      return false
    end
    if step_put("transport-belt", belt_pos, face) == "wait" then
      return false
    end
    local in_dir = face(base.x - arm_pos.x, base.y - arm_pos.y)
    note("placing an input inserter")
    if step_put("burner-inserter", arm_pos, in_dir) == "wait" then
      return false
    end
    local chest = nearest(body.surface, chest_pos, "wooden-chest", 1)
    if chest and chest.valid and count_of(body, ing.name) > 0 then
      local box = open_inv(chest, "chest")
      local main = open_inv(body, "character_main")
      if box and main then
        local give = math.min(count_of(body, ing.name), ing.amount * 4)
        if give > 0 then
          local moved = box.insert({name = ing.name, count = give})
          if moved > 0 then
            main.remove({name = ing.name, count = moved})
          end
        end
      end
    end
  end
  local asm = nearest(body.surface, base, "assembling-machine-1", 1.2)
  if asm and asm.valid then
    pcall(function()
      asm.set_recipe(product)
      asm.direction = face
    end)
  end
  local done_box = nearest(body.surface, out_chest, "wooden-chest", 1)
  if done_box and done_box.valid then
    local box = open_inv(done_box, "chest")
    if box and box.get_item_count(product) > 0 then
      local got = box.get_item_count(product)
      local moved = body.insert({name = product, count = got})
      if moved > 0 then
        box.remove({name = product, count = moved})
        note("took " .. product .. " from the chest")
      end
    end
  end
  local burners = body.surface.find_entities_filtered({position = base, radius = 8, name = "burner-inserter"})
  for _, arm in pairs(burners) do
    fuel_machine(body, arm)
  end
  note("feeding " .. product)
  return true
end

local function cancel_craft_queue(body)
  pcall(function()
    local size = body.crafting_queue_size or 0
    if size > 0 then
      body.cancel_crafting({index = 1, count = size})
    end
  end)
end

local function hand_craft(body, name, want)
  -- hand craft: her craft queue does not finish on its own
  cancel_craft_queue(body)
  local rows = ingredient_list(name)
  if #rows < 1 then
    return false
  end
  local main = open_inv(body, "character_main")
  if not main then
    return false
  end
  local batches = want or 1
  if batches < 1 then
    batches = 1
  end
  for _, ing in ipairs(rows) do
    local need = ing.amount or 1
    if need < 1 then
      need = 1
    end
    local have = main.get_item_count(ing.name) or 0
    local can = math.floor(have / need)
    if can < batches then
      batches = can
    end
  end
  if batches < 1 then
    return false
  end
  local product = name
  local makes = 1
  pcall(function()
    local recipe = prototypes.recipe[name]
    local out = recipe and recipe.products and recipe.products[1]
    if out and out.name then
      product = out.name
      makes = out.amount or out.amount_min or 1
    end
  end)
  for _, ing in ipairs(rows) do
    main.remove({name = ing.name, count = (ing.amount or 1) * batches})
  end
  main.insert({name = product, count = makes * batches})
  note("crafting " .. name)
  return true
end

local function line_count(ent, name)
  local total = 0
  if not ent or not ent.valid then
    return 0
  end
  pcall(function()
    for index = 1, 2 do
      local row = ent.get_transport_line(index)
      if row then
        total = total + (row.get_item_count(name) or 0)
      end
    end
  end)
  return total
end

local function take_line(ent, main, name, want)
  local moved = 0
  pcall(function()
    for index = 1, 2 do
      if moved >= want then
        return
      end
      local row = ent.get_transport_line(index)
      if row then
        local have = row.get_item_count(name) or 0
        local give = math.min(want - moved, have)
        if give > 0 then
          local removed = row.remove_item({name = name, count = give})
          if type(removed) == "number" and removed > 0 then
            local put = main.insert({name = name, count = removed})
            if type(put) ~= "number" or put < removed then
              local back = removed
              if type(put) == "number" and put > 0 then
                back = removed - put
                moved = moved + put
              end
              if back > 0 then
                row.insert_at_back({name = name, count = back})
              end
            else
              moved = moved + put
            end
          end
        end
      end
    end
  end)
  return moved
end

local function pull_supply(body, name, need)
  local missing = (need or 1) - count_of(body, name)
  if missing < 1 then
    return "have"
  end
  local data = bucket()
  local best, best_d, best_kind = nil, 1e9, nil
  local function nearer(ent, have, kind)
    if ent and ent.valid and have >= 1 then
      local away = dist(body.position, ent.position)
      if away < best_d then
        best = ent
        best_d = away
        best_kind = kind
      end
    end
  end
  local furnaces = body.surface.find_entities_filtered({position = body.position, radius = 42, type = "furnace", limit = 20})
  for _, ent in pairs(furnaces) do
    if ent.valid then
      local tagged = data.furnace_ore and data.furnace_ore[pos_key(ent.position)]
      if (not player_placed(ent)) or tagged then
        local _, _, result = furnace_boxes(ent)
        local have = result and (result.get_item_count(name) or 0) or 0
        nearer(ent, have, "furnace")
      end
    end
  end
  for _, kind in ipairs({"container", "logistic-container"}) do
    local chests = body.surface.find_entities_filtered({position = body.position, radius = 42, type = kind, limit = 24})
    for _, ent in pairs(chests) do
      if ent.valid then
        local box = open_inv(ent, "chest")
        local have = box and (box.get_item_count(name) or 0) or 0
        nearer(ent, have, "chest")
      end
    end
  end
  for _, kind in ipairs({"transport-belt", "underground-belt", "splitter"}) do
    local belts = body.surface.find_entities_filtered({position = body.position, radius = 42, type = kind, limit = 30})
    for _, ent in pairs(belts) do
      if ent.valid then
        nearer(ent, line_count(ent, name), "belt")
      end
    end
  end
  if not best then
    return "none"
  end
  if best_d > 3.2 then
    step_toward(body, best.position)
    note("taking what I need from the line")
    return "walk"
  end
  local main = open_inv(body, "character_main")
  if not main then
    return "none"
  end
  local took = 0
  if best_kind == "furnace" then
    local _, _, result = furnace_boxes(best)
    took = move_items(result, main, name, missing)
  elseif best_kind == "chest" then
    took = move_items(open_inv(best, "chest"), main, name, missing)
  else
    took = take_line(best, main, name, missing)
  end
  if took > 0 then
    note("taking what I need from the line")
  end
  if count_of(body, name) >= (need or 1) then
    return "have"
  end
  if took > 0 then
    return "some"
  end
  return "none"
end

function ensure_item(body, owner, name, count, depth)
  if (depth or 0) > 8 or not name or name == "" then
    return false
  end
  if count_of(body, name) >= count then
    local data = bucket()
    if data.section == name then
      data.section = nil
    end
    return true
  end
  local data = bucket()
  if data.section and data.section ~= name and count_of(body, data.section) < (data.section_need or 1) then
    note("still on " .. data.section)
    return ensure_item(body, owner, data.section, data.section_need or 1, (depth or 0) + 1)
  end
  data.section = name
  data.section_need = count
  if name == "wood" then
    local trees = body.surface.find_entities_filtered({position = body.position, radius = 24, type = "tree", limit = 6})
    local tree = trees[1]
    if tree and tree.valid then
      if dist(body.position, tree.position) > 2.2 then
        step_toward(body, tree.position)
      else
        pcall(function() body.mine_entity(tree) end)
        if tree.valid then
          step_toward(body, {x = tree.position.x + 3, y = tree.position.y + 2})
          note("trying another way")
        end
      end
    end
    note("gathering wood")
    return false
  end
  if name == "iron-ore" or name == "copper-ore" or name == "coal" or name == "stone" then
    mine_name(body, owner, name, count)
    note("gathering " .. name)
    return false
  end
  if name == "iron-plate" or name == "copper-plate" then
    local pulled = pull_supply(body, name, count)
    if pulled == "have" then
      return true
    end
    if pulled == "walk" or pulled == "some" then
      return false
    end
    local ore_name = name == "copper-plate" and "copper-ore" or "iron-ore"
    if smelt(body, owner, ore_name, name) and count_of(body, name) >= count then
      return true
    end
    return false
  end
  if name == "stone-brick" then
    smelt(body, owner, "stone", "stone-brick")
    return false
  end
  if name == "steel-plate" then
    if count_of(body, "iron-plate") < 5 then
      data.section = "iron-plate"
      data.section_need = 5
      note("need iron-plate for steel-plate")
      return ensure_item(body, owner, "iron-plate", 5, (depth or 0) + 1)
    end
    smelt(body, owner, "iron-plate", "steel-plate")
    return false
  end
  local known = false
  pcall(function()
    known = prototypes.recipe[name] ~= nil
  end)
  if not known then
    note("don't know how to make " .. name)
    return false
  end
  for _, ing in ipairs(ingredient_list(name)) do
    if count_of(body, ing.name) < ing.amount then
      local pulled = pull_supply(body, ing.name, ing.amount)
      if pulled == "have" then
        -- enough is already in hand
      elseif pulled == "walk" or pulled == "some" then
        note("taking what I need from the line")
        return false
      else
        data.section = ing.name
        data.section_need = ing.amount
        note("need " .. ing.name .. " for " .. name)
        return ensure_item(body, owner, ing.name, ing.amount, (depth or 0) + 1)
      end
    end
  end
  local hand_only = name == "pistol" or name == "firearm-magazine" or name == "iron-gear-wheel" or name == "transport-belt" or name == "burner-inserter" or name == "stone-furnace" or name == "burner-mining-drill"
  if not hand_only and (depth or 0) == 0 and not data.serving and name ~= "iron-plate" and name ~= "copper-plate" and name ~= "steel-plate" then
    data.serving = true
    local fed = serve_recipe(body, owner, name)
    data.serving = nil
    if not fed then
      return false
    end
  end
  if not hand_only and count >= 5 and not data.building_line then
    data.building_line = true
    local lined = build_craft_line(body, owner, name)
    data.building_line = nil
    if not lined then
      return false
    end
  end
  if hand_craft(body, name, count) and count_of(body, name) >= count then
    return true
  end
  if count_of(body, name) >= count then
    return true
  end
  note("crafting " .. name)
  return false
end

function craft_one(body, recipe)
  local started = false
  pcall(function()
    local owner = player()
    local data = bucket()
    if data.crafting_now == recipe then
      return
    end
    local previous = data.crafting_now
    data.crafting_now = recipe
    data.in_craft = true
    if owner and ensure_item then
      local ready = ensure_item(body, owner, recipe, 1, 0)
      data.crafting_now = previous
      if previous == nil then
        data.in_craft = nil
      end
      started = ready or count_of(body, recipe) >= 1
      return
    end
    data.crafting_now = previous
    if previous == nil then
      data.in_craft = nil
    end
  end)
  return started
end

local function place_item(body, owner, item, ore_name)
  local data = bucket()
  -- Anchor builds to the spot where the job started (or her base), never to
  -- wherever the host happens to be standing now.  Otherwise walking away
  -- moved the whole build.
  local at = data.build_at or data.base or starter_home(owner)
  if count_of(body, item) < 1 then
    take_from(owner, body, item, 1)
  end
  if count_of(body, item) < 1 and item == "stone-furnace" then
    if count_of(body, "stone") < 5 then
      mine_name(body, owner, "stone", 5)
      return false
    end
    craft_one(body, "stone-furnace")
    return false
  end
  if count_of(body, item) < 1 then
    return false
  end
  local spot = {x = at.x + 5, y = at.y + 3}
  if ore_name ~= "" then
    local ore = nearest(owner.surface, at, ore_name, 50)
    if ore then
      spot = ore.position
    end
  end
  if not step_toward(body, spot) then
    return false
  end
  local clutter = body.surface.find_entities_filtered({position = spot, radius = 1.4})
  for _, ent in pairs(clutter) do
    if ent.valid and (ent.type == "tree" or ent.type == "simple-entity" or ent.type == "item-on-ground") then
      pcall(function()
        if ent.valid then
          ent.destroy()
        end
      end)
    end
  end
  local ok, created = pcall(function()
    return owner.surface.create_entity({
      name = item,
      position = spot,
      force = owner.force,
    })
  end)
  if ok and created then
    local inv = body.get_inventory(defines.inventory.character_main)
    if inv then
      inv.remove({name = item, count = 1})
    end
    return true
  end
  return false
end

local function revive_near(body, owner, center)
  local names = {"iron-plate", "copper-plate", "iron-gear-wheel", "transport-belt", "inserter", "stone", "coal", "stone-furnace", "burner-mining-drill"}
  for _, name in pairs(names) do
    if count_of(body, name) < 10 then
      take_from(owner, body, name, 20)
    end
  end
  local at = center or bucket().build_at or bucket().base or starter_home(owner)
  local ghosts = owner.surface.find_entities_filtered({
    position = at,
    radius = 30,
    type = "entity-ghost",
  })
  local any = false
  for _, ghost in pairs(ghosts) do
    any = true
    if ghost.valid and dist(body.position, ghost.position) > 2 then
      step_toward(body, ghost.position)
      return false
    end
    if ghost.valid then
      pcall(function() ghost.revive({}) end)
    end
  end
  return not any
end

local function orders()
  local data = bucket()
  data.orders = data.orders or {use = {}, skip = {}}
  return data.orders
end

local function skipped(name)
  local list = orders()
  return list.skip and list.skip[name] == true
end

local function preferred(name)
  local list = orders()
  return list.use and list.use[name] == true
end

local function apply_order(item)
  local mode, name = string.match(item or "", "^(%w+):(.+)$")
  if not mode or not name then
    return
  end
  local list = orders()
  if name == "nuclear" then
    list.allow_nuclear = mode == "use"
    return
  end
  if mode == "skip" then
    list.skip[name] = true
    list.use[name] = nil
  elseif mode == "use" then
    list.use[name] = true
    list.skip[name] = nil
  end
end

local function ammo_count(body, names)
  local total = 0
  local pockets = {
    body.get_inventory(defines.inventory.character_ammo),
    body.get_inventory(defines.inventory.character_main),
  }
  if body.vehicle and body.vehicle.valid and defines.inventory.car_ammo then
    local trunk = body.vehicle.get_inventory(defines.inventory.car_ammo)
    if trunk then
      table.insert(pockets, trunk)
    end
  end
  for _, inv in pairs(pockets) do
    if inv then
      for _, name in pairs(names) do
        total = total + inv.get_item_count(name)
      end
    end
  end
  return total
end

local GUNS = {
  {name = "submachine-gun", ammo = {"piercing-rounds-magazine", "firearm-magazine"}},
  {name = "shotgun", ammo = {"piercing-shotgun-shell", "shotgun-shell"}},
  {name = "combat-shotgun", ammo = {"piercing-shotgun-shell", "shotgun-shell"}},
  {name = "pistol", ammo = {"piercing-rounds-magazine", "firearm-magazine"}},
  {name = "flamethrower", ammo = {"flamethrower-ammo"}},
  {name = "rocket-launcher", ammo = {"rocket", "explosive-rocket"}},
}

local function pick_gun(body)
  local best = nil
  local best_ammo = 0
  for _, gun in pairs(GUNS) do
    if not skipped(gun.name) then
      local have = ammo_count(body, gun.ammo)
      local rank = have
      if preferred(gun.name) then
        rank = rank + 1000
      end
      if have > 0 and rank > best_ammo then
        best = gun
        best_ammo = rank
      end
    end
  end
  return best, best_ammo
end

local function hold_gun(body, gun)
  if not gun then
    return false
  end
  local guns = body.get_inventory(defines.inventory.character_guns)
  if not guns then
    return false
  end
  local moved = false
  if guns.get_item_count(gun.name) < 1 then
    local main = body.get_inventory(defines.inventory.character_main)
    if not main or main.get_item_count(gun.name) < 1 then
      return false
    end
    main.remove({name = gun.name, count = 1})
    guns.insert({name = gun.name, count = 1})
    moved = true
  end
  if guns.get_item_count(gun.name) < 1 then
    return false
  end
  pcall(function() body.selected_gun_index = 1 end)
  return true, moved
end

local function item_stack(name)
  local size = 100
  pcall(function()
    local proto = prototypes.item[name]
    if proto and proto.stack_size and proto.stack_size > 0 then
      size = proto.stack_size
    end
  end)
  return size
end

local function weapon_ammo_name(body)
  local guns = body.get_inventory(defines.inventory.character_guns)
  local function holding(name)
    return guns and (guns.get_item_count(name) or 0) > 0
  end
  if holding("combat-shotgun") or holding("shotgun") then
    return "shotgun-shell"
  end
  if holding("rocket-launcher") then
    return "rocket"
  end
  return "firearm-magazine"
end

local function fill_weapon_ammo(body)
  local main = open_inv(body, "character_main")
  local ammo = body.get_inventory(defines.inventory.character_ammo)
  if not main or not ammo then
    return
  end
  local name = weapon_ammo_name(body)
  local size = item_stack(name)
  local sitting = ammo.get_item_count(name) or 0
  local spare = main.get_item_count(name) or 0
  if sitting < size and spare > 0 then
    local moved = ammo.insert({name = name, count = math.min(size - sitting, spare)})
    if type(moved) == "number" and moved > 0 then
      main.remove({name = name, count = moved})
      note("loading the ammo slot")
    end
  end
  sitting = ammo.get_item_count(name) or 0
  spare = main.get_item_count(name) or 0
  local reserve = size * 2
  local rig = body.vehicle
  if not rig or not rig.valid or sitting < size or spare <= reserve then
    return
  end
  for _, key in ipairs({"car_ammo", "spidertron_ammo"}) do
    local index = defines.inventory[key]
    if type(index) == "number" then
      local box = rig.get_inventory(index)
      if box then
        local in_rig = box.get_item_count(name) or 0
        local extra = spare - reserve
        if in_rig < size and extra > 0 then
          local ok_fit = true
          pcall(function() ok_fit = box.can_insert({name = name, count = 1}) end)
          if ok_fit then
            local moved = box.insert({name = name, count = math.min(size - in_rig, extra)})
            if type(moved) == "number" and moved > 0 then
              main.remove({name = name, count = moved})
              note("equipping the vehicle")
            end
          end
        end
      end
    end
  end
end

local function ammo_stocked(body)
  local main = open_inv(body, "character_main")
  local ammo = body.get_inventory(defines.inventory.character_ammo)
  if not main or not ammo then
    return false
  end
  local name = weapon_ammo_name(body)
  local size = item_stack(name)
  return (ammo.get_item_count(name) or 0) >= size and (main.get_item_count(name) or 0) >= size * 2
end

local function equip_loadout(body)
  local held, moved_gun = hold_gun(body, {name = "pistol"})
  if not held then
    for _, name in ipairs({"submachine-gun", "shotgun"}) do
      local got, moved = hold_gun(body, {name = name})
      if got then
        held = true
        moved_gun = moved
        break
      end
    end
  end
  fill_weapon_ammo(body)
  if moved_gun then
    note("equipping the pistol")
  end
  return held
end

local function alert_enemy(owner)
  local found = owner.surface.find_entities_filtered({
    position = owner.position,
    radius = 80,
    force = "enemy",
    limit = 15,
  })
  local worst = nil
  local worst_d = 1e9
  for _, ent in pairs(found) do
    if ent.valid then
      local d = dist(ent.position, owner.position)
      if d < worst_d then
        worst = ent
        worst_d = d
      end
    end
  end
  if worst and worst_d <= 70 then
    return worst
  end
  return nil
end

local function enter_named(body, owner, name)
  if skipped(name) then
    return false
  end
  if body.vehicle and body.vehicle.valid and body.vehicle.name == name then
    return true
  end
  local rig = nearest(owner.surface, body.position, name, 45)
  if not rig then
    return false
  end
  if not step_toward(body, rig.position) then
    return false
  end
  pcall(function() rig.set_driver(body) end)
  return body.vehicle and body.vehicle.valid and body.vehicle.name == name
end

local function choose_vehicle(body, owner)
  local want = nil
  if not skipped("tank") and (preferred("tank") or ammo_count(body, {"cannon-shell", "explosive-cannon-shell"}) > 0) then
    if nearest(owner.surface, body.position, "tank", 45) then
      want = "tank"
    end
  end
  if not want and not skipped("car") and nearest(owner.surface, body.position, "car", 45) then
    want = "car"
  end
  if want then
    enter_named(body, owner, want)
  end
end

local watch_combat

local function defend(owner, body, enemy)
  choose_vehicle(body, owner)
  local gun, rounds = pick_gun(body)
  hold_gun(body, gun)
  bucket().gun = gun and gun.name or ""
  bucket().ammo = rounds or 0
  if dist(mover(body).position, enemy.position) > 18 then
    step_toward(body, enemy.position)
  else
    local rig = mover(body)
    if rig == body then
      body.walking_state = {walking = false, direction = face(enemy.position.x - body.position.x, enemy.position.y - body.position.y)}
    else
      rig.speed = 0
    end
  end
  pcall(function()
    body.shooting_state = {state = defines.shooting.shooting_enemies, position = enemy.position}
  end)
  note("bugs")
  watch_combat(body)
end

local function ground_kind(name)
  name = name or ""
  if string.find(name, "water", 1, true) or string.find(name, "deep", 1, true) then
    return "water"
  end
  if string.find(name, "cliff", 1, true) or string.find(name, "out-of-map", 1, true) then
    return "cliff"
  end
  if string.find(name, "sand", 1, true) or string.find(name, "dirt", 1, true) then
    return "sand"
  end
  return "grass"
end

local function mark_kind(ent)
  if ent.force and ent.force.name == "enemy" then
    return "bug"
  end
  if ent.type == "resource" then
    return "ore"
  end
  if ent.type == "tree" then
    return "tree"
  end
  if ent.type == "simple-entity" or ent.type == "cliff" then
    return "rock"
  end
  if ent.type == "car" or ent.name == "tank" then
    return "ride"
  end
  return "obj"
end

local function write_marks(lines, rig, kind, filters)
  local found = rig.surface.find_entities_filtered(filters)
  for _, ent in pairs(found) do
    if ent.valid and ent.type ~= "character" then
      table.insert(lines, string.format("%s %.1f %.1f", kind or mark_kind(ent), ent.position.x, ent.position.y))
    end
  end
end

local function write_view(owner, body)
  local data = bucket()
  data.view_n = (data.view_n or 0) + 1
  if data.view_n % 4 ~= 1 then
    return
  end
  local rig = mover(body)
  local lines = {}
  table.insert(lines, "surface " .. ((rig.surface and rig.surface.name) or ""))
  table.insert(lines, string.format("self %.2f %.2f", rig.position.x, rig.position.y))
  table.insert(lines, string.format("host %.2f %.2f", owner.position.x, owner.position.y))
  local vehicle = ""
  if body.vehicle and body.vehicle.valid then
    vehicle = body.vehicle.name
  end
  table.insert(lines, "vehicle " .. vehicle)
  local task = bucket().task
  local task_kind = "stay"
  if task and task.kind and task.kind ~= "" then
    task_kind = task.kind
  end
  table.insert(lines, "task " .. task_kind .. " " .. ((task and task.item) or ""))
  table.insert(lines, "gun " .. (bucket().gun or "") .. " " .. tostring(bucket().ammo or 0))
  for gx = -16, 16, 8 do
    for gy = -16, 16, 8 do
      local px = math.floor(rig.position.x + gx)
      local py = math.floor(rig.position.y + gy)
      local tile = rig.surface.get_tile(px, py)
      if tile and tile.valid then
        table.insert(lines, string.format("tile %s %d %d", ground_kind(tile.name), px, py))
      end
    end
  end
  write_marks(lines, rig, "tree", {position = rig.position, radius = 16, type = "tree", limit = 12})
  write_marks(lines, rig, "rock", {position = rig.position, radius = 16, type = "simple-entity", limit = 8})
  write_marks(lines, rig, "ore", {position = rig.position, radius = 16, type = "resource", limit = 8})
  write_marks(lines, rig, "bug", {position = rig.position, radius = 18, force = "enemy", limit = 8})
  write_marks(lines, rig, nil, {position = rig.position, radius = 14, force = owner.force, limit = 12})
  pcall(helpers.write_file, "silva_view.txt", table.concat(lines, "\n"), false)
end

local function stop_walk(body)
  bucket().walk = nil
  if body.vehicle and body.vehicle.valid then
    body.vehicle.speed = 0
    return
  end
  body.walking_state = {walking = false, direction = body.direction}
  pcall(function() body.mining_state = {mining = false} end)
end

local function stash_nuclear(body)
  if orders().allow_nuclear == true then
    return
  end
  local ammo = body.get_inventory(defines.inventory.character_ammo)
  local main = body.get_inventory(defines.inventory.character_main)
  if not ammo or not main then
    return
  end
  local held = ammo.get_item_count("atomic-bomb")
  if held > 0 then
    ammo.remove({name = "atomic-bomb", count = held})
    main.insert({name = "atomic-bomb", count = held})
  end
end

local function stack_goal(name)
  local size = 100
  pcall(function()
    local proto = prototypes.item[name]
    if proto and proto.stack_size then
      size = proto.stack_size
    end
  end)
  return size * 3
end

local function ammo_low(body)
  local gun = pick_gun(body)
  if not gun then
    return count_of(body, "firearm-magazine") < stack_goal("firearm-magazine")
  end
  return ammo_count(body, gun.ammo) < stack_goal(gun.ammo[1])
end

local function outdated(body)
  local main = body.get_inventory(defines.inventory.character_main)
  if not main then
    return nil
  end
  local names = {}
  local function has(name)
    return count_of(body, name) > 0 or (body.get_inventory(defines.inventory.character_guns) and body.get_inventory(defines.inventory.character_guns).get_item_count(name) > 0)
  end
  if has("submachine-gun") or has("combat-shotgun") or has("rocket-launcher") then
    if count_of(body, "pistol") > 0 then table.insert(names, "pistol") end
  end
  if has("combat-shotgun") and count_of(body, "shotgun") > 0 then
    table.insert(names, "shotgun")
  end
  if count_of(body, "piercing-rounds-magazine") > 0 and count_of(body, "firearm-magazine") > 0 then
    table.insert(names, "firearm-magazine")
  end
  if #names == 0 then
    return nil
  end
  return names
end

local function clear_with_chest(body, names)
  local main = body.get_inventory(defines.inventory.character_main)
  if not main then
    return true
  end
  if count_of(body, "wooden-chest") < 1 then
    if count_of(body, "wood") < 2 then
      local tree = nearest(body.surface, body.position, "tree", 12)
      if not tree then
        local trees = body.surface.find_entities_filtered({position = body.position, radius = 12, type = "tree", limit = 5})
        tree = trees[1]
      end
      if tree and dist(body.position, tree.position) > 2.2 then
        step_toward(body, tree.position)
        return false
      end
      if tree then
        stop_walk(body)
        pcall(function() body.mining_state = {mining = true, position = tree.position} end)
      end
      return false
    end
    craft_one(body, "wooden-chest")
    return false
  end
  local spot = {x = body.position.x + 2, y = body.position.y}
  local chest = body.surface.create_entity({name = "wooden-chest", position = spot, force = body.force})
  if not chest then
    return false
  end
  local box = chest.get_inventory(defines.inventory.chest)
  for _, name in pairs(names) do
    local have = main.get_item_count(name)
    if box and have > 0 then
      local moved = box.insert({name = name, count = have})
      if moved > 0 then
        main.remove({name = name, count = moved})
      end
    end
  end
  note("storing the old gear")
  return true
end

local function uranium_ready(owner)
  return recipe_on(owner, "uranium-processing")
end

local function automate_line(body, owner, ore_name)
  local data = bucket()
  if ore_name ~= "coal" and not data.coal_line_done then
    coal_line(body, owner)
    note("placing a burner on the coal")
    return false
  end
  local ore = nearest(owner.surface, starter_home(owner), ore_name, 70)
  if not ore then
    note("no " .. ore_name .. " nearby, staying on the task")
    return false
  end
  if not open_resource(body, ore) then
    return false
  end
  local furnace = furnace_for_ore(owner, ore_name)
  local dx, dy = 1, 0
  if furnace then
    local fx = furnace.position.x - ore.position.x
    local fy = furnace.position.y - ore.position.y
    if math.abs(fx) >= math.abs(fy) then
      dx = fx >= 0 and 1 or -1
      dy = 0
    else
      dx = 0
      dy = fy >= 0 and 1 or -1
    end
  else
    local coal_patch = nearest(owner.surface, ore.position, "coal", 30)
    if coal_patch then
      local ax = ore.position.x - coal_patch.position.x
      local ay = ore.position.y - coal_patch.position.y
      if math.abs(ax) >= math.abs(ay) then
        dx = ax >= 0 and 1 or -1
        dy = 0
      else
        dx = 0
        dy = ay >= 0 and 1 or -1
      end
      note("furnace is off the coal")
    else
      dx, dy = line_step(data)
    end
  end
  local kind = "burner-mining-drill"
  if recipe_on(owner, "electric-mining-drill") and count_of(body, "electric-mining-drill") > 0 then
    kind = "electric-mining-drill"
  end
  local drill = nearest(body.surface, ore.position, "burner-mining-drill", 2.4) or nearest(body.surface, ore.position, "electric-mining-drill", 2.4)
  if not drill then
    if count_of(body, kind) < 1 then
      craft_one(body, kind)
      note("placing an extractor on the ore")
      return false
    end
    if dist(body.position, ore.position) > 3.4 then
      step_toward(body, ore.position)
      note("placing an extractor on the ore")
      return false
    end
    if hold_for_player(body, ore.position) then
      return false
    end
    pcall(function()
      local created = body.surface.create_entity({
        name = kind,
        position = ore.position,
        force = owner.force,
        direction = face(dx, dy),
      })
      if created then
        local main = open_inv(body, "character_main")
        if main then
          main.remove({name = kind, count = 1})
        end
        fuel_machine(body, created)
      end
    end)
    note("placing an extractor on the ore")
    return false
  end
  fuel_machine(body, drill)
  local flow = face(dx, dy)
  local reach = 4
  if furnace then
    local along = math.abs((furnace.position.x - drill.position.x) * dx + (furnace.position.y - drill.position.y) * dy)
    reach = math.max(2, math.min(8, math.floor(along) - 1))
  end
  for at = 1, reach do
    local pos = {x = drill.position.x + dx * at, y = drill.position.y + dy * at}
    if furnace and dist(pos, furnace.position) < 1.4 then
      break
    end
    local ready = lay_lane(body, owner, "transport-belt", pos, dx, dy)
    if not ready then
      note("automating from the extractor to the furnace")
      return false
    end
  end
  if not furnace then
    note("using the furnace already there")
    return false
  end
  local in_pos = {x = furnace.position.x - dx, y = furnace.position.y - dy}
  if dist(in_pos, owner.position) < 1.6 then
    in_pos = {x = furnace.position.x + dy, y = furnace.position.y - dx}
  end
  local drop_dx = furnace.position.x - in_pos.x
  local drop_dy = furnace.position.y - in_pos.y
  if not place_step(body, owner, "burner-inserter", in_pos, face(drop_dx, drop_dy), "input") then
    note("automating from the extractor to the furnace")
    return false
  end
  local out_pos = {x = furnace.position.x + dx, y = furnace.position.y + dy}
  if dist(out_pos, owner.position) < 1.6 then
    out_pos = {x = out_pos.x + dy * 2, y = out_pos.y + dx * 2}
  end
  if not place_step(body, owner, "burner-inserter", out_pos, flow, "output") then
    note("automating from the extractor to the furnace")
    return false
  end
  local belt_from = 2
  local belt_len = 4
  for at = belt_from, belt_from + belt_len - 1 do
    local pos = {x = furnace.position.x + dx * at, y = furnace.position.y + dy * at}
    if dist(pos, owner.position) < 1.6 then
      pos = {x = pos.x + dy * 2, y = pos.y + dx * 2}
    end
    local ready = lay_lane(body, owner, "transport-belt", pos, dx, dy)
    if not ready then
      note("running the belt to the chest")
      return false
    end
  end
  local chest_at = belt_from + belt_len + 1
  local chest_pos = {x = furnace.position.x + dx * chest_at, y = furnace.position.y + dy * chest_at}
  local take_pos = {x = furnace.position.x + dx * (chest_at - 1), y = furnace.position.y + dy * (chest_at - 1)}
  if dist(chest_pos, owner.position) < 1.6 then
    chest_pos = {x = chest_pos.x + dy * 2, y = chest_pos.y + dx * 2}
    take_pos = {x = chest_pos.x - dx, y = chest_pos.y - dy}
  end
  if not place_step(body, owner, "wooden-chest", chest_pos, flow, nil) then
    note("running the belt to the chest")
    return false
  end
  if not place_step(body, owner, "burner-inserter", take_pos, face(chest_pos.x - take_pos.x, chest_pos.y - take_pos.y), "output") then
    note("running the belt to the chest")
    return false
  end
  local main = open_inv(body, "character_main")
  local fuel = open_inv(furnace, "fuel")
  if main and fuel and (fuel.get_item_count("coal") or 0) < 4 then
    move_items(main, fuel, "coal", 8)
  end
  note("the plates go into the chest at the end of the belt")
  return true
end

local function line_nearby_ores(body, owner)
  local data = bucket()
  local names = {"iron-ore", "copper-ore", "stone"}
  if uranium_ready(owner) then
    table.insert(names, "uranium-ore")
  end
  local plates = {["iron-ore"] = "iron-plate", ["copper-ore"] = "copper-plate"}
  local home = starter_home(owner)
  for _, name in pairs(names) do
    local ore = nearest(owner.surface, home, name, 90)
    if ore and dist(ore.position, home) > 52 then
      note("keeping the build in the middle")
      ore = nil
    end
    if ore then
      local key = "row:" .. name
      if not data[key] then
        data.row_tries = data.row_tries or {}
        data.row_tries[name] = (data.row_tries[name] or 0) + 1
        if data.row_tries[name] > 80 then
          data[key] = true
          note("that spot is blocked")
          return false
        end
        if not open_resource(body, ore) then
          return false
        end
        local drill = nearest(body.surface, ore.position, "burner-mining-drill", 3) or nearest(body.surface, ore.position, "electric-mining-drill", 3)
        if not drill then
          local kind = "burner-mining-drill"
          if recipe_on(owner, "electric-mining-drill") then
            kind = "electric-mining-drill"
          end
          if count_of(body, kind) < 1 then
            craft_one(body, kind)
            note("placing an extractor on the ore")
            return false
          end
          if dist(body.position, ore.position) > 3.4 then
            step_toward(body, ore.position)
            note("placing an extractor on the ore")
            return false
          end
          pcall(function()
            local created = body.surface.create_entity({
              name = kind,
              position = ore.position,
              force = owner.force,
              direction = face(line_step(data)),
            })
            if created then
              local main = open_inv(body, "character_main")
              if main then
                main.remove({name = kind, count = 1})
              end
              fuel_machine(body, created)
            end
          end)
          note("placing an extractor on the ore")
          return false
        end
        local plate = plates[name]
        if plate then
          if not automate_line(body, owner, name) then
            return false
          end
        end
        data[key] = true
        note("placing extractors the way the videos showed")
        return false
      end
    end
  end
  return true
end

local function save_from_line(body, owner)
  local data = bucket()
  if game.tick < (data.save_tick or 0) + 45 then
    return
  end
  data.save_tick = game.tick
  local belts = body.surface.find_entities_filtered({position = body.position, radius = 6, type = "transport-belt", limit = 6})
  local main = open_inv(body, "character_main")
  for _, belt in pairs(belts) do
    if belt.valid and not player_placed(belt, owner) and main then
      for index = 1, 2 do
        pcall(function()
          local line = belt.get_transport_line(index)
          if not line then
            return
          end
          local contents = line.get_contents()
          if type(contents) ~= "table" then
            return
          end
          for _, stack in pairs(contents) do
            local name = stack.name
            local count = stack.count or 0
            if name and count > 0 and (name == "iron-plate" or name == "copper-plate" or name == "iron-gear-wheel" or name == "coal" or name == "stone") then
              local take = math.min(2, count)
              local removed = line.remove_item({name = name, count = take})
              if type(removed) == "number" and removed > 0 then
                main.insert({name = name, count = removed})
                note("saving some for crafting")
              end
            end
          end
        end)
      end
    end
  end
  if count_of(body, "iron-plate") >= 6 and count_of(body, "transport-belt") < 4 then
    craft_one(body, "transport-belt")
    note("using some to craft")
  elseif count_of(body, "iron-plate") >= 4 and count_of(body, "iron-gear-wheel") < 2 then
    craft_one(body, "iron-gear-wheel")
    note("using some to craft")
  elseif count_of(body, "iron-plate") >= 3 and count_of(body, "burner-inserter") < 2 then
    craft_one(body, "burner-inserter")
    note("using some to craft")
  end
end

local function gear_up(body, owner)
  stash_nuclear(body)
  local data = bucket()
  local armed_job = data.keep_trying or (data.task and data.task.kind == "arm")
  if not armed_job and not clear_starter_woods(body, owner) then
    return
  end
  local guns = body.get_inventory(defines.inventory.character_guns)
  local armed_now = guns and (guns.get_item_count("pistol") > 0 or guns.get_item_count("submachine-gun") > 0 or guns.get_item_count("shotgun") > 0)
  if not armed_now then
    data.weapon_job = true
    if count_of(body, "pistol") < 1 and count_of(body, "submachine-gun") < 1 and count_of(body, "shotgun") < 1 then
      ensure_item(body, owner, "pistol", 1, 0)
      note("making the pistol")
      return
    end
    equip_loadout(body)
    note("equipping the pistol")
    return
  end
  equip_loadout(body)
  local ammo_name = weapon_ammo_name(body)
  local ammo_size = item_stack(ammo_name)
  local ammo_box = body.get_inventory(defines.inventory.character_ammo)
  local in_slot = ammo_box and (ammo_box.get_item_count(ammo_name) or 0) or 0
  if in_slot < 1 and count_of(body, ammo_name) < 1 then
    data.weapon_job = true
    ensure_item(body, owner, ammo_name, 1, 0)
    fill_weapon_ammo(body)
    note("making the ammo")
    return
  end
  data.reach = 120
  tend_burners(body)
  tend_poles(body, owner)
  save_from_line(body, owner)
  if pull_outside(body, owner) then
    return
  end
  local kind_now = data.task and data.task.kind or ""
  local remembered = kind_now ~= "" and kind_now ~= "stay" and kind_now ~= "follow"
  local leave_coal = data.weapon_job or data.keep_trying or data.auto_mode or remembered or data.dropoff_override or (data.dropoff and data.dropoff.x) or data.layout_hands_off or kind_now == "follow" or (data.task and data.task.kind == "arm")
  if not armed_now or (in_slot < 1 and count_of(body, ammo_name) < 1) then
    data.weapon_job = true
    leave_coal = true
  end
  if not data.coal_line_done and not leave_coal then
    if not coal_line(body, owner) then
      if data.walk then
        data.coal_stall = 0
        note("staying on the coal line")
        return
      end
      data.coal_stall = (data.coal_stall or 0) + 1
      if data.coal_stall < 40 then
        return
      end
      data.coal_line_done = true
      data.coal_stall = 0
    else
      data.coal_stall = 0
    end
  end
  if not leave_coal and not line_nearby_ores(body, owner) then
    return
  end
  fill_weapon_ammo(body)
  in_slot = ammo_box and (ammo_box.get_item_count(ammo_name) or 0) or 0
  if in_slot < ammo_size and count_of(body, ammo_name) < 1 then
    ensure_item(body, owner, ammo_name, 1, 0)
    fill_weapon_ammo(body)
    note("making the ammo")
    return
  end
  if in_slot >= ammo_size and count_of(body, ammo_name) < ammo_size * 2 then
    ensure_item(body, owner, ammo_name, ammo_size * 2, 0)
    fill_weapon_ammo(body)
    note("keeping extra ammo")
    return
  end
  if data.task and data.task.kind == "arm" then
    return
  end
  note("chest is stocked, getting armed")
  data.weapon_job = nil
  if not data.auto_done_said then
    data.auto_done_said = true
    note("the auto task is done")
  end
end

local function wear_name(body)
  local armor = open_inv(body, "character_armor")
  if not armor then
    return ""
  end
  local ok, contents = pcall(function() return armor.get_contents() end)
  if not ok or type(contents) ~= "table" then
    return ""
  end
  if contents[1] and contents[1].name then
    return contents[1].name
  end
  for name, _count in pairs(contents) do
    if type(name) == "string" then
      return name
    end
  end
  return ""
end

local function work_suit(body, owner)
  local wearing = wear_name(body)
  local function missing_then(recipe, ingredient, ore)
    if count_of(body, ingredient) < 4 then
      if ore ~= "" then
        mine_name(body, owner, ore, 8)
      end
      return true
    end
    craft_one(body, recipe)
    return true
  end
  if wearing == "" then
    if count_of(body, "light-armor") < 1 then
      missing_then("light-armor", "iron-plate", "iron-ore")
      note("making light armor")
      return
    end
    local armor = open_inv(body, "character_armor")
    local main = open_inv(body, "character_main")
    if armor and main then
      pcall(function()
        armor.insert({name = "light-armor", count = 1})
        main.remove({name = "light-armor", count = 1})
      end)
    end
    return
  end
  if wearing == "light-armor" and count_of(body, "heavy-armor") < 1 then
    missing_then("heavy-armor", "steel-plate", "iron-ore")
    note("making heavy armor")
    return
  end
  if wearing == "heavy-armor" and count_of(body, "modular-armor") < 1 then
    missing_then("modular-armor", "steel-plate", "iron-ore")
    note("making modular armor")
  end
end

local ai = {}

local function own_work(body, owner)
  -- on my own: leave the step note in place so she can say what she is doing
  stash_nuclear(body)
  -- Deliberately no leash back to the host here.  It used to drag her back
  -- whenever the host walked more than 60 tiles away, which cancelled a chest
  -- or ore run; the haul then pulled her out again and she paced in a circle.
  -- Her own jobs are self-terminating, so she can finish them alone.
  if ai.auto_plan and ai.auto_plan(body, owner) then
    return
  end
  local old = outdated(body)
  if old then
    clear_with_chest(body, old)
    note("storing the old gear")
    return
  end
  gear_up(body, owner)
  if bucket().coal_line_done and not bucket().walk and ai.tend_shortage and ai.tend_shortage(body, owner) then
    return
  end
  if not bucket().woods_clear or bucket().walk then
    return
  end
  local gun = pick_gun(body)
  if not gun or ammo_low(body) then
    return
  end
  work_suit(body, owner)
  if not bucket().walk then
    bucket().watch = true
  end
end

local function threat_list(body)
  return body.surface.find_entities_filtered({
    position = body.position,
    radius = 16,
    force = "enemy",
    limit = 12,
  })
end

local function can_fight(body, found)
  local gun, rounds = pick_gun(body)
  if not gun or rounds < 10 then
    return false
  end
  local count = 0
  for _, ent in pairs(found) do
    if ent.valid then
      count = count + 1
      if ent.type == "unit-spawner" then
        return false
      end
    end
  end
  return count > 0 and count <= 3
end

local function retreat(body, enemy)
  local away = {
    x = body.position.x + (body.position.x - enemy.position.x),
    y = body.position.y + (body.position.y - enemy.position.y),
  }
  step_toward(body, away)
  note("need help I can't clear these bugs. I came back.")
  local gun = pick_gun(body)
  if gun then
    hold_gun(body, gun)
    pcall(function()
      body.shooting_state = {state = defines.shooting.shooting_enemies, position = enemy.position}
    end)
  end
  note("backing off")
end

local ARMOR_RANK = {
  ["light-armor"] = 1,
  ["heavy-armor"] = 2,
  ["modular-armor"] = 3,
  ["power-armor"] = 4,
  ["power-armor-mk2"] = 5,
  ["mech-armor"] = 6,
}

local function health_pair(ent)
  if not ent or not ent.valid then
    return nil, nil
  end
  local hp = ent.health or 0
  local max_hp = hp
  pcall(function()
    if ent.prototype and ent.prototype.max_health and ent.prototype.max_health > 0 then
      max_hp = ent.prototype.max_health
    end
  end)
  return hp, max_hp
end

local function equipment_grid(ent)
  if not ent or not ent.valid then
    return nil
  end
  local grid = nil
  pcall(function() grid = ent.grid end)
  if grid then
    return grid
  end
  if ent.type ~= "character" then
    return nil
  end
  local armor = open_inv(ent, "character_armor")
  if not armor or not armor[1] or not armor[1].valid_for_read then
    return nil
  end
  pcall(function() grid = armor[1].grid end)
  return grid
end

local function grid_has_robots(grid)
  if not grid then
    return false
  end
  local found = false
  pcall(function()
    for _, eq in pairs(grid.equipment) do
      local name = eq.name or ""
      if string.find(name, "roboport", 1, true) then
        found = true
      end
    end
  end)
  return found
end

local function has_robots(body)
  if count_of(body, "construction-robot") < 1 then
    return false
  end
  if grid_has_robots(equipment_grid(body)) then
    return true
  end
  if body.vehicle and body.vehicle.valid and grid_has_robots(equipment_grid(body.vehicle)) then
    return true
  end
  return false
end

local function use_repair_pack(body)
  local main = open_inv(body, "character_main")
  if not main or main.get_item_count("repair-pack") < 1 then
    return false
  end
  local data = bucket()
  if data.repair_tick and game.tick < data.repair_tick then
    return false
  end
  main.remove({name = "repair-pack", count = 1})
  data.repair_tick = game.tick + 90
  return true
end

local function watch_shields(grid, label)
  if not grid then
    return
  end
  local shield, shield_max = 0, 0
  local power, power_max = 0, 0
  pcall(function()
    for _, eq in pairs(grid.equipment) do
      if eq.max_shield and eq.max_shield > 0 then
        shield = shield + (eq.shield or 0)
        shield_max = shield_max + eq.max_shield
      end
      if eq.max_energy and eq.max_energy > 0 then
        power = power + (eq.energy or 0)
        power_max = power_max + eq.max_energy
      end
    end
  end)
  if shield_max > 0 and shield < shield_max * 0.35 then
    note(label .. " shields are low")
  end
  if power_max > 0 and power < power_max * 0.25 then
    note(label .. " power is low")
  end
end

local function wear_best(body)
  local wearing = wear_name(body)
  local best = wearing
  local best_rank = ARMOR_RANK[wearing] or 0
  local main = open_inv(body, "character_main")
  if not main then
    return
  end
  for name, rank in pairs(ARMOR_RANK) do
    if rank > best_rank and main.get_item_count(name) > 0 then
      best = name
      best_rank = rank
    end
  end
  if best == wearing or best == "" then
    return
  end
  local armor = open_inv(body, "character_armor")
  if not armor then
    return
  end
  pcall(function()
    if wearing ~= "" then
      armor.remove({name = wearing, count = 1})
      main.insert({name = wearing, count = 1})
    end
    local removed = main.remove({name = best, count = 1})
    if removed and removed > 0 then
      local placed = armor.insert({name = best, count = removed})
      if placed < removed then
        main.insert({name = best, count = removed - placed})
      end
    end
  end)
  note("checking my armor")
end

local function load_ammo(body)
  local gun = pick_gun(body)
  hold_gun(body, gun)
  local ammo_inv = body.get_inventory(defines.inventory.character_ammo)
  local main = open_inv(body, "character_main")
  if gun and ammo_inv and main then
    for _, name in pairs(gun.ammo) do
      if ammo_inv.get_item_count(name) < 10 and main.get_item_count(name) > 0 then
        local moved = math.min(10, main.get_item_count(name))
        main.remove({name = name, count = moved})
        ammo_inv.insert({name = name, count = moved})
        note("checking my ammo")
      end
    end
    if ammo_count(body, gun.ammo) < 10 then
      note("ammo is low")
    end
  end
  local rig = body.vehicle
  if not rig or not rig.valid or not main then
    return
  end
  local trunk = nil
  for _, key in pairs({"car_ammo", "spidertron_ammo"}) do
    local index = defines.inventory[key]
    if type(index) == "number" and not trunk then
      trunk = rig.get_inventory(index)
    end
  end
  if not trunk then
    return
  end
  for _, name in pairs({"cannon-shell", "explosive-cannon-shell", "piercing-rounds-magazine", "firearm-magazine", "rocket"}) do
    if trunk.get_item_count(name) < 5 and main.get_item_count(name) > 0 then
      local moved = math.min(10, main.get_item_count(name))
      main.remove({name = name, count = moved})
      trunk.insert({name = name, count = moved})
      note("loading the vehicle")
    end
  end
end

local function heal_self(body)
  local hp, max_hp = health_pair(body)
  if not hp or not max_hp or max_hp <= 0 or hp >= max_hp * 0.7 then
    return
  end
  note("checking my health")
  local main = open_inv(body, "character_main")
  if main and main.get_item_count("raw-fish") > 0 then
    main.remove({name = "raw-fish", count = 1})
    pcall(function() body.health = math.min(max_hp, hp + 80) end)
    note("eating to heal")
    return
  end
  if use_repair_pack(body) then
    pcall(function() body.health = math.min(max_hp, hp + 80) end)
    note("using a repair pack")
  end
end

local function repair_vehicle(body)
  local rig = body.vehicle
  if not rig or not rig.valid then
    return
  end
  watch_shields(equipment_grid(rig), "vehicle")
  local hp, max_hp = health_pair(rig)
  if not hp or not max_hp or max_hp <= 0 or hp >= max_hp * 0.85 then
    return
  end
  note("checking the vehicle")
  if count_of(body, "repair-pack") < 1 then
    note("vehicle needs repair")
    return
  end
  local stopped = true
  pcall(function()
    stopped = math.abs(rig.speed or 0) < 0.02
  end)
  if has_robots(body) then
    if use_repair_pack(body) then
      pcall(function() rig.health = math.min(max_hp, hp + 150) end)
      note("robots are repairing the vehicle")
    end
    return
  end
  if not stopped and hp > max_hp * 0.35 then
    note("waiting until the vehicle stops to repair")
    return
  end
  pcall(function() rig.speed = 0 end)
  if use_repair_pack(body) then
    pcall(function() rig.health = math.min(max_hp, hp + 150) end)
    note("using a repair pack on the vehicle")
  end
end

function watch_combat(body)
  heal_self(body)
  load_ammo(body)
  wear_best(body)
  watch_shields(equipment_grid(body), "armor")
  repair_vehicle(body)
end

local function point_ahead(owner)
  local dir = defines.direction.north
  if owner.character and owner.character.valid then
    dir = owner.character.direction
  end
  local dx, dy = 0, -15
  if dir == defines.direction.east then dx, dy = 15, 0
  elseif dir == defines.direction.south then dx, dy = 0, 15
  elseif dir == defines.direction.west then dx, dy = -15, 0
  elseif dir == defines.direction.northeast then dx, dy = 12, -12
  elseif dir == defines.direction.southeast then dx, dy = 12, 12
  elseif dir == defines.direction.southwest then dx, dy = -12, 12
  elseif dir == defines.direction.northwest then dx, dy = -12, -12
  end
  return {x = owner.position.x + dx, y = owner.position.y + dy}
end

local function label_silva(body)
  local data = bucket()
  if data.name_tag then
    local valid = false
    pcall(function() valid = rendering.is_valid(data.name_tag) end)
    if valid then
      return
    end
  end
  local ok, id = pcall(function()
    return rendering.draw_text({
      text = "Silva",
      surface = body.surface,
      target = body,
      target_offset = {0, -2.4},
      color = {0.49, 0.88, 1},
      scale = 1.5,
      alignment = "center",
      scale_with_zoom = true,
      only_in_alt_mode = false,
    })
  end)
  if ok then
    data.name_tag = id
  end
  local force = body.force
  if not force or not force.add_chart_tag then
    return
  end
  local last = data.pin_at
  if data.map_tag and last then
    local dx = body.position.x - last[1]
    local dy = body.position.y - last[2]
    if (dx * dx + dy * dy) < 36 then
      return
    end
    pcall(function()
      if data.map_tag.valid then
        data.map_tag.destroy()
      end
    end)
    data.map_tag = nil
  end
  local pinned, tag = pcall(function()
    return force.add_chart_tag(body.surface, {position = body.position, text = "Silva"})
  end)
  if pinned and tag then
    data.map_tag = tag
    data.pin_at = {body.position.x, body.position.y}
  end
end

local function where_is(name)
  for _, surface in pairs(game.surfaces) do
    local found = surface.find_entities_filtered({name = name, limit = 1})
    if found[1] then
      return surface.name
    end
  end
  return nil
end

local function automate_near(body, owner, ore_name)
  local ore = nearest(body.surface, body.position, ore_name, bucket().reach or 40)
  if not ore then
    local place = where_is(ore_name)
    if place and owner.surface and place ~= owner.surface.name then
      note(ore_name .. " is on " .. place)
    end
    return
  end
  if not open_resource(body, ore) then
    return
  end
  local drill = nearest(body.surface, ore.position, "burner-mining-drill", 4)
  if not drill then
    if count_of(body, "burner-mining-drill") < 1 then
      if count_of(body, "iron-plate") >= 9 and count_of(body, "iron-gear-wheel") >= 3 then
        craft_one(body, "burner-mining-drill")
      else
        mine_name(body, owner, "iron-ore", 12)
      end
      return
    end
    if dist(body.position, ore.position) > 3 then
      step_toward(body, ore.position)
      return
    end
    pcall(function()
      local created = body.surface.create_entity({
        name = "burner-mining-drill",
        position = ore.position,
        force = owner.force,
        direction = defines.direction.south,
      })
      if created then
        body.get_inventory(defines.inventory.character_main).remove({name = "burner-mining-drill", count = 1})
        fuel_machine(body, created)
      end
    end)
    return
  end
  if count_of(body, "transport-belt") < 4 then
    if count_of(body, "iron-plate") >= 3 and count_of(body, "iron-gear-wheel") >= 1 then
      craft_one(body, "transport-belt")
    else
      mine_name(body, owner, "iron-ore", 8)
    end
    return
  end
  if count_of(body, "inserter") < 1 then
    if count_of(body, "iron-plate") >= 1 and count_of(body, "iron-gear-wheel") >= 1 then
      craft_one(body, "inserter")
    end
  end
  if dist(body.position, drill.position) > 3 then
    step_toward(body, drill.position)
    return
  end
  for i = 1, 4 do
    local belt_pos = {x = drill.position.x, y = drill.position.y + i}
    local clutter = body.surface.find_entities_filtered({position = belt_pos, radius = 0.8})
    for _, ent in pairs(clutter) do
      if ent.valid and (ent.type == "tree" or ent.type == "simple-entity") then
        local bugs = threat_list(body)
        local foe = nil
        for _, bug in pairs(bugs) do
          if bug.valid then
            foe = bug
            break
          end
        end
        if foe then
          if can_fight(body, bugs) then
            defend(owner, body, foe)
            note("bugs on the belt path")
          else
            retreat(body, foe)
          end
          return
        end
        if dist(body.position, ent.position) > 2.4 then
          step_toward(body, ent.position)
          note("clearing a path for the belts")
          return
        end
        local kind = ent.type
        pcall(function() body.mine_entity(ent) end)
        if ent.valid then
          pcall(function() ent.destroy() end)
        end
        if kind == "tree" then
          note("cleared a tree")
        else
          note("cleared a rock")
        end
        note("cleared a path for the belts")
        return
      end
    end
  end
  local placed = false
  for i = 1, 4 do
    local belt_pos = {x = drill.position.x, y = drill.position.y + i}
    local existing = nearest(body.surface, belt_pos, "transport-belt", 0.6)
    if not existing and count_of(body, "transport-belt") > 0 then
      pcall(function()
        local created = body.surface.create_entity({
          name = "transport-belt",
          position = belt_pos,
          force = owner.force,
          direction = defines.direction.south,
        })
        if created then
          local main = open_inv(body, "character_main")
          if main then
            main.remove({name = "transport-belt", count = 1})
          end
          placed = true
        end
      end)
      break
    end
  end
  if not placed and (count_of(body, "burner-inserter") > 0 or count_of(body, "inserter") > 0) then
    local arm_name = "burner-inserter"
    if count_of(body, arm_name) < 1 then
      arm_name = "inserter"
    end
    local arm_pos = {x = drill.position.x + 1, y = drill.position.y + 1}
    local belt_pos = {x = drill.position.x, y = drill.position.y + 1}
    if not nearest(body.surface, arm_pos, arm_name, 0.6) then
      pcall(function()
        local created = body.surface.create_entity({
          name = arm_name,
          position = arm_pos,
          force = owner.force,
          direction = face(arm_pos.x - belt_pos.x, arm_pos.y - belt_pos.y),
        })
        if created then
          local main = open_inv(body, "character_main")
          if main then
            main.remove({name = arm_name, count = 1})
          end
          fuel_machine(body, created)
        end
      end)
      note("placing an output inserter")
    end
  end
  note("belts are moving " .. ore_name)
end

local function finish_here(data, line)
  data.task = {kind = "stay", item = "", ore = ""}
  data.mark = nil
  note(line)
end

local function work_research(body, owner)
  local force = owner.force
  local packs = {"automation-science-pack", "logistic-science-pack", "military-science-pack", "chemical-science-pack"}
  pcall(function()
    local empty = not force.current_research
    if empty and force.research_queue and #force.research_queue > 0 then
      empty = false
    end
    if empty then
      for _, tech in pairs(force.technologies) do
        if tech.enabled and not tech.researched and tech.researchable then
          force.add_research(tech)
          break
        end
      end
    end
  end)
  local lab = nearest(owner.surface, starter_home(owner), "lab", 50)
  if not lab then
    if count_of(body, "lab") < 1 then
      craft_one(body, "lab")
    else
      place_item(body, owner, "lab", "")
    end
    note("placing a lab")
    return
  end
  for _, pack in ipairs(packs) do
    local enabled = false
    pcall(function()
      local recipe = force.recipes[pack]
      enabled = recipe and recipe.enabled
    end)
    if enabled and count_of(body, pack) < 20 then
      if pack == "automation-science-pack" then
        if count_of(body, "iron-plate") >= 2 and count_of(body, "copper-plate") >= 1 then
          craft_one(body, pack)
        else
          mine_name(body, owner, "iron-ore", 8)
        end
      else
        ensure_item(body, owner, pack, 20, 0)
      end
      note("making science")
      return
    end
  end
  if dist(body.position, lab.position) > 2.5 then
    step_toward(body, lab.position)
    note("feeding the lab")
    return
  end
  pcall(function()
    local inv = lab.get_inventory(defines.inventory.lab_input)
    if not inv then
      return
    end
    for _, pack in ipairs(packs) do
      local have = count_of(body, pack)
      if have > 0 and inv.can_insert({name = pack, count = 1}) then
        local moved = inv.insert({name = pack, count = math.min(have, 10)})
        if moved > 0 then
          body.get_inventory(defines.inventory.character_main).remove({name = pack, count = moved})
        end
      end
    end
  end)
  local dx, dy = line_step(bucket())
  local labs = owner.surface.find_entities_filtered({position = lab.position, radius = 18, name = "lab", limit = 8})
  local count = 0
  for _, ent in pairs(labs) do
    if ent.valid then
      count = count + 1
    end
  end
  if count < 4 and count_of(body, "automation-science-pack") >= 10 then
    local spot = {x = lab.position.x + dx * (count * 2), y = lab.position.y + dy * (count * 2)}
    local between = {x = lab.position.x + dx * (count * 2 - 1), y = lab.position.y + dy * (count * 2 - 1)}
    local arm_name = "burner-inserter"
    if count_of(body, arm_name) < 1 then
      arm_name = "inserter"
    end
    if not nearest(owner.surface, between, arm_name, 0.6) and count_of(body, arm_name) > 0 then
      if dist(body.position, between) > 2.2 then
        step_toward(body, between)
      else
        pcall(function()
          local created = owner.surface.create_entity({
            name = arm_name,
            position = between,
            force = owner.force,
            direction = face(spot.x - between.x, spot.y - between.y),
          })
          if created then
            local main = open_inv(body, "character_main")
            if main then
              main.remove({name = arm_name, count = 1})
            end
            fuel_machine(body, created)
          end
        end)
      end
      note("placing an input inserter")
      return
    end
    if not nearest(owner.surface, spot, "lab", 0.8) then
      if count_of(body, "lab") < 1 then
        craft_one(body, "lab")
      elseif dist(body.position, spot) > 2.2 then
        step_toward(body, spot)
      else
        pcall(function()
          local created = owner.surface.create_entity({name = "lab", position = spot, force = owner.force})
          if created then
            local main = open_inv(body, "character_main")
            if main then
              main.remove({name = "lab", count = 1})
            end
          end
        end)
      end
      note("adding a lab to the line")
      return
    end
  end
  automate_near(body, owner, "iron-ore")
  if force.current_research or (force.research_queue and #force.research_queue > 0) then
    finish_here(bucket(), "research is going")
  else
    note("research is going")
  end
end

local CHEST_NAMES = {
  ["wooden-chest"] = true, ["iron-chest"] = true, ["steel-chest"] = true,
  ["buffer-chest"] = true, ["passive-provider-chest"] = true,
  ["active-provider-chest"] = true, ["storage-chest"] = true, ["requester-chest"] = true,
}
local ARM_NAMES = {
  ["inserter"] = true, ["burner-inserter"] = true, ["fast-inserter"] = true,
  ["long-handed-inserter"] = true, ["bulk-inserter"] = true,
}
local BELT_NAMES = {
  ["transport-belt"] = true, ["fast-transport-belt"] = true,
  ["express-transport-belt"] = true, ["turbo-transport-belt"] = true,
}

local function scan_buffer(surface, origin)
  if not surface or not origin then
    return false
  end
  local ok, ents = pcall(function()
    return surface.find_entities_filtered({position = origin, radius = 22})
  end)
  if not ok or type(ents) ~= "table" then
    return false
  end
  local chests = 0
  local chest_name, arm_name, belt_name, dir = nil, nil, nil, nil
  for _, ent in pairs(ents) do
    if ent.valid and ARM_NAMES[ent.name] and ent.drop_position then
      local hits = surface.find_entities_filtered({position = ent.drop_position, radius = 0.45})
      for _, hit in pairs(hits) do
        if hit.valid and CHEST_NAMES[hit.name] then
          chests = chests + 1
          chest_name = hit.name
          arm_name = ent.name
          dir = ent.direction
        end
      end
      if ent.pickup_position then
        local picks = surface.find_entities_filtered({position = ent.pickup_position, radius = 0.45})
        for _, hit in pairs(picks) do
          if hit.valid and BELT_NAMES[hit.name] then
            belt_name = hit.name
          end
        end
      end
    end
  end
  if chests < 1 or not arm_name then
    return false
  end
  bucket().buffer = {
    chests = math.min(chests, 4),
    chest = chest_name,
    inserter = arm_name,
    belt = belt_name or "transport-belt",
    dir = dir or defines.direction.east,
  }
  return true
end

local function watch_host(body, owner)
  if not owner or not body then
    return
  end
  scan_buffer(owner.surface, owner.position)
  if dist(body.position, owner.position) > 7 then
    step_toward(body, {x = owner.position.x + 5, y = owner.position.y})
  end
  if bucket().buffer then
    note("I see your fuel line")
  else
    note("watching how you place it")
  end
end

local function arm_into(machine)
  if not machine or not machine.valid then
    return nil
  end
  local list = machine.surface.find_entities_filtered({position = machine.position, radius = 2.4, type = "inserter"})
  for _, arm in pairs(list) do
    if arm.valid and arm.drop_position and dist(arm.drop_position, machine.position) < 1.3 then
      return arm
    end
  end
  return nil
end

local function source_chest(machine)
  local arm = arm_into(machine)
  local guard = 0
  local chest = nil
  while arm and guard < 4 do
    guard = guard + 1
    if not arm.pickup_position then
      break
    end
    local found = nil
    local picks = machine.surface.find_entities_filtered({position = arm.pickup_position, radius = 0.5})
    for _, hit in pairs(picks) do
      if hit.valid and CHEST_NAMES[hit.name] then
        found = hit
      end
    end
    if not found then
      break
    end
    chest = found
    arm = nil
    local around = machine.surface.find_entities_filtered({position = chest.position, radius = 2.2, type = "inserter"})
    for _, other in pairs(around) do
      if other.valid and other.drop_position and dist(other.drop_position, chest.position) < 1.3 then
        arm = other
      end
    end
  end
  return chest
end

local function back_step(dir)
  if dir == defines.direction.east then return -1, 0 end
  if dir == defines.direction.west then return 1, 0 end
  if dir == defines.direction.south then return 0, -1 end
  return 0, 1
end

local function place_named(body, owner, name, pos, direction)
  local clutter = body.surface.find_entities_filtered({position = pos, radius = 0.6})
  for _, ent in pairs(clutter) do
    if ent.valid and (ent.type == "tree" or ent.type == "simple-entity" or ent.type == "item-on-ground") then
      pcall(function()
        if ent.valid then ent.destroy() end
      end)
    elseif ent.valid and ent.name == name then
      return true
    elseif ent.valid and ent.type ~= "resource" and ent.type ~= "character" and ent.name ~= "item-on-ground" then
      return false
    end
  end
  if count_of(body, name) < 1 then
    craft_one(body, name)
    return false
  end
  if dist(body.position, pos) > 3 then
    step_toward(body, pos)
    return false
  end
  local ok, created = pcall(function()
    return body.surface.create_entity({
      name = name,
      position = pos,
      force = owner.force,
      direction = direction,
    })
  end)
  if ok and created then
    local main = open_inv(body, "character_main")
    if main then
      main.remove({name = name, count = 1})
    end
    note("copying your fuel line")
    return true
  end
  return false
end

local function build_buffer(body, owner, machine)
  local pattern = bucket().buffer
  if not pattern or not machine or not machine.valid then
    return false
  end
  if arm_into(machine) then
    return false
  end
  local bx, by = back_step(pattern.dir)
  local plan = {pattern.inserter}
  local hops = pattern.chests or 1
  for _ = 1, hops do
    table.insert(plan, pattern.chest)
    table.insert(plan, pattern.inserter)
  end
  for _ = 1, 4 do
    table.insert(plan, pattern.belt)
  end
  for index, name in ipairs(plan) do
    local pos = {x = machine.position.x + bx * index, y = machine.position.y + by * index}
    local facing = pattern.dir
    if BELT_NAMES[name] then
      facing = pattern.dir
    end
    local placed = place_named(body, owner, name, pos, facing)
    if not placed then
      return true
    end
  end
  note("copying your fuel line")
  return true
end

local function feed_fuel(entity, body, owner)
  local fuel = open_inv(entity, "fuel")
  if not fuel then
    return false
  end
  scan_buffer(entity.surface, entity.position)
  local chest = source_chest(entity)
  if chest then
    local box = open_inv(chest, "chest")
    local stored = 0
    if box then
      stored = box.get_item_count("coal")
    end
    if stored >= 5 or fuel.get_item_count("coal") >= 1 then
      bucket().watch = true
      note("your fuel line has coal")
      return true
    end
    if count_of(body, "coal") < 2 then
      mine_name(body, owner, "coal", 8)
      note("gathering coal for the buffer")
      return true
    end
    if dist(body.position, chest.position) > 2.4 then
      step_toward(body, chest.position)
      return true
    end
    if box then
      local n = math.min(10, count_of(body, "coal"))
      local put = box.insert({name = "coal", count = n})
      if put > 0 then
        local main = open_inv(body, "character_main")
        if main then
          main.remove({name = "coal", count = put})
        end
        note("filled the fuel buffer")
      end
    end
    return true
  end
  if bucket().buffer then
    build_buffer(body, owner, entity)
    return true
  end
  bucket().watch = true
  note("waiting for your fuel line")
  return true
end

local function work_power(body, owner)
  local names = {"boiler", "burner-mining-drill", "stone-furnace", "steel-furnace", "steam-engine", "solar-panel"}
  local found = 0
  local dry = nil
  for _, name in pairs(names) do
    local list = owner.surface.find_entities_filtered({name = name, force = owner.force, limit = 20})
    for _, ent in pairs(list) do
      if ent.valid then
        found = found + 1
        local fuel = open_inv(ent, "fuel")
        if fuel and fuel.get_item_count("coal") < 1 and not dry then
          dry = ent
        end
      end
    end
  end
  note("power machines " .. tostring(found))
  if dry then
    feed_fuel(dry, body, owner)
    return
  end
  local boilers = owner.surface.count_entities_filtered({name = "boiler", force = owner.force})
  local engines = owner.surface.count_entities_filtered({name = "steam-engine", force = owner.force})
  if boilers < 1 then
    if count_of(body, "boiler") < 1 then
      craft_one(body, "boiler")
    else
      place_item(body, owner, "boiler", "")
    end
    return
  end
  if engines < 1 then
    if count_of(body, "steam-engine") < 1 then
      craft_one(body, "steam-engine")
    else
      place_item(body, owner, "steam-engine", "")
    end
    return
  end
  stop_walk(body)
end

local function work_low(body, owner, item)
  local place = where_is(item)
  if place and owner.surface and place ~= owner.surface.name then
    note(item .. " is on " .. place)
  end
  if item == "iron-ore" or item == "copper-ore" or item == "coal" or item == "stone" then
    mine_name(body, owner, item, 40)
    automate_near(body, owner, item)
    return
  end
  if count_of(body, item) < 20 then
    craft_one(body, item)
    if count_of(body, "iron-plate") < 4 then
      mine_name(body, owner, "iron-ore", 8)
    end
    note("making " .. item)
    return
  end
  automate_near(body, owner, "iron-ore")
  note("extra " .. item)
end

local function can_make(owner, name)
  local ok, recipe = pcall(function()
    return owner.force.recipes[name]
  end)
  if ok and recipe then
    return recipe.enabled
  end
  return false
end

function ai.base_point(owner)
  local data = bucket()
  if data.base and data.base.x then
    return data.base
  end
  return starter_home(owner)
end

function ai.count_named(surface, pos, radius, name, force)
  local ok, total = pcall(function()
    return surface.count_entities_filtered({position = pos, radius = radius, name = name, force = force})
  end)
  if ok and type(total) == "number" then
    return total
  end
  return 0
end

function ai.buffer_chest(body, base)
  for _, name in ipairs({"buffer-chest", "steel-chest", "iron-chest", "wooden-chest", "passive-provider-chest", "storage-chest"}) do
    local found = nearest(body.surface, base, name, 24)
    if found then
      return found
    end
  end
  return nil
end

local SCIENCE_PACKS = {
  "automation-science-pack",
  "logistic-science-pack",
  "military-science-pack",
  "chemical-science-pack",
  "production-science-pack",
  "utility-science-pack",
  "space-science-pack",
  "metallurgic-science-pack",
  "electromagnetic-science-pack",
  "agricultural-science-pack",
  "cryogenic-science-pack",
  "promethium-science-pack",
}

local CRAFT_PACKS = {
  "automation-science-pack",
  "logistic-science-pack",
  "military-science-pack",
  "chemical-science-pack",
}

local STOCK_GOALS = {
  {"firearm-magazine", 50},
  {"piercing-rounds-magazine", 50},
  {"stone-wall", 50},
  {"gun-turret", 6},
  {"transport-belt", 50},
  {"inserter", 20},
  {"repair-pack", 10},
  {"stone-furnace", 10},
  {"burner-mining-drill", 6},
  {"iron-plate", 100},
  {"copper-plate", 50},
  {"steel-plate", 20},
  {"electronic-circuit", 50},
  {"iron-gear-wheel", 30},
  {"copper-cable", 50},
  {"pipe", 20},
  {"engine-unit", 10},
  {"advanced-circuit", 20},
  {"processing-unit", 10},
  {"low-density-structure", 10},
  {"rocket-fuel", 10},
}

function ai.lab_stock(base, owner)
  local counts = {}
  local labs = owner.surface.find_entities_filtered({position = base, radius = 90, name = "lab", force = owner.force, limit = 30})
  for _, lab in pairs(labs) do
    if lab.valid then
      local inv = nil
      pcall(function()
        inv = lab.get_inventory(defines.inventory.lab_input)
      end)
      if inv then
        for _, pack in ipairs(CRAFT_PACKS) do
          counts[pack] = (counts[pack] or 0) + (inv.get_item_count(pack) or 0)
        end
      end
    end
  end
  return counts
end

function ai.science_low(owner, body)
  local base = ai.base_point(owner)
  local counts = ai.lab_stock(base, owner)
  for _, name in ipairs(CRAFT_PACKS) do
    local enabled = false
    pcall(function()
      local recipe = owner.force.recipes[name]
      enabled = recipe and recipe.enabled
    end)
    if enabled then
      local have = (counts[name] or 0) + count_of(body, name)
      if have < 10 then
        return true
      end
    end
  end
  return false
end

function ai.stock_low(body, base)
  local chest = ai.buffer_chest(body, base)
  if not chest then
    return false
  end
  local box = open_inv(chest, "chest")
  if not box then
    return false
  end
  for _, row in ipairs(STOCK_GOALS) do
    if (box.get_item_count(row[1]) or 0) < row[2] then
      return true
    end
  end
  return false
end

function ai.remember_outpost(pos, ore, chest)
  local data = bucket()
  data.outposts = data.outposts or {}
  for _, post in ipairs(data.outposts) do
    if dist(pos, post) < 18 then
      post.x = pos.x
      post.y = pos.y
      if ore and ore ~= "" then
        post.ore = ore
      end
      if chest then
        post.chest = {x = chest.x, y = chest.y}
      end
      return post
    end
  end
  local post = {x = pos.x, y = pos.y, ore = ore or "", tick = game.tick or 0}
  if chest then
    post.chest = {x = chest.x, y = chest.y}
  end
  table.insert(data.outposts, post)
  while #data.outposts > 12 do
    table.remove(data.outposts, 1)
  end
  return post
end

function ai.seed_outposts(owner, base)
  local data = bucket()
  local now = game.tick or 0
  if data.outposts_seeded and data.seed_next and now < data.seed_next then
    return
  end
  data.outposts_seeded = true
  data.seed_next = now + 600
  local drills = owner.surface.find_entities_filtered({position = base, radius = 220, type = "mining-drill", force = owner.force, limit = 60})
  for _, drill in pairs(drills) do
    if drill.valid then
      local ore = nil
      local found = drill.surface.find_entities_filtered({position = drill.position, radius = 3.5, type = "resource", limit = 1})
      if found[1] then
        ore = found[1].name
      end
      ai.remember_outpost(drill.position, ore)
    end
  end
end

function ai.mark_outpost_hit(position)
  local data = bucket()
  if not data.outposts or #data.outposts < 1 then
    return false
  end
  if data.alert_tick == game.tick then
    return false
  end
  data.alert_tick = game.tick
  for _, post in ipairs(data.outposts) do
    if dist(position, post) < 45 then
      post.alert = game.tick or 0
      return true
    end
  end
  return false
end

function ai.outpost_armed(surface, post, force)
  local turrets = surface.find_entities_filtered({position = {x = post.x, y = post.y}, radius = 32, name = "gun-turret", force = force, limit = 20})
  local armed = 0
  for _, turret in pairs(turrets) do
    if turret.valid then
      local ammo = open_inv(turret, "turret_ammo")
      if ammo then
        local have = (ammo.get_item_count("firearm-magazine") or 0) + (ammo.get_item_count("piercing-rounds-magazine") or 0)
        if have > 0 then
          armed = armed + 1
        end
      end
    end
  end
  return armed, #turrets
end

function ai.outpost_danger(body, owner)
  local data = bucket()
  local posts = data.outposts or {}
  if #posts < 1 then
    return nil
  end
  local now = game.tick or 0
  for _, post in ipairs(posts) do
    if post.alert and now - post.alert < 1800 then
      local armed = ai.outpost_armed(body.surface, post, owner.force)
      if armed < 1 then
        return post
      end
    end
  end
  if data.outpost_scan and now < data.outpost_scan then
    if data.outpost_cache and ai.outpost_armed(body.surface, data.outpost_cache, owner.force) < 1 then
      return data.outpost_cache
    end
    return nil
  end
  data.outpost_scan = now + 90
  local best, best_d = nil, 1e9
  for _, post in ipairs(posts) do
    local foes = body.surface.find_entities_filtered({position = {x = post.x, y = post.y}, radius = 36, force = "enemy", limit = 30})
    local count = 0
    for _, foe in pairs(foes) do
      if foe.valid then
        count = count + 1
      end
    end
    if count > 0 then
      local armed = ai.outpost_armed(body.surface, post, owner.force)
      if armed < 1 then
        local away = dist(body.position, post)
        if away < best_d then
          best = post
          best_d = away
        end
      end
    end
  end
  data.outpost_cache = best
  return best
end

function ai.place_drill(body, owner, pos, dx, dy)
  if count_of(body, "burner-mining-drill") < 1 then
    if can_make(owner, "burner-mining-drill") then
      ensure_item(body, owner, "burner-mining-drill", 1, 0)
      note("making a drill for the outpost")
    end
    return false
  end
  local ok, created = pcall(function()
    return body.surface.create_entity({
      name = "burner-mining-drill",
      position = pos,
      force = owner.force,
      direction = face(dx, dy),
    })
  end)
  if not (ok and created) then
    return false
  end
  local main = open_inv(body, "character_main")
  if main then
    main.remove({name = "burner-mining-drill", count = 1})
  end
  fuel_machine(body, created)
  return true
end

function ai.repair_outpost(body, owner, post)
  local data = bucket()
  local now = game.tick or 0
  if data.repair_scan and now < data.repair_scan then
    return false
  end
  data.repair_scan = now + 20
  local area = {{x = post.x - 28, y = post.y - 28}, {x = post.x + 28, y = post.y + 28}}
  local found = body.surface.find_entities_filtered({area = area, force = owner.force, limit = 120})
  for _, ent in pairs(found) do
    if ent.valid then
      local hp, max_hp = health_pair(ent)
      if hp and max_hp and max_hp > 0 and hp < max_hp * 0.95 then
        if count_of(body, "repair-pack") < 1 then
          if can_make(owner, "repair-pack") then
            ensure_item(body, owner, "repair-pack", 2, 0)
            note("making repair packs for the outpost")
          end
          return true
        end
        if use_repair_pack(body) then
          pcall(function()
            ent.health = math.min(max_hp, hp + 250)
          end)
          note("repairing the outpost")
          return true
        end
      end
    end
  end
  return false
end

function ai.replace_outpost(body, owner, post)
  if post.ore and post.ore ~= "" then
    local at = {x = post.x, y = post.y}
    local drill = nearest(body.surface, at, "burner-mining-drill", 12) or nearest(body.surface, at, "electric-mining-drill", 12)
    if not drill then
      local dx, dy = ai.outpost_dir(post, ai.base_point(owner))
      if ai.place_drill(body, owner, post, dx, dy) then
        note("replacing the outpost drill")
        return true
      end
      return false
    end
    fuel_machine(body, drill)
  end
  local chest_pos = post.chest or {x = post.x + 4, y = post.y}
  local chest = nearest(body.surface, chest_pos, "wooden-chest", 2.5)
  if not chest then
    if count_of(body, "wooden-chest") < 1 then
      if can_make(owner, "wooden-chest") then
        ensure_item(body, owner, "wooden-chest", 1, 0)
        note("making a chest for the outpost")
      end
      return true
    end
    place_step(body, owner, "wooden-chest", chest_pos, defines.direction.north, nil)
    note("replacing the outpost chest")
    return true
  end
  return false
end

function ai.grow_patch(body, owner, post)
  local surface = body.surface
  local ore = post.ore or ""
  if ore == "" then
    return false
  end
  local drills = surface.find_entities_filtered({position = {x = post.x, y = post.y}, radius = 18, type = "mining-drill", force = owner.force, limit = 16})
  if #drills >= 4 then
    return false
  end
  if count_of(body, "burner-mining-drill") < 1 then
    if can_make(owner, "burner-mining-drill") then
      ensure_item(body, owner, "burner-mining-drill", 1, 0)
    end
    return true
  end
  if count_of(body, "wooden-chest") < 1 then
    if can_make(owner, "wooden-chest") then
      ensure_item(body, owner, "wooden-chest", 1, 0)
    end
    return true
  end
  local chest = post.chest or post
  local offsets = {
    {5, 0}, {-5, 0}, {0, 5}, {0, -5},
    {7, 7}, {-7, 7}, {7, -7}, {-7, -7},
    {9, 0}, {-9, 0}, {0, 9}, {0, -9},
  }
  for _, off in ipairs(offsets) do
    local pos = {x = post.x + off[1], y = post.y + off[2]}
    local res = surface.find_entities_filtered({position = pos, radius = 1.4, name = ore, limit = 1})
    local busy = nearest(surface, pos, "burner-mining-drill", 2.2) or nearest(surface, pos, "electric-mining-drill", 2.2)
    if res[1] and not busy then
      if ai.clear_ground(body, pos) then
        return true
      end
      local dx, dy = ai.outpost_dir(pos, chest)
      local box_pos = {x = pos.x + dx * 2, y = pos.y + dy * 2}
      local box_ok = false
      pcall(function()
        box_ok = surface.can_place_entity({name = "wooden-chest", position = box_pos, force = owner.force})
      end)
      if box_ok and ai.place_drill(body, owner, pos, dx, dy) then
        if not nearest(surface, box_pos, "wooden-chest", 0.8) then
          local ok, made = pcall(function()
            return surface.create_entity({name = "wooden-chest", position = box_pos, force = owner.force})
          end)
          if ok and made then
            local main = open_inv(body, "character_main")
            if main then
              main.remove({name = "wooden-chest", count = 1})
            end
          end
        end
        note("adding a drill to the patch")
        return true
      end
    end
  end
  return false
end

function ai.arm_for_outpost(body, owner)
  local guns = body.get_inventory(defines.inventory.character_guns)
  local armed = guns and ((guns.get_item_count("pistol") or 0) > 0 or (guns.get_item_count("submachine-gun") or 0) > 0 or (guns.get_item_count("shotgun") or 0) > 0)
  if not armed then
    if count_of(body, "pistol") < 1 and count_of(body, "submachine-gun") < 1 and count_of(body, "shotgun") < 1 then
      ensure_item(body, owner, "pistol", 1, 0)
      note("making a pistol for the outpost")
      return false
    end
    equip_loadout(body)
    note("arming up for the outpost")
    return false
  end
  local ammo_name = weapon_ammo_name(body)
  local ammo_size = item_stack(ammo_name)
  local ammo_box = body.get_inventory(defines.inventory.character_ammo)
  local in_slot = ammo_box and (ammo_box.get_item_count(ammo_name) or 0) or 0
  if in_slot < 1 and count_of(body, ammo_name) < 1 then
    ensure_item(body, owner, ammo_name, math.max(10, ammo_size), 0)
    note("making ammo for the outpost")
    return false
  end
  fill_weapon_ammo(body)
  return in_slot >= 1 or count_of(body, ammo_name) >= 1
end

function ai.note_resource_hit(ent)
  if not ent or not ent.valid then
    return
  end
  local owner = player()
  if not owner or not ent.force or ent.force ~= owner.force then
    return
  end
  local kind = ent.type
  local watched = kind == "mining-drill" or kind == "furnace" or kind == "container" or kind == "wall" or ent.name == "gun-turret" or kind == "transport-belt" or kind == "inserter"
  if not watched then
    return
  end
  if kind == "mining-drill" or kind == "furnace" or kind == "container" or kind == "wall" or ent.name == "gun-turret" then
    local ore = ""
    if kind == "mining-drill" then
      local found = ent.surface.find_entities_filtered({position = ent.position, radius = 3.5, type = "resource", limit = 1})
      if found[1] then
        ore = found[1].name
      end
    end
    ai.remember_outpost(ent.position, ore)
  end
  ai.mark_outpost_hit(ent.position)
end

function ai.answer_attack(body, owner)
  local data = bucket()
  ai.seed_outposts(owner, ai.base_point(owner))
  local post = ai.outpost_danger(body, owner)
  if not post then
    return false
  end
  local task = data.task
  local kind = task and task.kind or ""
  if kind == "line" or kind == "smelt" or kind == "mine" or kind == "give" or kind == "expand" or kind == "gather" then
    if not data.resume_task then
      data.resume_task = {kind = kind, item = task.item or "", ore = task.ore or ""}
    end
  end
  data.outpost_target = post
  note("heading to the undefended outpost")
  ai.work_outpost(body, owner)
  return true
end

function ai.revive_outpost(body, owner, post)
  local ghosts = body.surface.find_entities_filtered({
    position = {x = post.x, y = post.y},
    radius = 24,
    type = "entity-ghost",
    force = owner.force,
    limit = 16,
  })
  for _, ghost in pairs(ghosts) do
    if ghost.valid then
      local name = ghost.ghost_name
      if name and count_of(body, name) < 1 then
        if can_make(owner, name) then
          ensure_item(body, owner, name, 1, 0)
          note("replacing the outpost")
          return true
        end
      else
        if dist(body.position, ghost.position) > 3 then
          step_toward(body, ghost.position)
          note("replacing the outpost")
          return true
        end
        pcall(function()
          ghost.revive({})
        end)
        note("replacing the outpost")
        return true
      end
    end
  end
  return false
end

function ai.work_outpost(body, owner)
  local data = bucket()
  local post = data.outpost_target
  if not post then
    post = ai.outpost_danger(body, owner)
  end
  if not post and data.manual_outpost then
    local best_d = 1e9
    for _, candidate in ipairs(data.outposts or {}) do
      local away = dist(body.position, {x = candidate.x, y = candidate.y})
      if away < best_d then
        best_d = away
        post = candidate
      end
    end
  end
  if not post then
    data.manual_outpost = false
    finish_here(data, "the outposts are quiet")
    return
  end
  data.outpost_target = post
  if ai.needs_weapon(body) then
    ai.arm_for_outpost(body, owner)
    return
  end
  local foes = body.surface.find_entities_filtered({position = {x = post.x, y = post.y}, radius = 36, force = "enemy", limit = 30})
  local count = 0
  for _, foe in pairs(foes) do
    if foe.valid then
      count = count + 1
    end
  end
  local turrets = body.surface.find_entities_filtered({position = {x = post.x, y = post.y}, radius = 30, name = "gun-turret", force = owner.force, limit = 20})
  if count > 0 then
    local foe = foes[1]
    if can_fight(body, foes) then
      pcall(function()
        body.shooting_state = {state = defines.shooting.shooting_enemies, position = foe.position}
      end)
      step_toward(body, foe.position)
      watch_combat(body)
      note("defending the outpost")
      return
    end
    if #turrets > 0 then
      local turret = turrets[1]
      if turret.valid and dist(body.position, turret.position) > 5 then
        step_toward(body, turret.position)
      end
      pcall(function()
        body.shooting_state = {state = defines.shooting.shooting_enemies, position = foe.position}
      end)
      watch_combat(body)
      note("fighting beside the outpost turrets")
      return
    end
    retreat(body, foe)
    return
  end
  if post.alert then
    post.alert = nil
  end
  local at = {x = post.x, y = post.y}
  if dist(body.position, at) > 10 then
    step_toward(body, at)
    note("checking the outpost")
    return
  end
  if ai.revive_outpost(body, owner, post) then
    return
  end
  if ai.repair_outpost(body, owner, post) then
    return
  end
  if ai.replace_outpost(body, owner, post) then
    return
  end
  if #turrets < 4 then
    if ai.place_turret(body, owner, at) then
      note("putting a turret back on the outpost")
      return
    end
  end
  if ai.feed_turrets(body, owner, turrets) then
    return
  end
  local walls = ai.count_named(body.surface, at, 24, "stone-wall", owner.force)
  if walls < 16 then
    if ai.build_walls(body, owner, at) then
      note("walling the outpost")
      return
    end
  end
  data.outpost_target = nil
  data.outpost_cache = nil
  data.manual_outpost = false
  local resume = data.resume_task
  data.resume_task = nil
  if resume and resume.kind and resume.kind ~= "" and resume.kind ~= "stay" and resume.kind ~= "outpost" then
    data.task = resume
    note("the outpost is repaired and holding")
    return
  end
  finish_here(data, "the outpost is repaired and holding")
end

function ai.ore_drills(surface, base, ore, reach, force)
  local drills = surface.find_entities_filtered({position = base, radius = reach, type = "mining-drill", force = force, limit = 80})
  local count = 0
  for _, drill in pairs(drills) do
    if drill.valid then
      local found = surface.find_entities_filtered({position = drill.position, radius = 3.5, name = ore, limit = 1})
      if found[1] then
        count = count + 1
      end
    end
  end
  return count
end

function ai.low_resource(body, owner, base)
  local data = bucket()
  local now = game.tick or 0
  if data.resource_next and now < data.resource_next then
    return data.resource_need
  end
  data.resource_next = now + 180
  local chest = ai.buffer_chest(body, base)
  local box = chest and open_inv(chest, "chest")
  local main = open_inv(body, "character_main")
  local function have(name)
    local total = 0
    if main then
      total = total + (main.get_item_count(name) or 0)
    end
    if box then
      total = total + (box.get_item_count(name) or 0)
    end
    return total
  end
  local checks = {
    {"iron-ore", "iron-plate", 120, 2},
    {"copper-ore", "copper-plate", 80, 2},
    {"coal", "coal", 50, 2},
    {"stone", "stone", 40, 1},
  }
  local need = nil
  for _, row in ipairs(checks) do
    local drills = ai.ore_drills(body.surface, base, row[1], 180, owner.force)
    if have(row[2]) < row[3] or drills < row[4] then
      need = row[1]
      break
    end
  end
  data.resource_need = need
  return need
end

function ai.pull_from_buffer(body, base, target, name, want)
  local chest = ai.buffer_chest(body, base)
  local box = chest and open_inv(chest, "chest")
  if not box or not target then
    return 0
  end
  local have = box.get_item_count(name) or 0
  local moving = math.min(have, want)
  if moving < 1 then
    return 0
  end
  local put = target.insert({name = name, count = moving})
  if put and put > 0 then
    box.remove({name = name, count = put})
    return put
  end
  return 0
end

function ai.empty_output(body, output)
  local main = open_inv(body, "character_main")
  if not main or not output then
    return 0
  end
  local rows = nil
  pcall(function()
    rows = output.get_contents()
  end)
  if type(rows) ~= "table" then
    return 0
  end
  local list = {}
  if rows[1] and rows[1].name then
    for _, stack in pairs(rows) do
      table.insert(list, stack)
    end
  else
    for name, count in pairs(rows) do
      if type(name) == "string" and type(count) == "number" and count > 0 then
        table.insert(list, {name = name, count = count})
      end
    end
  end
  for _, stack in ipairs(list) do
    if stack.name and (stack.count or 0) > 0 then
      local moving = output.remove({name = stack.name, count = stack.count})
      if moving and moving > 0 then
        local put = main.insert({name = stack.name, count = moving})
        if put < moving then
          output.insert({name = stack.name, count = moving - put})
        end
        return moving
      end
    end
  end
  return 0
end

function ai.count_around(body, owner, name)
  local base = ai.base_point(owner)
  local total = 0
  local belts = body.surface.find_entities_filtered({position = base, radius = 70, type = "transport-belt", force = owner.force, limit = 50})
  for _, belt in pairs(belts) do
    if belt.valid then
      total = total + line_count(belt, name)
    end
  end
  local chests = body.surface.find_entities_filtered({position = base, radius = 70, type = "container", force = owner.force, limit = 20})
  for _, chest in pairs(chests) do
    if chest.valid then
      local box = open_inv(chest, "chest")
      if box then
        total = total + (box.get_item_count(name) or 0)
      end
    end
  end
  return total
end

function ai.hand_material(body, owner, item)
  local data = bucket()
  if dist(body.position, owner.position) > 3.2 then
    step_toward(body, owner.position)
    note("bringing you the short material")
    return true
  end
  local main = open_inv(body, "character_main")
  if not main then
    data.helping_item = nil
    return false
  end
  local give = math.min(10, count_of(body, item) - 8)
  if give < 1 then
    data.helping_item = nil
    return false
  end
  local moved = owner.insert({name = item, count = give})
  if type(moved) == "number" and moved > 0 then
    main.remove({name = item, count = moved})
    note("bringing you the short material")
  end
  data.helping_item = nil
  return true
end

function ai.idle_product(body, owner)
  local base = ai.base_point(owner)
  local machines = body.surface.find_entities_filtered({position = base, radius = 80, type = "assembling-machine", force = owner.force, limit = 30})
  for _, machine in pairs(machines) do
    if machine.valid then
      local recipe = nil
      pcall(function()
        recipe = machine.get_recipe()
      end)
      local product = recipe and recipe.products and recipe.products[1] and recipe.products[1].name
      if product and not string.find(product, "uranium", 1, true) then
        local near = body.surface.find_entities_filtered({position = machine.position, radius = 6, type = "transport-belt", force = owner.force, limit = 8})
        local on_belt = 0
        local belt_n = 0
        for _, belt in pairs(near) do
          if belt.valid then
            belt_n = belt_n + 1
            on_belt = on_belt + line_count(belt, product)
          end
        end
        if belt_n > 0 and on_belt < 4 then
          return product, machine
        end
      end
    end
  end
  return nil, nil
end

function ai.top_up_belt(body, machine, product)
  local main = open_inv(body, "character_main")
  if not main or not machine or not machine.valid then
    return false
  end
  local have = main.get_item_count(product) or 0
  if have < 1 then
    return false
  end
  local belts = body.surface.find_entities_filtered({position = machine.position, radius = 6, type = "transport-belt", force = machine.force, limit = 8})
  for _, belt in pairs(belts) do
    if belt.valid then
      local row = nil
      pcall(function()
        row = belt.get_transport_line(1)
      end)
      if row then
        local total = 0
        pcall(function()
          total = row.get_item_count() or 0
        end)
        local mine = line_count(belt, product)
        if mine > 0 or total < 1 then
          local moved = row.insert_at_back({name = product, count = math.min(4, have)})
          if type(moved) == "number" and moved > 0 then
            main.remove({name = product, count = moved})
            return true
          end
        end
      end
    end
  end
  return false
end

function ai.tend_shortage(body, owner)
  local data = bucket()
  if data.helping_item and data.helping_item ~= "" then
    return ai.hand_material(body, owner, data.helping_item)
  end
  local now = game.tick or 0
  if data.shortage_next and now < data.shortage_next then
    return false
  end
  data.shortage_next = now + 180
  local base = ai.base_point(owner)
  local checks = {
    {"iron-plate", "iron-ore", 30},
    {"copper-plate", "copper-ore", 20},
    {"coal", "coal", 15},
    {"stone", "stone", 10},
  }
  for _, row in ipairs(checks) do
    local item = row[1]
    local ore = row[2]
    if ai.count_around(body, owner, item) < row[3] then
      local owner_have = 0
      pcall(function()
        owner_have = owner.get_item_count(item) or 0
      end)
      if owner_have < 8 and count_of(body, item) >= 16 then
        data.helping_item = item
        return ai.hand_material(body, owner, item)
      end
      if ai.ore_drills(body.surface, base, ore, 180, owner.force) < 2 then
        data.want_ore = ore
        data.task = {kind = "expand", item = "", ore = ""}
        note("looking for a new patch")
        return true
      end
      if ai.feed_production(body, owner, base) then
        return true
      end
    end
  end
  local product, machine = ai.idle_product(body, owner)
  if product then
    if ai.feed_production(body, owner, base) then
      return true
    end
    if can_make(owner, product) and count_of(body, product) < 4 then
      ensure_item(body, owner, product, 4, 0)
      note("making more so the belt stays full")
      return true
    end
    if ai.top_up_belt(body, machine, product) then
      note("feeding the belt")
      return true
    end
  end
  return false
end

function ai.feed_production(body, owner, base)
  local data = bucket()
  local now = game.tick or 0
  if data.feed_next and now < data.feed_next then
    return false
  end
  data.feed_next = now + 90
  local main = open_inv(body, "character_main")
  if not main then
    return false
  end
  local groups = {
    body.surface.find_entities_filtered({position = base, radius = 90, type = "assembling-machine", force = owner.force, limit = 40}),
    body.surface.find_entities_filtered({position = base, radius = 90, type = "furnace", force = owner.force, limit = 40}),
  }
  local full = nil
  pcall(function()
    full = defines.entity_status.full_output
  end)
  for _, list in ipairs(groups) do
    for _, machine in pairs(list) do
      if machine.valid then
        local status = nil
        pcall(function()
          status = machine.status
        end)
        local output = nil
        local inv = nil
        if machine.type == "furnace" then
          local _fuel, source, result = furnace_boxes(machine)
          inv = source
          output = result
        else
          inv = open_inv(machine, "crafter_input")
          output = open_inv(machine, "crafter_output")
        end
        if full and status == full and output then
          if ai.empty_output(body, output) > 0 then
            note("clearing a full production output")
            return true
          end
        end
        local recipe = nil
        pcall(function()
          recipe = machine.get_recipe()
        end)
        if recipe and recipe.ingredients then
          if inv then
            for _, ing in pairs(recipe.ingredients) do
              if ing.name and ing.type == "item" then
                local amount = ing.amount or 1
                local want = amount * 4
                local have = inv.get_item_count(ing.name) or 0
                if have < want then
                  if ai.pull_from_buffer(body, base, inv, ing.name, want - have) > 0 then
                    note("feeding the production line")
                    return true
                  end
                  local carried = main.get_item_count(ing.name) or 0
                  if carried > 0 then
                    local put = inv.insert({name = ing.name, count = math.min(carried, want - have)})
                    if put > 0 then
                      main.remove({name = ing.name, count = put})
                      note("feeding the production line")
                      return true
                    end
                  elseif can_make(owner, ing.name) then
                    ensure_item(body, owner, ing.name, want, 0)
                    note("making " .. ing.name .. " for the production line")
                    return true
                  end
                end
              end
            end
          end
        end
      end
    end
  end
  return false
end

function ai.needs_weapon(body)
  local gun = pick_gun(body)
  if not gun then
    return count_of(body, "pistol") < 1 and count_of(body, "submachine-gun") < 1 and count_of(body, "shotgun") < 1
  end
  return ammo_count(body, gun.ammo) < 10
end

function ai.player_is_here(owner)
  local data = bucket()
  local body = data.helper
  if not body or not body.valid or not owner or not owner.surface or not body.surface then
    return false
  end
  if body.surface.index ~= owner.surface.index then
    return false
  end
  return dist(body.position, owner.position) < 80
end

function ai.too_far(body, owner)
  local data = bucket()
  local task = data.task
  local kind = task and task.kind or ""
  if kind ~= "" and kind ~= "stay" and kind ~= "follow" then
    return false
  end
  if not body or not body.surface or not owner or not owner.surface or body.surface.index ~= owner.surface.index then
    return false
  end
  local base = ai.base_point(owner)
  if dist(body.position, base) > 80 then
    step_toward(body, base)
    note("coming back to the base")
    return true
  end
  return false
end

function ai.guard_base(body, owner)
  local base = ai.base_point(owner)
  local foes = body.surface.find_entities_filtered({position = base, radius = 45, force = "enemy", limit = 20})
  local n = 0
  for _, foe in pairs(foes) do
    if foe.valid then
      n = n + 1
    end
  end
  if n < 1 then
    return false
  end
  local near = body.surface.find_entities_filtered({position = body.position, radius = 16, force = "enemy", limit = 12})
  if #near > 0 and can_fight(body, near) then
    local foe = near[1]
    pcall(function()
      body.shooting_state = {state = defines.shooting.shooting_enemies, position = foe.position}
    end)
    watch_combat(body)
    note("holding the checkpoint")
    return true
  end
  local turrets = body.surface.find_entities_filtered({position = body.position, radius = 30, name = "gun-turret", force = owner.force, limit = 6})
  local spot = base
  if turrets[1] and turrets[1].valid then
    spot = turrets[1].position
  end
  step_toward(body, spot)
  note("falling back to the turrets")
  return true
end

local TURRET_RING = {
  {14, 0}, {10, 10}, {0, 14}, {-10, 10},
  {-14, 0}, {-10, -10}, {0, -14}, {10, -10},
}

local WALL_RING = {
  {20, 0}, {18, 8}, {14, 14}, {8, 18}, {0, 20},
  {-8, 18}, {-14, 14}, {-18, 8}, {-20, 0},
  {-18, -8}, {-14, -14}, {-8, -18}, {0, -20},
  {8, -18}, {14, -14}, {18, -8},
}

function ai.place_turret(body, owner, base)
  if count_of(body, "gun-turret") < 1 then
    if can_make(owner, "gun-turret") then
      ensure_item(body, owner, "gun-turret", 1, 0)
      note("making a turret for the checkpoint")
      return true
    end
    return false
  end
  for _, off in ipairs(TURRET_RING) do
    local pos = {x = base.x + off[1], y = base.y + off[2]}
    if not nearest(body.surface, pos, "gun-turret", 1.4) then
      place_step(body, owner, "gun-turret", pos, defines.direction.north, nil)
      note("placing a turret")
      return true
    end
  end
  return false
end

function ai.feed_turrets(body, owner, turrets)
  for _, turret in pairs(turrets) do
    if turret.valid then
      local ammo = nil
      pcall(function()
        ammo = turret.get_inventory(defines.inventory.turret_ammo)
      end)
      if ammo then
        local have = (ammo.get_item_count("firearm-magazine") or 0) + (ammo.get_item_count("piercing-rounds-magazine") or 0)
        if have < 10 then
          local main = open_inv(body, "character_main")
          if main then
            for _, name in ipairs({"piercing-rounds-magazine", "firearm-magazine"}) do
              local stock = main.get_item_count(name) or 0
              if stock > 0 then
                local moved = ammo.insert({name = name, count = math.min(stock, 20 - have)})
                if moved > 0 then
                  main.remove({name = name, count = moved})
                  note("loading the turrets")
                  return true
                end
              end
            end
          end
          if can_make(owner, "firearm-magazine") then
            ensure_item(body, owner, "firearm-magazine", 20, 0)
            note("making ammo for the turrets")
            return true
          end
          return false
        end
      end
    end
  end
  return false
end

function ai.build_walls(body, owner, base)
  local walls = ai.count_named(body.surface, base, 26, "stone-wall", owner.force)
  if walls >= 32 then
    return false
  end
  if count_of(body, "stone-wall") < 1 then
    if can_make(owner, "stone-wall") then
      ensure_item(body, owner, "stone-wall", 4, 0)
      note("making walls for the checkpoint")
      return true
    end
    return false
  end
  for _, off in ipairs(WALL_RING) do
    local pos = {x = base.x + off[1], y = base.y + off[2]}
    if not nearest(body.surface, pos, "stone-wall", 0.8) then
      place_step(body, owner, "stone-wall", pos, defines.direction.north, nil)
      note("walling the checkpoint")
      return true
    end
  end
  return false
end

function ai.work_defend(body, owner)
  local data = bucket()
  local base = ai.base_point(owner)
  if ai.guard_base(body, owner) then
    return
  end
  if ai.too_far(body, owner) then
    return
  end
  local foes = threat_list(body)
  if #foes > 0 and can_fight(body, foes) then
    local foe = foes[1]
    pcall(function()
      body.shooting_state = {state = defines.shooting.shooting_enemies, position = foe.position}
    end)
    watch_combat(body)
    note("defending the checkpoint")
    return
  end
  local turrets = body.surface.find_entities_filtered({position = base, radius = 22, name = "gun-turret", force = owner.force, limit = 30})
  if #turrets < 8 then
    if ai.place_turret(body, owner, base) then
      return
    end
  end
  if ai.feed_turrets(body, owner, turrets) then
    return
  end
  if ai.build_walls(body, owner, base) then
    return
  end
  if dist(body.position, base) > 10 then
    step_toward(body, base)
    note("checking the checkpoint")
    return
  end
  finish_here(data, "the checkpoint is holding")
end

function ai.stock_chest(body, owner, base)
  local chest = ai.buffer_chest(body, base)
  if chest then
    return chest
  end
  local spots = {{6, 4}, {-6, 4}, {6, -4}, {-6, -4}, {10, 0}, {0, 10}, {-10, 0}, {0, -10}}
  for _, off in ipairs(spots) do
    local pos = {x = base.x + off[1], y = base.y + off[2]}
    if not nearest(body.surface, pos, "wooden-chest", 1.2) then
      if count_of(body, "wooden-chest") < 1 then
        if can_make(owner, "wooden-chest") then
          ensure_item(body, owner, "wooden-chest", 1, 0)
          note("making a chest for the buffer")
        end
        return nil
      end
      place_step(body, owner, "wooden-chest", pos, defines.direction.north, nil)
      return nil
    end
  end
  return nil
end

function ai.work_stock(body, owner)
  local data = bucket()
  local base = ai.base_point(owner)
  if ai.guard_base(body, owner) then
    return
  end
  if ai.too_far(body, owner) then
    return
  end
  local chest = ai.stock_chest(body, owner, base)
  if not chest then
    note("getting a buffer chest ready")
    return
  end
  local box = open_inv(chest, "chest")
  local main = open_inv(body, "character_main")
  if not box or not main then
    finish_here(data, "I could not open the buffer chest")
    return
  end
  if not ai.stock_low(body, base) then
    data.stock_blocked = nil
    finish_here(data, "the buffer chests are full")
    return
  end
  for _, row in ipairs(STOCK_GOALS) do
    local name = row[1]
    local need = row[2] - (box.get_item_count(name) or 0)
    if need > 0 then
      local have = main.get_item_count(name) or 0
      if have > 0 then
        local moved = box.insert({name = name, count = math.min(have, need)})
        if moved > 0 then
          main.remove({name = name, count = moved})
          data.stock_blocked = nil
          note("stocking the buffer with " .. name)
          return
        end
      end
    end
  end
  for _, row in ipairs(STOCK_GOALS) do
    local name = row[1]
    local need = row[2] - (box.get_item_count(name) or 0)
    local want = math.min(need, 10)
    if need > 0 and want > 0 and can_make(owner, name) and count_of(body, name) < want then
      ensure_item(body, owner, name, want, 0)
      data.stock_blocked = nil
      note("making " .. name .. " for the buffer")
      return
    end
  end
  data.stock_blocked = game.tick or 0
  finish_here(data, "I need more materials for the buffer")
end

function ai.open_patch(owner, base, reach, want)
  local function scan(names)
    local best, best_d, best_name = nil, 1e9, nil
    for _, name in ipairs(names) do
      local found = owner.surface.find_entities_filtered({position = base, radius = reach, name = name, limit = 300})
      for _, ore in pairs(found) do
        if ore.valid then
          local worked = nearest(owner.surface, ore.position, "burner-mining-drill", 8) or nearest(owner.surface, ore.position, "electric-mining-drill", 8)
          if not worked then
            local away = dist(ore.position, base)
            if away > 14 and away < best_d then
              best = ore
              best_d = away
              best_name = name
            end
          end
        end
      end
    end
    return best, best_name
  end
  local names = {"iron-ore", "copper-ore", "coal", "stone"}
  if want and want ~= "" then
    names = {want}
  end
  local best, best_name = scan(names)
  if not best and want and want ~= "" then
    best, best_name = scan({"iron-ore", "copper-ore", "coal", "stone"})
  end
  return best, best_name
end

function ai.outpost_dir(spot, base)
  local dx = base.x - spot.x
  local dy = base.y - spot.y
  if math.abs(dx) >= math.abs(dy) then
    if dx >= 0 then return 1, 0 end
    return -1, 0
  end
  if dy >= 0 then return 0, 1 end
  return 0, -1
end

-- Put the first drill on the edge of the patch that faces her base, so the
-- output tile (and the belt that follows it) is off the resource instead of
-- buried in the middle of the ore.
function ai.edge_drill_spot(surface, spot, ore_name, dx, dy)
  local tiles = surface.find_entities_filtered({position = spot, radius = 16, name = ore_name, limit = 200})
  local best = nil
  local best_proj = -1e9
  for _, tile in pairs(tiles) do
    if tile.valid then
      local proj = tile.position.x * dx + tile.position.y * dy
      if proj > best_proj then
        best_proj = proj
        best = {x = tile.position.x, y = tile.position.y}
      end
    end
  end
  return best or {x = spot.x, y = spot.y}
end

-- Read the drill that is already in the game and use its own drop side.  A
-- drill placed by the player (or by an earlier pass) may face a different way
-- than the base; the belts have to follow the drill, not a guess.
function ai.drill_face(drill, dx, dy)
  local ok, drop = pcall(function() return drill.drop_position end)
  if ok and drop then
    local ddx = drop.x - drill.position.x
    local ddy = drop.y - drill.position.y
    if math.abs(ddx) >= math.abs(ddy) then
      return ddx >= 0 and 1 or -1, 0
    end
    return 0, ddy >= 0 and 1 or -1
  end
  return dx, dy
end

function ai.prep_patch(body, spot, sink)
  local data = bucket()
  data.clear_skip = data.clear_skip or {}
  local function consider(list, blocks)
    for _, ent in pairs(list or {}) do
      if ent.valid and not data.clear_skip[ent.unit_number] and (ent.type == "tree" or ent.type == "simple-entity") then
        table.insert(blocks, ent)
      end
    end
  end
  local blocks = {}
  local ores = body.surface.find_entities_filtered({position = spot, radius = 28, type = "resource", limit = 160})
  local minx, miny, maxx, maxy = spot.x, spot.y, spot.x, spot.y
  for _, res in pairs(ores) do
    if res.valid then
      if res.position.x < minx then minx = res.position.x end
      if res.position.y < miny then miny = res.position.y end
      if res.position.x > maxx then maxx = res.position.x end
      if res.position.y > maxy then maxy = res.position.y end
    end
  end
  local margin = 5
  local cx = (minx + maxx) / 2
  local cy = (miny + maxy) / 2
  local reach = math.max(maxx - minx, maxy - miny) / 2 + margin + 4
  local function around(ent)
    if not ent or not ent.valid then
      return false
    end
    local x, y = ent.position.x, ent.position.y
    return x >= minx - margin and x <= maxx + margin and y >= miny - margin and y <= maxy + margin
  end
  local function take_around(list)
    local kept = {}
    for _, ent in pairs(list or {}) do
      if around(ent) then
        table.insert(kept, ent)
      end
    end
    consider(kept, blocks)
  end
  take_around(body.surface.find_entities_filtered({position = {x = cx, y = cy}, radius = reach, type = "tree", limit = 200}))
  take_around(body.surface.find_entities_filtered({position = {x = cx, y = cy}, radius = reach, type = "simple-entity", limit = 80}))
  local goal = sink or spot
  local dx = goal.x - spot.x
  local dy = goal.y - spot.y
  local stepx, stepy = 0, 0
  if math.abs(dx) + math.abs(dy) > 0.5 then
    if math.abs(dx) >= math.abs(dy) then
      stepx = dx >= 0 and 1 or -1
    else
      stepy = dy >= 0 and 1 or -1
    end
  else
    stepx = 1
  end
  for n = 1, 12 do
    local pos = {x = spot.x + stepx * n, y = spot.y + stepy * n}
    consider(body.surface.find_entities_filtered({position = pos, radius = 2.4, type = "tree", limit = 8}), blocks)
    consider(body.surface.find_entities_filtered({position = pos, radius = 2.4, type = "simple-entity", limit = 4}), blocks)
  end
  local block, best = nil, 1e9
  for _, ent in ipairs(blocks) do
    local away = dist(body.position, ent.position)
    if away < best then
      block = ent
      best = away
    end
  end
  if not block then
    return false
  end
  if dist(body.position, block.position) > 2.2 then
    step_toward(body, block.position)
    note("clearing the patch before the extractors")
    return true
  end
  pcall(function() body.mine_entity(block) end)
  if block.valid then
    data.clear_skip[block.unit_number] = true
    note("trying another spot")
    return true
  end
  note("clearing the patch before the extractors")
  return true
end

function ai.clear_ground(body, spot)
  local data = bucket()
  data.clear_skip = data.clear_skip or {}
  local lists = {
    body.surface.find_entities_filtered({position = spot, radius = 2.2, type = "tree", limit = 4}),
    body.surface.find_entities_filtered({position = spot, radius = 2.2, type = "simple-entity", limit = 4}),
  }
  local block = nil
  for _, list in ipairs(lists) do
    for _, ent in pairs(list) do
      if ent.valid and not data.clear_skip[ent.unit_number] then
        block = ent
        break
      end
    end
    if block then
      break
    end
  end
  if not block then
    return false
  end
  if dist(body.position, block.position) > 2.2 then
    step_toward(body, block.position)
    note("clearing the new patch")
    return true
  end
  pcall(function()
    body.mine_entity(block)
  end)
  if block.valid then
    data.clear_skip[block.unit_number] = true
    note("trying another spot")
    return true
  end
  note("clearing the new patch")
  return true
end

function ai.join_line(body, owner, chest, drill)
  if not chest or not chest.valid or not drill or not drill.valid then
    return false
  end
  local belts = body.surface.find_entities_filtered({
    position = chest.position,
    radius = 18,
    type = "transport-belt",
    force = owner.force,
    limit = 40,
  })
  local link = nil
  local link_d = 18
  for _, belt in pairs(belts) do
    if belt.valid and dist(belt.position, drill.position) > 5.5 then
      local away = dist(belt.position, chest.position)
      if away > 1.5 and away < link_d then
        link = belt
        link_d = away
      end
    end
  end
  if not link then
    return false
  end
  local dx = link.position.x - chest.position.x
  local dy = link.position.y - chest.position.y
  local stepx, stepy = 0, 0
  if math.abs(dx) >= math.abs(dy) then
    if dx >= 0 then stepx = 1 else stepx = -1 end
  else
    if dy >= 0 then stepy = 1 else stepy = -1 end
  end
  local pos = {x = chest.position.x, y = chest.position.y}
  for _ = 1, 12 do
    local nextp = {x = pos.x + stepx, y = pos.y + stepy}
    if dist(nextp, link.position) < 1.2 then
      return false
    end
    if not nearest(body.surface, nextp, "transport-belt", 0.6) and not nearest(body.surface, nextp, "underground-belt", 0.6) then
      local ready = lay_lane(body, owner, "transport-belt", nextp, stepx, stepy)
      if not ready then
        note("going around the chest")
      end
      note("feeding the belt")
      return true
    end
    pos = nextp
  end
  return false
end

function ai.work_expand(body, owner)
  local data = bucket()
  local base = ai.base_point(owner)
  if ai.guard_base(body, owner) then
    return
  end
  if ai.too_far(body, owner) then
    return
  end
  local target = data.expand_target
  if target and target.ore then
    local still = body.surface.find_entities_filtered({position = {x = target.x, y = target.y}, radius = 14, name = target.ore, limit = 1})
    if #still < 1 then
      data.expand_target = nil
      target = nil
    end
  end
  if not target then
    local ore, ore_name = ai.open_patch(owner, base, 160, data.want_ore)
    if not ore then
      data.want_ore = nil
      data.expand_blocked = game.tick or 0
      finish_here(data, "I do not see another patch close by")
      return
    end
    data.expand_blocked = nil
    data.expand_ore = ore_name
    data.expand_target = {x = ore.position.x, y = ore.position.y, ore = ore_name}
    target = data.expand_target
  end
  local spot = target
  local ore_name = target.ore or data.expand_ore or "iron-ore"
  local post = ai.remember_outpost(spot, ore_name, target.chest)
  local foes = body.surface.find_entities_filtered({position = spot, radius = 30, force = "enemy", limit = 24})
  local n = 0
  for _, foe in pairs(foes) do
    if foe.valid then
      n = n + 1
    end
  end
  if n > 0 then
    if can_fight(body, foes) then
      local foe = foes[1]
      pcall(function()
        body.shooting_state = {state = defines.shooting.shooting_enemies, position = foe.position}
      end)
      step_toward(body, spot)
      watch_combat(body)
      note("clearing the way to " .. ore_name)
      return
    end
    retreat(body, foes[1])
    note("bugs are on the new patch. I need help clearing it.")
    return
  end
  local dx, dy = ai.outpost_dir(spot, base)
  if count_of(body, "burner-mining-drill") < 1 then
    if can_make(owner, "burner-mining-drill") then
      ensure_item(body, owner, "burner-mining-drill", 1, 0)
    end
    if count_of(body, "burner-mining-drill") < 1 then
      -- The drill needs iron plates, and the last handful of ore is often on
      -- the patch we are expanding to.  Mine that patch instead of standing
      -- at the dropoff saying "getting a drill" forever.
      local short_iron = count_of(body, "iron-plate") < 9 and count_of(body, "iron-ore") < 9
      if short_iron and can_make(owner, "burner-mining-drill") then
        local iron_at = nearest(owner.surface, spot, "iron-ore", 90) or nearest(owner.surface, base, "iron-ore", 200)
        if iron_at then
          if mine_name(body, owner, "iron-ore", 12, iron_at.position) then
            note("smelting the iron for a drill")
          else
            note("gathering iron for the drill")
          end
          return
        end
      end
      if not can_make(owner, "burner-mining-drill") then
        if mine_name(body, owner, ore_name, 12, spot) then
          note("mining the patch by hand until I unlock drills")
        else
          note("mining the new patch by hand")
        end
        return
      end
      local near_drop = data.dropoff and data.dropoff.x and dist(body.position, data.dropoff) < 10
      local walking_away = data.walk and dist(data.walk, body.position) > 8
      if near_drop and not walking_away then
        data.walk = nil
        data.section = nil
        local iron = nearest(owner.surface, starter_home(owner), "iron-ore", 180)
        if iron then
          step_toward(body, iron.position)
          note("getting iron for the drill")
        else
          step_toward(body, spot)
          note("heading to the new patch")
        end
        return
      end
      -- Do not freeze.  If she is idle and not near her supplies, walk back to
      -- the dropoff/base so ensure_item can keep working there.
      if not data.walk then
        if data.dropoff and data.dropoff.x and dist(body.position, data.dropoff) > 8 then
          step_toward(body, data.dropoff)
        elseif data.base and dist(body.position, data.base) > 8 then
          step_toward(body, data.base)
        end
      end
      note("getting a drill for the new patch")
      return
    end
  end
  if dist(body.position, spot) > 3.4 then
    step_toward(body, spot)
    note("expanding to " .. ore_name)
    return
  end
  local sink = data.dropoff
  if not sink or not sink.x then
    sink = base
  end
  if ai.prep_patch(body, spot, sink) then
    return
  end
  if ai.clear_ground(body, spot) then
    return
  end
  local drill = nearest(body.surface, spot, "burner-mining-drill", 4.2) or nearest(body.surface, spot, "electric-mining-drill", 4.2)
  if not drill then
    local place = ai.edge_drill_spot(body.surface, spot, ore_name, dx, dy)
    if ai.place_drill(body, owner, place, dx, dy) then
      note("placing an extractor on the new patch edge")
    end
    return
  end
  fuel_machine(body, drill)
  -- Follow the facing of the drill that is already on the ground.  The output
  -- has to leave the resource on the drill's own side, not on a guessed side.
  local bdx, bdy = ai.drill_face(drill, dx, dy)
  if count_of(body, "transport-belt") < 1 then
    if can_make(owner, "transport-belt") then
      ensure_item(body, owner, "transport-belt", 6, 0)
      note("making belts for the outpost")
    end
    return
  end
  local start = {x = drill.position.x + bdx, y = drill.position.y + bdy}
  pcall(function()
    if drill.drop_position then
      start = {x = drill.drop_position.x, y = drill.drop_position.y}
    end
  end)
  for at = 0, 3 do
    local pos = {x = start.x + bdx * at, y = start.y + bdy * at}
    if not nearest(body.surface, pos, "transport-belt", 0.6) and not nearest(body.surface, pos, "underground-belt", 0.6) then
      local ready = lay_lane(body, owner, "transport-belt", pos, bdx, bdy)
      if not ready then
        note("running the belt at the outpost")
        return
      end
    end
  end
  local chest_pos = post.chest or {x = start.x + bdx * 5, y = start.y + bdy * 5}
  local chest = nearest(body.surface, chest_pos, "wooden-chest", 2.2)
  if not chest then
    if count_of(body, "wooden-chest") < 1 then
      if can_make(owner, "wooden-chest") then
        ensure_item(body, owner, "wooden-chest", 1, 0)
        note("making the outpost chest")
      end
      return
    end
    place_step(body, owner, "wooden-chest", chest_pos, defines.direction.north, nil)
    note("placing the outpost chest")
    return
  end
  post.chest = {x = chest.position.x, y = chest.position.y}
  target.chest = {x = chest.position.x, y = chest.position.y}
  if ai.join_line(body, owner, chest, drill) then
    return
  end
  local drills = body.surface.find_entities_filtered({position = {x = post.x, y = post.y}, radius = 16, type = "mining-drill", force = owner.force, limit = 16})
  if #drills < 4 then
    if count_of(body, "burner-mining-drill") < 1 then
      if can_make(owner, "burner-mining-drill") then
        ensure_item(body, owner, "burner-mining-drill", 1, 0)
      end
      note("getting more drills for the patch")
      return
    end
    if count_of(body, "wooden-chest") < 1 then
      if can_make(owner, "wooden-chest") then
        ensure_item(body, owner, "wooden-chest", 1, 0)
      end
      note("getting chests for the patch")
      return
    end
    if ai.clear_ground(body, {x = post.x, y = post.y}) then
      return
    end
    if ai.grow_patch(body, owner, post) then
      note("adding drills to the patch")
      return
    end
    data.expand_target = nil
    data.want_ore = nil
    finish_here(data, "the patch is as full as I can make it")
    return
  end
  if count_of(body, "gun-turret") > 0 then
    local guard = {x = chest.position.x + 2, y = chest.position.y}
    if not nearest(body.surface, guard, "gun-turret", 1.2) then
      place_step(body, owner, "gun-turret", guard, defines.direction.north, nil)
      note("putting a turret on the outpost")
      return
    end
  end
  data.expand_target = nil
  data.want_ore = nil
  finish_here(data, "the new outpost is running")
end

function ai.best_drills(surface, spot, ore)
  local tiles = surface.find_entities_filtered({position = spot, radius = 22, name = ore, limit = 400})
  local open = {}
  for _, ent in pairs(tiles) do
    if ent.valid then
      table.insert(open, {x = ent.position.x, y = ent.position.y})
    end
  end
  local picks = {}
  local function covers(px, py, tx, ty)
    return math.abs(tx - px) <= 1.2 and math.abs(ty - py) <= 1.2
  end
  for _ = 1, 8 do
    local best_n, bx, by = 0, nil, nil
    for _, tile in ipairs(open) do
      local crowded = false
      for _, pick in ipairs(picks) do
        if math.abs(pick.x - tile.x) < 2 and math.abs(pick.y - tile.y) < 2 then
          crowded = true
        end
      end
      if not crowded then
        local n = 0
        for _, other in ipairs(open) do
          if covers(tile.x, tile.y, other.x, other.y) then
            n = n + 1
          end
        end
        if n > best_n then
          best_n = n
          bx = tile.x
          by = tile.y
        end
      end
    end
    if bx == nil or best_n < 1 then
      break
    end
    table.insert(picks, {x = bx, y = by})
    local left = {}
    for _, tile in ipairs(open) do
      if not covers(bx, by, tile.x, tile.y) then
        table.insert(left, tile)
      end
    end
    open = left
  end
  return picks
end

function ai.gather_sink(body, owner, spot, ore)
  local data = bucket()
  if ore == "iron-ore" or ore == "copper-ore" then
    local furnace = nearest(body.surface, spot, "stone-furnace", 48) or nearest(body.surface, spot, "steel-furnace", 48) or nearest(body.surface, spot, "electric-furnace", 48)
    if furnace then
      return {x = furnace.position.x, y = furnace.position.y}, true
    end
  end
  if ore == "coal" or ore == "stone" then
    local belt = nearest(body.surface, ai.base_point(owner), "transport-belt", 36)
    if belt then
      return {x = belt.position.x, y = belt.position.y}, true
    end
  end
  if data.dropoff and data.dropoff.x then
    return {x = data.dropoff.x, y = data.dropoff.y}, true
  end
  local dx, dy = ai.outpost_dir(spot, owner.position)
  return {x = spot.x + dx * 8, y = spot.y + dy * 8}, false
end

function ai.fill_extractor(body, owner, drill)
  local fuel = nil
  pcall(function()
    if drill.get_fuel_inventory then
      fuel = drill.get_fuel_inventory()
    end
  end)
  if not fuel then
    return true
  end
  if (fuel.get_item_count("coal") or 0) >= 5 then
    return true
  end
  local main = open_inv(body, "character_main")
  local held = main and (main.get_item_count("coal") or 0) or 0
  if held < 1 then
    ensure_item(body, owner, "coal", 5, 0)
    note("filling the extractors")
    return false
  end
  local moved = fuel.insert({name = "coal", count = math.min(5, held)})
  if type(moved) == "number" and moved > 0 and main then
    main.remove({name = "coal", count = moved})
  end
  note("filling the extractors")
  return (fuel.get_item_count("coal") or 0) >= 5
end

function ai.work_gather(body, owner)
  local data = bucket()
  local spot = data.gather_at
  if not spot then
    spot = {x = owner.position.x, y = owner.position.y}
    data.gather_at = spot
  end
  local phase = data.gather_phase or "stock"
  if phase == "stock" then
    if count_of(body, "iron-plate") < 12 then
      ensure_item(body, owner, "iron-plate", 12, 0)
      note("grabbing materials for the extractors")
      return
    end
    if count_of(body, "iron-gear-wheel") < 6 then
      ensure_item(body, owner, "iron-gear-wheel", 6, 0)
      note("grabbing materials for the extractors")
      return
    end
    data.gather_phase = "walk"
    phase = "walk"
  end
  if phase == "walk" then
    if dist(body.position, spot) > 6 then
      step_toward(body, spot)
      note("heading to the gathering spot")
      return
    end
    data.gather_phase = "map"
    phase = "map"
  end
  if phase == "map" then
    local names = {"iron-ore", "copper-ore", "coal", "stone"}
    if recipe_on(owner, "uranium-processing") then
      table.insert(names, "uranium-ore")
    end
    local best, best_n = nil, 0
    for _, name in ipairs(names) do
      local found = body.surface.find_entities_filtered({position = spot, radius = 18, name = name, limit = 200})
      local n = 0
      for _, ent in pairs(found) do
        if ent.valid then
          n = n + 1
        end
      end
      if n > best_n then
        best = name
        best_n = n
      end
    end
    if not best then
      local uranium = body.surface.find_entities_filtered({position = spot, radius = 18, name = "uranium-ore", limit = 1})
      if uranium[1] then
        finish_here(data, "uranium waits until processing is researched")
        return
      end
      finish_here(data, "I do not see ore on this spot")
      return
    end
    data.gather_ore = best
    data.gather_phase = "pick"
    note("mapping the resource")
    return
  end
  if phase == "pick" then
    local ore = data.gather_ore or "iron-ore"
    local first = ai.best_drills(body.surface, spot, ore)
    local second = ai.best_drills(body.surface, spot, ore)
    if #second >= #first then
      data.gather_spots = second
    else
      data.gather_spots = first
    end
    if #(data.gather_spots or {}) < 1 then
      finish_here(data, "that patch is already covered")
      return
    end
    data.gather_phase = "clear"
    data.gather_i = 1
    note("scanning the patch again")
    return
  end
  if phase == "clear" then
    local ore = data.gather_ore or "iron-ore"
    local sink = data.gather_sink
    if not sink then
      sink = select(1, ai.gather_sink(body, owner, spot, ore))
      data.gather_sink = sink
    end
    if ai.prep_patch(body, spot, sink) then
      return
    end
    data.gather_phase = "craft"
    note("the patch is clear for the extractors")
    return
  end
  if phase == "craft" then
    local need = #(data.gather_spots or {})
    if count_of(body, "burner-mining-drill") < need then
      ensure_item(body, owner, "burner-mining-drill", need, 0)
      note("making extractors for the patch")
      return
    end
    if count_of(body, "coal") < need then
      ensure_item(body, owner, "coal", need, 0)
      note("filling the extractors")
      return
    end
    data.gather_phase = "place"
    data.gather_i = 1
    return
  end
  if phase == "place" then
    local spots = data.gather_spots or {}
    local i = data.gather_i or 1
    if i > #spots then
      local ore = data.gather_ore or "iron-ore"
      local sink, already = ai.gather_sink(body, owner, spot, ore)
      data.gather_sink = sink
      data.gather_smelt = (not already) and (ore == "iron-ore" or ore == "copper-ore")
      data.gather_drop = (not already) and (ore == "coal" or ore == "stone")
      data.gather_phase = "belts"
      data.gather_i = 1
      data.gather_belt_n = 1
      if already and (ore == "iron-ore" or ore == "copper-ore") then
        note("the smelt line is already there")
      end
      return
    end
    local pos = spots[i]
    if ai.clear_ground(body, pos) then
      return
    end
    local drill = nearest(body.surface, pos, "burner-mining-drill", 1.4) or nearest(body.surface, pos, "electric-mining-drill", 1.4)
    if not drill then
      if count_of(body, "burner-mining-drill") < 1 then
        note("making extractors for the patch")
        return
      end
      local dx, dy = ai.outpost_dir(pos, owner.position)
      if not ai.place_drill(body, owner, pos, dx, dy) then
        data.gather_i = i + 1
        note("trying another spot")
        return
      end
      note("placing extractors on the patch")
      return
    end
    if not ai.fill_extractor(body, owner, drill) then
      return
    end
    data.gather_i = i + 1
    return
  end
  if phase == "belts" then
    local spots = data.gather_spots or {}
    local i = data.gather_i or 1
    local sink = data.gather_sink or spot
    if i > #spots then
      if data.gather_smelt then
        data.gather_phase = "chain"
        data.gather_chain_i = 1
        note("building the smelt line")
      elseif data.gather_drop then
        data.gather_phase = "drop"
      else
        data.gather_phase = "done"
      end
      return
    end
    local drill = spots[i]
    local stepx, stepy = 0, 0
    local dx = sink.x - drill.x
    local dy = sink.y - drill.y
    if math.abs(dx) >= math.abs(dy) then
      if dx >= 0 then stepx = 1 else stepx = -1 end
    else
      if dy >= 0 then stepy = 1 else stepy = -1 end
    end
    local n = data.gather_belt_n or 1
    local pos = {x = drill.x + stepx * n, y = drill.y + stepy * n}
    if n > 16 or dist(pos, sink) < 1.6 then
      data.gather_i = i + 1
      data.gather_belt_n = 1
      return
    end
    local ready, skip = lay_lane(body, owner, "transport-belt", pos, stepx, stepy)
    if not ready then
      note("running belts from the extractors")
      return
    end
    data.gather_belt_n = n + (skip or 1)
    return
  end
  if phase == "drop" then
    local sink = data.gather_sink or spot
    if nearest(body.surface, sink, "wooden-chest", 1.2) or nearest(body.surface, sink, "iron-chest", 1.2) then
      data.gather_phase = "done"
      return
    end
    if not place_step(body, owner, "wooden-chest", sink, defines.direction.north, nil) then
      note("running belts from the extractors")
      return
    end
    data.gather_phase = "done"
    return
  end
  if phase == "chain" then
    local ore = data.gather_ore or ""
    if ore ~= "iron-ore" and ore ~= "copper-ore" then
      data.gather_phase = "done"
      return
    end
    local sink = data.gather_sink or spot
    local dx, dy = ai.outpost_dir(spot, sink)
    local chain = {
      {"burner-inserter", "input"},
      {"wooden-chest", ""},
      {"burner-inserter", "input"},
      {"wooden-chest", ""},
      {"burner-inserter", "input"},
      {"stone-furnace", ""},
      {"burner-inserter", "output"},
      {"transport-belt", ""},
      {"burner-inserter", "input"},
      {"wooden-chest", ""},
      {"burner-inserter", "input"},
      {"wooden-chest", ""},
    }
    local index = data.gather_chain_i or 1
    if index > #chain then
      data.gather_phase = "done"
      return
    end
    local row = chain[index]
    local pos = {x = sink.x + dx * (index - 1), y = sink.y + dy * (index - 1)}
    local role = row[2]
    if role == "" then
      role = nil
    end
    if not place_step(body, owner, row[1], pos, face(dx, dy), role) then
      note("building the smelt line")
      return
    end
    data.gather_chain_i = index + 1
    return
  end
  finish_here(data, "the gathering spot is maxed")
end

function ai.silo_inventory(silo)
  local keys = {"rocket_silo_rocket", "crafter_input", "chest"}
  for _, key in ipairs(keys) do
    local ok, inv = pcall(function()
      return silo.get_inventory(defines.inventory[key])
    end)
    if ok and inv then
      return inv
    end
  end
  return nil
end

function ai.clear_spot(surface, base, radius, force)
  local offsets = {
    {radius, 0}, {0, radius}, {-radius, 0}, {0, -radius},
    {radius, radius}, {-radius, radius}, {radius, -radius}, {-radius, -radius},
  }
  for _, off in ipairs(offsets) do
    local pos = {x = base.x + off[1], y = base.y + off[2]}
    local ok, can = pcall(function()
      return surface.can_place_entity({name = "rocket-silo", position = pos, force = force})
    end)
    if ok and can then
      return pos
    end
  end
  return nil
end

function ai.automation_unlocked(owner)
  return recipe_on(owner, "assembling-machine-1")
end

function ai.smelt_chest(body, owner)
  local data = bucket()
  local furnaces = body.surface.find_entities_filtered({position = body.position, radius = 90, type = "furnace", force = owner.force, limit = 24})
  local best, best_d = nil, 1e9
  for _, furnace in pairs(furnaces) do
    if furnace.valid then
      local chests = body.surface.find_entities_filtered({position = furnace.position, radius = 6, type = "container", limit = 8})
      for _, chest in pairs(chests) do
        if chest.valid and not (data.dropoff and data.dropoff.x and dist(chest.position, data.dropoff) < 8) then
          local away = dist(chest.position, furnace.position)
          if away < best_d then
            best = chest
            best_d = away
          end
        end
      end
    end
  end
  return best
end

function ai.merge_science(body, owner)
  local base = ai.base_point(owner)
  local lab = nearest(owner.surface, base, "lab", 140)
  if not lab then
    return false
  end
  local found = owner.surface.find_entities_filtered({
    position = lab.position,
    radius = 16,
    type = "transport-belt",
    force = owner.force,
    limit = 40,
  })
  local belts = {}
  for _, belt in pairs(found) do
    if belt.valid then
      table.insert(belts, belt)
    end
  end
  if #belts < 1 then
    return false
  end
  table.sort(belts, function(a, b)
    return dist(a.position, lab.position) < dist(b.position, lab.position)
  end)
  local packs = {}
  for _, name in ipairs(SCIENCE_PACKS) do
    if recipe_on(owner, name) then
      table.insert(packs, name)
    end
  end
  if #packs < 1 then
    return false
  end
  local origin = belts[1]
  local stepx, stepy = 1, 0
  local dir = origin.direction
  if dir == defines.direction.north or dir == defines.direction.south then
    stepx, stepy = 1, 0
  else
    stepx, stepy = 0, 1
  end
  local main = open_inv(body, "character_main")
  local moved = false
  for index, name in ipairs(packs) do
    local pair = math.floor((index - 1) / 2)
    local side = ((index - 1) % 2) + 1
    local belt = belts[pair + 1]
    if not belt then
      local pos = {x = origin.position.x + stepx * pair, y = origin.position.y + stepy * pair}
      belt = nearest(owner.surface, pos, "transport-belt", 0.6)
      if not belt then
        if not place_step(body, owner, "transport-belt", pos, origin.direction, nil) then
          note("merging science onto the belt")
          return true
        end
        belt = nearest(owner.surface, pos, "transport-belt", 0.8)
      end
    end
    local have = main and (main.get_item_count(name) or 0) or 0
    if belt and belt.valid and have > 0 then
      local line = nil
      pcall(function()
        line = belt.get_transport_line(side)
      end)
      if line and line.insert_at then
        local put = 0
        pcall(function()
          put = line.insert_at(0.5, {name = name, count = 1}) or 0
        end)
        if type(put) == "number" and put > 0 and main then
          main.remove({name = name, count = put})
          moved = true
        end
      end
    end
  end
  if moved then
    note("merging science onto the belt")
    return true
  end
  return false
end

function ai.lay_space_line(body, owner)
  local data = bucket()
  local products = {
    {name = "iron-gear-wheel"},
  }
  for _, name in ipairs(SCIENCE_PACKS) do
    table.insert(products, {name = name})
  end
  local index = data.space_index or 1
  while index <= #products and not recipe_on(owner, products[index].name) do
    local locked = products[index].name
    pcall(function()
      local tech = owner.force.technologies[locked]
      if tech and not tech.researched and tech.researchable then
        owner.force.add_research(tech)
      end
    end)
    index = index + 1
  end
  data.space_index = index
  if index > #products then
    return true
  end
  local row = products[index]
  if not recipe_on(owner, row.name) then
    note("researching toward the rocket")
    return true
  end
  local source = nil
  if data.space_from and data.space_from.x then
    source = nearest(body.surface, data.space_from, "wooden-chest", 2.5)
  end
  if not source then
    source = ai.smelt_chest(body, owner)
  end
  if not source then
    note("the smelt chest is not there yet")
    return true
  end
  local dx, dy = 1, 0
  local furnace = nearest(body.surface, source.position, "stone-furnace", 8) or nearest(body.surface, source.position, "steel-furnace", 8)
  if furnace then
    if math.abs(source.position.x - furnace.position.x) >= math.abs(source.position.y - furnace.position.y) then
      if source.position.x >= furnace.position.x then dx, dy = 1, 0 else dx, dy = -1, 0 end
    else
      if source.position.y >= furnace.position.y then dx, dy = 0, 1 else dx, dy = 0, -1 end
    end
  end
  local sx, sy = -dy, dx
  local function at(n)
    return {x = source.position.x + dx * n + sx * (index - 1) * 4, y = source.position.y + dy * n + sy * (index - 1) * 4}
  end
  local steps = {
    {name = "burner-inserter", at = 1},
    {name = "wooden-chest", at = 2},
    {name = "burner-inserter", at = 3},
    {name = "transport-belt", at = 4},
    {name = "transport-belt", at = 5},
    {name = "transport-belt", at = 6},
    {name = "burner-inserter", at = 7},
    {name = "assembling-machine-1", at = 8},
    {name = "burner-inserter", at = 9},
    {name = "transport-belt", at = 10},
    {name = "burner-inserter", at = 11},
    {name = "wooden-chest", at = 12},
    {name = "burner-inserter", at = 13},
    {name = "wooden-chest", at = 14},
  }
  for _, step in ipairs(steps) do
    local pos = at(step.at)
    if not place_step(body, owner, step.name, pos, face(dx, dy), nil) then
      note("laying the automation line")
      return false
    end
    local made = nearest(body.surface, pos, step.name, 1.2)
    if made and made.unit_number then
      data.layout_ids = data.layout_ids or {}
      data.layout_ids[made.unit_number] = true
    end
  end
  local asm = nearest(body.surface, at(8), "assembling-machine-1", 1.4)
  if asm and asm.valid then
    pcall(function()
      asm.set_recipe(row.name)
    end)
    if asm.unit_number then
      data.layout_ids = data.layout_ids or {}
      data.layout_ids[asm.unit_number] = true
    end
  end
  data.space_from = at(14)
  data.space_index = index + 1
  note("the automation line is in")
  return false
end

function ai.work_space(body, owner)
  local data = bucket()
  local base = ai.base_point(owner)
  local force = owner.force
  if ai.guard_base(body, owner) then
    return
  end
  if ai.too_far(body, owner) then
    return
  end
  if not ai.automation_unlocked(owner) then
    pcall(function()
      local tech = force.technologies["automation"]
      if tech and not tech.researched and tech.researchable then
        force.add_research(tech)
      end
    end)
    if count_of(body, "iron-gear-wheel") < 10 then
      ensure_item(body, owner, "iron-gear-wheel", 10, 0)
    elseif recipe_on(owner, "automation-science-pack") and count_of(body, "automation-science-pack") < 10 then
      ensure_item(body, owner, "automation-science-pack", 10, 0)
    end
    note("looking up the way to space")
    note("crafting by hand until automation is unlocked")
    return
  end
  if not ai.lay_space_line(body, owner) then
    return
  end
  if ai.merge_science(body, owner) then
    return
  end
  pcall(function()
    local empty = not force.current_research
    if empty and force.research_queue and #force.research_queue > 0 then
      empty = false
    end
    if empty then
      for _, tech in pairs(force.technologies) do
        if tech.enabled and not tech.researched and tech.researchable then
          force.add_research(tech)
          break
        end
      end
    end
  end)
  local main = open_inv(body, "character_main")
  local labs = owner.surface.find_entities_filtered({position = base, radius = 90, name = "lab", force = force, limit = 30})
  if main and #labs > 0 then
    for _, lab in pairs(labs) do
      if lab.valid then
        local inv = nil
        pcall(function()
          inv = lab.get_inventory(defines.inventory.lab_input)
        end)
        if inv then
          local moved = 0
          for _, pack in ipairs(SCIENCE_PACKS) do
            local have = main.get_item_count(pack) or 0
            if have > 0 and inv.can_insert({name = pack, count = 1}) then
              local put = inv.insert({name = pack, count = math.min(have, 10)})
              if put > 0 then
                main.remove({name = pack, count = put})
                moved = moved + put
              end
            end
          end
          if moved > 0 then
            note("feeding the labs")
            return
          end
        end
      end
    end
  end
  for _, pack in ipairs(CRAFT_PACKS) do
    local enabled = false
    pcall(function()
      local recipe = force.recipes[pack]
      enabled = recipe and recipe.enabled
    end)
    if enabled and count_of(body, pack) < 10 and can_make(owner, pack) then
      ensure_item(body, owner, pack, 10, 0)
      note("making science for the rocket")
      return
    end
  end
  local silo = nearest(owner.surface, base, "rocket-silo", 220)
  if not silo then
    local unlocked = false
    pcall(function()
      local recipe = force.recipes["rocket-silo"]
      unlocked = recipe and recipe.enabled
    end)
    if not unlocked then
      data.task = {kind = "research", item = "", ore = ""}
      note("researching toward the rocket")
      return
    end
    if count_of(body, "rocket-silo") < 1 then
      ensure_item(body, owner, "rocket-silo", 1, 0)
      note("making the rocket silo")
      return
    end
    local spot = ai.clear_spot(owner.surface, base, 16, force)
    if not spot then
      note("I need clear ground for the rocket silo")
      return
    end
    if dist(body.position, spot) > 4 then
      step_toward(body, spot)
      note("going to the rocket silo spot")
      return
    end
    local ok, created = pcall(function()
      return owner.surface.create_entity({name = "rocket-silo", position = spot, force = force})
    end)
    if ok and created then
      local inv = open_inv(body, "character_main")
      if inv then
        inv.remove({name = "rocket-silo", count = 1})
      end
      data.base = spot
      note("placing the rocket silo")
    end
    return
  end
  data.base = data.base or base
  local input = ai.silo_inventory(silo)
  local recipe = nil
  pcall(function()
    recipe = prototypes.recipe["rocket-part"]
  end)
  if input and recipe and recipe.ingredients then
    for _, ing in pairs(recipe.ingredients) do
      local name = ing.name or ing[1]
      local amount = ing.amount or ing[2] or 1
      if name and main then
        local have = main.get_item_count(name) or 0
        if have > 0 and input.can_insert({name = name, count = 1}) then
          local put = input.insert({name = name, count = math.min(have, amount * 10)})
          if put > 0 then
            main.remove({name = name, count = put})
            note("loading the rocket silo")
            return
          end
        end
      end
    end
    for _, ing in pairs(recipe.ingredients) do
      local name = ing.name or ing[1]
      if name and can_make(owner, name) and count_of(body, name) < 10 then
        ensure_item(body, owner, name, 10, 0)
        note("making " .. name .. " for the rocket")
        return
      end
    end
  end
  pcall(function()
    local status = silo.rocket_silo_status
    if status and defines.rocket_silo_status and status == defines.rocket_silo_status.rocket_ready then
      silo.launch_rocket()
      note("the rocket is going up")
    end
  end)
  note("working toward space")
end

function ai.rocket_ready(owner, base)
  if nearest(owner.surface, base, "rocket-silo", 220) then
    return true
  end
  local ok, recipe = pcall(function()
    return owner.force.recipes["rocket-silo"]
  end)
  return ok and recipe and recipe.enabled
end

function ai.auto_plan(body, owner)
  local data = bucket()
  if not data.auto_mode then
    return false
  end
  local now = game.tick or 0
  if data.auto_next and now < data.auto_next then
    return false
  end
  data.auto_next = now + 60
  local base = ai.base_point(owner)
  ai.seed_outposts(owner, base)
  local foes = body.surface.find_entities_filtered({position = base, radius = 45, force = "enemy", limit = 20})
  if #foes > 0 then
    data.task = {kind = "defend", item = "", ore = ""}
    return true
  end
  local post = ai.outpost_danger(body, owner)
  if post then
    if ai.needs_weapon(body) then
      data.task = {kind = "arm", item = "", ore = ""}
      return true
    end
    data.outpost_target = post
    data.task = {kind = "outpost", item = "", ore = ""}
    return true
  end
  local drills = ai.count_named(body.surface, base, 90, "burner-mining-drill", owner.force) + ai.count_named(body.surface, base, 90, "electric-mining-drill", owner.force)
  if drills < 1 then
    return false
  end
  if ai.needs_weapon(body) then
    data.task = {kind = "arm", item = "", ore = ""}
    return true
  end
  if ai.feed_production(body, owner, base) then
    return true
  end
  local dry = nil
  local machines = body.surface.find_entities_filtered({position = base, radius = 70, force = owner.force, limit = 80})
  for _, ent in pairs(machines) do
    if ent.valid and (ent.type == "boiler" or ent.type == "burner-mining-drill" or ent.type == "stone-furnace" or ent.type == "steel-furnace" or ent.type == "steam-engine") then
      local fuel = open_inv(ent, "fuel")
      if fuel and (fuel.get_item_count("coal") or 0) < 5 then
        dry = ent
        break
      end
    end
  end
  if dry then
    data.task = {kind = "power", item = "", ore = ""}
    return true
  end
  local labs = ai.count_named(body.surface, base, 90, "lab", owner.force)
  if labs < 1 or ai.science_low(owner, body) then
    data.task = {kind = "research", item = "", ore = ""}
    return true
  end
  local want = ai.low_resource(body, owner, base)
  local can_expand = not (data.expand_blocked and now - data.expand_blocked < 3600)
  if want and can_expand then
    data.want_ore = want
    data.task = {kind = "expand", item = "", ore = ""}
    return true
  end
  local can_stock = not (data.stock_blocked and now - data.stock_blocked < 3600)
  if ai.buffer_chest(body, base) and ai.stock_low(body, base) and can_stock then
    data.task = {kind = "stock", item = "", ore = ""}
    return true
  end
  if ai.rocket_ready(owner, base) then
    data.task = {kind = "space", item = "", ore = ""}
    return true
  end
  if drills < 4 and can_expand then
    data.task = {kind = "expand", item = "", ore = ""}
    return true
  end
  return false
end

local function work_supply(body, owner)
  local names = {"iron-ore", "copper-ore", "coal", "stone", "calcite", "tungsten-ore", "scrap", "holmium-ore", "uranium-ore"}
  for _, name in pairs(names) do
    if name == "uranium-ore" and not uranium_ready(owner) then
      -- uranium stays until that processing is researched
    elseif count_of(body, name) < 20 and nearest(body.surface, body.position, name, bucket().reach or 40) then
      mine_name(body, owner, name, 20)
      note("collecting " .. name)
      return
    end
  end
  stop_walk(body)
  note("resources are with me")
end

local function work_basics(body)
  if count_of(body, "iron-gear-wheel") < 10 and count_of(body, "iron-plate") >= 4 then
    craft_one(body, "iron-gear-wheel")
  elseif count_of(body, "transport-belt") < 20 and count_of(body, "iron-plate") >= 3 and count_of(body, "iron-gear-wheel") >= 1 then
    craft_one(body, "transport-belt")
  elseif count_of(body, "inserter") < 10 and count_of(body, "iron-plate") >= 2 and count_of(body, "iron-gear-wheel") >= 1 then
    craft_one(body, "inserter")
  elseif count_of(body, "firearm-magazine") < stack_goal("firearm-magazine") and count_of(body, "iron-plate") >= 4 then
    craft_one(body, "firearm-magazine")
  else
    stop_walk(body)
  end
  note("crafting the basics")
end

local function work_wall(body, owner)
  local data = bucket()
  if count_of(body, "stone-wall") < 1 then
    if count_of(body, "stone-brick") >= 5 then
      craft_one(body, "stone-wall")
    elseif count_of(body, "stone") >= 5 then
      smelt(body, owner, "stone", "stone-brick")
    else
      mine_name(body, owner, "stone", 10)
    end
    note("making walls")
    return
  end
  local placed = false
  pcall(function()
    local center = data.base or starter_home(owner)
    local spot = {x = center.x + 8, y = center.y}
    local created = owner.surface.create_entity({name = "stone-wall", position = spot, force = owner.force})
    if created then
      local main = body.get_inventory(defines.inventory.character_main)
      if main then
        main.remove({name = "stone-wall", count = 1})
      end
      placed = true
    end
  end)
  if not placed then
    stop_walk(body)
  end
  note("walling the area")
end

local function work_trees(body)
  local trees = body.surface.find_entities_filtered({position = body.position, radius = 22, type = "tree", limit = 16})
  local pick = nil
  for _, tree in pairs(trees) do
    if tree.valid then
      local under = body.surface.find_entities_filtered({position = tree.position, radius = 0.6, type = "resource", limit = 1})
      if under[1] then
        pick = tree
        break
      end
      if not pick then
        pick = tree
      end
    end
  end
  if not pick then
    stop_walk(body)
    note("trees are clear")
    return
  end
  if dist(body.position, pick.position) > 2.2 then
    step_toward(body, pick.position)
    note("clearing a tree")
    return
  end
  stop_walk(body)
  local foe = nil
  local bugs = threat_list(body)
  for _, bug in pairs(bugs) do
    if bug.valid then
      foe = bug
      break
    end
  end
  if foe and not can_fight(body, bugs) then
    retreat(body, foe)
    return
  end
  pcall(function() body.mine_entity(pick) end)
  if pick.valid then
    pcall(function() pick.destroy() end)
  end
  note("cleared a tree")
end

local function work_share(body, owner, data)
  local main = body.get_inventory(defines.inventory.character_main)
  if main then
    local keep = {["firearm-magazine"] = true, ["piercing-rounds-magazine"] = true, ["pistol"] = true, ["submachine-gun"] = true, ["shotgun"] = true, ["atomic-bomb"] = true, ["wooden-chest"] = true}
    local function give(name, count)
      if keep[name] or not count or count <= 0 then
        return
      end
      local moved = owner.insert({name = name, count = count})
      if moved > 0 then
        main.remove({name = name, count = moved})
      end
    end
    local contents = main.get_contents()
    if contents[1] and contents[1].name then
      for _, stack in pairs(contents) do
        give(stack.name, stack.count)
      end
    else
      for name, count in pairs(contents) do
        give(name, count)
      end
    end
  end
  finish_here(data, "gave you the extra")
end

local function near_host(body, owner)
  if dist(mover(body).position, owner.position) <= 4.5 then
    local rig = mover(body)
    if rig == body then
      body.walking_state = {walking = false, direction = body.direction}
    else
      rig.speed = 0
    end
    return true
  end
  step_toward(body, {x = owner.position.x + 5, y = owner.position.y})
  return false
end

local function leave_vehicle(body)
  if body.vehicle and body.vehicle.valid then
    pcall(function() body.vehicle.set_driver(nil) end)
  end
end

local function write_inventory(body)
  local lines = {}
  local function dump(inv)
    if not inv then
      return
    end
    local ok, contents = pcall(function() return inv.get_contents() end)
    if not ok or type(contents) ~= "table" then
      return
    end
    if contents[1] and contents[1].name then
      for _, stack in pairs(contents) do
        if stack.name and stack.count and stack.count > 0 then
          table.insert(lines, stack.name .. " " .. tostring(stack.count))
        end
      end
      return
    end
    for name, count in pairs(contents) do
      if type(name) == "string" and type(count) == "number" and count > 0 then
        table.insert(lines, name .. " " .. tostring(count))
      end
    end
  end
  dump(open_inv(body, "character_main"))
  dump(open_inv(body, "character_guns"))
  dump(open_inv(body, "character_ammo"))
  dump(open_inv(body, "character_armor"))
  pcall(helpers.write_file, "silva_inventory.txt", table.concat(lines, "\n"), false)
end

local function work_trade(body, owner)
  local inv = nil
  pcall(function() inv = owner.get_main_inventory() end)
  local needs = {
    {"coal", 8, "the furnaces and the boilers"},
    {"iron-plate", 10, "belts and the pistol"},
    {"copper-plate", 5, "the pistol"},
    {"iron-gear-wheel", 4, "the drills"},
    {"stone", 5, "a furnace"},
  }
  for _, row in pairs(needs) do
    local name, want, why = row[1], row[2], row[3]
    local yours = 0
    if inv then
      yours = inv.get_item_count(name)
    end
    if count_of(body, name) < want and yours > 0 then
      local line = "need " .. name .. " for " .. why .. ", you have " .. tostring(yours)
      pcall(helpers.write_file, "silva_ask.txt", line .. "\n", false)
      note(line)
      return
    end
  end
  pcall(helpers.write_file, "silva_ask.txt", "need nothing\n", false)
  note("I don't need anything you are carrying")
end

local function soft_blocker(surface, pos, radius)
  local hits = surface.find_entities_filtered({position = pos, radius = radius or 1.2})
  local best = nil
  local best_d = 1e9
  for _, ent in pairs(hits) do
    if ent.valid and (ent.type == "tree" or ent.type == "simple-entity") then
      local d = dist(pos, ent.position)
      if d < best_d then
        best = ent
        best_d = d
      end
    end
  end
  return best
end

local function chop_blocker(body, ent)
  if not ent or not ent.valid then
    return false
  end
  local kind = ent.type
  if dist(body.position, ent.position) > 2.2 then
    return false
  end
  local goal = bucket().walk
  pcall(function() body.mine_entity(ent) end)
  if ent.valid then
    return false
  end
  if goal then
    bucket().walk = goal
  end
  if kind == "tree" then
    note("cleared a tree")
  else
    note("cleared a rock")
  end
  return true
end

local function watch_circle(body)
  local data = bucket()
  local now = game.tick or 0
  if data.circle_hold and now < data.circle_hold then
    return false
  end
  if data.circle_next and now < data.circle_next then
    return false
  end
  data.circle_next = now + 60
  data.circle_pts = data.circle_pts or {}
  table.insert(data.circle_pts, {x = body.position.x, y = body.position.y})
  while #data.circle_pts > 30 do
    table.remove(data.circle_pts, 1)
  end
  if #data.circle_pts < 30 then
    return false
  end
  local sx, sy = 0, 0
  for _, point in ipairs(data.circle_pts) do
    sx = sx + point.x
    sy = sy + point.y
  end
  sx = sx / #data.circle_pts
  sy = sy / #data.circle_pts
  local far = 0
  for _, point in ipairs(data.circle_pts) do
    local away = dist(point, {x = sx, y = sy})
    if away > far then
      far = away
    end
  end
  local net = dist(data.circle_pts[1], data.circle_pts[#data.circle_pts])
  if far >= 4 or net >= 3 then
    return false
  end
  data.circle_pts = {}
  data.circle_hold = now + 900
  local away_x = body.position.x - sx
  local away_y = body.position.y - sy
  if math.abs(away_x) + math.abs(away_y) < 0.2 then
    away_x = 1
    away_y = 0
  end
  local mag = math.sqrt(away_x * away_x + away_y * away_y)
  data.walk = {x = body.position.x + (away_x / mag) * 8, y = body.position.y + (away_y / mag) * 8}
  data.side_x = nil
  data.side_y = nil
  data.stuck_n = 0
  note("stopping the circle")
  return true
end

local function smooth_step(body, owner)
  if game.tick_paused then
    return
  end
  local data = bucket()
  local rig = mover(body)
  if not rig or not rig.valid then
    return
  end
  local goal = data.walk
  if not goal then
    data.circle_pts = nil
    return
  end
  if watch_circle(rig) then
    return
  end
  local dx = goal.x - rig.position.x
  local dy = goal.y - rig.position.y
  local dist_goal = math.sqrt(dx * dx + dy * dy)
  if data.stuck_x and math.abs(data.stuck_x - goal.x) < 0.4 and math.abs(data.stuck_y - goal.y) < 0.4 then
    if dist_goal >= (data.stuck_dist or dist_goal) - 0.04 then
      data.stuck_n = (data.stuck_n or 0) + 1
    else
      data.stuck_n = 0
    end
  else
    data.stuck_n = 0
  end
  data.stuck_x, data.stuck_y, data.stuck_dist = goal.x, goal.y, dist_goal
  if (data.stuck_n or 0) > 8 then
    data.stuck_n = 0
    local block = soft_blocker(rig.surface, {x = rig.position.x + dx / math.max(dist_goal, 0.1), y = rig.position.y + dy / math.max(dist_goal, 0.1)}, 1.6)
    if block then
      chop_blocker(body, block)
    end
    if rig == body then
      body.walking_state = {walking = false, direction = body.direction}
    else
      rig.speed = 0
    end
    return
  end
  if dist_goal < 1.2 then
    data.walk = nil
    data.stuck_n = 0
    if rig == body then
      body.walking_state = {walking = false, direction = body.direction}
    else
      rig.speed = 0
    end
    return
  end
  local want_x = dx / dist_goal
  local want_y = dy / dist_goal
  local hx = data.head_x or want_x
  local hy = data.head_y or want_y
  hx = hx + (want_x - hx) * 0.22
  hy = hy + (want_y - hy) * 0.22
  local mag = math.sqrt(hx * hx + hy * hy)
  if mag > 0.01 then
    hx = hx / mag
    hy = hy / mag
  end
  data.head_x = hx
  data.head_y = hy
  local facing = face(hx, hy)
  if rig == body then
    body.direction = facing
    body.walking_state = {walking = true, direction = facing}
    local step = 0.14
    local dest = {x = rig.position.x + hx * step, y = rig.position.y + hy * step}
    if owner and dist(dest, owner.position) < 1.5 then
      local left = {x = rig.position.x - hy * 0.35, y = rig.position.y + hx * 0.35}
      local right = {x = rig.position.x + hy * 0.35, y = rig.position.y - hx * 0.35}
      if dist(left, owner.position) >= 1.5 and not blocked(rig.surface, left, false) then
        dest = left
      elseif dist(right, owner.position) >= 1.5 and not blocked(rig.surface, right, false) then
        dest = right
      else
        data.walk = {x = owner.position.x + 5, y = owner.position.y + 1}
        data.stuck_n = 0
        note("moving again")
        return
      end
    end
    if owner and owner.vehicle and owner.vehicle.valid and dist(dest, owner.vehicle.position) < 3 then
      return
    end
    if blocked(rig.surface, dest, false) then
      local block = soft_blocker(rig.surface, dest, 1.2)
      if block then
        chop_blocker(body, block)
        return
      end
      if not data.side_x or game.tick > (data.side_tick or 0) + 90 then
        local left_x, left_y = -hy, hx
        local right_x, right_y = hy, -hx
        local left_pos = {x = rig.position.x + left_x * 0.45, y = rig.position.y + left_y * 0.45}
        local right_pos = {x = rig.position.x + right_x * 0.45, y = rig.position.y + right_y * 0.45}
        local pick_x, pick_y = left_x, left_y
        local left_open = not blocked(rig.surface, left_pos, false)
        local right_open = not blocked(rig.surface, right_pos, false)
        if right_open and not left_open then
          pick_x, pick_y = right_x, right_y
        elseif left_open and right_open and data.side_x and (data.side_x * right_x + (data.side_y or 0) * right_y) > 0 then
          pick_x, pick_y = right_x, right_y
        end
        data.side_x = pick_x
        data.side_y = pick_y
        data.side_tick = game.tick
      end
      local sx = (data.side_x or -hy) * 0.45 + hx * 0.55
      local sy = (data.side_y or hx) * 0.45 + hy * 0.55
      local sm = math.sqrt(sx * sx + sy * sy)
      if sm > 0.01 then
        sx = sx / sm
        sy = sy / sm
      end
      data.head_x = sx
      data.head_y = sy
      dest = {x = rig.position.x + sx * 0.1, y = rig.position.y + sy * 0.1}
      if not blocked(rig.surface, dest, false) then
        pcall(function() body.teleport(dest) end)
      end
      return
    end
    data.side_x = nil
    pcall(function() body.teleport(dest) end)
    return
  end
  if owner and owner.vehicle and owner.vehicle.valid and dist(rig.position, owner.vehicle.position) < 5 then
    rig.speed = 0
    return
  end
  local aim = math.atan2(dx, -dy)
  local ahead = {x = rig.position.x + math.sin(aim) * 2.2, y = rig.position.y - math.cos(aim) * 2.2}
  if blocked(rig.surface, ahead, rig.name == "tank") then
    data.spin = (data.spin or 0) + 1
    if data.spin > 4 then
      rig.speed = 0
      data.walk = nil
      data.spin = 0
      note("that spot is blocked")
      return
    end
    aim = aim + 0.7
    rig.speed = 0
  else
    data.spin = 0
    rig.speed = 0.05
  end
  rig.orientation = (aim / (2 * math.pi)) % 1
end

local function recover_items(body, owner)
  local data = bucket()
  local pos = data.death_pos
  if not pos then
    return false
  end
  if body.surface.name ~= pos.surface then
    note("my items are on " .. tostring(pos.surface))
    return true
  end
  local goal = {x = pos.x, y = pos.y}
  if data.recover_wait and game.tick < data.recover_wait then
    local gun, rounds = pick_gun(body)
    if not gun or (rounds or 0) < 10 then
      gear_up(body, owner)
      note("making a weapon before I go back")
    else
      step_toward(body, {x = owner.position.x + 4, y = owner.position.y})
      note("waiting to go back")
    end
    return true
  end
  local away = dist(body.position, goal)
  local bugs = body.surface.find_entities_filtered({position = goal, radius = 18, force = "enemy", limit = 8})
  local close_bug = nil
  local close_d = 1e9
  for _, bug in pairs(bugs) do
    if bug.valid then
      local d = dist(body.position, bug.position)
      if d < close_d then
        close_bug = bug
        close_d = d
      end
    end
  end
  if close_bug and close_d < 12 and not can_fight(body, bugs) then
    gear_up(body, owner)
    data.recover_wait = game.tick + 6000
    step_toward(body, {x = owner.position.x + 4, y = owner.position.y})
    note("backing off, I'll come back")
    return true
  end
  if close_bug and away < 28 and can_fight(body, bugs) then
    hold_gun(body, pick_gun(body))
    pcall(function()
      body.shooting_state = {state = defines.shooting.shooting_enemies, position = close_bug.position}
    end)
    if close_d < 14 then
      note("clearing the area")
      watch_combat(body)
      return true
    end
  end
  if away > 25 then
    choose_vehicle(body, owner)
  elseif body.vehicle and body.vehicle.valid and away < 8 then
    pcall(function() body.vehicle.set_driver(nil) end)
  end
  if away > 2.4 then
    step_toward(body, goal)
    note("going back for my items")
    return true
  end
  local corpses = body.surface.find_entities_filtered({position = goal, radius = 4, name = "character-corpse"})
  local corpse = corpses[1]
  if corpse and corpse.valid then
    pcall(function() body.mine_entity(corpse) end)
    local inv = open_inv(corpse, "character_corpse")
    if inv and corpse.valid then
      local ok, contents = pcall(function() return inv.get_contents() end)
      if ok and type(contents) == "table" then
        local main = open_inv(body, "character_main")
        if contents[1] and contents[1].name then
          for _, stack in pairs(contents) do
            if main and stack.name and stack.count and stack.count > 0 then
              local moved = main.insert({name = stack.name, count = stack.count})
              if moved > 0 then
                inv.remove({name = stack.name, count = moved})
              end
            end
          end
        else
          for name, count in pairs(contents) do
            if main and type(name) == "string" and type(count) == "number" and count > 0 then
              local moved = main.insert({name = name, count = count})
              if moved > 0 then
                inv.remove({name = name, count = moved})
              end
            end
          end
        end
      end
    end
    if corpse.valid then
      note("picking up my items")
      return true
    end
  end
  local ground = body.surface.find_entities_filtered({position = goal, radius = 3, name = "item-on-ground", limit = 6})
  if ground[1] and ground[1].valid then
    pcall(function() body.mine_entity(ground[1]) end)
    note("picking up my items")
    return true
  end
  data.death_pos = nil
  data.recover_wait = nil
  note("got my items")
  return true
end

local function chest_with_item(body, item)
  local list = body.surface.find_entities_filtered({position = body.position, radius = 40, type = "container", limit = 16})
  local best = nil
  local best_d = 1e9
  for _, chest in pairs(list) do
    if chest.valid and not player_placed(chest) then
      local box = open_inv(chest, "chest")
      if box and (box.get_item_count(item) or 0) > 0 then
        local away = dist(body.position, chest.position)
        if away < best_d then
          best = chest
          best_d = away
        end
      end
    end
  end
  return best
end

local function deliver_item(body, owner, item, count)
  local data = bucket()
  if count < 1 then
    count = 1
  end
  local have = count_of(body, item)
  if have < count then
    local chest = chest_with_item(body, item)
    if chest then
      if dist(body.position, chest.position) > 3.4 then
        step_toward(body, chest.position)
        note("getting it from the chest")
        return
      end
      local box = open_inv(chest, "chest")
      local main = open_inv(body, "character_main")
      if box and main then
        local give = math.min(count - have, box.get_item_count(item))
        local moved = main.insert({name = item, count = give})
        if type(moved) == "number" and moved > 0 then
          box.remove({name = item, count = moved})
        end
      end
      note("getting it from the chest")
      return
    end
    if item == "iron-plate" or item == "copper-plate" then
      note("I'll bring them when the chest has enough")
      return
    elseif item == "burner-mining-drill" then
      ensure_item(body, owner, item, count, 0)
      note("making the drills you asked for")
      return
    elseif item == "wood" then
      local trees = body.surface.find_entities_filtered({position = body.position, radius = 24, type = "tree", limit = 4})
      local tree = trees[1]
      if tree and tree.valid then
        if dist(body.position, tree.position) > 2.2 then
          step_toward(body, tree.position)
        else
          pcall(function() body.mine_entity(tree) end)
        end
      end
    else
      mine_name(body, owner, item, count)
    end
    note("digging up what you asked for")
    return
  end
  if dist(body.position, owner.position) > 3.4 then
    step_toward(body, owner.position)
    note("bringing it to you")
    return
  end
  local main = open_inv(body, "character_main")
  local moved = 0
  if main then
    local give = math.min(count, main.get_item_count(item))
    local ok, inserted = pcall(function() return owner.insert({name = item, count = give}) end)
    if ok and type(inserted) == "number" then
      moved = inserted
    end
    if moved > 0 then
      main.remove({name = item, count = moved})
    end
  end
  note("I put it in your inventory for you")
  data.give_miss = (data.give_miss or 0) + 1
  if moved > 0 or data.give_miss > 4 then
    data.give_miss = nil
    finish_here(data, "I put it in your inventory for you")
  end
end

-- A watched job can spin on the same step forever (one missing plate, a tree
-- she cannot reach, a furnace with no fuel).  This notices that she has not
-- moved and has been saying the same thing for a while, throws away the cached
-- intermediate step, and lets her pick a different path.  After several such
-- stalls it ends the job so the base upkeep can take over instead of freezing.
ai.idle_kinds = {
  stay = true,
  [""] = true,
  follow = true,
  defend = true,
  outpost = true,
  standdown = true,
  inv = true,
}

-- A short, cheap picture of what she is carrying.  Mining, smelting and
-- crafting all change this even when she stands still, so a furnace that is
-- really working is not mistaken for a frozen step.
function ai.held_fingerprint(body)
  local inv = body.get_inventory(defines.inventory.character_main)
  if not inv then
    return ""
  end
  local parts = {}
  pcall(function()
    for name, count in pairs(inv.get_contents()) do
      table.insert(parts, name .. "=" .. tostring(count))
    end
  end)
  table.sort(parts)
  return table.concat(parts, ",")
end

function ai.progress_check(body)
  local data = bucket()
  local now = game.tick or 0
  local line = data.recent and data.recent[#data.recent] or ""
  local pos = body.position
  local hold = ai.held_fingerprint(body)
  local last = data.progress
  if not last then
    data.progress = {x = pos.x, y = pos.y, tick = now, line = line, hold = hold}
    return false
  end
  local moved = math.abs(pos.x - (last.x or pos.x)) + math.abs(pos.y - (last.y or pos.y)) > 1.0
  if moved or line ~= last.line or hold ~= (last.hold or "") then
    data.progress = {x = pos.x, y = pos.y, tick = now, line = line, hold = hold}
    data.stall_n = 0
    return false
  end
  if now - (last.tick or now) < 2400 then
    return false
  end
  data.progress = {x = pos.x, y = pos.y, tick = now, line = line, hold = hold}
  data.stall_n = (data.stall_n or 0) + 1
  -- Drop the cached hand-crafting step so ensure_item starts clean.
  data.section = nil
  data.section_need = nil
  data.serving = nil
  data.building_line = nil
  data.crafting_now = nil
  data.in_craft = nil
  data.ore_job = nil
  data.fuel_job = nil
  data.row_nudge = nil
  data.weapon_job = nil
  if data.stall_n >= 3 then
    data.stall_n = 0
    return true
  end
  note("trying another way")
  return false
end

local function run_task(owner, body)
  local data = bucket()
  if data.dropoff and data.dropoff.x then
    data.coal_store_off = true
    data.dropoff_override = true
  end
  data.watch = nil
  local task = data.task
  stash_nuclear(body)
  local gun, rounds = pick_gun(body)
  if gun and rounds >= 10 then
    data.reach = 70
  else
    data.reach = 40
  end
  if task and task.kind == "order" then
    apply_order(task.item)
    data.task = {kind = "stay", item = "", ore = ""}
    task = data.task
  end
  if task and not ai.idle_kinds[task.kind or ""] then
    if ai.progress_check(body) then
      -- Three clean retries did not move her.  Do not sit on the step: keep
      -- the base moving instead of freezing on the same order.
      data.task = {kind = "auto", item = "", ore = ""}
      data.auto_mode = true
      data.progress = nil
      data.stall_n = 0
      note("I'm stuck on this step, I'll keep the base running instead")
      return
    end
  else
    data.progress = nil
    data.stall_n = 0
  end
  local found = threat_list(body)
  local home = starter_home(owner)
  local pollution = 0
  pcall(function()
    pollution = owner.surface.get_pollution(home) or 0
  end)
  if pollution > 40 and not data.pollution_noted then
    data.pollution_noted = true
    note("pollution is building")
  end
  local nearest_enemy = nil
  local nearest_d = 1e9
  for _, ent in pairs(found) do
    if ent.valid and dist(ent.position, body.position) < nearest_d then
      nearest_enemy = ent
      nearest_d = dist(ent.position, body.position)
    end
  end
  if data.death_pos then
    recover_items(body, owner)
    write_view(owner, body)
    return
  end
  if nearest_enemy and not gun and nearest_d <= 2.2 then
    retreat(body, nearest_enemy)
    watch_combat(body)
    write_view(owner, body)
    return
  end
  if nearest_enemy and gun and nearest_d <= 5 and not can_fight(body, found) then
    retreat(body, nearest_enemy)
    watch_combat(body)
    write_view(owner, body)
    return
  end
  if nearest_enemy and nearest_d <= 8 and can_fight(body, found) then
    pcall(function()
      body.shooting_state = {state = defines.shooting.shooting_enemies, position = nearest_enemy.position}
    end)
    watch_combat(body)
  end
  repair_vehicle(body)
  fill_weapon_ammo(body)
  write_view(owner, body)
  if data.equip_gun then
    equip_loadout(body)
    data.equip_gun = nil
  end
  if data.free_player then
    if free_player(body, owner) then
      data.free_player = nil
    end
    return
  end
  if data.dropoff_phase == "think" then
    note("thinking about this area")
    data.dropoff_phase = "scan"
    return
  end
  if data.dropoff_phase == "scan" then
    local spot = data.dropoff or owner.position
    local found = body.surface.find_entities_filtered({position = spot, radius = 14, name = "wooden-chest", limit = 12})
    local best, best_d = nil, 1e9
    for _, ent in pairs(found) do
      if ent.valid then
        local away = dist(ent.position, spot)
        if away < best_d then
          best = ent
          best_d = away
        end
      end
    end
    if best and best.unit_number then
      data.dropoff_chest = best.unit_number
      data.dropoff_phase = nil
      note("ok I'll use this area from now on")
      return
    end
    data.dropoff_phase = "boxes"
    data.dropoff_boxes = 0
    note("making chests for the dropoff")
    return
  end
  if data.dropoff_phase == "boxes" then
    local spot = data.dropoff or owner.position
    local found = body.surface.find_entities_filtered({position = spot, radius = 8, name = "wooden-chest", limit = 8})
    local have = 0
    local closest, closest_d = nil, 1e9
    for _, ent in pairs(found) do
      if ent.valid then
        have = have + 1
        local away = dist(ent.position, spot)
        if away < closest_d then
          closest = ent
          closest_d = away
        end
      end
    end
    if have >= 2 and closest and closest.unit_number then
      data.dropoff_chest = closest.unit_number
      data.dropoff_phase = nil
      note("ok I'll use this area from now on")
      return
    end
    if count_of(body, "wooden-chest") < 1 then
      ensure_item(body, owner, "wooden-chest", 2, 0)
      note("making chests for the dropoff")
      return
    end
    local offsets = {{3, 0}, {-3, 0}, {0, 3}, {0, -3}, {4, 2}, {-4, 2}}
    for _, off in ipairs(offsets) do
      local pos = {x = spot.x + off[1], y = spot.y + off[2]}
      local ore = body.surface.find_entities_filtered({position = pos, radius = 1.2, type = "resource", limit = 1})
      local tree = body.surface.find_entities_filtered({position = pos, radius = 0.8, type = "tree", limit = 1})
      if not ore[1] and not tree[1] and not nearest(body.surface, pos, "wooden-chest", 1.2) and dist(pos, owner.position) > 1.6 then
        if not place_step(body, owner, "wooden-chest", pos, defines.direction.north, nil) then
          note("placing chests at the dropoff")
          return
        end
      end
    end
    note("placing chests at the dropoff")
    return
  end
  local kind_now = task and task.kind or ""
  if kind_now ~= "follow" and kind_now ~= "outpost" and kind_now ~= "defend" then
    if ai.answer_attack(body, owner) then
      return
    end
  end
  if data.hold_position and (not task or task.kind == "" or task.kind == "stay") then
    stop_walk(body)
    note("holding position")
    return
  end
  if not task or task.kind == "" or task.kind == "stay" then
    own_work(body, owner)
    return
  end
  if task.kind == "follow" then
    near_host(body, owner)
    note("with you")
    return
  end
  if task.kind == "reach" then
    if not data.mark then
      data.mark = point_ahead(owner)
    end
    if dist(body.position, data.mark) <= 2.5 then
      stop_walk(body)
      finish_here(data, "at the point")
    else
      step_toward(body, data.mark)
      note("going to the point")
    end
    return
  end
  if task.kind == "supply" then
    work_supply(body, owner)
    return
  end
  if task.kind == "basics" then
    work_basics(body)
    return
  end
  if task.kind == "wall" then
    work_wall(body, owner)
    return
  end
  if task.kind == "trees" then
    data.woods_clear = nil
    data.clear_lock = nil
    clear_starter_woods(body, owner)
    return
  end
  if task.kind == "give" then
    local item = task.item or "stone"
    local count = tonumber(task.ore) or 10
    local plates = item == "iron-plate" or item == "copper-plate"
    local stored = 0
    if plates then
      local chest = chest_with_item(body, item)
      if chest then
        local box = open_inv(chest, "chest")
        stored = box and (box.get_item_count(item) or 0) or 0
      end
    end
    if plates and count_of(body, item) + stored < count then
      note("I'll bring them when the chest has enough")
      own_work(body, owner)
      return
    end
    deliver_item(body, owner, item, count)
    return
  end
  if task.kind == "share" then
    work_share(body, owner, data)
    return
  end
  if task.kind == "research" then
    work_research(body, owner)
    return
  end
  if task.kind == "power" then
    work_power(body, owner)
    return
  end
  if task.kind == "stock" then
    ai.work_stock(body, owner)
    return
  end
  if task.kind == "defend" then
    ai.work_defend(body, owner)
    return
  end
  if task.kind == "outpost" then
    ai.work_outpost(body, owner)
    return
  end
  if task.kind == "expand" then
    ai.work_expand(body, owner)
    return
  end
  if task.kind == "gather" then
    ai.work_gather(body, owner)
    return
  end
  if task.kind == "space" then
    ai.work_space(body, owner)
    return
  end
  if task.kind == "auto" then
    local data_auto = bucket()
    data_auto.auto_mode = true
    if not ai.auto_plan(body, owner) then
      own_work(body, owner)
    end
    return
  end
  if task.kind == "standdown" then
    data.auto_mode = false
    finish_here(data, "holding position")
    return
  end
  if task.kind == "low" then
    work_low(body, owner, task.item or "")
    return
  end
  if task.kind == "arm" then
    gear_up(body, owner)
    local guns = body.get_inventory(defines.inventory.character_guns)
    local holding = (guns and (guns.get_item_count("pistol") > 0 or guns.get_item_count("submachine-gun") > 0 or guns.get_item_count("shotgun") > 0)) or count_of(body, "pistol") > 0
    if count_of(body, "pistol") > 0 then
      hold_gun(body, {name = "pistol"})
    end
    if holding and ammo_stocked(body) then
      finish_here(data, "armed")
    end
    return
  end
  if task.kind == "suit" then
    work_suit(body, owner)
    return
  end
  if task.kind == "trade" then
    work_trade(body, owner)
    return
  end
  if task.kind == "inv" then
    write_inventory(body)
    note("inventory ready")
    return
  end
  if task.kind == "take" then
    take_from(owner, body, task.item or "", 20)
    note("took " .. (task.item or ""))
    finish_here(data, "took " .. (task.item or ""))
    return
  end
  local done = false
  if task.kind == "line" then
    automate_line(body, owner, task.ore or "iron-ore")
    return
  end
  if task.kind == "mine" then
    if task.item == "" then
      work_supply(body, owner)
      return
    end
    done = mine_name(body, owner, task.item, 20)
    if done then
      stop_walk(body)
      finish_here(data, "have the " .. task.item)
    end
  elseif task.kind == "smelt" then
    done = smelt(body, owner, task.ore, task.item)
    if data.line_ore and not data.fuel_job and not data.ore_job then
      automate_near(body, owner, data.line_ore)
    end
    if done then
      stop_walk(body)
      finish_here(data, "have the plates")
    end
  elseif task.kind == "craft" then
    done = ensure_item(body, owner, task.item, 5, 0)
    if done then
      stop_walk(body)
      finish_here(data, "made them")
    end
  elseif task.kind == "help" then
    local build_at = data.build_at or owner.position
    local ghosts = body.surface.find_entities_filtered({
      position = build_at,
      radius = 30,
      type = "entity-ghost",
      limit = 20,
    })
    local waiting = 0
    for _, ghost in pairs(ghosts) do
      if ghost.valid then
        waiting = waiting + 1
      end
    end
    if waiting > 0 then
      data.help_seen = true
      revive_near(body, owner, build_at)
      note("helping you build it")
      return
    end
    if not data.help_seen then
      near_host(body, owner)
      note("ok lets build it")
      return
    end
    local resume = data.paused_task
    data.paused_task = nil
    data.help_seen = nil
    if resume and resume.kind and resume.kind ~= "" and resume.kind ~= "stay" and resume.kind ~= "help" then
      data.task = resume
      note("back to my task")
      return
    end
    finish_here(data, "built it")
    return
  elseif task.kind == "build" then
    if task.item == "" then
      done = revive_near(body, owner, data.build_at)
    else
      done = place_item(body, owner, task.item, task.ore or "")
    end
    if done then
      stop_walk(body)
      finish_here(data, "built it")
    end
  end
end

local function wants_join(text)
  local line = string.lower(text or "")
  if line == "join" then
    return true
  end
  if string.find(line, "join", 1, true) and (string.find(line, "game", 1, true) or string.find(line, "world", 1, true) or string.find(line, "factorio", 1, true) or string.find(line, "multiplayer", 1, true)) then
    return true
  end
  return false
end

local purge_old_bodies

local function accept(owner, text, said)
  local raw = text or ""
  local line = string.lower(raw)
  if line == "live-clear" then
    bucket().live_src = ""
    return
  end
  if string.sub(line, 1, 5) == "live " then
    local data = bucket()
    data.live_src = (data.live_src or "") .. string.sub(raw, 6)
    return
  end
  if line == "live-go" then
    local data = bucket()
    data.live_keep = true
    local src = string.gsub(data.live_src or "", "~n~", "\n")
    data.live_src = ""
    local fn, err = load(src, "silva_live")
    if not fn then
      note("could not load the script")
      return
    end
    local ok = pcall(fn)
    if ok then
      note("script is live")
    else
      note("could not load the script")
    end
    return
  end
  if string.find(line, "clean", 1, true) or string.find(line, "fix it", 1, true) then
    bucket().clean_layout = true
    note("I'll make the line cleaner")
    return
  end
  if string.find(line, "watch my layout", 1, true) then
    local data = bucket()
    data.watch_layout = true
    data.layout_hands_off = true
    data.task = {kind = "follow", item = "", ore = ""}
    note("watching how you place it")
    return
  end
  if string.find(line, "layout is this", 1, true) then
    local data = bucket()
    data.watch_layout = false
    data.layout_hands_off = false
    data.follow_layout = true
    note("I see it, I'll place them that way")
    return
  end
  if string.find(line, "leave the layout", 1, true) then
    local data = bucket()
    data.layout_hands_off = true
    data.follow_layout = false
    note("I won't change your layout")
    return
  end
  if line == "quit" then
    local data = bucket()
    data.joined = false
    data.spawn_hold = true
    data.walk = nil
    data.death_pos = nil
    data.watch = nil
    data.task = {kind = "stay", item = "", ore = ""}
    if data.helper and data.helper.valid and data.helper ~= owner.character then
      pcall(function() data.helper.destroy() end)
    end
    data.helper = nil
    if data.map_tag then
      pcall(function()
        if data.map_tag.valid then
          data.map_tag.destroy()
        end
      end)
      data.map_tag = nil
    end
    note("left the world")
    return
  end
  local give_item, give_count = string.match(line, "^give ([%a%-]+) (%d+)$")
  if give_item and give_count then
    set_task(owner, {kind = "give", item = give_item, ore = give_count}, said or "")
    return
  end
  if string.find(line, "already took", 1, true) or string.find(line, "took it from you", 1, true) or string.find(line, "took it out of your inventory", 1, true) then
    local data = bucket()
    data.walk = nil
    data.task = {kind = "stay", item = "", ore = ""}
    note("I put it in your inventory for you")
    return
  end
  if string.find(line, "check threats", 1, true) then
    local data = bucket()
    local body = data.helper
    local found = {}
    if body and body.valid then
      found = body.surface.find_entities_filtered({position = owner.position, radius = 80, force = "enemy", limit = 20})
    else
      found = owner.surface.find_entities_filtered({position = owner.position, radius = 80, force = "enemy", limit = 20})
    end
    local n = 0
    for _, ent in pairs(found) do
      if ent.valid then
        n = n + 1
      end
    end
    if n < 1 then
      note("no threats nearby")
    else
      note("threats nearby")
    end
    return
  end
  local furnace_ore, furnace_n = string.match(line, "^furnaces for ([%a%-]+)%s*(%d*)$")
  if furnace_ore then
    local data = bucket()
    data.furnace_ore = data.furnace_ore or {}
    if furnace_ore == "nearest" then
      local best, best_d = nil, 1e9
      for _, name in pairs({"iron-ore", "copper-ore", "coal", "stone", "uranium-ore"}) do
        local ore = nearest(owner.surface, owner.position, name, 40)
        if ore then
          local away = dist(ore.position, owner.position)
          if away < best_d then
            best = name
            best_d = away
          end
        end
      end
      furnace_ore = best or "iron-ore"
    end
    local list = owner.surface.find_entities_filtered({position = owner.position, radius = 18, type = "furnace", limit = 12})
    local ranked = {}
    for _, ent in pairs(list) do
      if ent.valid then
        table.insert(ranked, {ent = ent, away = dist(ent.position, owner.position)})
      end
    end
    table.sort(ranked, function(a, b) return a.away < b.away end)
    local cap = tonumber(furnace_n)
    if not cap or cap < 1 then
      cap = #ranked
    end
    local tagged = 0
    for _, row in ipairs(ranked) do
      if tagged >= cap then
        break
      end
      data.furnace_ore[pos_key(row.ent.position)] = furnace_ore
      tagged = tagged + 1
    end
    note("these furnaces are for " .. furnace_ore)
    return
  end
  if string.find(line, "equip gun", 1, true) then
    local data = bucket()
    data.equip_gun = true
    note("equipping the pistol")
    return
  end
  if string.find(line, "destroy old stuff", 1, true) then
    local data = bucket()
    data.allow_destroy = true
    note("clearing the old stuff you don't need")
    return
  end
  if string.find(line, "unstick", 1, true) then
    local data = bucket()
    data.stuck_n = 0
    data.side_x = nil
    data.in_craft = nil
    data.crafting_now = nil
    data.free_player = nil
    data.clear_lock = nil
    data.hold_n = 0
    data.ore_job = nil
    data.keep_trying = true
    data.walk = {x = owner.position.x + 5, y = owner.position.y + 1}
    local kind = data.task and data.task.kind or ""
    if string.find(line, "gun", 1, true) or string.find(line, "pistol", 1, true) or string.find(line, "weapon", 1, true) or kind == "" or kind == "stay" then
      data.task = {kind = "arm", item = "", ore = ""}
    end
    note("trying again")
    note("moving again")
    return
  end
  if string.find(line, "use furnaces already there", 1, true) then
    local data = bucket()
    data.prefer_furnaces = true
    data.free_player = true
    data.walk = nil
    note("using the furnace already there")
    return
  end
  if string.find(line, "pick up off me", 1, true) then
    local data = bucket()
    data.free_player = true
    data.walk = nil
    note("picking it up so you can move")
    return
  end
  if string.find(line, "dropoff here", 1, true) then
    local data = bucket()
    data.dropoff = {x = owner.position.x, y = owner.position.y}
    data.dropoff_phase = "think"
    data.dropoff_chest = nil
    data.dropoff_override = true
    data.coal_store_off = true
    pcall(helpers.write_file, "silva_dropoff.txt", data.dropoff.x .. "," .. data.dropoff.y .. "\n", false)
    note("thinking about this area")
    note("the coal store is off")
    return
  end
  if string.find(line, "continue this task", 1, true) then
    local data = bucket()
    data.walk = nil
    data.task = {kind = "stay", item = "", ore = ""}
    note("continuing this task")
    return
  end
  if string.sub(line, 1, 5) == "take " then
    set_task(owner, {kind = "take", item = string.sub(line, 6), ore = ""}, said or "")
    return
  end
  if line == "refresh" or wants_join(text) then
    local data = bucket()
    local saved_drop = data.dropoff
    if not (saved_drop and saved_drop.x) and FILE_DROPOFF and FILE_DROPOFF.x then
      saved_drop = {x = FILE_DROPOFF.x, y = FILE_DROPOFF.y}
    end
    local saved_chest = data.dropoff_chest
    local saved_task = data.task
    local saved_resume = data.resume_task
    local saved_auto = data.auto_mode
    local saved_weapon = data.weapon_job or data.keep_trying or (saved_task and saved_task.kind == "arm")
    local saved_coal = data.coal_line_done
    local saved_hold = data.hold_position
    local saved_posts = data.outposts
    local saved_base = data.base
    local saved_kind = saved_task and saved_task.kind or ""
    local saved_item = saved_task and saved_task.item or ""
    local saved_ore = saved_task and saved_task.ore or ""
    purge_old_bodies(owner, nil)
    data = bucket()
    data.dropoff = saved_drop
    data.dropoff_chest = saved_chest
    data.coal_line_done = saved_coal
    data.coal_line_done = true
    if saved_drop and saved_drop.x then
      data.coal_store_off = true
      data.dropoff_override = true
    end
    data.auto_mode = saved_auto
    data.hold_position = saved_hold
    data.outposts = saved_posts
    data.base = saved_base
    data.resume_task = saved_resume
    data.weapon_job = saved_weapon and true or false
    if saved_kind ~= "" and saved_kind ~= "stay" and saved_kind ~= "follow" then
      data.task = {kind = saved_kind, item = saved_item, ore = saved_ore}
    elseif saved_resume and saved_resume.kind and saved_resume.kind ~= "" and saved_resume.kind ~= "stay" then
      data.task = {kind = saved_resume.kind, item = saved_resume.item or "", ore = saved_resume.ore or ""}
    elseif saved_auto then
      data.task = {kind = "auto", item = "", ore = ""}
    elseif saved_weapon then
      data.task = {kind = "arm", item = "", ore = ""}
      data.keep_trying = true
    end
    data.joined = true
    data.spawn_hold = nil
    data.restored = nil
    data.watch = nil
    data.fuel_job = nil
    data.ore_job = nil
    if data.task and data.task.kind and data.task.kind ~= "" and data.task.kind ~= "stay" then
      note("back to my task")
    elseif data.dropoff and data.dropoff.x then
      note("using the dropoff")
    else
      note("joining")
    end
    helper_for(owner)
    return
  end
  local task = read_task(text)
  if not task then
    return
  end
  set_task(owner, task, said or "")
  pcall(helpers.write_file, "silva_task.txt", (text or "") .. "\n" .. (task.kind or "") .. "|" .. (task.item or "") .. "\n", false)
end

script.on_event(defines.events.on_console_chat, function(event)
  local owner = player()
  if not owner or event.player_index ~= owner.index then
    return
  end
  accept(owner, event.message or "", "")
end)

pcall(function() commands.remove_command("silva") end)
pcall(function()
  commands.add_command("silva", "tell Silva what to do", function(command)
    local owner = player()
    accept(owner, command.parameter or "", "")
  end)
end)

if defines.events.on_udp_packet_received then
  script.on_event(defines.events.on_udp_packet_received, function(event)
    local owner = player()
    accept(owner, event.payload or "", "")
  end)
end

local function remember_build(event)
  local ent = event.entity
  if not ent or not ent.valid then
    return
  end
  local owner = player()
    if owner and event.player_index == owner.index then
    local data = bucket()
    data.player_built = data.player_built or {}
    if ent.unit_number then
      data.player_built[ent.unit_number] = true
    end
    local steps = data.host_steps
    if type(steps) ~= "table" then
      steps = {}
    end
    table.insert(steps, {name = ent.name, x = ent.position.x, y = ent.position.y})
    while #steps > 12 do
      table.remove(steps, 1)
    end
    data.host_steps = steps
    note("watching how you place it")
  end
  scan_buffer(ent.surface, ent.position)
end

if defines.events.on_built_entity then
  script.on_event(defines.events.on_built_entity, function(event)
    if game.tick_paused then
      return
    end
    pcall(function() remember_build(event) end)
  end)
end

script.on_nth_tick(3, function()
  if game.tick_paused then
    return
  end
  pcall(function()
    local owner = player()
    local data = bucket()
    local body = data.helper
    if owner and body and body.valid and data.joined then
      smooth_step(body, owner)
    end
  end)
end)

local session_open = false

local function copy_contents(inv)
  local rows = {}
  if not inv then
    return rows
  end
  local ok, contents = pcall(function() return inv.get_contents() end)
  if not ok or type(contents) ~= "table" then
    return rows
  end
  if contents[1] and contents[1].name then
    for _, stack in pairs(contents) do
      if stack.name and stack.count and stack.count > 0 then
        table.insert(rows, {name = stack.name, count = stack.count})
      end
    end
  else
    for name, count in pairs(contents) do
      if type(name) == "string" and type(count) == "number" and count > 0 then
        table.insert(rows, {name = name, count = count})
      end
    end
  end
  return rows
end

local function snapshot_character(body)
  return {
    main = copy_contents(open_inv(body, "character_main")),
    guns = copy_contents(open_inv(body, "character_guns")),
    ammo = copy_contents(open_inv(body, "character_ammo")),
    armor = copy_contents(open_inv(body, "character_armor")),
  }
end

local function pack_size(pack)
  local total = 0
  if not pack then
    return 0
  end
  for _, key in pairs({"main", "guns", "ammo", "armor"}) do
    for _, row in pairs(pack[key] or {}) do
      total = total + (row.count or 0)
    end
  end
  return total
end

local function give_pack(body, pack)
  if not pack then
    return
  end
  local slots = {
    main = "character_main",
    guns = "character_guns",
    ammo = "character_ammo",
    armor = "character_armor",
  }
  for key, slot in pairs(slots) do
    local inv = open_inv(body, slot)
    if inv then
      for _, row in pairs(pack[key] or {}) do
        pcall(function() inv.insert({name = row.name, count = row.count}) end)
      end
    end
  end
end

function purge_old_bodies(owner, keep)
  local data = bucket()
  if not owner or not owner.character or not owner.surface then
    return
  end
  local best = data.kept
  local function take(body)
    if not body or not body.valid or body == owner.character or body == keep or body.player then
      return
    end
    local pack = snapshot_character(body)
    if pack_size(pack) > pack_size(best) then
      best = pack
    end
    pcall(function() body.destroy() end)
  end
  for _, surface in pairs(game.surfaces) do
    local bodies = surface.find_entities_filtered({name = "character", force = owner.force})
    for _, body in pairs(bodies) do
      take(body)
    end
  end
  if best and pack_size(best) > 0 then
    data.kept = best
  end
  data.helper = nil
  data.restored = nil
  data.purged = true
  data.map_tag = nil
  data.name_tag = nil
  data.pin_at = nil
  for _, surface in pairs(game.surfaces) do
    for _, force in pairs(game.forces) do
      pcall(function()
        if not force.find_chart_tags then
          return
        end
        local tags = force.find_chart_tags(surface)
        for _, tag in pairs(tags or {}) do
          if tag.valid and tag.text == "Silva" then
            tag.destroy()
          end
        end
      end)
    end
  end
  pcall(function()
    local ids = rendering.get_all_ids("silva_coop")
    for _, id in pairs(ids or {}) do
      rendering.destroy(id)
    end
  end)
  note("removed the old body")
end

local function dismiss_saved_body(owner)
  local data = bucket()
  data.joined = false
  data.spawn_hold = true
  data.watch = nil
  purge_old_bodies(owner, nil)
end

script.on_event(defines.events.on_entity_damaged, function(event)
  local ent = event.entity
  if not ent or not ent.valid then
    return
  end
  local owner = player()
  if not owner or not ent.force or ent.force ~= owner.force then
    return
  end
  local cause = event.cause
  if not (cause and cause.valid and cause.force and cause.force.name == "enemy") then
    return
  end
  ai.note_resource_hit(ent)
end)

script.on_event(defines.events.on_entity_died, function(event)
  local data = bucket()
  local ent = event.entity
  if ent and ent.valid then
    local owner = player()
    if owner and ent.force and ent.force == owner.force then
      ai.note_resource_hit(ent)
    end
  end
  if not data.helper or not ent or ent ~= data.helper then
    return
  end
  local pos = data.last_pos
  pcall(function()
    pos = {x = ent.position.x, y = ent.position.y, surface = ent.surface.name}
  end)
  data.death_pos = pos
  data.recover_wait = nil
  data.helper = nil
  data.walk = nil
  data.restored = true
  note("died, my items stayed there")
end)

script.on_nth_tick(15, function()
  if game.tick_paused then
    return
  end
  pcall(function()
    if helpers.recv_udp then
      helpers.recv_udp()
    end
  end)
  local ok = pcall(function()
    local owner = player()
    if not owner then
      note("waiting for you")
      return
    end
    local data = bucket()
    if not session_open then
      session_open = true
      if data.live_keep then
        data.live_keep = nil
        note("script is live")
      else
        dismiss_saved_body(owner)
        note("waiting to join")
        return
      end
    end
    if STEP_IN_ON_LOAD then
      data.joined = true
    end
    if PENDING_TASK ~= "" and not data.pending_done then
      data.pending_done = true
      local queued = read_task(PENDING_TASK)
      if queued then
        set_task(owner, queued, "")
      end
    end
    if not data.joined then
      if not data.purged then
        purge_old_bodies(owner, nil)
      end
      local standing = data.helper
      if standing and standing.valid then
        local dx = standing.position.x - owner.position.x
        local dy = standing.position.y - owner.position.y
        if math.sqrt(dx * dx + dy * dy) < 3 then
          pcall(function() standing.destroy() end)
          data.helper = nil
        end
      end
      note("waiting to join")
      return
    end
    local body = helper_for(owner)
    if not body or not body.valid then
      note("could not step in")
      return
    end
    data.last_pos = {x = body.position.x, y = body.position.y, surface = body.surface.name}
    if data.kept and not data.restored and not data.death_pos then
      give_pack(body, data.kept)
      data.restored = true
      note("kept what I was carrying")
    end
    label_silva(body)
    write_inventory(body)
    run_task(owner, body)
    local job = data.task
    local busy = job and job.kind and job.kind ~= "" and job.kind ~= "stay"
    if bucket().watch and not busy then
      watch_host(body, owner)
    end
  end)
  if not ok then
    note("could not step in")
  end
end)

pcall(helpers.write_file, "silva_live_ok.txt", "ok\n", false)
"""


def _mods_dir() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Factorio" / "mods"


def _status_file() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Factorio" / "script-output" / _STATUS_NAME


def _factorio_log() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Factorio" / "factorio-current.log"


def mod_loaded_in_log(text: str) -> bool:
    """True when the latest Factorio start loaded silva_coop.

    A control-only mod does not print "Loading mod silva_coop". The checksum
    lines are what this Factorio writes when the script is in the session.
    """
    marker = "Loading mod core "
    start = text.rfind(marker)
    tail = text[start:] if start >= 0 else text
    return (
        "Loading mod silva_coop" in tail
        or "Checksum of silva_coop" in tail
        or "__silva_coop__/control.lua" in tail
    )


def _script_is_running() -> bool:
    """The open world is already running her script and waiting for a join."""
    action = _status()
    if action.startswith(("with you", "brought", "built")):
        return True
    if action in {"waiting to join", "joining", "could not step in", "bugs", "waiting for you"}:
        return True
    return mod_loaded_in_log(_log_head())


def _log_head() -> str:
    try:
        with _factorio_log().open("rb") as handle:
            raw = handle.read(120_000)
    except OSError:
        return ""
    return raw.decode("utf-8", errors="replace")


def join_report() -> str:
    """What the watch window shows before she has a position on the map."""
    if not _factorio_open():
        return (
            "Factorio is not open.\n"
            "I cannot step in until it is running."
        )
    mod = _mods_dir() / f"{_MOD_NAME}_{_MOD_VERSION}" / "control.lua"
    if not mod.is_file():
        return "Factorio is open.\nThe mod that lets me in is not written yet."
    action = _status()
    if _script_is_running():
        if action:
            return f"Factorio is open.\nAction: {action}"
        return "Factorio is open.\nI am in this session, waiting for you to tell me to join."
    return (
        "Factorio is open.\n"
        "This running session does not have the co-op script yet.\n"
        "The next time Factorio starts, tell me to join and I will step in."
    )


def _factorio_open() -> bool:
    try:
        from silva.commands.game_library import running_exe_names

        names = running_exe_names()
    except Exception:
        return False
    return any(str(name).lower() in {"factorio.exe", "factorio"} for name in names)


def _version() -> str:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    log = Path(appdata) / "Factorio" / "factorio-current.log"
    try:
        head = log.read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        head = ""
    match = re.search(r"Factorio (\d+\.\d+)", head)
    if match:
        return match.group(1)
    return "2.0"


def _lua_find(needle: str) -> str:
    return f"string.find(line, {json.dumps(needle)}, 1, true)"


def _lua_reader() -> str:
    lines = [
        "local function read_task(text)",
        '  local line = string.lower(text or "")',
        '  if line == "" then return nil end',
    ]
    for all_of, any_of, kind, item, ore, _reply in _RULES:
        parts = [_lua_find(word) for word in all_of]
        if any_of:
            parts.append("(" + " or ".join(_lua_find(word) for word in any_of) + ")")
        if not parts:
            continue
        lines.append(
            "  if "
            + " and ".join(parts)
            + " then return {kind="
            + json.dumps(kind)
            + ", item="
            + json.dumps(item)
            + ", ore="
            + json.dumps(ore)
            + "} end"
        )
    lines.append("  return nil")
    lines.append("end")
    return "\n".join(lines)


_step_in = False
_pending_task = ""


def _saved_dropoff_lua() -> str:
    """Keep the dropoff she already marked, even when the save did not store it."""
    try:
        raw = (_status_file().parent / "silva_dropoff.txt").read_text(encoding="utf-8", errors="replace")
        x_text, y_text = raw.strip().splitlines()[0].split(",", 1)
        x = float(x_text)
        y = float(y_text)
    except (OSError, ValueError, IndexError):
        return "local FILE_DROPOFF = nil"
    return f"local FILE_DROPOFF = {{x = {x}, y = {y}}}"


def _control_lua(version: str) -> str:
    lua = _CONTROL_HEAD + "\n" + _lua_reader() + "\n" + _CONTROL_TAIL
    if version.startswith("1."):
        lua = lua.replace("local store = storage", "local store = nil")
    if _step_in:
        lua = lua.replace("local STEP_IN_ON_LOAD = false", "local STEP_IN_ON_LOAD = true", 1)
    if _pending_task:
        lua = lua.replace('local PENDING_TASK = ""', "local PENDING_TASK = " + json.dumps(_pending_task), 1)
    lua = lua.replace("local FILE_DROPOFF = nil", _saved_dropoff_lua(), 1)
    return lua


def hear_game_line(text: str) -> str:
    """Fold tongue-tie and misheard 'max out' lines into the command she knows."""
    line = " ".join(str(text or "").lower().split())
    folded = line.replace("'", "")
    fixed = re.sub(
        r"\b(?:match up|match out|maps at|maps out|matts out|mats out|macs out|macks out|maxed out|max at|maxed at|max this|macks at|macs at|maxed this)\b",
        "max out",
        folded,
    )
    if fixed != folded:
        line = fixed
    line = re.sub(
        r"\bfill (?:this |the )?(?:resource |ore )?(?:area|spot|patch)(?: up)?(?: to the max)?\b",
        "max out this spot",
        line,
    )
    line = re.sub(
        r"\b(?:super\s+)?(?:fill|feel)\s+(?:up\s+)?(?:this\s+)?(?:resource|ore|patch|area|spot)(?:\s+to\s+(?:the\s+)?max)?\b",
        "max out this spot",
        line,
    )
    line = re.sub(
        r"\bmatthew at this resource\b",
        "max out this spot",
        line,
    )
    return line


def parse_task(text: str) -> tuple[str, str, str, str] | None:
    """Kind, item, words to send, and the short line she says. None if it is not a job."""
    line = hear_game_line(text)
    if not line or not _ASK_RE.search(line):
        return None
    if re.search(r"\b(?:already there|on top of me|can't move|cannot move|cant move)\b", line):
        return None
    if re.search(r"\bwhy\b", line) and "furnace" in line:
        return None
    for all_of, any_of, kind, item, _ore, reply in _RULES:
        if all_of and not all(word in line for word in all_of):
            continue
        if any_of and not any(word in line for word in any_of):
            continue
        if not all_of and not any_of:
            continue
        if kind == "follow" and re.search(
            r"\b(?:wasn't|was not|weren't|didn't|did not|don't|do not)\b",
            line,
        ):
            return "stay", "", "stop following", "I'll stay on my own work."
        words = _canonical(kind, item, line)
        return kind, item, words, reply
    return None


def _canonical(kind: str, item: str, line: str) -> str:
    if kind == "order" and ":" in item:
        mode, name = item.split(":", 1)
        word = name.split("-", 1)[0]
        if mode == "skip":
            return f"exclude {word}"
        return f"use {word}"
    if kind == "line" and item == "iron-plate":
        return "build a bunch of iron plates"
    if kind == "line" and item == "copper-plate":
        return "build a bunch of copper plates"
    if kind == "smelt" and item == "iron-plate":
        return "get iron plates"
    if kind == "smelt" and item == "copper-plate":
        return "get copper plates"
    if kind == "mine" and item == "":
        return "get this"
    if kind == "mine" and item == "iron-ore":
        return "get iron"
    if kind == "mine" and item == "copper-ore":
        return "get copper"
    if kind == "mine" and item == "coal":
        return "get coal"
    if kind == "mine" and item == "stone":
        return "get stone"
    if kind == "craft" and item == "iron-gear-wheel":
        return "make gears"
    if kind == "craft" and item == "transport-belt":
        return "make belts"
    if kind == "craft" and item == "inserter":
        return "make inserters"
    if kind == "build" and item == "stone-furnace":
        return "build furnace"
    if kind == "build" and item == "burner-mining-drill":
        if "copper" in line:
            return "build drill copper"
        return "build drill iron"
    if kind == "build" and item == "assembling-machine-1":
        return "build assembler"
    if kind == "build":
        return "build this"
    if kind == "follow":
        return "follow me"
    if kind == "stay":
        return "stop following"
    if kind == "supply":
        return "work towards the main resources"
    if kind == "basics":
        return "auto craft the basic things"
    if kind == "wall":
        return "wall off the area"
    if kind == "trees":
        return "clear trees on resources"
    if kind == "share":
        return "give me the extra"
    if kind == "reach":
        return "reach this point"
    if kind == "arm":
        return "get a weapon"
    if kind == "inv":
        return "what do you have"
    if kind == "trade":
        return "check my inventory"
    if kind == "suit":
        return "work on the suits"
    if kind == "research":
        return "help me research"
    if kind == "power":
        return "help me with power"
    if kind == "low" and item == "automation-science-pack":
        return "running low on red science"
    if kind == "low" and item == "logistic-science-pack":
        return "running low on green science"
    if kind == "low" and item == "chemical-science-pack":
        return "running low on blue science"
    if kind == "low" and item == "space-science-pack":
        return "running low on space science"
    if kind == "low" and item == "iron-ore":
        return "running low on iron"
    if kind == "low" and item == "copper-ore":
        return "running low on copper"
    if kind == "low" and item == "coal":
        return "running low on coal"
    if kind == "low":
        return f"running low on {item}"
    if kind == "stock":
        return "stock the buffer chests"
    if kind == "defend":
        return "defend the checkpoint"
    if kind == "outpost":
        return "defend the outpost"
    if kind == "expand":
        return "expand the base"
    if kind == "space":
        return "go to space"
    if kind == "help":
        return "want to build this"
    if kind == "gather":
        return "max out this spot"
    if kind == "auto":
        return "run the base"
    if kind == "standdown":
        return "stand down"
    return "stop following"


def _write_mod() -> Path:
    version = _version()
    folder = _mods_dir() / f"{_MOD_NAME}_{_MOD_VERSION}"
    folder.mkdir(parents=True, exist_ok=True)
    for old_version in ("1.0.0", "1.1.0"):
        old = _mods_dir() / f"{_MOD_NAME}_{old_version}"
        if old.is_dir() and old != folder:
            for child in old.iterdir():
                try:
                    child.unlink()
                except OSError:
                    pass
            try:
                old.rmdir()
            except OSError:
                pass
    info = {
        "name": _MOD_NAME,
        "version": _MOD_VERSION,
        "title": "Silva Co-op",
        "author": "Silva",
        "factorio_version": version,
        "description": "Silva works in the local world and takes jobs from chat or from outside.",
    }
    lua = _control_lua(version)
    (folder / "info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    (folder / "control.lua").write_text(lua, encoding="utf-8")
    previous = _mods_dir() / f"{_MOD_NAME}_1.2.0"
    if previous != folder:
        previous.mkdir(parents=True, exist_ok=True)
        previous_info = dict(info)
        previous_info["version"] = "1.2.0"
        (previous / "info.json").write_text(json.dumps(previous_info, indent=2), encoding="utf-8")
        (previous / "control.lua").write_text(lua, encoding="utf-8")
    _enable(folder.parent)
    return folder


def _enable(mods_dir: Path) -> None:
    listing = mods_dir / "mod-list.json"
    try:
        data = json.loads(listing.read_text(encoding="utf-8")) if listing.is_file() else {"mods": []}
    except (OSError, json.JSONDecodeError):
        data = {"mods": []}
    mods = data.get("mods")
    if not isinstance(mods, list):
        mods = []
    found = False
    for item in mods:
        if isinstance(item, dict) and item.get("name") == _MOD_NAME:
            item["enabled"] = True
            found = True
    if not found:
        mods.append({"name": _MOD_NAME, "enabled": True})
    data["mods"] = mods
    try:
        listing.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        return


def view_file() -> Path:
    return _status_file().with_name("silva_view.txt")


def _status() -> str:
    try:
        return _status_file().read_text(encoding="utf-8", errors="replace").strip().lower()
    except OSError:
        return ""


def _udp_on_command_line() -> bool:
    """True when this Factorio was started with ``--enable-lua-udp``.

    Without that launch flag Factorio never raises ``on_udp_packet_received``,
    so no live script can reach the running world.  Checking the real command
    line keeps Silva from promising a live reload that cannot arrive.
    """
    try:
        import psutil

        for proc in psutil.process_iter(["name", "cmdline"]):
            if (proc.info.get("name") or "").lower() != "factorio.exe":
                continue
            cmd = " ".join(proc.info.get("cmdline") or []).lower()
            return "enable-lua-udp" in cmd
    except Exception:
        pass
    try:
        import subprocess

        completed = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_Process -Filter \"name = 'factorio.exe'\" | Select-Object -ExpandProperty CommandLine",
            ],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "enable-lua-udp" in (completed.stdout or "").lower()


def _arm_voice_port() -> None:
    """Remember the local port on the Steam launch line so the next open hears her."""
    try:
        from silva.commands.game_library import steam_root
    except Exception:
        return
    root = steam_root()
    if root is None:
        return
    users = root / "userdata"
    if not users.is_dir():
        return
    flag = f"--enable-lua-udp {_UDP_PORT}"
    for config in users.glob("*/config/localconfig.vdf"):
        try:
            text = config.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        match = re.search(r'"427520"(\s*\{)(\s*)"LastPlayed"', text)
        if not match:
            continue
        window = text[match.start() : match.start() + 700]
        if "enable-lua-udp" in window:
            return
        if '"LaunchOptions"' in window:
            window = re.sub(
                r'("LaunchOptions"\s+")([^"]*)"',
                lambda found: found.group(1)
                + (found.group(2) + " " + flag).strip()
                + '"',
                window,
                count=1,
            )
            text = text[: match.start()] + window + text[match.start() + 700 :]
        else:
            indent = match.group(2)
            insert = f'{indent}"LaunchOptions"\t\t"{flag}"'
            at = match.start(2)
            text = text[:at] + insert + text[at:]
        try:
            config.write_text(text, encoding="utf-8")
        except OSError:
            return
        return


def _open_watch() -> None:
    if watch_is_closed():
        return
    try:
        import importlib

        import silva.gui.factorio_watch_popup as popup

        popup = importlib.reload(popup)
        popup.open_factorio_watch()
    except Exception:
        return


def _console_line(words: str) -> str:
    return "/silva " + " ".join(str(words or "").split())


def _factorio_hwnd() -> int:
    try:
        from silva.commands.game_library import task_manager_processes
    except Exception:
        return 0
    for row in task_manager_processes():
        exe = str(row.get("exe") or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
        if exe == "factorio.exe" and "factorio" in str(row.get("title") or "").lower():
            return int(row.get("hwnd") or 0)
    for row in task_manager_processes():
        exe = str(row.get("exe") or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
        if exe == "factorio.exe":
            return int(row.get("hwnd") or 0)
    return 0


def _tap(vk: int = 0, scan: int = 0, flags: int = 0) -> None:
    import ctypes

    extra = ctypes.c_ulong(0)

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", ctypes.c_ushort),
            ("wScan", ctypes.c_ushort),
            ("dwFlags", ctypes.c_ulong),
            ("time", ctypes.c_ulong),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", ctypes.c_long),
            ("dy", ctypes.c_long),
            ("mouseData", ctypes.c_ulong),
            ("dwFlags", ctypes.c_ulong),
            ("time", ctypes.c_ulong),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", ctypes.c_ulong),
            ("wParamL", ctypes.c_short),
            ("wParamH", ctypes.c_ushort),
        ]

    class INPUTUNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ulong), ("ii", INPUTUNION)]

    user32 = ctypes.windll.user32
    item = INPUT()
    item.type = 1
    item.ii.ki = KEYBDINPUT(vk, scan, flags, 0, ctypes.pointer(extra))
    user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(item))


def _focus_game(hwnd: int) -> int:
    """Bring Factorio forward only long enough to pass one console line."""
    import ctypes
    import subprocess
    import time

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    previous = int(user32.GetForegroundWindow() or 0)
    if previous == hwnd:
        return previous
    try:
        subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(New-Object -ComObject WScript.Shell).AppActivate('Factorio') | Out-Null",
            ],
            check=False,
            timeout=3,
        )
    except Exception:
        pass
    time.sleep(0.2)
    if int(user32.GetForegroundWindow() or 0) == hwnd:
        return previous
    current = int(kernel32.GetCurrentThreadId())
    target = int(user32.GetWindowThreadProcessId(hwnd, None) or 0)
    fg_thread = int(user32.GetWindowThreadProcessId(previous, None) or 0) if previous else 0
    if fg_thread:
        user32.AttachThreadInput(current, fg_thread, True)
    if target:
        user32.AttachThreadInput(current, target, True)
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    if target:
        user32.AttachThreadInput(current, target, False)
    if fg_thread:
        user32.AttachThreadInput(current, fg_thread, False)
    time.sleep(0.2)
    return previous


def _press(vk: int) -> None:
    _tap(vk=vk)
    _tap(vk=vk, flags=0x0002)


def _press_scan(scan: int) -> None:
    _tap(scan=scan, flags=0x0008)
    _tap(scan=scan, flags=0x0008 | 0x0002)


def _type_text(line: str) -> None:
    import ctypes
    import time

    user32 = ctypes.windll.user32
    for char in line:
        scanned = int(user32.VkKeyScanW(ord(char)))
        if scanned < 0:
            continue
        vk = scanned & 0xFF
        if scanned & 0x100:
            _tap(vk=0x10)
        _press(vk)
        if scanned & 0x100:
            _tap(vk=0x10, flags=0x0002)
        time.sleep(0.012)


def _set_clipboard(text: str) -> None:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    data = str(text).encode("utf-16-le") + b"\x00\x00"
    if not user32.OpenClipboard(None):
        raise OSError("clipboard busy")
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(0x0002, len(data))
        if not handle:
            raise OSError("clipboard alloc failed")
        locked = kernel32.GlobalLock(handle)
        if not locked:
            raise OSError("clipboard lock failed")
        ctypes.memmove(locked, data, len(data))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(13, handle):
            raise OSError("clipboard set failed")
    finally:
        user32.CloseClipboard()


def _paste_line(line: str) -> bool:
    """Open the Factorio console and paste one line. No extra Enter before it."""
    import time

    hwnd = _factorio_hwnd()
    if not hwnd:
        return False
    user32 = __import__("ctypes").windll.user32
    _focus_game(hwnd)
    if int(user32.GetForegroundWindow() or 0) != hwnd:
        return False
    try:
        _set_clipboard(line)
    except OSError:
        return False
    _press_scan(0x2B)
    time.sleep(0.15)
    _tap(scan=0x1D, flags=0x0008)
    _press_scan(0x1E)
    _tap(scan=0x1D, flags=0x0008 | 0x0002)
    _tap(scan=0x1D, flags=0x0008)
    _press_scan(0x2F)
    _tap(scan=0x1D, flags=0x0008 | 0x0002)
    time.sleep(0.05)
    _press_scan(0x1C)
    return True


_walk_ready = False
_pending_need = ""


def _output_file(name: str) -> Path:
    return _status_file().parent / name


def watch_closed_flag() -> Path:
    path = Path.home() / ".silva" / "factorio_watch_closed"
    return path


def watch_is_closed() -> bool:
    return watch_closed_flag().is_file()


def mark_watch_closed() -> None:
    path = watch_closed_flag()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("closed\n", encoding="utf-8")


def mark_watch_open() -> None:
    try:
        watch_closed_flag().unlink()
    except OSError:
        pass


def session_failed() -> bool:
    try:
        text = _factorio_log().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    failed = text.rfind("changing state from(InGame) to(Failed)")
    running = text.rfind("changing state from(CreatingGame) to(InGame)")
    return failed > running and failed >= 0


def _issue_lines() -> list[str]:
    """Script errors from the latest world load, kept for a coding pass."""
    try:
        text = _factorio_log().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    start = text.rfind("Loading script.dat")
    tail = text[start:] if start >= 0 else text[-12000:]
    found = []
    for line in tail.splitlines():
        if "Error" in line and (
            "silva" in line.lower() or "control.lua" in line or "get_inventory" in line
        ):
            found.append(line.strip())
    return found[-8:]


def store_issue(summary: str, detail: str = "") -> Path | None:
    """Write one plain-text issue another coding session can open."""
    from datetime import datetime

    summary = " ".join(str(summary or "").split())
    if not summary:
        return None
    folder = Path.home() / ".silva" / "issues"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        body = (
            f"Silva issue\nWhen: {datetime.now().isoformat(timespec='seconds')}\n"
            f"Summary: {summary}\n\n{detail.strip()}\n"
        )
        note = folder / f"{stamp}.txt"
        note.write_text(body, encoding="utf-8")
        latest = folder / "LATEST.txt"
        latest.write_text(f"{note}\n\n{body}", encoding="utf-8")
    except OSError:
        return None
    return note


def script_error_note() -> str:
    """Store a script crash instead of speaking the troubleshooting line."""
    found = _issue_lines()
    if not found:
        return ""
    store_issue(
        "Factorio script error while reloading the player",
        "Errors:\n" + "\n".join(found),
    )
    return " I stored an issue."


def game_is_paused() -> bool:
    """A quiet view file is not a pause. The script itself waits when the tick is paused."""
    return False


def world_is_running() -> bool:
    """True only while the latest Factorio log still has the world in game."""
    try:
        text = _factorio_log().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    marks = []
    for label, token in (
        ("in", "to(InGame)"),
        ("out", "to(Closed)"),
        ("out", "to(Failed)"),
        ("out", "to(Disconnected)"),
    ):
        at = text.rfind(token)
        if at >= 0:
            marks.append((at, label))
    if not marks:
        return False
    marks.sort()
    return marks[-1][1] == "in"


def _read_fresh(name: str, wait: float = 0.8) -> str:
    import time

    path = _output_file(name)
    started = time.time()
    while time.time() - started < wait:
        try:
            if path.stat().st_mtime >= started - 0.2:
                return path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            pass
        time.sleep(0.15)
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _inventory_speech() -> str:
    raw = _read_fresh("silva_inventory.txt")
    if not raw:
        return "I don't have a current inventory yet. Load the save and ask me again."
    parts = []
    for line in raw.splitlines():
        bits = line.split()
        if len(bits) < 2:
            continue
        count = bits[-1]
        name = " ".join(bits[:-1]).replace("-", " ")
        parts.append(f"{count} {name}")
    if not parts:
        return "I'm not carrying anything."
    if len(parts) == 1:
        return f"I'm carrying {parts[0]}."
    return "I'm carrying " + ", ".join(parts[:-1]) + f", and {parts[-1]}."


def _trade_speech() -> str:
    global _pending_need
    raw = _read_fresh("silva_ask.txt")
    if not raw or raw.startswith("need nothing"):
        _pending_need = ""
        return "I don't need anything you're carrying."
    if raw.startswith("need "):
        body = raw[5:]
        item = body.split(" for ", 1)[0].replace("-", " ")
        _pending_need = body.split(" for ", 1)[0]
        why = ""
        if " for " in body:
            why = body.split(" for ", 1)[1]
        return f"I need {item} for {why}. Can I take it?"
    _pending_need = ""
    return "I don't need anything you're carrying."


def trade_answer(text: str) -> str | None:
    """Yes takes the item she asked for. No sends her to gather it herself."""
    global _pending_need
    if not _pending_need:
        return None
    line = " ".join(str(text or "").lower().split())
    item = _pending_need.replace("-", " ")
    if re.search(r"\b(?:no|don't|do not|leave it|keep it)\b", line):
        _pending_need = ""
        tell_game("stop following")
        return f"I'll leave your {item} and get it myself."
    if re.search(r"\b(?:yes|take it|go ahead|you can)\b", line):
        stored = _pending_need
        _pending_need = ""
        tell_game("take " + stored)
        return f"I'll take the {item}."
    return None


def ensure_live_walk() -> bool:
    """Do not inject a console walker. That path crashed the open session."""
    return False


def tell_game(words: str) -> bool:
    """Pass one /silva line into the game that is already running.

    UDP is the real channel.  The console paste is only a fallback for a game
    that is focused; when Factorio is fullscreen or behind another window the
    paste fails, but the task has still arrived.
    """
    if not world_is_running():
        return False
    delivered = send_task(words)
    pasted = _paste_line(_console_line(words))
    if not pasted:
        from silva.logger import log_info

        log_info(f"Factorio console paste skipped; UDP delivered {words[:40]!r}")
    return delivered


def _script_fresh() -> bool:
    import time

    now = time.time()
    for path in (_status_file(), view_file()):
        try:
            if now - path.stat().st_mtime < 5:
                return True
        except OSError:
            continue
    return False


def send_task(words: str) -> bool:
    payload = words.encode("utf-8")
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.sendto(payload, ("127.0.0.1", _UDP_PORT))
        finally:
            sock.close()
    except OSError:
        return False
    return True


_told_to_join = False


def leave_world() -> str:
    """Remove her body from the open world. His game stays open."""
    if not _factorio_open():
        return "Factorio is not open, so I am not in a world."
    if not world_is_running():
        return "The world is already closed."
    if not tell_game("quit"):
        return "The world is open, but I could not leave it."
    return "I'm leaving the world so I don't get stuck in it."


def join_local_world(*, refresh: bool = False) -> str:
    """Step in only after she is asked. Loading a save never does this by itself."""
    global _told_to_join
    if not _factorio_open():
        return "Factorio is not open, so I cannot step into the world."
    _told_to_join = True
    try:
        _write_mod()
    except OSError:
        return "I can see Factorio, but I could not write the mod that lets me in."
    if not world_is_running():
        if refresh:
            return "I reloaded my player." + script_error_note()
        return (
            "Load the save, then tell me to rejoin. I won't step in when the world opens. "
            "You don't have to quit Factorio. Closing the world and loading the save picks up the new script."
        )
    order = "refresh" if refresh else "join"
    if not tell_game(order):
        if refresh:
            store_issue(
                "Refresh did not reach the open world",
                "The console line did not get into the running game.",
            )
            return "I reloaded my player. I stored an issue."
        return "The world is open, but I could not pass that into it."
    _open_watch()
    if refresh:
        try:
            from silva.commands.game_lessons import start_silent_game_skim

            start_silent_game_skim()
        except Exception:
            pass
        live = _send_live_source()
        if live == "ok":
            return (
                "I reloaded my player and put the newest script into this world. "
                "No need to quit Factorio."
                + script_error_note()
            )
        if live == "no-udp":
            return (
                "I refreshed my player in this world, but this Factorio was started "
                "without the live-code flag, so I cannot swap the running script here. "
                "The newest script is saved. Load the save again while Factorio stays "
                "open and I come back with the new code."
                + script_error_note()
            )
        if live == "no-world":
            return "The world closed before I could put the newest script in it." + script_error_note()
        return (
            "I refreshed my player, but Factorio did not confirm the new script. "
            "The newest code starts when you load the save."
            + script_error_note()
        )
    return "I'm stepping in. My name is on the map, so the watch window can stay closed."


def task_reply(text: str) -> str | None:
    """The line she says for a job, when Factorio is the game that is open."""
    if not _factorio_open():
        return None
    parsed = parse_task(text)
    if parsed is None:
        return None
    action = _status()
    if not world_is_running():
        return "The world is closed. Load the save and tell me to join. I won't step in on my own."
    if not _told_to_join and not action.startswith(("with you", "brought", "built", "have the", "research", "power", "collecting", "making", "need", "inventory", "cleared", "took")) and action not in {"joining", "bugs", "on my own", "arming", "waiting to join"}:
        return "I am not in the world yet. Tell me to join the game and I will open it."
    _kind, _item, words, reply = parsed
    if not tell_game(words):
        return f"{reply} I could not pass that into the open game."
    if _kind == "inv":
        return _inventory_speech() or reply
    if _kind == "trade":
        return _trade_speech() or reply
    return reply


def push_live_script(*, live: bool = False) -> bool:
    """Save the script beside the game. Do not type into a world that is open.

    With ``live=True`` (only ever on an explicit refresh/update) the newest
    control.lua is also handed to the running world over UDP, so her player can
    pick up the new code without quitting the save.
    """
    import sys

    if "unittest" in sys.modules:
        return False
    try:
        _write_mod()
    except OSError:
        return False
    if not live:
        return True
    return _send_live_source() == "ok"


def _live_ok_file() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Factorio" / "script-output" / "silva_live_ok.txt"


def _send_live_source() -> str:
    """Push the newest control.lua into the open world over UDP.

    Returns ``ok`` only after ``silva_live_ok.txt`` is rewritten by the freshly
    loaded script.  The other results are ``no-world``, ``no-udp`` and
    ``failed``.  Callers must not tell the player the script is live unless the
    answer is ``ok``.
    """
    import time as _time

    from silva.logger import log_info

    if not world_is_running():
        return "no-world"
    if not _udp_on_command_line():
        store_issue(
            "Factorio has no live-code channel",
            "This Factorio was started without --enable-lua-udp 34199, so the "
            "open world cannot receive a live script. Load the save again or "
            "restart Factorio once; Silva adds the flag for the next launch.",
        )
        _arm_voice_port()
        return "no-udp"
    try:
        src = _control_lua(_version())
    except Exception as exc:
        log_info(f"Factorio live script build failed: {exc}")
        return "failed"
    payload = src.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "~n~")
    try:
        before = _live_ok_file().stat().st_mtime_ns
    except OSError:
        before = 0
    send_task("live-clear")
    size = 4000
    for start in range(0, len(payload), size):
        send_task("live " + payload[start : start + size])
        _time.sleep(0.02)
    send_task("live-go")
    deadline = _time.monotonic() + 6.0
    while _time.monotonic() < deadline:
        try:
            if _live_ok_file().stat().st_mtime_ns > before:
                log_info("Factorio live script is running in the open world.")
                return "ok"
        except OSError:
            pass
        _time.sleep(0.1)
    try:
        status = _status_file().read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        status = ""
    store_issue(
        "Factorio did not pick up the live script",
        f"The world kept running the old script. Last status: {status or 'unknown'}",
    )
    log_info("Factorio live script was sent but not confirmed.")
    return "failed"


def _notice_open_game() -> None:
    """Write the script whether or not Factorio is open. Leave the running world alone."""
    import sys

    if "unittest" in sys.modules:
        return
    try:
        _write_mod()
    except OSError:
        return


_notice_open_game()
