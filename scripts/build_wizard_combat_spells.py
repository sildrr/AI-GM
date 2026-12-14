"""Reviewed wizard combat definitions. Never infer executable effects from prose.

This generator writes only its own batch; existing shared definitions are retained.
Full source completeness is separate from runtime instruction support.
"""

import json
from pathlib import Path
from build_rule_batch01 import c, r, op, scale, spell, recipient, actor_param, each, roll, derived, condition, cost
from build_rule_batch01 import program as make_program
from app.rule_paths import relative_path

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "rules/dnd2024/executor/live/rules/shared/spells"


def damage(amount, kind, identifier="damage"):
    return dict(id=identifier, type="damage", subject="target", amount=amount, damage_type=kind)


def saving_damage(ability, count, sides, kind):
    return [
        roll("damage_roll", count, sides, sharing="per_cast"),
        each([
            dict(id="save", type="test", kind="save", subject="target", ability=ability,
                 dc=r("actor.spell_dc"), tags=["spell"]),
            dict(id="resolve_save", type="branch", condition=r("roll.save.success"),
                 then=[damage(op("floor", op("divide", r("roll.damage_roll.total"), c(2))), kind, "half")],
                 otherwise=[damage(r("roll.damage_roll.total"), kind)]),
        ]),
    ]


