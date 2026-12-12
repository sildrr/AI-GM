from types import SimpleNamespace

from app.combat_v2.interface import miniature_form


def unit(**overrides):
    fields = dict(beast_form=None, form=None, ranger_beast=None, familiar=False,
                  summon_spell=None, summon_option=None)
    return SimpleNamespace(**(fields | overrides))


def test_form_overrides_and_reverts_to_original_piece():
    actor = unit()
    assert miniature_form(actor) is None
    actor.form = object()
    assert miniature_form(actor) == "wolf"
    actor.beast_form = SimpleNamespace(name="giant-ape")
    assert miniature_form(actor) == "giant-ape"
    actor.beast_form = actor.form = None
    assert miniature_form(actor) is None


def test_summons_and_ranger_companion_forms():
    assert miniature_form(unit(familiar=True)) == "owl"
    for form, expected in [("land","wolf"), ("sea","shark"), ("sky","giant-eagle")]:
        assert miniature_form(unit(ranger_beast=form, familiar=True)) == expected
    for spell, option, expected in [
        ("summon-beast","water","shark"), ("summon-undead","ghostly","ghost"),
        ("summon-undead","skeletal","skeleton"), ("summon-undead","putrid","zombie"),
        ("summon-elemental","earth","earth"), ("summon-dragon","cold","dragon"),
        ("giant-insect","spider","spider"), ("summon-fey","tricksy","fey"),
        ("giant-insect","wasp","wasp"), ("giant-insect","centipede","centipede"),
        ("summon-aberration","mind-flayer","mind-flayer"), ("summon-aberration","beholderkin","beholderkin"),
        ("summon-aberration","slaad","slaad"), ("summon-construct","metal","construct"),
        ("summon-fiend","devil","fiend"), ("summon-celestial","defender","celestial"),
    ]:
        assert miniature_form(unit(summon_spell="spell."+spell,summon_option=option)) == expected
