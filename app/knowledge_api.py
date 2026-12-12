from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from . import knowledge


class AdventureSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    collection_id: str | None = Field(default=None, max_length=100)
    opening_document: str | None = Field(default=None, max_length=200)


def router(store, actor, room_for):
    routes = APIRouter()

    def host(rid, member):
        return room_for(rid, member, host=True)

    def scope(room):
        if room.get("ruleset") == "coc7":
            return knowledge.allowed_collections(room)
        return [item["id"] for item in knowledge.collections() if item.get("ruleset") != "coc7"]

    @routes.get("/api/library/adventures")
    async def adventures(ruleset: str = "dnd2024", member=Depends(actor)):
        try:
            return dict(adventures=[{key: item[key] for key in ("id", "title", "edition")}
                                    | ({"starting_levels": knowledge.START_LEVELS[item["id"]]}
                                       if ruleset == "dnd2024" and item["id"] in knowledge.START_LEVELS else {})
                                    for item in knowledge.collections() if knowledge.adventure_matches(item, ruleset)])
        except ValueError as error:
            raise HTTPException(503, str(error)) from error

    @routes.get("/api/rooms/{rid}/library")
    async def catalog(rid: str, member=Depends(actor)):
        room = host(rid, member)
        try:
            allowed = scope(room)
            return dict(collections=[item for item in knowledge.collections() if item["id"] in allowed])
        except ValueError as error:
            raise HTTPException(503, str(error)) from error

    @routes.get("/api/rooms/{rid}/library/adventure")
    async def adventure_contents(rid: str, member=Depends(actor)):
        room = room_for(rid, member, host=True)
        try:
            context = knowledge.gm_context(room)
            if not context:
                raise HTTPException(404, "本战役没有绑定模组")
            return dict(contents=context["contents"], assets=knowledge.assets(context["selection"]["collection_id"]))
        except ValueError as error:
            raise HTTPException(503, str(error)) from error

    @routes.get("/api/rooms/{rid}/library/search")
    async def search(rid: str, q: str = Query(min_length=1, max_length=200), collection_id: str | None = None,
                     limit: int = Query(default=5, ge=1, le=20), member=Depends(actor)):
        room = host(rid, member)
        allowed = scope(room)
        if collection_id and collection_id not in allowed:
            raise HTTPException(404, "资料不存在")
        return dict(results=knowledge.search(q, [collection_id] if collection_id else allowed, limit))

    @routes.get("/api/rooms/{rid}/library/documents/{identifier}")
    async def document(rid: str, identifier: str, member=Depends(actor)):
        room = host(rid, member)
        result = knowledge.document(identifier, scope(room))
        if not result:
            raise HTTPException(404, "资料不存在")
        return result

    @routes.get("/api/rooms/{rid}/library/assets")
    async def assets(rid: str, collection_id: str, member=Depends(actor)):
        room = host(rid, member)
        if collection_id not in scope(room):
            raise HTTPException(404, "资料不存在")
        return dict(assets=knowledge.assets(collection_id))

    @routes.get("/api/rooms/{rid}/library/assets/{identifier}")
    async def asset(rid: str, identifier: str, member=Depends(actor)):
        room = host(rid, member)
        result = knowledge.asset_file(identifier)
        if not result:
            raise HTTPException(404, "资源不存在")
        metadata, path = result
        if metadata["collection_id"] not in scope(room):
            raise HTTPException(404, "资源不存在")
        return FileResponse(path, media_type="application/pdf" if path.suffix == ".pdf" else "image/webp")

    @routes.put("/api/rooms/{rid}/adventure")
    async def select(rid: str, data: AdventureSelection, member=Depends(actor)):
        saved = room_for(rid, member, host=True)
        selection = None
        if data.collection_id:
            item = knowledge.collection(data.collection_id)
            if not item or not knowledge.adventure_matches(item, saved.get("ruleset")):
                raise HTTPException(404, "模组不存在")
            identifier = data.opening_document or item["opening_document"]
            if not knowledge.document(identifier, [item["id"]]):
                raise HTTPException(400, "开场资料不属于所选模组")
            selection = dict(collection_id=item["id"], title=item["title"], edition=item["edition"], opening_document=identifier)
        with store.edit(rid) as room:
            if room["busy"]:
                raise HTTPException(409, "请等待当前生成结束")
            if saved.get("ruleset") == "coc7" and selection != room.get("adventure") and any(
                room.get(key) for key in ("coc_pending", "coc_checkpoint", "coc_result")
            ):
                raise HTTPException(409, "请先完成当前 KP 裁定，再更换模组。")
            if selection:
                room["adventure"] = selection
                from . import coc7

                if room.pop("coc_example", False) and room.get("gm_notes") == coc7.DEMO_NOTES:
                    room["gm_notes"] = ""
            else:
                room.pop("adventure", None)
            room.pop("dm_checkpoint", None)
            room.pop("tool_results", None)
        return dict(adventure=selection)

    return routes