def documents():
    out = {}
    from app.rule_mechanics import DAMAGE_STAGES

    out["true-strike"] = spell("true-strike", "克敌先击", 0, "divination",
        ["bard", "artificer", "sorcerer", "wizard", "warlock"], [
            dict(id="strike", type="weapon_attack", ability="spellcasting", spell_attack=True,
                 extra_damage_dice=scale("actor.level", [(1, 0), (5, 1), (11, 2), (17, 3)]), extra_damage_sides=6),
        ], target=dict(entity="creature", parameter="target", relation="other"), parameters=[
            dict(id="target", kind="actor", label="攻击目标", minimum=1, maximum=1),
            dict(id="weapon", kind="text", label="持握且熟练的武器"),
            dict(id="damage_type", kind="option", label="伤害类型", options=["weapon", "radiant"])],
        components=(False, True, True))
    out["true-strike"]["binding"]["source_complete"] = False
    out["true-strike"]["definition"]["components"]["focus_substitution"] = False

    missile_id = "spell.magic_missile"
    missile_components = dict(id=missile_id + ".components", kind="material_casting", applies_to=[missile_id],
        verbal=True, somatic=True, free_hand="required", requirements=[], consume_at="attempt",
        inventory_owner="caster", failure_releases_reservation=True)
    missile_count = op("add", r("choice.slot"), c(2))
    out["magic-missile"] = spell("magic-missile", "魔法飞弹", 1, "evocation", ["sorcerer", "wizard"], [
        dict(id="components", type="consume_components", spec_id=missile_components["id"]),
        dict(id="missiles", type="repeat", count=missile_count, allocation_parameter="missiles", steps=[
            roll("missile", c(1), 4, add=c(1), sharing="per_attack"),
            damage(r("roll.missile.total"), "force"),
        ]),
    ], target=recipient(11, range_ft=c(120), requires_sight=True) | dict(maximum=missile_count),
        parameters=[actor_param(11), dict(id="missiles", kind="allocation", label="每个目标的飞弹数量", required=False)],
        components=(True, True, False), mechanics=[missile_components])

    weak_id = "spell.ray_of_enfeeblement"
    weak_duration = dict(kind="seconds", amount=c(60), concentration=True)
    weak_material = dict(id=weak_id + ".components", kind="material_casting", applies_to=[weak_id],
        verbal=True, somatic=True, free_hand="required", requirements=[], consume_at="attempt",
        inventory_owner="caster", failure_releases_reservation=True)
    weak_success = dict(id=weak_id + ".glancing", kind="ongoing_effects", applies_to=[weak_id],
        source_definition_id=weak_id, duration=dict(kind="rounds",amount=c(1),tick="owner_turn_start",concentration=True),
        test_modifiers=[dict(kinds=["attack"],mode="disadvantage",uses=1)])
    weak_failure = dict(id=weak_id + ".weakness", kind="ongoing_effects", applies_to=[weak_id],
        source_definition_id=weak_id,
        duration=dict(**weak_duration,repeat_save=dict(at="target_turn_end",ability="con",dc=r("actor.spell_dc"),end_on_success=True)),
        test_modifiers=[dict(kinds=["attack","save","check"],abilities=["str"],mode="disadvantage")],
        damage_roll_penalty=dict(count=1,sides=8))
    out["ray-of-enfeeblement"] = spell("ray-of-enfeeblement", "衰弱射线", 2, "necromancy", ["warlock","wizard"], [
        dict(id="components",type="consume_components",spec_id=weak_material["id"]),
        dict(id="save",type="test",kind="save",subject="target",ability="con",dc=r("actor.spell_dc"),tags=["spell"]),
        dict(id="result",type="branch",condition=r("roll.save.success"),
             then=[dict(id="glancing",type="ongoing_effect",operation="install",spec_id=weak_success["id"])],
             otherwise=[dict(id="weakness",type="ongoing_effect",operation="install",spec_id=weak_failure["id"])])
    ], target=recipient(range_ft=c(60)), parameters=[actor_param()],components=(True,True,False),
        duration=weak_duration,mechanics=[weak_material,weak_success,weak_failure],group=weak_id)

    touch_id = "spell.vampiric_touch"
    touch_action = "action.vampiric_touch_attack"
    touch_duration = dict(kind="seconds", amount=c(60), concentration=True)
    touch_material = dict(id=touch_id + ".components", kind="material_casting", applies_to=[touch_id],
        verbal=True, somatic=True, free_hand="required", requirements=[], consume_at="attempt",
        inventory_owner="caster", failure_releases_reservation=True)
    touch_link = dict(id=touch_id + ".hand", kind="ongoing_effects", applies_to=[touch_id, touch_action],
        source_definition_id=touch_id, duration=touch_duration,
        continuation_action=touch_action, continuation_program="touch", continuation_parameters=["recipient"])
    touch_steps = [
        dict(id="attack", type="test", kind="attack", subject="actor", dc=r("target.ac"), tags=["spell", "melee"]),
        dict(id="hit", type="branch", condition=r("roll.attack.success"), then=[
            roll("damage_roll", r("choice.slot"), 6),
            damage(r("roll.damage_roll.total"), "necrotic", "drain"),
            dict(id="living", type="branch", condition=op("not", r("actor.dead")), then=[
                dict(id="recovery", type="heal", subject="actor",
                     amount=op("floor", op("divide", r("roll.drain.applied"), c(2)))),
            ]),
        ]),
    ]
    out["vampiric-touch"] = spell("vampiric-touch", "吸血鬼之触", 3, "necromancy",
        ["sorcerer", "warlock", "wizard"], [
            dict(id="components", type="consume_components", spec_id=touch_material["id"]),
            dict(id="hand", type="ongoing_effect", operation="install", spec_id=touch_link["id"], subject="actor"),
            *touch_steps,
        ], target=recipient(range_ft=c(5)), parameters=[actor_param()], components=(True, True, False),
        duration=touch_duration, mechanics=[touch_material, touch_link], group=touch_id)
    touch = make_program(touch_steps, target=recipient(range_ft=c(5)))
    touch.update(id="touch")
    out["vampiric-touch"]["definition"]["programs"].append(touch)
    out["vampiric-touch-attack"] = dict(source_entry="spell:vampiric-touch", mechanics=[], definition=dict(
        id=touch_action, name="吸血鬼之触：再次攻击", kind="action", tags=["magic"], parameters=[actor_param()],
        triggers=[dict(id="use", event="activate")], mechanic_ids=[touch_link["id"]],
        programs=[make_program([dict(id="touch", type="ongoing_effect", operation="continue", spec_id=touch_link["id"])],
                               target=recipient(range_ft=c(5)), costs=[cost("action")])]),
        binding=dict(op="feature", key="vampiric_touch_attack", combat_only=True, source_complete=True,
                     description="后续回合以魔法动作再次近战法术攻击触及内生物，命中后恢复实际暗蚀伤害的一半。"))

    fog_id = "spell.fog_cloud"
    fog_duration = dict(kind="seconds", amount=c(3600), concentration=True)
    fog_area = dict(shape="sphere", origin="point", point_parameter="point", radius_ft=20,
                    radius_multiplier=r("choice.slot"), include_origin=True)
    fog_material = dict(id=fog_id + ".components", kind="material_casting", applies_to=[fog_id],
        verbal=True, somatic=True, free_hand="required", requirements=[], consume_at="attempt",
        inventory_owner="caster", failure_releases_reservation=True)
    fog_zone = dict(id=fog_id + ".fog", kind="persistent_zones", applies_to=[fog_id],
        source_definition_id=fog_id, geometry=fog_area, anchor="fixed", duration=fog_duration,
        affects=["creature"], movement="normal", sight="heavily_obscured", dispersed_by_strong_wind=True)
    out["fog-cloud"] = spell("fog-cloud", "云雾术", 1, "conjuration", ["druid", "ranger", "sorcerer", "wizard"],
        [dict(id="components", type="consume_components", spec_id=fog_material["id"]),
         dict(id="fog", type="create_zone", spec_id=fog_zone["id"], point_parameter="point")],
        target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(120), area=fog_area),
        parameters=[dict(id="point", kind="point", label="浓雾中心")], components=(True, True, False),
        duration=fog_duration, mechanics=[fog_material, fog_zone], group=fog_id)

    gust_id = "spell.gust_of_wind"
    gust_duration = dict(kind="seconds", amount=c(60), concentration=True)
    gust_area = dict(shape="line", origin="actor", direction_parameter="direction", length_ft=60, width_ft=10)
    gust_material = dict(id=gust_id + ".components", kind="material_casting", applies_to=[gust_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="bean_seed", tags=["material.gust_of_wind"], quantity=1,
                           consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    gust_zone = dict(id=gust_id + ".zone", kind="persistent_zones", applies_to=[gust_id],
        source_definition_id=gust_id, geometry=gust_area, anchor="owner", duration=gust_duration,
        affects=["creature"], movement="normal", sight="normal",
        predicates=[op("ne", r("target.id"), r("actor.id"))],
        callbacks=[dict(event="created", program="gust"),
                   dict(event="turn_end", program="gust")])
    gust_program = make_program([
        dict(id="save", type="test", kind="save", subject="target", ability="str", dc=r("actor.spell_dc"), tags=["spell"]),
        dict(id="failed", type="branch", condition=op("not", r("roll.save.success")), then=[
            dict(id="push", type="push_away", distance_ft=c(15), direction_parameter="direction")]),
    ], target=recipient(requires_line_of_effect=False))
    gust_program.update(id="gust")
    out["gust-of-wind"] = spell("gust-of-wind", "造风术", 2, "evocation", ["druid", "ranger", "sorcerer", "wizard"], [
        dict(id="components", type="consume_components", spec_id=gust_material["id"]),
        dict(id="zone", type="create_zone", spec_id=gust_zone["id"])],
        target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(0), area=gust_area),
        parameters=[dict(id="direction", kind="direction", label="风向"),
                    dict(id="recipient", kind="actor", label="风道中的生物", required=False, maximum=100, supply_at="window")],
        components=(True, True, True), duration=gust_duration, mechanics=[gust_material, gust_zone], group=gust_id)
    out["gust-of-wind"]["definition"]["programs"].append(gust_program)
    out["gust-of-wind"]["binding"]["source_complete"] = False

    stink_id = "spell.stinking_cloud"
    stink_duration = dict(kind="seconds", amount=c(60), concentration=True)
    stink_area = dict(shape="sphere", origin="point", point_parameter="point", radius_ft=20, include_origin=True)
    stink_material = dict(id=stink_id + ".components", kind="material_casting", applies_to=[stink_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="rotten_egg", tags=["material.stinking_cloud"], quantity=1,
                           consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    stink_zone = dict(id=stink_id + ".zone", kind="persistent_zones", applies_to=[stink_id],
        source_definition_id=stink_id, geometry=stink_area, anchor="fixed", duration=stink_duration,
        affects=["creature"], movement="normal", sight="heavily_obscured", dispersed_by_strong_wind=True,
        callbacks=[dict(event="turn_start", program="stink")])
    stink_program = make_program([
        dict(id="save", type="test", kind="save", subject="target", ability="con", dc=r("actor.spell_dc"), tags=["spell"]),
        dict(id="failed", type="branch", condition=op("not", r("roll.save.success")), then=[
            dict(id="poisoned", type="condition", subject="target", operation="add", condition="poisoned"),
            dict(id="actions", type="combat_constraint", subject="target", restriction="no_actions", required_condition="poisoned"),
            dict(id="bonus", type="combat_constraint", subject="target", restriction="no_bonus", required_condition="poisoned")]),
    ], target=recipient(requires_line_of_effect=False), duration=dict(kind="rounds", amount=c(1), tick="target_turn_end", include_current_turn=True), group=stink_id)
    stink_program.update(id="stink")
    out["stinking-cloud"] = spell("stinking-cloud", "臭云术", 3, "conjuration", ["bard", "sorcerer", "wizard"], [
        dict(id="components", type="consume_components", spec_id=stink_material["id"]),
        dict(id="zone", type="create_zone", spec_id=stink_zone["id"], point_parameter="point")],
        target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(90), area=stink_area),
        parameters=[dict(id="point", kind="point", label="臭云中心"),
                    dict(id="recipient", kind="actor", label="臭云中的生物", required=False, maximum=100, supply_at="window")],
        components=(True, True, True),
        duration=stink_duration, mechanics=[stink_material, stink_zone], group=stink_id)
    out["stinking-cloud"]["definition"]["programs"].append(stink_program)
    out["stinking-cloud"]["binding"]["source_complete"] = False

    sleet_id = "spell.sleet_storm"
    sleet_duration = dict(kind="seconds", amount=c(60), concentration=True)
    sleet_area = dict(shape="cylinder", origin="point", point_parameter="point", radius_ft=20, height_ft=40, include_origin=True)
    sleet_material = dict(id=sleet_id + ".components", kind="material_casting", applies_to=[sleet_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="mini_umbrella", tags=["material.sleet_storm"], quantity=1,
                           consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    sleet_zone = dict(id=sleet_id + ".zone", kind="persistent_zones", applies_to=[sleet_id],
        source_definition_id=sleet_id, geometry=sleet_area, anchor="fixed", duration=sleet_duration,
        affects=["creature"], movement="difficult", sight="heavily_obscured",
        callbacks=[dict(event="created", program="sleet"),
                   dict(event="enter", program="sleet"),
                   dict(event="turn_start", program="sleet")])
    sleet_program = make_program([
        dict(id="save", type="test", kind="save", subject="target", ability="dex", dc=r("actor.spell_dc"), tags=["spell"]),
        dict(id="failed", type="branch", condition=op("not", r("roll.save.success")), then=[condition("prone", "add")]),
    ], target=recipient(requires_line_of_effect=False))
    sleet_program.update(id="sleet")
    out["sleet-storm"] = spell("sleet-storm", "雪雨暴", 3, "conjuration", ["druid", "sorcerer", "wizard"], [
        dict(id="components", type="consume_components", spec_id=sleet_material["id"]),
        dict(id="zone", type="create_zone", spec_id=sleet_zone["id"], point_parameter="point")],
        target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(150), area=sleet_area),
        parameters=[dict(id="point", kind="point", label="雪雨暴中心"),
                    dict(id="recipient", kind="actor", label="雪雨暴中的生物", required=False, maximum=100, supply_at="window")],
        components=(True, True, True), duration=sleet_duration, mechanics=[sleet_material, sleet_zone], group=sleet_id)
    out["sleet-storm"]["definition"]["programs"].append(sleet_program)
    out["sleet-storm"]["binding"]["source_complete"] = False

    darkness_id = "spell.darkness"
    darkness_duration = dict(kind="seconds", amount=c(600), concentration=True)
    darkness_area = dict(shape="sphere", origin="point", point_parameter="point", radius_ft=15,
                         include_origin=True)
    darkness_material = dict(id=darkness_id + ".components", kind="material_casting", applies_to=[darkness_id],
        verbal=True, somatic=False, free_hand="focus_hand_allowed",
        requirements=[dict(id="fur_and_coal", tags=["material.darkness"], quantity=1,
                           consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    darkness_zone = dict(id=darkness_id + ".zone", kind="persistent_zones", applies_to=[darkness_id],
        source_definition_id=darkness_id, geometry=darkness_area, anchor="fixed", duration=darkness_duration,
        affects=["creature"], movement="normal", sight="magical_darkness")
    out["darkness"] = spell("darkness", "黑暗术", 2, "evocation", ["sorcerer", "warlock", "wizard"],
        [dict(id="components", type="consume_components", spec_id=darkness_material["id"]),
         dict(id="darkness", type="create_zone", spec_id=darkness_zone["id"], point_parameter="point")],
        target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(60), area=darkness_area),
        parameters=[dict(id="point", kind="point", label="黑暗区域中心")], components=(True, False, True),
        duration=darkness_duration, mechanics=[darkness_material, darkness_zone], group=darkness_id)
    out["darkness"]["binding"]["source_complete"] = False

    dark_id = "spell.darkvision"
    dark_material = dict(id=dark_id + ".components", kind="material_casting", applies_to=[dark_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="carrot", tags=["material.darkvision"], quantity=1, consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    dark_sense = dict(id=dark_id + ".sight", kind="perception_knowledge", applies_to=[dark_id],
        senses=[dict(kind="darkvision", range_ft=c(150), blocked_by=["blindness", "total_cover"])],
        tracks=["visible"], audience="observer_controller")
    out["darkvision"] = spell("darkvision", "黑暗视觉", 2, "transmutation", ["druid", "ranger", "sorcerer", "wizard"],
        [dict(id="components", type="consume_components", spec_id=dark_material["id"]),
         each([dict(id="sight", type="apply_perception", spec_id=dark_sense["id"], subject="target")])],
        target=recipient(range_ft=c(5), willing=True), parameters=[actor_param()],
        components=(True, True, True), duration=dict(kind="seconds", amount=c(28800)),
        mechanics=[dark_material, dark_sense], group=dark_id)

    haste_id = "spell.haste"
    haste_duration = dict(kind="seconds", amount=c(60), concentration=True)
    haste_material = dict(id=haste_id + ".components", kind="material_casting", applies_to=[haste_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="licorice_root", tags=["material.haste"], quantity=1,
                           consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    haste_ac = derived(haste_id + ".statistics", haste_id, [
        dict(id="armor", statistic="ac", operation="add", value=c(2)),
        dict(id="speed", statistic="speed", operation="multiply", value=c(2))])
    haste_effect = dict(id=haste_id + ".effect", kind="ongoing_effects", applies_to=[haste_id],
        source_definition_id=haste_id, duration=haste_duration, end_callback_on_removal=True,
        test_modifiers=[dict(kinds=["save"], abilities=["dex"], mode="advantage")],
        callbacks=[dict(event="created", program="grant_haste_action"),
                   dict(event="turn_start", program="grant_haste_action"),
                   dict(event="ended", program="haste_lethargy")])
    haste_lethargy = derived(haste_id + ".lethargy", haste_id, [
        dict(id="speed", statistic="speed", operation="maximum", value=c(0))])
    haste_budget = dict(id=haste_id + ".action", kind="action_restrictions", applies_to=[haste_id],
        budget="action", amount=c(1), allowed_tags=["attack", "dash", "disengage", "hide", "utilize"],
        forbidden_tags=["magic"], expires="owner_turn_end", limit=dict(count=1, scope="owner_turn"))
    out["haste"] = spell("haste", "加速术", 3, "transmutation", ["sorcerer", "wizard"],
        [dict(id="components", type="consume_components", spec_id=haste_material["id"]),
         dict(id="armor", type="apply_derived", spec_id=haste_ac["id"], subject="target"),
         dict(id="effect", type="ongoing_effect", operation="install", spec_id=haste_effect["id"], subject="target")],
        target=recipient(range_ft=c(30), requires_sight=True, willing=True), parameters=[actor_param()],
        components=(True, True, True), duration=haste_duration,
        mechanics=[haste_material, haste_ac, haste_effect, haste_budget, haste_lethargy], group=haste_id)
    out["haste"]["definition"]["programs"].append(dict(
        id="grant_haste_action", trigger="use", target=recipient(), costs=[],
        steps=[dict(id="grant", type="grant_restricted_budget", spec_id=haste_budget["id"], subject="target")]))
    lethargy = make_program([
        dict(id="speed", type="apply_derived", spec_id=haste_lethargy["id"], subject="target"),
        dict(id="incapacitated", type="condition", condition="incapacitated", operation="add", subject="target"),
    ], target=recipient(requires_line_of_effect=False),
        duration=dict(kind="rounds", amount=c(1), tick="target_turn_end"), group=haste_id + ".lethargy")
    lethargy["id"] = "haste_lethargy"
    out["haste"]["definition"]["programs"].append(lethargy)
    out["haste"]["binding"]["source_complete"] = False

    fly_id = "spell.fly"
    fly_duration = dict(kind="seconds", amount=c(600), concentration=True)
    fly_material = dict(id=fly_id + ".components", kind="material_casting", applies_to=[fly_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="feather", tags=["material.fly"], quantity=1,
                           consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    fly_effect = dict(id=fly_id + ".effect", kind="ongoing_effects", applies_to=[fly_id],
        source_definition_id=fly_id, duration=fly_duration, flight_speed_ft=60)
    out["fly"] = spell("fly", "飞行术", 3, "transmutation", ["sorcerer", "wizard"], [
        dict(id="components", type="consume_components", spec_id=fly_material["id"]),
        each([dict(id="flight", type="ongoing_effect", operation="install", spec_id=fly_effect["id"], subject="target")]),
    ], target=recipient(7, range_ft=c(5), willing=True) | dict(maximum=op("subtract", r("choice.slot"), c(2))),
        parameters=[actor_param(7)], components=(True, True, True), duration=fly_duration,
        mechanics=[fly_material, fly_effect], group=fly_id)
    out["fly"]["binding"]["source_complete"] = False

    see_id = "spell.see_invisibility"
    see_material = dict(id=see_id + ".components", kind="material_casting", applies_to=[see_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="talc", tags=["material.see_invisibility"], quantity=1,
                           consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    see_sense = dict(id=see_id + ".sight", kind="perception_knowledge", applies_to=[see_id],
        senses=[dict(kind="see_invisible", range_ft=c(9999), blocked_by=["blindness", "total_cover", "opaque_surface"])],
        tracks=["visible"], audience="observer_controller")
    out["see-invisibility"] = spell("see-invisibility", "识破隐形", 2, "divination", ["bard", "sorcerer", "wizard"],
        [dict(id="components", type="consume_components", spec_id=see_material["id"]),
         dict(id="sight", type="apply_perception", spec_id=see_sense["id"], subject="actor")],
        target=dict(entity="self"), components=(True, True, True),
        duration=dict(kind="seconds", amount=c(3600)), mechanics=[see_material, see_sense], group=see_id)
    out["see-invisibility"]["binding"]["source_complete"] = False

    stone_id = "spell.stoneskin"
    stone_material = dict(id=stone_id + ".components", kind="material_casting", applies_to=[stone_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="diamond_dust", tags=["material.diamond_dust"], quantity=1,
                           minimum_value_cp_each=10000, consumed=True, allow_focus=False)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=False)
    out["stoneskin"] = spell("stoneskin", "石肤术", 4, "transmutation", ["druid", "ranger", "sorcerer", "wizard"], [
        dict(id="components", type="consume_components", spec_id=stone_material["id"]),
        each([dict(id="physical_resistance", type="combat_constraint", restriction="damage_resistance",
                   damage_types=["bludgeoning", "piercing", "slashing"])]),
    ], target=recipient(range_ft=c(5), willing=True), parameters=[actor_param()],
        components=(True, True, True), duration=dict(kind="seconds", amount=c(3600), concentration=True),
        mechanics=[stone_material], group=stone_id)

    fire_id = "spell.fire_shield"
    fire_duration = dict(kind="seconds", amount=c(600))
    fire_material = dict(id=fire_id + ".components", kind="material_casting", applies_to=[fire_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="phosphorus_or_firefly", tags=["material.fire_shield"], quantity=1, consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    fire_link = dict(id=fire_id + ".flames", kind="ongoing_effects", applies_to=[fire_id],
        source_definition_id=fire_id, duration=fire_duration, light=dict(bright_ft=10, dim_ft=10),
        resistances=[dict(damage_types=[kind], conditions=[op("eq", r("choice.shield"), c(mode))])
                     for mode, kind in [("warm", "cold"), ("chill", "fire")]],
        melee_hit_range_ft=5, callbacks=[dict(event="melee_hit_received", program="flare")])
    fire_steps = [dict(id="components", type="consume_components", spec_id=fire_material["id"]),
        dict(id="flames", type="ongoing_effect", operation="install", spec_id=fire_link["id"], subject="actor")]
    out["fire-shield"] = spell("fire-shield", "火焰护盾", 4, "evocation", ["druid", "sorcerer", "wizard"], fire_steps,
        parameters=[dict(id="shield", kind="option", label="护盾类型", options=["warm", "chill"]),
                    dict(id="recipient", kind="actor", label="近战命中者", maximum=1, required=False, supply_at="window")],
        components=(True, True, True), duration=fire_duration, mechanics=[fire_material, fire_link], group=fire_id)
    flare = make_program([roll("flare", c(2), 8),
        dict(id="warm", type="branch", condition=op("eq", r("choice.shield"), c("warm")),
             then=[damage(r("roll.flare.total"), "fire", "warm_damage")], otherwise=[damage(r("roll.flare.total"), "cold", "chill_damage")])],
        target=recipient(range_ft=c(5), requires_line_of_effect=False))
    flare["id"] = "flare"
    out["fire-shield"]["definition"]["programs"].append(flare)

    for key, name, rank, seconds, classes in [
        ("invisibility", "隐形术", 2, 3600, ["bard", "sorcerer", "warlock", "wizard"]),
        ("greater-invisibility", "高等隐形术", 4, 60, ["bard", "sorcerer", "wizard"]),
    ]:
        identifier = "spell." + key.replace("-", "_")
        ordinary = key == "invisibility"
        material = dict(id=identifier + ".components", kind="material_casting", applies_to=[identifier],
            verbal=True, somatic=True, free_hand="focus_hand_allowed" if ordinary else "required",
            requirements=([dict(id="eyelash", tags=["material.invisibility"], quantity=1, consumed=False, allow_focus=True)] if ordinary else []),
            consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
        grant = dict(id="invisible", type="condition", subject="target", condition="invisible", operation="add")
        if ordinary:
            grant["ends_on"] = ["attack_roll", "damage_dealt", "spell_cast"]
        doc = spell(key, name, rank, "illusion", classes,
            [dict(id="components", type="consume_components", spec_id=material["id"]), each([grant])],
            target=recipient(range_ft=c(5)), parameters=[actor_param(8 if ordinary else 1)],
            components=(True, True, ordinary), duration=dict(kind="seconds", amount=c(seconds), concentration=True),
            mechanics=[material], group=identifier)
        if ordinary:
            doc["definition"]["programs"][0]["target"]["maximum"] = op("subtract", r("choice.slot"), c(1))
        out[key] = doc

    vigor = []
    for sides in (6, 8, 10, 12):
        key = "vigor_" + str(sides)
        vigor.append(dict(id="die_" + str(sides), type="branch", condition=op("eq", r("actor.hit_die"), c(sides)), then=[
            roll(key, r("choice.dice"), sides, add=r("actor.spellcasting.modifier")),
            dict(id="heal_" + str(sides), type="heal", subject="actor", amount=op("max", c(0), r("roll." + key + ".total"))),
        ]))
    out["arcane-vigor"] = spell("arcane-vigor", "复苏秘法", 2, "abjuration", ["sorcerer", "wizard"], vigor,
        parameters=[dict(id="dice", kind="integer", label="消耗生命骰（至多法术位环阶）", minimum=1, maximum=9)],
        action="bonus", components=(True, True, False))
    out["arcane-vigor"]["definition"]["conditions"] = [op("le", r("choice.dice"), r("choice.slot")),
        op("any", *[op("eq", r("actor.hit_die"), c(sides)) for sides in (6,8,10,12)])]
    out["arcane-vigor"]["definition"]["programs"][0]["costs"].append(cost("hit_die", r("choice.dice"), "character.hit_dice"))

    mirror_id = "spell.mirror_image"
    mirror_duration = dict(kind="seconds", amount=c(60))
    mirrors = dict(id=mirror_id + ".decoys", kind="ongoing_effects", applies_to=[mirror_id],
        source_definition_id=mirror_id, duration=mirror_duration,
        decoys=dict(initial_count=3, die_sides=6, intercept_at_least=3, bypass_senses=["blindsight", "truesight"]))
    out["mirror-image"] = spell("mirror-image", "镜影术", 2, "illusion", ["bard", "sorcerer", "warlock", "wizard"],
        [dict(id="images", type="ongoing_effect", operation="install", subject="actor", spec_id=mirrors["id"])],
        components=(True, True, False), duration=mirror_duration, mechanics=[mirrors], group=mirror_id)

    control_duration = dict(kind="seconds", amount=c(60), concentration=True)
    sleep_id = "spell.sleep"
    sleep_area = dict(shape="sphere", origin="point", point_parameter="point", radius_ft=5, include_origin=True)
    sleep = dict(id=sleep_id + ".control", kind="ongoing_effects", applies_to=[sleep_id],
        source_definition_id=sleep_id, duration=control_duration, control=dict(
            save_ability="wis", save_dc=r("actor.spell_dc"),
            auto_success_if=["does_not_sleep", "exhaustion_immunity"], damage_response="end", rouse_range_ft=5,
            stages=[dict(granted_conditions=["incapacitated"], end_turn_save=True, next_stage_on_failure=1),
                    dict(granted_conditions=["unconscious"], potency=1)]))
    out["sleep"] = spell("sleep", "睡眠术", 1, "enchantment", ["bard", "sorcerer", "wizard"],
        [each([dict(id="drowsiness", type="ongoing_effect", operation="install", spec_id=sleep["id"])])],
        target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(60), area=sleep_area, selection_parameter="recipients"),
        parameters=[dict(id="point", kind="point", label="睡眠区域中心"),
                    dict(id="recipients", kind="actor", label="区域内选择的生物", required=False, minimum=0, maximum=100)],
        components=(True, True, True), duration=control_duration, mechanics=[sleep], group=sleep_id)

    laughter_id = "spell.hideous_laughter"
    laughter = dict(id=laughter_id + ".control", kind="ongoing_effects", applies_to=[laughter_id],
        source_definition_id=laughter_id, duration=control_duration, control=dict(
            save_ability="wis", save_dc=r("actor.spell_dc"), damage_response="save", damage_save_advantage=True,
            behavior="uncontrolled_laughter", stages=[dict(granted_conditions=["prone", "incapacitated"],
                prevent_self_stand=True, end_turn_save=True)]))
    out["hideous-laughter"] = spell("hideous-laughter", "塔莎狂笑术", 1, "enchantment", ["bard", "warlock", "wizard"],
        [each([dict(id="laughter", type="ongoing_effect", operation="install", spec_id=laughter["id"])])],
        target=recipient(9, range_ft=c(30), requires_sight=True) | dict(maximum=r("choice.slot")),
        parameters=[actor_param(9)], components=(True, True, True), duration=control_duration,
        mechanics=[laughter], group=laughter_id)
    out["hideous-laughter"]["binding"]["aliases"] = ["tasha-s-hideous-laughter"]

    pattern_id = "spell.hypnotic_pattern"
    pattern_area = dict(shape="cube", origin="point", point_parameter="point", length_ft=30, include_origin=True)
    pattern = dict(id=pattern_id + ".control", kind="ongoing_effects", applies_to=[pattern_id],
        source_definition_id=pattern_id, duration=control_duration, control=dict(save_ability="wis", save_dc=r("actor.spell_dc"),
            required_condition="charmed", damage_response="end", rouse_range_ft=5,
            stages=[dict(granted_conditions=["charmed", "incapacitated"], speed_zero=True)]))
    out["hypnotic-pattern"] = spell("hypnotic-pattern", "催眠图纹", 3, "illusion", ["bard", "sorcerer", "warlock", "wizard"],
        [each([dict(id="trance", type="ongoing_effect", operation="install", spec_id=pattern["id"])])],
        target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(120), area=pattern_area, area_requires_vision=True),
        parameters=[dict(id="point", kind="point", label="图纹区域中心")], components=(False, True, True),
        duration=control_duration, mechanics=[pattern], group=pattern_id)

    fear_id = "spell.fear"
    fear_duration = dict(kind="seconds", amount=c(60), concentration=True)
    fear_material = dict(id=fear_id + ".components", kind="material_casting", applies_to=[fear_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="white_feather", tags=["material.fear"], quantity=1,
                           consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    fear_control = dict(id=fear_id + ".control", kind="ongoing_effects", applies_to=[fear_id],
        source_definition_id=fear_id, duration=fear_duration,
        control=dict(save_ability="wis", save_dc=r("actor.spell_dc"),
                     required_condition="frightened",
                     stages=[dict(granted_conditions=["frightened"], end_turn_save=True,
                                  end_turn_save_requires_no_sight_to_source=True)]))
    fear_area = dict(shape="cone", origin="actor", direction_parameter="direction", length_ft=30)
    out["fear"] = spell("fear", "恐惧术", 3, "illusion", ["bard", "sorcerer", "warlock", "wizard"],
        [dict(id="components", type="consume_components", spec_id=fear_material["id"]),
         each([dict(id="terror", type="ongoing_effect", operation="install", spec_id=fear_control["id"])])],
        target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(0), area=fear_area),
        parameters=[dict(id="direction", kind="direction", label="恐惧锥方向")],
        components=(True, True, True), duration=fear_duration, mechanics=[fear_material, fear_control], group=fear_id)
    out["fear"]["binding"]["source_complete"] = False

    slow_id = "spell.slow"
    slow_duration = dict(kind="seconds", amount=c(60), concentration=True,
                         repeat_save=dict(at="target_turn_end", ability="wis",
                                          dc=r("actor.spell_dc"), end_on_success=True))
    slow_stats = derived(slow_id + ".statistics", slow_id, [
        dict(id="armor", statistic="ac", operation="add", value=c(-2)),
        dict(id="dexterity", statistic="save", selector="dex", operation="add", value=c(-2)),
        dict(id="speed", statistic="speed", operation="add",
             value=op("subtract", op("floor", op("divide", r("target.speed.current"), c(2))),
                       r("target.speed.current"))),
    ])
    slow_effect = dict(id=slow_id + ".effect", kind="ongoing_effects", applies_to=[slow_id],
        source_definition_id=slow_id, duration=slow_duration, somatic_failure_percent=25)
    slow_material = dict(id=slow_id + ".components", kind="material_casting", applies_to=[slow_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="molasses", tags=["material.slow"], quantity=1,
                           consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    slow_area = dict(shape="cube", origin="point", point_parameter="point", length_ft=40, include_origin=True)
    slow_steps = [dict(id="components", type="consume_components", spec_id=slow_material["id"]), each([
        dict(id="save", type="test", kind="save", subject="target", ability="wis",
             dc=r("actor.spell_dc"), tags=["spell"]),
        dict(id="failed", type="branch", condition=op("not", r("roll.save.success")), then=[
            dict(id="statistics", type="apply_derived", spec_id=slow_stats["id"], subject="target"),
            dict(id="effect", type="ongoing_effect", operation="install", spec_id=slow_effect["id"], subject="target"),
            dict(id="reactions", type="combat_constraint", subject="target", restriction="no_reactions"),
            dict(id="choice", type="combat_constraint", subject="target", restriction="one_action_or_bonus"),
            dict(id="attacks", type="combat_constraint", subject="target", restriction="single_attack_action"),
        ]),
    ])]
    out["slow"] = spell("slow", "迟缓术", 3, "transmutation",
        ["bard", "sorcerer", "wizard"], slow_steps,
        target=dict(entity="area", minimum=0, maximum=c(6), range_ft=c(120), area=slow_area,
                    selection_parameter="recipients"),
        parameters=[dict(id="point", kind="point", label="迟缓区域中心"),
                    dict(id="recipients", kind="actor", label="区域内选择的生物", required=False, minimum=0, maximum=6)],
        components=(True, True, True), duration=slow_duration,
        mechanics=[slow_stats, slow_effect, slow_material], group=slow_id)
    out["slow"]["binding"]["source_complete"] = False

    out["rouse"] = dict(source_entry="spell:sleep", mechanics=[], definition=dict(
        id="action.rouse", name="摇醒生物", kind="action", tags=["nonmagic"], parameters=[actor_param()],
        triggers=[dict(id="use", event="activate")], mechanic_ids=[],
        programs=[make_program([dict(id="rouse", type="rouse_control")],
            target=recipient(range_ft=c(5), relation="other"), costs=[cost("action")])]),
        binding=dict(op="action", key="rouse", combat_only=True,
            description="消耗动作摇醒5尺内受可唤醒法术影响的另一名生物。"))

    retreat_id = "spell.expeditious_retreat"
    retreat_action = "action.expeditious_retreat_dash"
    retreat_duration = dict(kind="seconds", amount=c(600), concentration=True)
    retreat_link = dict(id=retreat_id + ".dash", kind="ongoing_effects", applies_to=[retreat_id, retreat_action],
        source_definition_id=retreat_id, duration=retreat_duration,
        continuation_action=retreat_action, continuation_program="dash", subsequent_turns_only=False)
    dash = dict(id="movement", type="grant_budget", subject="actor", budget="movement",
                amount=r("actor.speed.maximum"), allowed_actions=["move"])
    out["expeditious-retreat"] = spell("expeditious-retreat", "脚底抹油", 1, "transmutation",
        ["sorcerer", "warlock", "wizard"], [dash,
            dict(id="control", type="ongoing_effect", operation="install", spec_id=retreat_link["id"], subject="actor")],
        action="bonus", components=(True, True, False), duration=retreat_duration,
        mechanics=[retreat_link], group=retreat_id)
    retreat_dash = make_program([dash])
    retreat_dash.update(id="dash")
    out["expeditious-retreat"]["definition"]["programs"].append(retreat_dash)
    out["expeditious-retreat-dash"] = dict(source_entry="spell:expeditious-retreat", mechanics=[], definition=dict(
        id=retreat_action, name="脚底抹油：疾走", kind="action", tags=["movement"], parameters=[],
        triggers=[dict(id="use", event="activate")], mechanic_ids=[retreat_link["id"]],
        programs=[make_program([dict(id="dash", type="ongoing_effect", operation="continue", spec_id=retreat_link["id"])],
                               costs=[cost("bonus")])]),
        binding=dict(op="feature", key="expeditious_retreat_dash", combat_only=True, source_complete=True,
                     description="法术持续期间，以附赠动作疾走；增加等同当前速度的本回合移动预算。"))

    wave_area = dict(shape="cube", origin="actor", length_ft=15, include_origin=False,
        cube_origin="face", direction_parameter="direction", face_horizontal_parameter="face_horizontal",
        face_vertical_parameter="face_vertical", face_rotation_parameter="face_rotation")
    out["thunderwave"] = spell("thunderwave", "雷鸣波", 1, "evocation", ["bard", "druid", "sorcerer", "wizard"], [
        dict(id="noise", type="emit_sound", radius_ft=c(300), description="雷鸣波的雷霆巨响，可在300尺内听见。"),
        roll("thunder_damage", op("add", c(1), r("choice.slot")), 8, sharing="per_cast"),
        each([
            dict(id="save", type="test", kind="save", subject="target", ability="con", dc=r("actor.spell_dc"), tags=["spell"]),
            dict(id="saved", type="branch", condition=r("roll.save.success"),
                then=[damage(op("floor", op("divide", r("roll.thunder_damage.total"), c(2))), "thunder", "half")],
                otherwise=[damage(r("roll.thunder_damage.total"), "thunder"), dict(id="push", type="push_away", distance_ft=c(10))]),
        ]),
        dict(id="objects", type="push_area_objects", distance_ft=c(10)),
    ], target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(0), area=wave_area),
        parameters=[dict(id="direction", kind="direction", label="雷鸣波方向"),
            dict(id="face_horizontal", kind="number", label="源点距立方体左侧边缘（尺）", minimum=0, maximum=15, required=False, default=7.5),
            dict(id="face_vertical", kind="number", label="源点距立方体底边（尺）", minimum=0, maximum=15, required=False, default=0.0),
            dict(id="face_rotation", kind="number", label="立方体绕施法方向旋转（度）", minimum=0, maximum=360, required=False, default=0.0)],
        components=(True, True, False))

    thunder_area = dict(shape="emanation", origin="actor", radius_ft=5, include_origin=False)
    thunder_count = scale("actor.level", [(1, 1), (5, 2), (11, 3), (17, 4)])
    potent_thunder = op("all", op("eq", r("actor.class_id"), c("wizard")),
                       op("eq", r("actor.subclass"), c("evoker")), op("ge", r("actor.level"), c(3)))
    out["thunderclap"] = spell("thunderclap", "鸣雷破", 0, "evocation",
        ["bard", "druid", "sorcerer", "warlock", "wizard"], [
            dict(id="noise", type="emit_sound", radius_ft=c(100), description="鸣雷破的巨大声响，可在100尺内听见。"),
            roll("thunder_damage", thunder_count, 6, sharing="per_cast"),
            each([dict(id="save", type="test", kind="save", subject="target", ability="con", dc=r("actor.spell_dc"), tags=["spell"]),
                  dict(id="resolve_save", type="branch", condition=op("not", r("roll.save.success")),
                       then=[damage(r("roll.thunder_damage.total"), "thunder")],
                       otherwise=[dict(id="potent", type="branch", condition=potent_thunder,
                           then=[damage(op("floor", op("divide", r("roll.thunder_damage.total"), c(2))), "thunder", "half")])])]),
        ], target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(0), area=thunder_area),
        components=(False, True, False))

    knife_burst = dict(entity="area", parameter="recipient", minimum=0, maximum=c(100),
        requires_line_of_effect=False,
        area=dict(shape="sphere", origin="target", radius_ft=5, include_origin=True))
    out["ice-knife"] = spell("ice-knife", "冰刃", 1, "conjuration", ["druid", "sorcerer", "wizard"], [
        dict(id="attack", type="test", kind="attack", subject="actor", dc=r("target.ac"), tags=["spell", "ranged"]),
        dict(id="hit", type="branch", condition=r("roll.attack.success"),
             then=[roll("impact_damage", c(1), 10), damage(r("roll.impact_damage.total"), "piercing", "impact")]),
        dict(id="burst", type="for_each_area", target=knife_burst, steps=[
            roll("cold_damage", op("add", c(1), r("choice.slot")), 6, sharing="per_cast"),
            dict(id="save", type="test", kind="save", subject="target", ability="dex", dc=r("actor.spell_dc"), tags=["spell"]),
            dict(id="failed", type="branch", condition=op("not", r("roll.save.success")),
                 then=[damage(r("roll.cold_damage.total"), "cold", "explosion")])]),
    ], target=recipient(range_ft=c(60)), parameters=[actor_param()], components=(False, True, True))

    web_id = "spell.web"
    web_action = "action.web_escape"
    web_area = dict(shape="cube", origin="point", point_parameter="point", length_ft=20, include_origin=True)
    web_zone = dict(id=web_id + ".zone", kind="persistent_zones", applies_to=[web_id, web_action],
        source_definition_id=web_id,
        geometry=web_area, anchor="fixed", surface_depth_ft=5,
        duration=dict(kind="seconds", amount=c(3600), concentration=True), affects=["creature"],
        movement="difficult", sight="obscured",
        escape=dict(action_id=web_action, condition="restrained", ability="str", skill="athletics", dc=r("actor.spell_dc")),
        callbacks=[dict(event="enter", program="entangle", limit=dict(count=1, scope="turn", key_by=[r("target.id")])),
                   dict(event="turn_start", program="entangle")])
    out["web"] = spell("web", "蛛网术", 2, "conjuration", ["sorcerer", "wizard"],
        [dict(id="webs", type="create_zone", spec_id=web_zone["id"], point_parameter="point")],
        target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(60), area=web_area),
        parameters=[dict(id="point", kind="point", label="蛛网区域中心"),
                    dict(id="recipient", kind="actor", label="蛛网触发生物", required=False, maximum=100, supply_at="window")],
        components=(True, True, True), mechanics=[web_zone],
        duration=dict(kind="seconds", amount=c(3600), concentration=True), group=web_id)
    entangle = make_program([
        dict(id="save", type="test", kind="save", subject="target", ability="dex", dc=r("actor.spell_dc"), tags=["spell"]),
        dict(id="failed", type="branch", condition=op("not", r("roll.save.success")), then=[
            dict(id="restrain", type="condition", subject="target", operation="add", condition="restrained", bound_zone=r("event.effect.id"))]),
    ], target=recipient(requires_line_of_effect=False), duration=dict(kind="permanent"), group=web_id)
    entangle.update(id="entangle")
    out["web"]["definition"]["programs"].append(entangle)
    out["web"]["binding"]["source_complete"] = False  # Floor layer only; unsupported spans/collapse and flammability remain.
    out["web-escape"] = dict(source_entry="spell:web", mechanics=[], definition=dict(
        id=web_action, name="挣脱蛛网", kind="action", tags=["nonmagic"], parameters=[],
        triggers=[dict(id="use", event="activate")], mechanic_ids=[web_zone["id"]],
        programs=[make_program([dict(id="escape", type="escape_zone", spec_id=web_zone["id"])], costs=[cost("action")])]),
        binding=dict(op="feature", key="web_escape", combat_only=True, source_complete=True,
                     description="消耗动作进行力量（运动）检定，成功解除这片蛛网施加的束缚。"))

    tentacle_id = "spell.black_tentacles"
    tentacle_action = "action.black_tentacles_escape"
    tentacle_area = dict(shape="cube", origin="point", point_parameter="point", length_ft=20, include_origin=True)
    tentacle_material = dict(id=tentacle_id + ".components", kind="material_casting", applies_to=[tentacle_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="tentacle", tags=["material.black_tentacles"], quantity=1,
                           consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    tentacle_zone = dict(id=tentacle_id + ".zone", kind="persistent_zones", applies_to=[tentacle_id, tentacle_action],
        source_definition_id=tentacle_id, geometry=tentacle_area, anchor="fixed", surface_depth_ft=5,
        duration=dict(kind="seconds", amount=c(60), concentration=True), affects=["creature"],
        movement="difficult", sight="normal", release_bound_conditions_on_leave=False,
        escape=dict(action_id=tentacle_action, condition="restrained", ability="str", skill="athletics", dc=r("actor.spell_dc")),
        callbacks=[dict(event="created", program="entangle", limit=dict(count=1, scope="turn", key_by=[r("target.id")])),
                   dict(event="enter", program="entangle", limit=dict(count=1, scope="turn", key_by=[r("target.id")])),
                   dict(event="turn_end", program="entangle", limit=dict(count=1, scope="turn", key_by=[r("target.id")]))])
    tentacle_program = make_program([
        dict(id="save", type="test", kind="save", subject="target", ability="str", dc=r("actor.spell_dc"), tags=["spell"]),
        dict(id="failed", type="branch", condition=op("not", r("roll.save.success")), then=[
            roll("damage_roll", c(3), 6), damage(r("roll.damage_roll.total"), "bludgeoning"),
            dict(id="restrain", type="condition", subject="target", operation="add", condition="restrained", bound_zone=r("event.effect.id"))]),
    ], target=recipient(requires_line_of_effect=False), duration=dict(kind="permanent"), group=tentacle_id)
    tentacle_program.update(id="entangle")
    out["black-tentacles"] = spell("black-tentacles", "艾伐黑触手", 4, "conjuration", ["wizard"], [
        dict(id="components", type="consume_components", spec_id=tentacle_material["id"]),
        dict(id="zone", type="create_zone", spec_id=tentacle_zone["id"], point_parameter="point")],
        target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(90), area=tentacle_area),
        parameters=[dict(id="point", kind="point", label="触手区域中心"),
                    dict(id="recipient", kind="actor", label="触手触发生物", required=False, maximum=100, supply_at="window")],
        components=(True, True, True), duration=dict(kind="seconds", amount=c(60), concentration=True),
        mechanics=[tentacle_material, tentacle_zone], group=tentacle_id)
    out["black-tentacles"]["definition"]["programs"].append(tentacle_program)
    out["black-tentacles"]["binding"]["source_complete"] = False
    out["black-tentacles"]["binding"]["aliases"] = ["evard-s-black-tentacles"]
    out["black-tentacles-escape"] = dict(source_entry="spell:black-tentacles", mechanics=[], definition=dict(
        id=tentacle_action, name="艾伐黑触手：挣脱", kind="action", tags=["nonmagic"], parameters=[],
        triggers=[dict(id="use", event="activate")], mechanic_ids=[tentacle_zone["id"]],
        programs=[make_program([dict(id="escape", type="escape_zone", spec_id=tentacle_zone["id"])], costs=[cost("action")])]),
        binding=dict(op="feature", key="black_tentacles_escape", combat_only=True, source_complete=True,
                     description="消耗动作进行力量（运动）检定，成功解除这片触手施加的束缚。"))

    cloud_id = "spell.cloud_of_daggers"
    cloud_action = "action.cloud_of_daggers_move"
    cloud_area = dict(shape="cube", origin="point", point_parameter="point", length_ft=5, include_origin=True)
    cloud_duration = dict(kind="seconds", amount=c(60), concentration=True)
    cloud = dict(id=cloud_id + ".zone", kind="persistent_zones", applies_to=[cloud_id],
        geometry=cloud_area, anchor="fixed", duration=cloud_duration, affects=["creature"],
        movement="normal", sight="normal", relocation_range_ft=30,
        callbacks=[dict(event=event, program="cut", limit=dict(count=1, scope="turn", key_by=[r("target.id")]))
                   for event in ["created", "enter", "turn_end"]])
    cloud_link = dict(id=cloud_id + ".control", kind="ongoing_effects", applies_to=[cloud_id, cloud_action],
        source_definition_id=cloud_id, duration=cloud_duration, required_zone_id=cloud["id"],
        continuation_action=cloud_action, continuation_program="shift", continuation_parameters=["point"])
    out["cloud-of-daggers"] = spell("cloud-of-daggers", "匕首之云", 2, "conjuration", ["bard", "sorcerer", "warlock", "wizard"],
        [dict(id="cloud", type="create_zone", spec_id=cloud["id"], point_parameter="point"),
         dict(id="control", type="ongoing_effect", operation="install", spec_id=cloud_link["id"], subject="actor")],
        target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(60), area=cloud_area),
        parameters=[dict(id="point", kind="point", label="匕首区域中心"),
                    dict(id="recipient", kind="actor", label="区域伤害接收者", required=False, maximum=100, supply_at="window")],
        components=(True, True, True), duration=cloud_duration, mechanics=[cloud, cloud_link], group=cloud_id)
    cut = make_program([roll("cuts", op("multiply", c(2), r("choice.slot")), 4), damage(r("roll.cuts.total"), "slashing")],
        target=recipient(requires_line_of_effect=False))
    cut.update(id="cut")
    shift = make_program([dict(id="shift", type="relocate_zone", spec_id=cloud["id"], point_parameter="point")])
    shift.update(id="shift")
    out["cloud-of-daggers"]["definition"]["programs"].extend([cut, shift])
    out["cloud-of-daggers-move"] = dict(source_entry="spell:cloud-of-daggers", mechanics=[], definition=dict(
        id=cloud_action, name="匕首之云：传送区域", kind="action", tags=["magic"],
        parameters=[dict(id="point", kind="point", label="传送落点")], triggers=[dict(id="use", event="activate")],
        mechanic_ids=[cloud_link["id"]], programs=[make_program([
            dict(id="move_cloud", type="ongoing_effect", operation="continue", spec_id=cloud_link["id"])], costs=[cost("action")])]),
        binding=dict(op="feature", key="cloud_of_daggers_move", combat_only=True, source_complete=True,
                     description="后续回合以魔法动作将原匕首区域传送至多30尺，不再次施法。"))

    sphere_id = "spell.flaming_sphere"
    sphere_action = "action.flaming_sphere_move"
    sphere_area = dict(shape="sphere", origin="point", point_parameter="point", radius_ft=5, include_origin=True)
    sphere_duration = dict(kind="seconds", amount=c(60), concentration=True)
    sphere_material = dict(id=sphere_id + ".components", kind="material_casting", applies_to=[sphere_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="wax_ball", tags=["material.flaming_sphere"], quantity=1,
                           consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    sphere_zone = dict(id=sphere_id + ".zone", kind="persistent_zones", applies_to=[sphere_id, sphere_action],
        source_definition_id=sphere_id, geometry=sphere_area, anchor="fixed", duration=sphere_duration,
        affects=["creature"], movement="normal", sight="normal", relocation_range_ft=30,
        requires_unoccupied_ground=True,
        callbacks=[dict(event=event, program="burn") for event in ["enter", "turn_end"]])
    sphere_link = dict(id=sphere_id + ".control", kind="ongoing_effects", applies_to=[sphere_id, sphere_action],
        source_definition_id=sphere_id, duration=sphere_duration, required_zone_id=sphere_zone["id"],
        continuation_action=sphere_action, continuation_program="move", continuation_parameters=["point"])
    out["flaming-sphere"] = spell("flaming-sphere", "炽焰法球", 2, "conjuration",
        ["druid", "sorcerer", "wizard"],
        [dict(id="components", type="consume_components", spec_id=sphere_material["id"]),
         dict(id="sphere", type="create_zone", spec_id=sphere_zone["id"], point_parameter="point"),
         dict(id="control", type="ongoing_effect", operation="install", spec_id=sphere_link["id"], subject="actor")],
        target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(60), area=sphere_area),
        parameters=[dict(id="point", kind="point", label="法球初始位置"),
                    dict(id="recipient", kind="actor", label="法球伤害目标", required=False, maximum=100, supply_at="window")],
        components=(True, True, True), duration=sphere_duration,
        mechanics=[sphere_material, sphere_zone, sphere_link], group=sphere_id)
    burn = make_program([
        roll("fire_damage", op("add", c(2), op("subtract", r("choice.slot"), c(2))), 6, sharing="per_cast"),
        dict(id="save", type="test", kind="save", subject="target", ability="dex", dc=r("actor.spell_dc"), tags=["spell"]),
        dict(id="resolve", type="branch", condition=r("roll.save.success"),
             then=[damage(op("floor", op("divide", r("roll.fire_damage.total"), c(2))), "fire", "half")],
             otherwise=[damage(r("roll.fire_damage.total"), "fire")])],
        target=recipient(requires_line_of_effect=False))
    burn.update(id="burn")
    out["flaming-sphere"]["definition"]["programs"].append(burn)
    move = make_program([dict(id="move", type="relocate_zone", spec_id=sphere_zone["id"], point_parameter="point")])
    move.update(id="move")
    out["flaming-sphere"]["definition"]["programs"].append(move)
    out["flaming-sphere-move"] = dict(source_entry="spell:flaming-sphere", mechanics=[], definition=dict(
        id=sphere_action, name="炽焰法球：移动", kind="action", tags=["magic"],
        parameters=[dict(id="point", kind="point", label="法球移动落点")], triggers=[dict(id="use", event="activate")],
        mechanic_ids=[sphere_link["id"], sphere_zone["id"]], programs=[make_program([
            dict(id="move_sphere", type="ongoing_effect", operation="continue", spec_id=sphere_link["id"])], costs=[cost("bonus")])]),
        binding=dict(op="feature", key="flaming_sphere_move", combat_only=True, source_complete=True,
                     description="后续回合以附赠动作将炽焰法球移动至多30尺。"))
    out["flaming-sphere"]["binding"]["source_complete"] = False

    blight_count = op("add", r("choice.slot"), c(4))
    blight_steps = [
        dict(id="plant", type="branch", condition=op("eq", r("target.creature_type"), c("plant")),
             then=[damage(r("roll.necrotic_damage.total"), "necrotic", "plant_damage")], otherwise=[
                 dict(id="save", type="test", kind="save", subject="target", ability="con", dc=r("actor.spell_dc"), tags=["spell"]),
                 dict(id="resolve_save", type="branch", condition=r("roll.save.success"),
                      then=[damage(op("floor", op("divide", r("roll.necrotic_damage.total"), c(2))), "necrotic", "half")],
                      otherwise=[damage(r("roll.necrotic_damage.total"), "necrotic")])])]
    out["blight"] = spell("blight", "枯萎术", 4, "necromancy", ["druid", "sorcerer", "warlock", "wizard"],
        [roll("necrotic_damage", blight_count, 8)] + blight_steps,
        target=recipient(range_ft=c(30), requires_sight=True), parameters=[actor_param()], components=(True, True, False))
    # The 2024 plant-creature exception is automatic failure, not maximized
    # damage; undead/constructs no longer have the 2014 spell's blanket immunity.
    out["blight"]["binding"]["source_complete"] = False  # Noncreature plants still require world-object support.

    sphere_id = "spell.vitriolic_sphere"
    acid_delay = dict(id=sphere_id + ".delayed", kind="ongoing_effects", applies_to=[sphere_id],
        source_definition_id=sphere_id, duration=dict(kind="rounds", amount=c(1), tick="target_turn_end"),
        outside_combat_timeout="resolve_ended_callback",
        callbacks=[dict(event=e, program="later") for e in ["turn_end", "ended"]])
    sphere_area = dict(shape="sphere", origin="point", point_parameter="point", radius_ft=20, include_origin=True)
    out["vitriolic-sphere"] = spell("vitriolic-sphere", "浓酸球", 4, "evocation", ["sorcerer", "wizard"], [
        roll("acid_damage", op("add", c(10), op("multiply", c(2), op("subtract", r("choice.slot"), c(4)))), 4, sharing="per_cast"),
        each([dict(id="save", type="test", kind="save", subject="target", ability="dex", dc=r("actor.spell_dc"), tags=["spell"]),
              dict(id="resolve_save", type="branch", condition=r("roll.save.success"),
                   then=[damage(op("floor", op("divide", r("roll.acid_damage.total"), c(2))), "acid", "half")],
                   otherwise=[damage(r("roll.acid_damage.total"), "acid"),
                              dict(id="delay", type="ongoing_effect", operation="install", spec_id=acid_delay["id"])])]),
    ], target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(150), area=sphere_area),
        parameters=[dict(id="point", kind="point", label="浓酸球爆炸中心")], components=(True, True, True), mechanics=[acid_delay])
    later = make_program([roll("residual_acid", c(5), 4), damage(r("roll.residual_acid.total"), "acid")],
                         target=recipient(requires_line_of_effect=False))
    later.update(id="later")
    out["vitriolic-sphere"]["definition"]["programs"].append(later)
    out["vitriolic-sphere"]["definition"]["parameters"].append(dict(
        id="recipient", kind="actor", label="延迟伤害接收者", maximum=100, required=False, supply_at="window"))

    out["blur"] = spell("blur", "朦胧术", 2, "illusion", ["sorcerer", "wizard"],
        [dict(id="blur", type="combat_constraint", subject="actor", restriction="blurred_attacks")],
        components=(True, False, False), duration=dict(kind="seconds", amount=c(60), concentration=True),
        group="spell.blur")

    energy_types = ["acid", "cold", "fire", "lightning", "thunder"]
    out["protection-from-energy"] = spell("protection-from-energy", "防护能量", 3, "abjuration",
        ["cleric", "druid", "ranger", "sorcerer", "wizard"], [
            dict(id="choose_" + kind, type="branch", condition=op("eq", r("choice.energy"), c(kind)),
                 then=[dict(id="resist_" + kind, type="combat_constraint", restriction="damage_resistance", damage_types=[kind])])
            for kind in energy_types],
        target=recipient(range_ft=c(5), willing=True), parameters=[actor_param(),
            dict(id="energy", kind="option", label="抗性伤害类型", options=energy_types)],
        components=(True, True, False), duration=dict(kind="seconds", amount=c(3600), concentration=True),
        group="spell.protection_from_energy")

    grease_area = dict(shape="cube", origin="point", point_parameter="point", length_ft=10, include_origin=True)
    grease = dict(id="spell.grease.zone", kind="persistent_zones", applies_to=["spell.grease"],
                  geometry=grease_area, anchor="fixed", affects=["creature"], movement="difficult", sight="normal",
                  duration=dict(kind="seconds", amount=c(60)),
                  predicates=[r("target.grounded")],
                  callbacks=[dict(event=e, program="slip") for e in ["created", "enter", "turn_end"]])
    out["grease"] = spell("grease", "油腻术", 1, "conjuration", ["sorcerer", "wizard"],
        [dict(id="grease", type="create_zone", spec_id=grease["id"], point_parameter="point")],
        target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(60), area=grease_area, predicates=[r("target.grounded")]),
        parameters=[dict(id="point", kind="point", label="油腻区域中心")], components=(True, True, True), mechanics=[grease])
    slip = make_program([dict(id="save", type="test", kind="save", subject="target", ability="dex", dc=r("actor.spell_dc"), tags=["spell"]),
                    dict(id="failed", type="branch", condition=op("not", r("roll.save.success")), then=[condition("prone", "add")])],
                   target=recipient(range_ft=None, requires_line_of_effect=False))
    slip.update(id="slip")
    out["grease"]["definition"]["programs"].append(slip)
    # Recipients of callbacks are bound from the server's persistent zone, not a
    # second client target choice at declaration.
    out["grease"]["definition"]["parameters"].append(dict(id="recipient", kind="actor", label="区域触发生物", maximum=100, required=False, supply_at="window"))

    acid_id = "spell.acid_arrow"
    acid = dict(id=acid_id + ".delayed", kind="ongoing_effects", applies_to=[acid_id],
                source_definition_id=acid_id, duration=dict(kind="rounds", amount=c(1), tick="target_turn_end"),
                outside_combat_timeout="resolve_ended_callback",
                callbacks=[dict(event=e, program="later") for e in ["turn_end", "ended"]])
    out["acid-arrow"] = spell("acid-arrow", "强酸箭", 2, "evocation", ["wizard"], [
        dict(id="attack", type="test", kind="attack", subject="actor", dc=r("target.ac"), tags=["spell", "ranged"]),
        dict(id="hit", type="branch", condition=r("roll.attack.success"), then=[
            roll("damage_roll", op("add", r("choice.slot"), c(2)), 4), damage(r("roll.damage_roll.total"), "acid"),
            dict(id="delay", type="ongoing_effect", operation="install", spec_id=acid["id"]),
        ], otherwise=[roll("splash", op("add", r("choice.slot"), c(2)), 4),
            damage(op("floor", op("divide", r("roll.splash.total"), c(2))), "acid", "splash_damage")]),
    ], target=recipient(range_ft=c(90)), parameters=[actor_param()], components=(True, True, True), mechanics=[acid])
    later = make_program([roll("later_damage", r("choice.slot"), 4), damage(r("roll.later_damage.total"), "acid")],
                    target=recipient(requires_line_of_effect=False))
    later.update(id="later")
    out["acid-arrow"]["definition"]["programs"].append(later)
    out["acid-arrow"]["binding"]["aliases"] = ["melf-s-acid-arrow"]
    out["acid-arrow"]["binding"]["source_complete"] = False  # Object targets remain unimplemented.

    mind_spike_damage = op("add", c(1), r("choice.slot"))
    out["mind-spike"] = spell("mind-spike", "心灵尖刺", 2, "divination",
        ["sorcerer", "wizard", "warlock"],
        saving_damage("wis", mind_spike_damage, 8, "psychic"),
        target=recipient(range_ft=c(120), requires_sight=True),
        parameters=[actor_param()], components=(False, True, False))
    out["mind-spike"]["binding"]["source_complete"] = False

    killer_id = "spell.phantasmal_killer"
    killer_duration = dict(kind="seconds", amount=c(60), concentration=True)
    killer_components = dict(id=killer_id + ".components", kind="material_casting", applies_to=[killer_id],
        verbal=True, somatic=True, free_hand="required", requirements=[], consume_at="attempt",
        inventory_owner="caster", failure_releases_reservation=True)
    killer_link = dict(id=killer_id + ".nightmare", kind="ongoing_effects", applies_to=[killer_id],
        source_definition_id=killer_id, duration=killer_duration,
        test_modifiers=[dict(kinds=["attack", "check"], mode="disadvantage")],
        callbacks=[dict(event="turn_end", program="nightmare")])
    killer_end = dict(id=killer_id + ".end", kind="dispel_suppression", applies_to=[killer_id],
        operation="end_effect", preserves_instance=False)
    killer_count = r("choice.slot")
    out["phantasmal-killer"] = spell("phantasmal-killer", "魅影杀手", 4, "illusion",
        ["bard", "wizard"], [
            dict(id="components", type="consume_components", spec_id=killer_components["id"]),
            dict(id="save", type="test", kind="save", subject="target", ability="wis", dc=r("actor.spell_dc"), tags=["spell"]),
            roll("nightmare_damage", killer_count, 10),
            dict(id="result", type="branch", condition=r("roll.save.success"),
                then=[damage(op("floor", op("divide", r("roll.nightmare_damage.total"), c(2))), "psychic", "half")],
                otherwise=[damage(r("roll.nightmare_damage.total"), "psychic"),
                    dict(id="nightmare", type="ongoing_effect", operation="install", spec_id=killer_link["id"])]),
        ], target=recipient(range_ft=c(120), requires_sight=True), parameters=[actor_param()],
        components=(True, True, False), duration=killer_duration,
        mechanics=[killer_components, killer_link, killer_end], group=killer_id)
    nightmare = make_program([
        dict(id="save", type="test", kind="save", subject="target", ability="wis", dc=r("actor.spell_dc"), tags=["spell"]),
        dict(id="result", type="branch", condition=r("roll.save.success"),
            then=[dict(id="end", type="alter_effect", spec_id=killer_end["id"], effect_reference=r("event.effect.id"))],
            otherwise=[roll("nightmare_damage", killer_count, 10), damage(r("roll.nightmare_damage.total"), "psychic")]),
    ], target=recipient(requires_line_of_effect=False))
    nightmare["id"] = "nightmare"
    out["phantasmal-killer"]["definition"]["programs"].append(nightmare)
    out["phantasmal-killer"]["binding"]["source_complete"] = False

    witch_id = "spell.witch_bolt"
    pulse_id = "action.witch_bolt_pulse"
    link = dict(id=witch_id + ".link", kind="ongoing_effects", applies_to=[witch_id, pulse_id], source_definition_id=witch_id,
                duration=dict(kind="seconds", amount=c(60), concentration=True), maximum_distance_ft=60,
                requires_line_of_effect=True, continuation_action=pulse_id, continuation_program="pulse")
    out["witch-bolt"] = spell("witch-bolt", "巫术箭", 1, "evocation", ["sorcerer", "warlock", "wizard"], [
        dict(id="attack", type="test", kind="attack", subject="actor", dc=r("target.ac"), tags=["spell", "ranged"]),
        dict(id="hit", type="branch", condition=r("roll.attack.success"), then=[
            roll("damage_roll", op("add", r("choice.slot"), c(1)), 12), damage(r("roll.damage_roll.total"), "lightning")]),
        dict(id="link", type="ongoing_effect", operation="install", spec_id=link["id"]),
    ], target=recipient(range_ft=c(60)), parameters=[actor_param()], components=(True, True, True), mechanics=[link],
        duration=dict(kind="seconds", amount=c(60), concentration=True), group=witch_id)
    pulse = make_program([roll("pulse_damage", c(1), 12), damage(r("roll.pulse_damage.total"), "lightning")],
                    target=recipient(range_ft=c(60)))
    pulse.update(id="pulse")
    out["witch-bolt"]["definition"]["programs"].append(pulse)
    out["witch-bolt-pulse"] = dict(source_entry="spell:witch-bolt", mechanics=[], definition=dict(
        id=pulse_id, name="巫术箭：持续电击", kind="action", tags=["magic"], parameters=[],
        triggers=[dict(id="use", event="activate")], mechanic_ids=[link["id"]],
        programs=[make_program([dict(id="pulse", type="ongoing_effect", operation="continue", spec_id=link["id"])], costs=[cost("bonus")])]),
        binding=dict(op="feature", key="witch_bolt_pulse", combat_only=True, source_complete=True,
                     description="对巫术箭的原目标造成1d12闪电伤害，不再消耗法术位或重新施法。"))

    breath_id = "spell.dragon_s_breath"
    breath_action = "action.dragon_s_breath"
    breath_duration = dict(kind="seconds", amount=c(60), concentration=True)
    breath_material = dict(id=breath_id + ".components", kind="material_casting", applies_to=[breath_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="pepper", tags=["material.dragon_breath"], quantity=1, consumed=False, allow_focus=True)], consume_at="attempt",
        inventory_owner="caster", failure_releases_reservation=True)
    breath_types = ["acid", "cold", "fire", "lightning", "poison"]
    breath_area = dict(shape="cone", origin="actor", direction_parameter="direction", length_ft=15)
    breath_link = dict(id=breath_id + ".breath", kind="ongoing_effects", applies_to=[breath_id, breath_action],
        source_definition_id=breath_id, duration=breath_duration, continuation_action=breath_action,
        continuation_program="breath", continuation_parameters=["direction"], subsequent_turns_only=False)
    breath_steps = []
    for kind in breath_types:
        typed_damage = [
            roll("breath_roll_" + kind, op("add", c(1), r("choice.slot")), 6, sharing="per_cast"),
            each([
                dict(id="save_" + kind, type="test", kind="save", subject="target", ability="dex", dc=r("actor.spell_dc"), tags=["spell"]),
                dict(id="saved_" + kind, type="branch", condition=r("roll.save_" + kind + ".success"),
                    then=[damage(op("floor", op("divide", r("roll.breath_roll_" + kind + ".total"), c(2))), kind, "half_" + kind)],
                    otherwise=[damage(r("roll.breath_roll_" + kind + ".total"), kind, "full_" + kind)]),
            ]),
        ]
        typed_damage[1]["id"] = "targets_" + kind
        breath_steps.append(dict(id="branch_" + kind, type="branch",
            condition=op("eq", r("choice.damage_type"), c(kind)),
            then=typed_damage))
    out["dragon-s-breath"] = spell("dragon-s-breath", "龙息术", 2, "transmutation",
        ["sorcerer", "wizard"], [
            dict(id="components", type="consume_components", spec_id=breath_material["id"]),
            dict(id="link", type="ongoing_effect", operation="install", spec_id=breath_link["id"], subject="actor"),
        ], target=dict(entity="self"), parameters=[dict(id="damage_type", kind="option", label="伤害类型", options=breath_types),
            dict(id="direction", kind="direction", label="喷吐方向", required=False)],
        action="bonus", components=(True, True, True), duration=breath_duration,
        mechanics=[breath_material, breath_link], group=breath_id)
    breath = make_program(breath_steps, target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(0), area=breath_area))
    breath.update(id="breath")
    out["dragon-s-breath"]["definition"]["programs"].append(breath)
    out["dragon-s-breath"]["binding"]["source_complete"] = False
    out["dragon-s-breath-action"] = dict(source_entry="spell:dragon-s-breath", mechanics=[], definition=dict(
        id=breath_action, name="龙息术：喷吐", kind="action", tags=["magic"],
        parameters=[dict(id="direction", kind="direction", label="喷吐方向", required=False)],
        triggers=[dict(id="use", event="activate")], mechanic_ids=[breath_link["id"]],
        programs=[make_program([dict(id="continue_breath", type="ongoing_effect", operation="continue", spec_id=breath_link["id"])],
                               target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(0), area=breath_area), costs=[cost("action")])]),
        binding=dict(op="feature", key="dragon_s_breath", combat_only=True, source_complete=False,
                     description="持续期间以魔法动作向15尺锥形区域喷吐所选伤害类型；当前仅支持施法者自身，触及授予他人待补充。"))

    protection_id = "spell.protection_from_evil_and_good"
    protected_types = ["aberration", "celestial", "elemental", "fey", "fiend", "undead"]
    protection_material = dict(id=protection_id + ".components", kind="material_casting", applies_to=[protection_id],
        verbal=True, somatic=True, free_hand="required",
        requirements=[dict(id="holy_water", tags=["material.protection_evil_good"], quantity=1,
                           minimum_value_cp_each=2500, consumed=True, allow_focus=False)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=False)
    out["protection-from-evil-and-good"] = spell("protection-from-evil-and-good", "防护善恶", 1, "abjuration",
        ["cleric", "druid", "paladin", "warlock", "wizard"], [
            dict(id="components", type="consume_components", spec_id=protection_material["id"]),
            dict(id="ward", type="combat_constraint", subject="target", restriction="incoming_attack_disadvantage",
                 creature_types=protected_types),
            dict(id="mind_ward", type="combat_constraint", subject="target", restriction="condition_immunity_by_attacker",
                 creature_types=protected_types, condition_types=["charmed", "frightened"]),
        ], target=recipient(range_ft=c(5), willing=True), parameters=[actor_param()],
        components=(True, True, True), duration=dict(kind="seconds", amount=c(600), concentration=True),
        mechanics=[protection_material], group=protection_id)
    out["protection-from-evil-and-good"]["binding"]["source_complete"] = False

    counter_id = "spell.counterspell"
    counter = dict(id=counter_id + ".interrupt", kind="dispel_suppression", applies_to=[counter_id],
                   operation="interrupt_cast", slot_on_interrupt="refund_to_caster", preserves_instance=False)
    out["counterspell"] = spell("counterspell", "反制法术", 3, "abjuration", ["sorcerer", "warlock", "wizard"], [
        dict(id="save", type="test", kind="save", subject="target", ability="con", dc=r("actor.spell_dc"), tags=["spell"]),
        dict(id="failed", type="branch", condition=op("not", r("roll.save.success")), then=[
            dict(id="interrupt", type="alter_effect", spec_id=counter["id"], effect_reference=r("event.triggering_event_id")),
        ]),
    ], action="reaction", target=recipient(range_ft=c(60), requires_sight=True, relation="other"),
        parameters=[actor_param()], components=(False, True, False), mechanics=[counter])
    out["counterspell"]["definition"]["reactions"] = [dict(id="casting", event="spell_declared", subject="any",
        conditions=[r("event.cast_has_components")], bindings={"recipient": r("event.actor_id")})]

    dispel_id = "spell.dispel_magic"
    dispel = dict(id=dispel_id + ".end", kind="dispel_suppression", applies_to=[dispel_id],
                  operation="end_effect", preserves_instance=False, check_program="dispel_check",
                  check_required_if=op("gt", r("event.effect.level"), r("choice.slot")))
    out["dispel-magic"] = spell("dispel-magic", "解除魔法", 3, "abjuration",
        ["bard", "cleric", "druid", "paladin", "sorcerer", "warlock", "wizard"], [
            dict(id="dispel", type="alter_effect", spec_id=dispel["id"],
                 effect_reference=r("choice.effect")),
        ], target=recipient(range_ft=c(120), requires_sight=True),
        parameters=[actor_param(), dict(id="effect", kind="effect", label="要解除的魔法效果")],
        components=(True, True, False), mechanics=[dispel])
    out["dispel-magic"]["binding"]["source_complete"] = False
    dispel_check = make_program([
        dict(id="check", type="test", kind="check", subject="actor",
             dc=op("add", c(10), r("event.effect.level")), tags=["spell"]),
    ], target=dict(entity="self"))
    dispel_check.update(id="dispel_check")
    out["dispel-magic"]["definition"]["programs"].append(dispel_check)

    shield_id = "spell.shield"
    shield_ac = derived(shield_id + ".ac", shield_id, [dict(id="shield", statistic="ac", operation="add", value=c(5))])
    out["shield"] = spell("shield", "护盾术", 1, "abjuration", ["sorcerer", "wizard"], [
        dict(id="armor", type="apply_derived", spec_id=shield_ac["id"], subject="actor"),
        dict(id="missile_immunity", type="combat_constraint", subject="actor", restriction="spell_damage_immunity", spell_ids=["spell.magic_missile"]),
    ], action="reaction", components=(True, True, False),
        duration=dict(kind="rounds", amount=c(1), tick="owner_turn_start"), group=shield_id, mechanics=[shield_ac])
    out["shield"]["definition"]["reactions"] = [
        dict(id="hit", event="attack_would_hit"),
        dict(id="missiles", event="spell_targeted", conditions=[op("eq", r("event.spell_id"), c("spell.magic_missile"))]),
    ]

    color_area = dict(shape="cone", origin="actor", direction_parameter="direction", length_ft=15)
    out["color-spray"] = spell("color-spray", "七彩喷射", 1, "illusion", ["bard", "sorcerer", "wizard"], [each([
        dict(id="save", type="test", kind="save", subject="target", ability="con", dc=r("actor.spell_dc"), tags=["spell"]),
        dict(id="failed", type="branch", condition=op("not", r("roll.save.success")), then=[condition("blinded", "add")]),
    ])], target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(0), area=color_area),
        parameters=[dict(id="direction", kind="direction", label="彩光方向")], components=(True, True, True),
        duration=dict(kind="rounds", amount=c(1), tick="owner_turn_end"), group="spell.color_spray")

    out["hold-person"] = spell("hold-person", "定身类人", 2, "enchantment",
        ["bard", "cleric", "druid", "sorcerer", "warlock", "wizard"], [each([
            dict(id="save", type="test", kind="save", subject="target", ability="wis", dc=r("actor.spell_dc"), tags=["spell"]),
            dict(id="failed", type="branch", condition=op("not", r("roll.save.success")), then=[condition("paralyzed", "add")]),
        ])], target=recipient(8, range_ft=c(60), requires_sight=True,
                            predicates=[op("eq", r("target.creature_type"), c("humanoid"))]) | dict(maximum=op("subtract", r("choice.slot"), c(1))),
        parameters=[actor_param(8)], components=(True, True, True),
        duration=dict(kind="seconds", amount=c(60), concentration=True,
                      repeat_save=dict(at="target_turn_end", ability="wis", dc=r("actor.spell_dc"), end_on_success=True)),
        group="spell.hold_person")

    deafblind_id = "spell.blindness_deafness"
    deafblind_duration = dict(kind="seconds", amount=c(60),
        repeat_save=dict(at="target_turn_end", ability="con", dc=r("actor.spell_dc"), end_on_success=True))
    deafblind_steps = [each([
        dict(id="save_blind_deaf", type="test", kind="save", subject="target", ability="con", dc=r("actor.spell_dc"), tags=["spell"]),
        dict(id="failed_blind_deaf", type="branch", condition=op("not", r("roll.save_blind_deaf.success")), then=[
            dict(id="blind", type="branch", condition=op("eq", r("choice.condition"), c("blinded")),
                 then=[condition("blinded", "add")], otherwise=[condition("deafened", "add")]),
        ]),
    ])]
    out["blindness-deafness"] = spell("blindness-deafness", "目盲术/耳聋术", 2, "transmutation",
        ["bard", "cleric", "sorcerer", "wizard"], deafblind_steps,
        target=recipient(8, range_ft=c(120), requires_sight=True) | dict(maximum=op("subtract", r("choice.slot"), c(1))),
        parameters=[actor_param(8), dict(id="condition", kind="option", label="状态", options=["blinded", "deafened"])],
        components=(True, False, False), duration=deafblind_duration, group=deafblind_id)

    charm_id = "spell.charm_person"
    charm_duration = dict(kind="seconds", amount=c(3600))
    charm = dict(id=charm_id + ".control", kind="ongoing_effects", applies_to=[charm_id],
        source_definition_id=charm_id, duration=charm_duration,
        control=dict(save_ability="wis", save_dc=r("actor.spell_dc"), damage_response="end",
                     initial_save_advantage_if_hostile=True,
                     damage_source="caster_or_allies", required_condition="charmed",
                     stages=[dict(granted_conditions=["charmed"])]))
    out["charm-person"] = spell("charm-person", "魅惑类人", 1, "enchantment",
        ["bard", "druid", "sorcerer", "warlock", "wizard"],
        [each([dict(id="charm", type="ongoing_effect", operation="install", spec_id=charm["id"])])],
        target=recipient(9, range_ft=c(30), requires_sight=True,
                         predicates=[op("eq", r("target.creature_type"), c("humanoid"))])
              | dict(maximum=op("add", c(1), op("subtract", r("choice.slot"), c(1)))),
        parameters=[actor_param(9)], components=(True, True, False), duration=charm_duration,
        mechanics=[charm], group=charm_id)
    out["charm-person"]["binding"]["source_complete"] = False

    charm_monster_id = "spell.charm_monster"
    charm_monster_duration = dict(kind="seconds", amount=c(3600))
    charm_monster = dict(id=charm_monster_id + ".control", kind="ongoing_effects",
        applies_to=[charm_monster_id], source_definition_id=charm_monster_id,
        duration=charm_monster_duration,
        control=dict(save_ability="wis", save_dc=r("actor.spell_dc"), damage_response="end",
                     initial_save_advantage_if_hostile=True,
                     damage_source="caster_or_allies", required_condition="charmed",
                     stages=[dict(granted_conditions=["charmed"])]))
    out["charm-monster"] = spell("charm-monster", "魅惑怪物", 4, "enchantment",
        ["bard", "druid", "sorcerer", "warlock", "wizard"],
        [each([dict(id="charm", type="ongoing_effect", operation="install", spec_id=charm_monster["id"])])],
        target=recipient(9, range_ft=c(30), requires_sight=True)
              | dict(maximum=op("add", c(1), op("subtract", r("choice.slot"), c(4)))),
        parameters=[actor_param(9)], components=(True, True, False), duration=charm_monster_duration,
        mechanics=[charm_monster], group=charm_monster_id)
    out["charm-monster"]["binding"]["source_complete"] = False

    enhance_id = "spell.enhance_ability"
    abilities = ["str", "dex", "int", "wis", "cha"]
    enhance_material = dict(id=enhance_id + ".components", kind="material_casting", applies_to=[enhance_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="fur_or_feather", tags=["material.enhance_ability"], quantity=1,
                           consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    enhance_specs = [enhance_material]
    enhance_steps = []
    for ability in abilities:
        spec_id = enhance_id + "." + ability
        spec = dict(id=spec_id, kind="ongoing_effects", applies_to=[enhance_id],
            source_definition_id=enhance_id,
            duration=dict(kind="seconds", amount=c(3600), concentration=True),
            test_stacking_group=enhance_id,
            test_modifiers=[dict(kinds=["check"], abilities=[ability], mode="advantage")])
        enhance_specs.append(spec)
        enhance_steps.append(dict(id="install_" + ability, type="branch",
            condition=op("eq", op("lookup", r("choice.abilities"), r("target.id")), c(ability)),
            then=[dict(id="effect_" + ability, type="ongoing_effect", operation="install",
                       spec_id=spec_id, subject="target")]))
    out["enhance-ability"] = spell("enhance-ability", "强化属性", 2, "transmutation",
        ["bard", "cleric", "druid", "ranger", "sorcerer", "wizard"],
        [dict(id="components", type="consume_components", spec_id=enhance_material["id"]),
         each(enhance_steps)], target=recipient(range_ft=c(5)) | dict(
            maximum=op("add", c(1), op("subtract", r("choice.slot"), c(2)))),
        parameters=[actor_param(9), dict(id="ability", kind="option", label="统一强化属性",
                                         options=abilities, required=False),
                    dict(id="abilities", kind="actor_options", label="逐目标强化属性", options=abilities,
                         required=False, recipient_parameter="recipient", fallback_option_parameter="ability")],
        components=(True, True, True),
        duration=dict(kind="seconds", amount=c(3600), concentration=True), mechanics=enhance_specs,
        group=enhance_id)

    enlarge_id = "spell.enlarge_reduce"
    enlarge_material = dict(id=enlarge_id + ".components", kind="material_casting", applies_to=[enlarge_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="powdered_iron", tags=["material.enlarge_reduce"], quantity=1,
                           consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    enlarge_effect = dict(id=enlarge_id + ".enlarge", kind="ongoing_effects", applies_to=[enlarge_id],
        source_definition_id=enlarge_id,
        duration=dict(kind="seconds", amount=c(60), concentration=True),
        test_modifiers=[dict(kinds=["check", "save"], abilities=["str"], mode="advantage")])
    reduce_effect = dict(id=enlarge_id + ".reduce", kind="ongoing_effects", applies_to=[enlarge_id],
        source_definition_id=enlarge_id,
        duration=dict(kind="seconds", amount=c(60), concentration=True),
        test_modifiers=[dict(kinds=["check", "save"], abilities=["str"], mode="disadvantage")],
        damage_roll_penalty=dict(count=1, sides=4))
    enlarge_steps = [
        dict(id="components", type="consume_components", spec_id=enlarge_material["id"]),
        dict(id="enlarge", type="branch", condition=op("eq", r("choice.effect"), c("enlarge")),
             then=[dict(id="apply_enlarge", type="ongoing_effect", operation="install",
                        spec_id=enlarge_effect["id"], subject="target")]),
        dict(id="reduce", type="branch", condition=op("eq", r("choice.effect"), c("reduce")),
             then=[dict(id="apply_reduce", type="ongoing_effect", operation="install",
                        spec_id=reduce_effect["id"], subject="target")]),
    ]
    out["enlarge-reduce"] = spell("enlarge-reduce", "变巨/缩小术", 2, "transmutation",
        ["bard", "druid", "sorcerer", "wizard"], enlarge_steps,
        target=recipient(range_ft=c(30), willing=True),
        parameters=[actor_param(), dict(id="effect", kind="option", label="效果", options=["enlarge", "reduce"])],
        components=(True, True, True),
        duration=dict(kind="seconds", amount=c(60), concentration=True),
        mechanics=[enlarge_material, enlarge_effect, reduce_effect], group=enlarge_id)
    out["enlarge-reduce"]["binding"]["source_complete"] = False

    levitate_id = "spell.levitate"
    levitate_material = dict(id=levitate_id + ".components", kind="material_casting", applies_to=[levitate_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="leather_loop", tags=["material.levitate"], quantity=1,
                           consumed=False, allow_focus=True)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    out["levitate"] = spell("levitate", "浮空术", 2, "transmutation",
        ["sorcerer", "wizard"], [
            dict(id="components", type="consume_components", spec_id=levitate_material["id"]),
            dict(id="float", type="combat_constraint", subject="target", restriction="speed_zero"),
        ], target=recipient(range_ft=c(60), willing=True), parameters=[actor_param()],
        components=(True, True, True), duration=dict(kind="seconds", amount=c(600), concentration=True),
        mechanics=[levitate_material], group=levitate_id)
    out["levitate"]["binding"]["source_complete"] = False

    curse_id = "spell.bestow_curse"
    curse_material = dict(id=curse_id + ".components", kind="material_casting", applies_to=[curse_id],
        verbal=True, somatic=True, free_hand="required", requirements=[], consume_at="attempt",
        inventory_owner="caster", failure_releases_reservation=True)
    curse_specs = []
    curse_steps = [dict(id="components", type="consume_components", spec_id=curse_material["id"]),
                   dict(id="save", type="test", kind="save", subject="target", ability="wis", dc=r("actor.spell_dc"), tags=["spell"])]
    for ability in ["str", "dex", "con", "int", "wis", "cha"]:
        spec = dict(id=curse_id + "." + ability, kind="ongoing_effects", applies_to=[curse_id],
                    source_definition_id=curse_id,
                    duration=dict(kind="seconds", amount=c(60), concentration=True,
                                  repeat_save=dict(at="target_turn_start", ability="wis", dc=r("actor.spell_dc"), end_on_success=True)),
                    test_modifiers=[dict(kinds=["check", "save"], abilities=[ability], mode="disadvantage")])
        curse_specs.append(spec)
        curse_steps.append(dict(id="curse_" + ability, type="branch",
                                condition=op("all", op("not", r("roll.save.success")),
                                              op("eq", r("choice.ability"), c(ability))),
                                then=[dict(id="apply_" + ability, type="ongoing_effect", operation="install",
                                           spec_id=spec["id"], subject="target")]))
    curse_attack = dict(id=curse_id + ".attack", kind="ongoing_effects", applies_to=[curse_id],
                        source_definition_id=curse_id,
                        duration=dict(kind="seconds", amount=c(60), concentration=True,
                                      repeat_save=dict(at="target_turn_start", ability="wis", dc=r("actor.spell_dc"), end_on_success=True)),
                        test_modifiers=[dict(kinds=["attack"], mode="disadvantage", against_source=True)])
    curse_specs.append(curse_attack)
    curse_steps.append(dict(id="curse_attack", type="branch",
                            condition=op("all", op("not", r("roll.save.success")),
                                          op("eq", r("choice.ability"), c("attack"))),
                            then=[dict(id="apply_attack", type="ongoing_effect", operation="install",
                                       spec_id=curse_attack["id"], subject="target")]))
    curse_steps.append(dict(id="curse_dodge", type="branch",
                            condition=op("all", op("not", r("roll.save.success")),
                                          op("eq", r("choice.ability"), c("dodge"))),
                            then=[dict(id="apply_dodge", type="combat_constraint", subject="target",
                                       restriction="forced_dodge",
                                       repeat_save=dict(at="target_turn_start", ability="wis",
                                                         dc=r("actor.spell_dc"), end_on_success=True))]))
    curse_damage = dict(id=curse_id + ".damage", kind="ongoing_effects", applies_to=[curse_id],
                        source_definition_id=curse_id,
                        duration=dict(kind="seconds", amount=c(60), concentration=True,
                                      repeat_save=dict(at="target_turn_start", ability="wis", dc=r("actor.spell_dc"), end_on_success=True)),
                        melee_hit_range_ft=5,
                        callbacks=[dict(event="melee_hit_received", program="curse_damage")])
    curse_specs.append(curse_damage)
    curse_steps.append(dict(id="curse_damage", type="branch",
                            condition=op("all", op("not", r("roll.save.success")),
                                          op("eq", r("choice.ability"), c("damage"))),
                            then=[dict(id="apply_damage", type="ongoing_effect", operation="install",
                                       spec_id=curse_damage["id"], subject="target")]))
    out["bestow-curse"] = spell("bestow-curse", "降咒", 3, "necromancy", ["bard", "cleric", "wizard"],
        curse_steps, target=recipient(range_ft=c(5), requires_sight=True),
        parameters=[actor_param(), dict(id="ability", kind="option", label="诅咒属性",
                                        options=["str", "dex", "con", "int", "wis", "cha", "attack", "dodge", "damage"])],
        components=(True, True, False), duration=dict(kind="seconds", amount=c(60), concentration=True),
        mechanics=[curse_material, *curse_specs], group=curse_id)
    out["bestow-curse"]["binding"]["source_complete"] = False
    curse_damage_program = make_program([
        roll("curse_damage", c(1), 8), damage(r("roll.curse_damage.total"), "necrotic")
    ], target=recipient(range_ft=c(5), requires_line_of_effect=False))
    curse_damage_program.update(id="curse_damage")
    out["bestow-curse"]["definition"]["programs"].append(curse_damage_program)

    weapon_bonus = scale("choice.slot", [(2, 1), (3, 2), (6, 3)])
    magic_weapon_material = dict(id="spell.magic_weapon.components", kind="material_casting",
        applies_to=["spell.magic_weapon"], verbal=True, somatic=True, free_hand="required",
        requirements=[], consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    out["magic-weapon"] = spell("magic-weapon", "魔化武器", 2, "transmutation",
        ["paladin", "ranger", "sorcerer", "wizard"],
        [dict(id="components", type="consume_components", spec_id=magic_weapon_material["id"]),
         dict(id="magic", type="combat_constraint", subject="actor",
              restriction="weapon_magic_bonus", weapon_id=r("choice.weapon"), bonus=weapon_bonus)],
        target=dict(entity="self"), parameters=[dict(id="weapon", kind="text", label="非魔法武器")],
        action="bonus", components=(True, True, False),
        duration=dict(kind="seconds", amount=c(3600)), group="spell.magic_weapon", mechanics=[magic_weapon_material])
    out["magic-weapon"]["binding"]["source_complete"] = False

    identifier = "spell.ice_storm"
    area = dict(shape="cylinder", origin="point", point_parameter="point", radius_ft=20, height_ft=40, include_origin=True)
    pipeline = dict(id=identifier + ".damage", kind="damage_pipeline", applies_to=[identifier],
                    stages=list(DAMAGE_STAGES), rounding="floor_at_each_division")
    terrain = dict(id=identifier + ".hail", kind="persistent_zones", applies_to=[identifier],
                   geometry=area | dict(height_ft=5), anchor="fixed", affects=["creature"],
                   movement="difficult", sight="normal",
                   duration=dict(kind="rounds", amount=c(1), tick="owner_turn_end"))

    def ice_damage(half):
        return dict(id="half" if half else "full", type="apply_damage", spec_id=pipeline["id"], parts=[
            dict(damage_type=kind, amount=op("floor", op("divide", r("roll." + key + ".total"), c(2))) if half else r("roll." + key + ".total"))
            for kind, key in [("bludgeoning", "hail_damage"), ("cold", "cold_damage")]
        ])

    out["ice-storm"] = spell("ice-storm", "冰风暴", 4, "evocation", ["druid", "sorcerer", "wizard"], [
        roll("hail_damage", op("subtract", r("choice.slot"), c(2)), 10, sharing="per_cast"),
        roll("cold_damage", c(4), 6, sharing="per_cast"),
        each([dict(id="save", type="test", kind="save", subject="target", ability="dex", dc=r("actor.spell_dc"), tags=["spell"]),
              dict(id="resolve_save", type="branch", condition=r("roll.save.success"), then=[ice_damage(True)], otherwise=[ice_damage(False)])]),
        dict(id="terrain", type="create_zone", spec_id=terrain["id"], point_parameter="point"),
    ], target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(300), area=area),
        parameters=[dict(id="point", kind="point", label="冰风暴中心")], components=(True, True, True), mechanics=[pipeline, terrain])

    wall_id = "spell.wall_of_fire"
    wall_area = dict(shape="line", origin="actor", direction_parameter="direction",
                     length_ft=60, width_ft=5)
    wall_pipeline = dict(id=wall_id + ".damage", kind="damage_pipeline", applies_to=[wall_id],
                         stages=list(DAMAGE_STAGES), rounding="floor_at_each_division")
    wall_zone = dict(id=wall_id + ".zone", kind="persistent_zones", applies_to=[wall_id],
                     source_definition_id=wall_id, geometry=wall_area, anchor="fixed",
                     affects=["creature"], movement="normal", sight="normal",
                     duration=dict(kind="seconds", amount=c(60), concentration=True),
                     callbacks=[dict(event="created", program="wall"),
                                dict(event="enter", program="wall"),
                                dict(event="turn_end", program="wall")])
    wall_program = make_program([
        roll("wall_damage", op("add", c(5), op("multiply", op("subtract", r("choice.slot"), c(4)), c(1))), 8),
        dict(id="save", type="test", kind="save", subject="target", ability="dex", dc=r("actor.spell_dc"), tags=["spell"]),
        dict(id="resolve", type="branch", condition=r("roll.save.success"),
             then=[dict(id="half", type="apply_damage", spec_id=wall_pipeline["id"], parts=[
                 dict(damage_type="fire", amount=op("floor", op("divide", r("roll.wall_damage.total"), c(2))))])],
             otherwise=[dict(id="full", type="apply_damage", spec_id=wall_pipeline["id"], parts=[
                 dict(damage_type="fire", amount=r("roll.wall_damage.total"))])]),
    ], target=recipient(requires_line_of_effect=False))
    wall_program.update(id="wall")
    out["wall-of-fire"] = spell("wall-of-fire", "火墙术", 4, "evocation", ["druid", "sorcerer", "wizard"], [
        dict(id="zone", type="create_zone", spec_id=wall_zone["id"]),
    ], target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(120), area=wall_area),
        parameters=[dict(id="direction", kind="direction", label="火墙方向"),
                    dict(id="recipient", kind="actor", label="火墙中的生物", required=False, maximum=100, supply_at="window")],
        components=(True, True, True), duration=wall_zone["duration"],
        mechanics=[wall_pipeline, wall_zone], group=wall_id)
    out["wall-of-fire"]["definition"]["programs"].append(wall_program)
    out["wall-of-fire"]["binding"]["source_complete"] = False
    # These spells also affect unattended objects. Their creature execution is
    # usable, but source_complete stays false until world-object integration.
    for key, name, level, school, classes, ability, count, sides, kind, distance, area in [
        ("fireball", "火球术", 3, "evocation", ["sorcerer", "wizard"], "dex",
         op("add", c(5), r("choice.slot")), 6, "fire", 150,
         dict(shape="sphere", origin="point", point_parameter="point", radius_ft=20, include_origin=True)),
        ("lightning-bolt", "闪电束", 3, "evocation", ["sorcerer", "wizard"], "dex",
         op("add", c(5), r("choice.slot")), 6, "lightning", 0,
         dict(shape="line", origin="actor", direction_parameter="direction", length_ft=100, width_ft=5)),
        ("shatter", "粉碎音波", 2, "evocation", ["bard", "sorcerer", "wizard"], "con",
         op("add", c(1), r("choice.slot")), 8, "thunder", 60,
         dict(shape="sphere", origin="point", point_parameter="point", radius_ft=10, include_origin=True)),
        ("burning-hands", "燃烧之手", 1, "evocation", ["sorcerer", "wizard"], "dex",
         op("add", c(2), r("choice.slot")), 6, "fire", 0,
         dict(shape="cone", origin="actor", direction_parameter="direction", length_ft=15)),
    ]:
        parameter = "point" if area["origin"] == "point" else "direction"
        doc = spell(key, name, level, school, classes, saving_damage(ability, count, sides, kind),
                    target=dict(entity="area", minimum=0, maximum=c(100), range_ft=c(distance), area=area),
                    parameters=[dict(id=parameter, kind=parameter, label="区域中心" if parameter == "point" else "施法方向")],
                    components=(True, True, key != "burning-hands"))
        if key == "shatter":
            doc["definition"]["programs"][0]["steps"][1]["steps"][0]["disadvantage_if_creature_types"] = ["construct"]
        doc["binding"]["source_complete"] = False
        out[key] = doc
    # 2024 Poison Spray is a ranged spell ATTACK (not the 2014 Con save).
    for key, name, school, classes, sides, kind, distance, components in [
        ("poison-spray", "毒气喷溅", "necromancy", ["druid", "sorcerer", "warlock", "wizard"], 12, "poison", 30, (True, True, False)),
        ("fire-bolt", "火焰箭", "evocation", ["sorcerer", "wizard"], 10, "fire", 120, (True, True, False)),
        ("ray-of-frost", "冷冻射线", "evocation", ["sorcerer", "wizard"], 8, "cold", 60, (True, True, False)),
        ("chill-touch", "寒冷之触", "necromancy", ["sorcerer", "warlock", "wizard"], 10, "necrotic", 5, (True, True, False)),
        ("shocking-grasp", "电爪", "evocation", ["sorcerer", "wizard"], 8, "lightning", 5, (True, True, False)),
    ]:
        steps = [
            dict(id="attack", type="test", kind="attack", subject="actor", dc=r("target.ac"), tags=["spell", "ranged"]),
            dict(id="hit", type="branch", condition=r("roll.attack.success"), then=[
                roll("damage_roll", scale("actor.level", [(1, 1), (5, 2), (11, 3), (17, 4)]), sides),
                damage(r("roll.damage_roll.total"), kind),
            ]),
        ]
        steps[1]["otherwise"] = [dict(
            id="potent", type="branch", condition=op("all",
                op("eq", r("actor.class_id"), c("wizard")),
                op("eq", r("actor.subclass"), c("evoker")),
                op("ge", r("actor.level"), c(3))),
            then=[roll("miss_damage", scale("actor.level", [(1, 1), (5, 2), (11, 3), (17, 4)]), sides),
                  damage(op("floor", op("divide", r("roll.miss_damage.total"), c(2))), kind, "miss_half")],
        )]
        doc = spell(key, name, 0, school, classes, steps,
                    target=recipient(range_ft=c(distance)), parameters=[actor_param()], components=components)
        if key == "fire-bolt":
            doc["binding"]["source_complete"] = False
        if key in {"chill-touch", "shocking-grasp"}:
            program = doc["definition"]["programs"][0]
            program["steps"][0]["tags"] = ["spell", "melee"]
            program["steps"][1]["then"].append(dict(id="restriction", type="combat_constraint",
                restriction="healing" if key == "chill-touch" else "opportunity_attacks"))
            program["duration"] = dict(kind="rounds", amount=c(1), tick="owner_turn_end" if key == "chill-touch" else "target_turn_start")
            program["stacking"] = dict(group=doc["definition"]["id"], policy="no_stack", identity=["definition_id", "target_id"])
        if key == "ray-of-frost":
            identifier = doc["definition"]["id"]
            spec = derived(identifier + ".speed", identifier, [dict(id="slow", statistic="speed", operation="add", value=c(-10))])
            doc["mechanics"] = [spec]
            doc["definition"]["mechanic_ids"] = [spec["id"]]
            program = doc["definition"]["programs"][0]
            program["steps"][1]["then"].append(dict(id="slow", type="apply_derived", subject="target", spec_id=spec["id"]))
            program["duration"] = dict(kind="rounds", amount=c(1), tick="owner_turn_start")
            program["stacking"] = dict(group=identifier, policy="no_stack", identity=["definition_id", "target_id"])
        out[key] = doc
    potent = op("all", op("eq", r("actor.class_id"), c("wizard")),
                op("eq", r("actor.subclass"), c("evoker")), op("ge", r("actor.level"), c(3)))
    upgrade = scale("actor.level", [(1, 1), (5, 2), (11, 3), (17, 4)])
    for key, name, school, classes, ability, sides, kind in [
        ("mind-sliver", "心灵之楔", "enchantment", ["sorcerer", "warlock", "wizard"], "int", 6, "psychic"),
        ("toll-the-dead", "亡者丧钟", "necromancy", ["cleric", "warlock", "wizard"], "wis", 8, "necrotic"),
    ]:
        def damage_roll(identifier):
            if key == "toll-the-dead":
                return dict(id=identifier + "_size", type="branch", condition=op("lt", r("target.hp"), r("target.max_hp")),
                            then=[roll(identifier + "_wounded", upgrade, 12), damage(r("roll." + identifier + "_wounded.total"), kind, "full_wounded")],
                            otherwise=[roll(identifier + "_healthy", upgrade, 8), damage(r("roll." + identifier + "_healthy.total"), kind, "full_healthy")])
            return None

        failed = [roll("damage_roll", upgrade, sides), damage(r("roll.damage_roll.total"), kind)]
        if key == "toll-the-dead":
            failed = [damage_roll("damage_roll")]
        else:
            failed.append(dict(id="sliver", type="combat_constraint", restriction="save_penalty", dice_sides=4, uses=1))
        # On a successful save Potent Cantrip does half damage only, no rider.
        half = [roll("miss_damage", upgrade, sides), damage(op("floor", op("divide", r("roll.miss_damage.total"), c(2))), kind, "half_damage")]
        if key == "toll-the-dead":
            half = [dict(id="half_die", type="branch", condition=op("lt", r("target.hp"), r("target.max_hp")),
                then=[roll("wounded_half", upgrade, 12), damage(op("floor", op("divide", r("roll.wounded_half.total"), c(2))), kind, "half_wounded")],
                otherwise=[roll("healthy_half", upgrade, 8), damage(op("floor", op("divide", r("roll.healthy_half.total"), c(2))), kind, "half_healthy")])]
        doc = spell(key, name, 0, school, classes, [
            dict(id="save", type="test", kind="save", subject="target", ability=ability, dc=r("actor.spell_dc"), tags=["spell"]),
            dict(id="resolve_save", type="branch", condition=op("not", r("roll.save.success")), then=failed,
                 otherwise=[dict(id="potent", type="branch", condition=potent, then=half)]),
        ], target=recipient(range_ft=c(60), requires_sight=True), parameters=[actor_param()], components=(True, key != "mind-sliver", False))
        if key == "mind-sliver":
            program = doc["definition"]["programs"][0]
            program["duration"] = dict(kind="rounds", amount=c(1), tick="owner_turn_end")
            program["stacking"] = dict(group=doc["definition"]["id"], policy="no_stack", identity=["definition_id", "target_id"])
        out[key] = doc
    out["blade-ward"] = spell("blade-ward", "剑刃防护", 0, "abjuration", ["bard", "sorcerer", "warlock", "wizard"],
        [dict(id="ward", type="combat_constraint", subject="actor", restriction="incoming_attack_penalty", dice_sides=4)],
        components=(True, True, False), duration=dict(kind="seconds", amount=c(60), concentration=True), group="spell.blade_ward")
    out["scorching-ray"] = spell("scorching-ray", "灼热射线", 2, "evocation", ["sorcerer", "wizard"], [
        dict(id="rays", type="repeat", count=op("add", c(1), r("choice.slot")), allocation_parameter="rays", steps=[
            dict(id="attack", type="test", kind="attack", subject="actor", dc=r("target.ac"), tags=["spell", "ranged"]),
            dict(id="hit", type="branch", condition=r("roll.attack.success"), then=[
                roll("damage_roll", c(2), 6), damage(r("roll.damage_roll.total"), "fire"),
            ]),
        ]),
    ], target=recipient(range_ft=c(120)) | dict(maximum=op("add", c(1), r("choice.slot"))),
        parameters=[actor_param(10), dict(id="rays", kind="allocation", label="每个目标的射线数量", required=False)],
        components=(True, True, False))

    orb_types = ["acid", "cold", "fire", "lightning", "poison", "thunder"]
    orb_id = "spell.chromatic_orb"
    orb_material = dict(id=orb_id + ".components", kind="material_casting", applies_to=[orb_id],
        verbal=True, somatic=True, free_hand="focus_hand_allowed",
        requirements=[dict(id="diamond", tags=["material.diamond"], quantity=1,
                           minimum_value_cp_each=5000, consumed=False, allow_focus=False)],
        consume_at="attempt", inventory_owner="caster", failure_releases_reservation=True)
    orb_damage = []
    for orb_type in orb_types:
        orb_damage.append(dict(
            id="damage_" + orb_type,
            type="branch",
            condition=op("eq", r("choice.damage_type"), c(orb_type)),
            then=[roll("orb_roll_" + orb_type, op("add", c(2), r("choice.slot")), 8),
                  damage(r("roll.orb_roll_" + orb_type + ".total"), orb_type, "orb_damage_" + orb_type)],
        ))
    out["chromatic-orb"] = spell("chromatic-orb", "繁彩球", 1, "evocation",
        ["sorcerer", "wizard"], [
            dict(id="components", type="consume_components", spec_id=orb_material["id"]),
            dict(id="attack", type="test", kind="attack", subject="actor", dc=r("target.ac"), tags=["spell", "ranged"]),
            dict(id="hit", type="branch", condition=r("roll.attack.success"), then=orb_damage),
        ], target=recipient(range_ft=c(90)),
        parameters=[actor_param(), dict(id="damage_type", kind="option", label="伤害类型", options=orb_types)],
        components=(True, True, True), mechanics=[orb_material])
    out["chromatic-orb"]["binding"]["source_complete"] = False
    identifier = "spell.mage_armor"
    spec = derived(identifier + ".ac", identifier, [dict(
        id="armor", statistic="ac", operation="base_formula", value=op("add", c(13), r("target.modifiers.dex")),
        conditions=[op("eq", r("target.armor"), c("none"))],
    )])
    out["mage-armor"] = spell("mage-armor", "法师护甲", 1, "abjuration", ["sorcerer", "wizard"],
        [dict(id="armor", type="apply_derived", spec_id=spec["id"], subject="target")],
        target=recipient(range_ft=c(5), willing=True, predicates=[op("eq", r("target.armor"), c("none"))]),
        parameters=[actor_param()], components=(True, True, True),
        duration=dict(kind="seconds", amount=c(28800), end_conditions=[op("ne", r("target.armor"), c("none"))]), mechanics=[spec], group=identifier)
    for doc in out.values():
        doc["binding"]["source_group"] = [d["definition"]["id"] for d in out.values() if d["source_entry"] == doc["source_entry"]]
        if doc["definition"]["kind"] != "spell":
            continue
        if doc["definition"].get("reactions"):
            for parameter in doc["definition"]["parameters"]:
                if parameter["id"] == "slot":
                    parameter.update(supply_at="window", required=False)
        if doc["definition"]["school"] == "evocation" and doc["definition"]["programs"][0]["target"].get("area"):
            doc["definition"]["parameters"].append(dict(id="sculpt", kind="actor", label="塑形法术保护目标", required=False, minimum=0, maximum=10))
    return out


if __name__ == "__main__":
    for key, document in documents().items():
        path = LIVE.parents[1] / relative_path(document)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
