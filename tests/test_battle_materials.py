from app import battlefield, battle_director
from app.battle_materials import CATALOG
from app.combat_v2.interface import terrain_view
from types import SimpleNamespace


def test_encounter_tool_and_terrain_share_visual_vocabulary():
    tool = battle_director.START_TOOL["function"]["parameters"]["properties"]["map"]
    fields = tool["properties"]
    assert fields["theme"]["enum"] == list(CATALOG["themes"])
    assert "theme" not in tool["required"]
    for key, group in [("regions", "floors"), ("obstacles", "walls")]:
        spec = fields[key]["items"]
        assert spec["properties"]["material"]["enum"] == list(CATALOG[group])
        assert "material" not in spec["required"]


def test_materials_round_trip_without_changing_collision_or_elevation():
    raw = dict(width=4, height=4, regions=[dict(id="trail", elevation_ft=5, runs=[[y, 0, 4] for y in range(4)])],
               obstacles=[{"id":"fence", "kind":"wall", "from":{"x":0,"y":5}, "to":{"x":10,"y":5}}])
    legacy = battlefield.validate(raw)
    raw["theme"] = "forest"
    raw["regions"][0]["material"] = "dirt_road"
    raw["obstacles"][0]["material"] = "palisade"
    terrain = battlefield.validate(raw)
    projection = terrain_view(SimpleNamespace(terrain=terrain, objects={}))
    assert projection.pop("scene_entities") == []
    assert battlefield.validate(projection) == terrain
    assert projection.pop("theme") == "forest"
    assert projection["regions"][0].pop("material") == "dirt_road"
    assert projection["obstacles"][0].pop("material") == "palisade"
    assert projection == legacy
    raw["theme"] = "unknown"
    raw["regions"][0]["material"] = "hedge"
    raw["obstacles"][0]["material"] = ["iron"]
    assert battlefield.validate(raw) == legacy
