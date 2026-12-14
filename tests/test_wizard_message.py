"""Server-recorded private message delivery for Message."""

from app import dnd2024 as dnd
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


def test_message_records_sender_recipient_and_text():
    room, caster, target = setup("message", "wizard", 3)
    room["combat"]["positions"][caster["id"]] = dict(x=4, y=4)
    room["combat"]["positions"][target["id"]] = dict(x=8, y=4)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)

    result = command(
        room,
        caster,
        "cast",
        spell="message",
        targets=[target["id"]],
        parameters={"message": "前方安全。"},
    )

    message = next(effect for effect in result["effects"] if effect["type"] == "message")
    assert message == {
        "type": "message",
        "source": caster["id"],
        "recipient": target["id"],
        "text": "前方安全。",
    }
