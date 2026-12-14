"""Explicit starting roster for tests that exercise multiple characters."""

from app import dnd2024, inventory
from app.main import character


def add_test_teammates(room, profile=None):
    for name, role in (("米拉", "法师 · Lv.1"), ("索恩", "战士 · Lv.1")):
        teammate = character(name, role, None, profile or room["dm_profile"], "ai")
        if room.get("ruleset") == dnd2024.RULESET:
            dnd2024.initialize(teammate)
            inventory.ensure_character(room, teammate)
        room["characters"].append(teammate)


def with_test_teammates(client, created):
    path = f"/api/rooms/{created['id']}"
    with client.app.state.store.edit(created["id"]) as room:
        add_test_teammates(room)
    return client.get(path).json()
