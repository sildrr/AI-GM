import asyncio
import json
import threading
import time
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app.store import emit
from app.engine import context
from app import models
from test_main_battle_flow import settlement_call
from party_fixture import with_test_teammates


@pytest.fixture
def game(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as c:
        c.get('/api/bootstrap')
        c.post('/api/auth/register',json={'username':'host','password':'test-password'})
        room = c.post('/api/rooms', json={'name':'测试战役'}).json()
        yield c, app, with_test_teammates(c, room)


def wait(c, rid):
    for _ in range(100):
        room = c.get('/api/rooms/'+rid).json()
        if not room['busy']:
            return room
        time.sleep(.04)
    raise AssertionError('Turn did not finish')


def open_scene(c, rid):
    assert c.post(f'/api/rooms/{rid}/turn').status_code == 200
    room = wait(c, rid)
    assert any(e['kind'] == 'narration' for e in room['events'])
    return room


def test_delete_campaign_requires_host_and_idle_room(game):
    c, app, r = game
    rid = r['id']
    other = c.post('/api/rooms', json={'name': '保留战役'}).json()
    with TestClient(app) as guest:
        guest.post('/api/auth/register', json={'username': 'guest', 'password': 'test-password'})
        code = c.post(f"/api/rooms/{rid}/invites/{r['characters'][1]['id']}").json()['code']
        assert guest.post('/api/join', json={'code': code}).status_code == 200
        assert guest.delete(f'/api/rooms/{rid}').status_code == 403
        with app.state.store.edit(rid) as stored:
            stored['busy'] = True
        assert c.delete(f'/api/rooms/{rid}').status_code == 409
        assert app.state.store.get('rooms', rid) is not None
        with app.state.store.edit(rid) as stored:
            stored['busy'] = False
        assert c.delete(f'/api/rooms/{rid}').status_code == 200
        assert guest.get(f'/api/rooms/{rid}').status_code == 404
        assert guest.post('/api/join', json={'code': code}).status_code != 200
        assert all(room['id'] != rid for room in guest.get('/api/bootstrap').json()['rooms'])
    assert app.state.store.get('rooms', rid) is None
    assert c.get(f"/api/rooms/{other['id']}").status_code == 200
    assert all(room['id'] != rid for room in c.get('/api/bootstrap').json()['rooms'])
    assert c.delete(f'/api/rooms/{rid}').status_code == 404
    with TestClient(app) as anonymous:
        assert anonymous.delete(f"/api/rooms/{other['id']}").status_code == 401


def test_play_dice_and_restore(game):
    c, app, r = game
    rid, pc = r['id'], r['characters'][0]
    open_scene(c, rid)
    payload = {'character_id':pc['id'],'version':0,'text':'我检查铜徽章。','request_id':'action-001'}
    assert c.post(f'/api/rooms/{rid}/actions',json=payload).status_code == 200
    assert c.post(f'/api/rooms/{rid}/actions',json=payload).json()['duplicate']
    for _ in range(2):
        result=c.post(f'/api/rooms/{rid}/dice',json={'character_id':pc['id'],'notation':'d20+3','request_id':'dice-0001'})
        assert result.status_code == 200
    assert c.post(f'/api/rooms/{rid}/turn').status_code == 200
    r = wait(c,rid)
    assert r['round'] == 3 and not r['error']
    assert len([e for e in r['events'] if e['kind']=='dice']) == 1
    assert len([e for e in r['events'] if e.get('controller')=='human']) == 1
    assert len([e for e in r['events'] if e.get('controller')=='ai']) == 2
    bundle = c.get(f'/api/rooms/{rid}/export').json()
    assert 'invites' not in bundle and 'requests' not in bundle
    restored=c.post('/api/restore',json={'name':'恢复','bundle':bundle}).json()
    assert restored['id']!=rid and restored['round']==3
    assert restored['characters'][0]['hp']==pc['hp']
    assert restored['events'][-2]['kind']=='narration'


def test_takeover_during_generation_and_stale_version(game):
    c, app, r=game
    ai=r['characters'][1]; rid=r['id']
    open_scene(c, rid)
    with TestClient(app) as guest:
        guest.post('/api/auth/register',json={'username':'guest','password':'test-password'})
        code=c.post(f"/api/rooms/{rid}/invites/{ai['id']}").json()['code']
        guest.post('/api/join',json={'code':code})
        view=guest.get(f'/api/rooms/{rid}').json()
        pc=view['characters'][1]
        guest.post(f"/api/rooms/{rid}/control/{pc['id']}",json={'mode':'ai','version':pc['control_version']})
        version=pc['control_version']+1
        c.post(f'/api/rooms/{rid}/turn')
        result=guest.post(f"/api/rooms/{rid}/control/{pc['id']}",json={'mode':'human','version':version})
        assert result.status_code == 200
        assert guest.post(f"/api/rooms/{rid}/control/{pc['id']}",json={'mode':'ai','version':version}).status_code==409
        result=wait(c,rid)
        assert not [e for e in result['events'] if e.get('character_id')==pc['id'] and e['kind']=='action']
        assert result['characters'][1]['mode']=='human'


def test_recap_complete_and_private_isolation(game):
    c, app, r=game; rid=r['id']; pc=r['characters'][0]
    c.post(f"/api/rooms/{rid}/control/{pc['id']}",json={'mode':'ai','version':0,'handoff':'别透露雇主。'})
    with app.state.store.edit(rid) as live:
        live['gm_notes']='GM-SECRET-9471'
        emit(live,'secret','GM-SECRET-9471',audience='gm')
        for i in range(145):
            emit(live,'narration',f'事件{i}')
        emit(live,'secret','OTHER-PRIVATE-123',audience='someone-else')
    snap=app.state.store.get('rooms',rid)
    assert 'GM-SECRET-9471' not in context(snap,snap['characters'][0])
    recap=c.post(f'/api/rooms/{rid}/recap').json()
    assert len(recap['events'])==147 # handoff + control + 145; GM and other's private excluded
    assert 'GM-SECRET' not in json.dumps(recap) and 'OTHER-PRIVATE' not in json.dumps(recap)
    before=c.get(f'/api/rooms/{rid}').json()['read_cursor']
    assert before==1
    c.post(f'/api/rooms/{rid}/read',json={'until':recap['until']})
    assert c.post(f'/api/rooms/{rid}/recap').json()['events']==[]


def test_invite_and_guest_permissions(game):
    host,app,r=game; rid=r['id']; pc=r['characters'][0]
    open_scene(host, rid)
    with TestClient(app) as guest:
        guest.get('/api/bootstrap')
        guest.post('/api/auth/register',json={'username':'guest','password':'test-password'})
        assert guest.get(f'/api/rooms/{rid}').status_code==403
        code=host.post(f"/api/rooms/{rid}/invites/{pc['id']}").json()['code']
        assert guest.post('/api/join',json={'code':code}).status_code==200
        assert guest.post('/api/join',json={'code':code}).status_code==404
        view=guest.get(f'/api/rooms/{rid}').json()
        assert 'gm_notes' not in view and 'invites' not in view
        assert guest.post(f'/api/rooms/{rid}/turn').status_code==403
        other=view['characters'][1]
        assert 'persona' not in other and 'handoff' not in other
        assert guest.post(f"/api/rooms/{rid}/control/{other['id']}",json={'mode':'human','version':0}).status_code==403
        assert guest.post('/api/profiles',json={'name':'steal','model':'x','base_url':'https://example.com/v1'}).status_code==403
        owned=view['characters'][0]
        assert guest.post(f'/api/rooms/{rid}/actions',json={'character_id':owned['id'],'version':owned['control_version'],'text':'我到了','request_id':'guest-001'}).status_code==200


def test_profile_key_mask_and_validation(game):
    c,app,r=game
    p=c.post('/api/profiles',json={'name':'实际模型','base_url':'https://example.com/v1','model':'some-id','api_key':'secret-test-key'}).json()
    assert p['has_key'] and 'api_key' not in p
    assert 'secret-test-key' not in c.get('/api/bootstrap').text
    c.post('/api/profiles',json={'id':p['id'],'name':'改名','base_url':'https://example.com/v1','model':'same-id'})
    assert app.state.store.get('profiles',p['id'])['api_key']=='secret-test-key'
    assert c.post('/api/profiles',json={'name':'x','base_url':'file:///etc','model':'x'}).status_code==400
    pc=r['characters'][0]
    assert c.post(f"/api/rooms/{r['id']}/dice",json={'character_id':pc['id'],'notation':'999999999d20','request_id':'bad-dice-1'}).status_code==400


def test_pause_invalidates_results_and_retry_no_duplicate_ai(game):
    c,app,r=game;rid=r['id']
    open_scene(c, rid)
    c.post(f'/api/rooms/{rid}/turn')
    time.sleep(.65) # first AI committed, second may still be computing
    c.post(f'/api/rooms/{rid}/pause')
    time.sleep(.55)
    snap=c.get(f'/api/rooms/{rid}').json()
    assert snap['paused'] and not snap['busy']
    count=len([e for e in snap['events'] if e['kind']=='action'])
    assert count==1
    c.post(f'/api/rooms/{rid}/pause')
    c.post(f'/api/rooms/{rid}/turn')
    result=wait(c,rid)
    assert len([e for e in result['events'] if e['kind']=='action'])==2


def test_legacy_import_hides_notes(game):
    c,app,r=game
    r=c.post('/api/import',json={'name':'旧战役','markdown':'# State\n公开的港口\n## GM Notes (hidden from players)\n凶手是船长'}).json()
    assert '凶手' not in r['premise'] and '凶手' in r['gm_notes']
    raw=app.state.store.get('rooms',r['id'])
    assert '凶手' not in context(raw,raw['characters'][0])


def test_restart_marks_interrupted_job(tmp_path):
    app=create_app(tmp_path)
    with TestClient(app) as c:
        c.get('/api/bootstrap');c.post('/api/auth/register',json={'username':'host','password':'test-password'});r=c.post('/api/rooms',json={'name':'恢复测试'}).json()
        with app.state.store.edit(r['id']) as live:
            live['busy']=True;live['run_id']='interrupted'
    restarted=create_app(tmp_path)
    with TestClient(restarted):
        room=restarted.state.store.get('rooms',r['id'])
        assert not room['busy'] and room['run_id'] is None and room['error']


def test_real_gateway_auth_and_tool_loop(game,monkeypatch):
    c,app,r=game; calls=[]
    open_scene(c, r['id'])
    async def fake_complete(profile,messages,tools=None):
        calls.append(messages.copy())
        if any(tool["function"]["name"] == "settle_scene" for tool in tools or []):
            return settlement_call()
        if "服务器结算回执" in messages[-1]["content"]:
            return {'content':'你们找到了暗格，但仍需决定是否打开。'}
        if tools and messages[-1]['role']!='tool':
            return {'content':None,'tool_calls':[{'id':'tool-a','type':'function','function':{'name':'roll_dice','arguments':'{"notation":"d20+2"}'}}]}
        if tools:
            assert messages[-1]['role']=='tool'
            return {'content':'你们找到了暗格，但仍需决定是否打开。'}
        return {'content':'我举起灯，留意身后的入口。'}
    monkeypatch.setattr(models,'complete',fake_complete)
    p=c.post('/api/profiles',json={'name':'测试网关','base_url':'https://example.com/v1','model':'test','api_key':'hidden'}).json()
    c.post(f"/api/rooms/{r['id']}/settings",json={'dm_profile':p['id'],'gm_notes':'秘密资料'})
    for char in r['characters'][1:]:
        c.post(f"/api/rooms/{r['id']}/control/{char['id']}",json={'mode':'ai','version':0,'profile_id':p['id']})
    c.post(f"/api/rooms/{r['id']}/turn")
    result=wait(c,r['id'])
    assert result['round']==3 and not result['error']
    assert len([e for e in result['events'] if e['kind']=='dice'])==1
    assert '秘密资料' not in json.dumps(calls[0],ensure_ascii=False)
    assert '秘密资料' in json.dumps(calls[-1],ensure_ascii=False)


def test_tool_checkpoint_resumes_without_reroll(game, monkeypatch):
    c,app,r=game;rid=r['id']; count=0
    async def fake(profile,messages,tools=None):
        nonlocal count
        count+=1
        if any(tool["function"]["name"] == "settle_scene" for tool in tools or []):
            return settlement_call()
        if "服务器结算回执" in messages[-1]["content"]:
            return {'content':'你借着灯光看清了门上的印记。'}
        if messages[-1]['role']!='tool':
            return {'content':None,'tool_calls':[{'id':'once-only','type':'function','function':{'name':'roll_dice','arguments':'{"notation":"d20"}'}}]}
        if count==2:
            raise models.ModelError('测试中断')
        return {'content':'你借着灯光看清了门上的印记。'}
    monkeypatch.setattr(models,'complete',fake)
    p=c.post('/api/profiles',json={'name':'工具测试','base_url':'https://example.com/v1','model':'x'}).json()
    c.post(f'/api/rooms/{rid}/settings',json={'dm_profile':p['id']})
    c.post(f'/api/rooms/{rid}/turn');result=wait(c,rid)
    assert result['error']=='测试中断'
    assert 'dm_checkpoint' not in result
    first=[e for e in result['events'] if e['kind']=='dice']
    assert len(first)==1
    c.post(f'/api/rooms/{rid}/turn');result=wait(c,rid)
    assert not result['error'] and result['round']==2
    assert [e for e in result['events'] if e['kind']=='dice']==first


def test_tool_replay_after_crash_between_effect_and_checkpoint(game):
    c,app,r=game;rid=r['id']
    with app.state.store.edit(rid) as live:
        live['busy']=True;live['run_id']='test-run'
    a=app.state.engine.apply_tool(rid,'test-run','roll_dice',{'notation':'d20'},'call-1')
    b=app.state.engine.apply_tool(rid,'test-run','roll_dice',{'notation':'d20'},'call-1')
    assert a==b
    assert len([e for e in app.state.store.get('rooms',rid)['events'] if e['kind']=='dice'])==1


def test_optional_config_import_idempotent_and_secret_masked(game,tmp_path):
    from app.config_import import import_opencode
    c,app,r=game
    path=tmp_path/'opencode.json'
    path.write_text(json.dumps({'providers':{'custom':{'name':'My Model','package':'@opencode/ai/providers/openai-compatible',
        'settings':{'baseURL':'https://example.com/v1','apiKey':'local-secret'},'models':{'upstream-id':{'name':'Display Name'}}}}}))
    first=import_opencode(app.state.store,path)
    second=import_opencode(app.state.store,path)
    assert first[0]['id']==second[0]['id'] and first[0]['api_key']=='local-secret'
    assert 'local-secret' not in c.get('/api/bootstrap').text


def test_compatible_gateway_sends_bearer_and_sanitizes_errors(monkeypatch):
    import httpx
    actual_client=httpx.AsyncClient
    requests=[]
    def respond(request):
        requests.append(request)
        if len(requests)==1:
            return httpx.Response(200,json={'choices':[{'message':{'role':'assistant','content':'OK'}}]})
        return httpx.Response(401,text='diagnostic includes private-api-key')
    transport=httpx.MockTransport(respond)
    monkeypatch.setattr(models.httpx,'AsyncClient',lambda **kw: actual_client(transport=transport,**kw))
    p={'base_url':'https://example.com/v1','model':'exact-model','api_key':'private-api-key'}
    assert asyncio.run(models.complete(p,[{'role':'user','content':'hi'}]))['content']=='OK'
    assert requests[0].url.path=='/v1/chat/completions'
    assert requests[0].headers['authorization']=='Bearer private-api-key'
    assert json.loads(requests[0].content)['model']=='exact-model'
    with pytest.raises(models.ModelError) as exc:
        asyncio.run(models.complete(p,[{'role':'user','content':'hi'}]))
    assert 'private-api-key' not in str(exc.value)


def test_no_cross_origin_writes(game):
    c,app,r=game
    assert c.post('/api/rooms',json={'name':'forged'},headers={'Origin':'https://untrusted.example'}).status_code==403


def test_opening_is_narrated_before_any_pc_action(game):
    c,app,r=game;rid=r['id'];pc=r['characters'][0]
    blocked=c.post(f'/api/rooms/{rid}/actions',json={'character_id':pc['id'],'version':0,
        'text':'我先行动','request_id':'before-opening'})
    assert blocked.status_code==409
    opening=open_scene(c,rid)
    assert [e['kind'] for e in opening['events']]==['system','narration']
    assert '灯塔' in opening['events'][-1]['text']
    assert opening['activity']=='' and not opening['busy']
    assert c.post(f'/api/rooms/{rid}/actions',json={'character_id':pc['id'],'version':0,
        'text':'我检查徽章','request_id':'after-opening'}).status_code==200
    c.post(f'/api/rooms/{rid}/turn')
    next_round=wait(c,rid)
    assert [e['kind'] for e in next_round['events']]==['system','narration','action','action','action','narration']


def test_live_opening_has_explicit_scene_instruction_and_no_pc_calls(game,monkeypatch):
    c,app,r=game;rid=r['id'];calls=[]
    async def fake(profile,messages,tools=None):
        calls.append(messages)
        if any(tool["function"]["name"] == "settle_scene" for tool in tools or []):
            return settlement_call()
        return {'content':'雨夜的渡鸦旅店里，你们围坐在壁炉旁。一封信静静躺在桌上。你们想先看看信，还是询问旅店老板？'}
    monkeypatch.setattr(models,'complete',fake)
    p=c.post('/api/profiles',json={'name':'DM开场测试','base_url':'https://example.com/v1','model':'test'}).json()
    c.post(f'/api/rooms/{rid}/settings',json={'dm_profile':p['id']})
    # If PC agents were incorrectly invoked, this profile would cause extra calls.
    for char in r['characters'][1:]:
        c.post(f"/api/rooms/{rid}/control/{char['id']}",json={'mode':'ai','version':0,'profile_id':p['id']})
    result=open_scene(c,rid)
    assert len(calls)==3
    assert '当前是首次开场' in calls[0][0]['content']
    assert not [e for e in result['events'] if e['kind']=='action']


def test_old_save_with_opening_continues_instead_of_reopening(game):
    c,app,r=game;rid=r['id']
    with app.state.store.edit(rid) as live:
        emit(live,'narration','以前的开场背景。',actor='DM',round=1)
        live['round']=2
    result=open_scene(c,rid)
    assert len([e for e in result['events'] if e.get('controller')=='ai'])==2
    assert len([e for e in result['events'] if e['kind']=='narration'])==2
