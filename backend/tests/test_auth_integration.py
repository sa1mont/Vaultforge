from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import engine, get_session
from app.main import app
from app.modules.auth import dependencies
from app.modules.auth import router as auth_module
from app.modules.auth.service import create_account
from app.modules.auth.models import Account, AuthSession
from app.modules.events import router as event_module
from app.modules.players.service import get_player

PASSWORD = "Long test password 123!"
ORIGIN = "http://127.0.0.1:8080"
HEADERS = {"Origin": ORIGIN, "X-Vaultforge-CSRF": "1"}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_authentication_rbac_and_private_websocket(monkeypatch):
    if not get_settings().postgres_db.endswith("_test"):
        pytest.skip("Use a dedicated migrated database ending in _test")
    # Redis limiter has its own contract; auth/authorization here uses real PostgreSQL.
    async def allow(*args, **kwargs): pass
    monkeypatch.setattr(auth_module, "throttle", allow)
    try:
        async with engine.connect() as connection:
            outer = await connection.begin()
            def make_session():
                return AsyncSession(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint")
            async def override():
                async with make_session() as session:
                    yield session
            app.dependency_overrides[get_session] = override
            monkeypatch.setattr(dependencies, "SessionLocal", make_session)
            monkeypatch.setattr(event_module, "SessionLocal", make_session)
            try:
                suffix=uuid4().hex[:10]
                async with make_session() as db:
                    admin = await create_account(db,"admin_"+suffix,PASSWORD,role="admin")
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url=ORIGIN,headers=HEADERS) as client:
                    # No game endpoint accepts unauthenticated reads or mutations.
                    for path in ["/players","/items","/economy/currencies","/marketplace/listings","/crafting/recipes","/events","/events/queue"]:
                        assert (await client.get("/api/v1"+path)).status_code==401, path
                    assert (await client.post("/api/v1/players",json={"username":"unauthenticated"})).status_code==401
                    names=["alice_"+suffix,"bob_"+suffix]
                    accounts=[]
                    for name in names:
                        result=await client.post("/api/v1/auth/register",json={"username":name,"password":PASSWORD})
                        assert result.status_code==201,result.text
                        accounts.append(result.json())
                    a,b=accounts
                    assert a["role"]=="player" and "password_hash" not in a
                    assert (await client.post("/api/v1/auth/register",json={"username":names[0],"password":PASSWORD})).status_code==409
                    assert (await client.post("/api/v1/auth/login",json={"username":names[0],"password":"invalid password 123"})).status_code==401
                    result=await client.post("/api/v1/auth/login",json={"username":names[0],"password":PASSWORD})
                    assert result.status_code==200,result.text
                    assert "HttpOnly" in result.headers["set-cookie"] and "SameSite=strict" in result.headers["set-cookie"]
                    assert "access_token" not in result.json()
                    assert (await client.get("/api/v1/auth/me")).json()["id"]==a["id"]
                    assert (await client.get("/api/v1/players")).json()[0]["id"]==a["player_id"]
                    directory=(await client.get("/api/v1/players/directory")).json()
                    assert any(x["id"]==b["player_id"] for x in directory) and all(set(x)=={"id","username"} for x in directory)
                    assert (await client.get("/api/v1/players/"+b["player_id"])).status_code==403
                    assert (await client.get("/api/v1/inventories",params={"player_id":b["player_id"]})).status_code==403
                    async with make_session() as db:
                        from uuid import UUID
                        bag_b=(await get_player(db, UUID(b["player_id"]))).inventory.id
                        bag_a=(await get_player(db, UUID(a["player_id"]))).inventory.id
                    assert (await client.get(f"/api/v1/inventories/{bag_b}")).status_code==404
                    assert (await client.get(f"/api/v1/inventories/{bag_a}")).status_code==200
                    assert (await client.post(f"/api/v1/inventories/{bag_a}/add",json={"item_template_id":str(uuid4()),"quantity":20})).status_code==403
                    assert (await client.post("/api/v1/economy/credit",json={"wallet_id":str(uuid4()),"amount":100,"idempotency_key":str(uuid4())})).status_code==403
                    assert (await client.get("/api/v1/crafting/jobs",params={"player_id":b["player_id"]})).status_code==403
                    assert (await client.get("/api/v1/events",params={"player_id":b["player_id"]})).status_code==403
                    assert (await client.get("/api/v1/events/queue")).status_code==403
                    assert (await client.post("/api/v1/inventories",json={"player_id":b["player_id"]})).status_code==403
                    assert (await client.post("/api/v1/inventories",json={"player_id":a["player_id"]},headers={"Origin":"https://evil.example"})).status_code==403
                    assert (await client.post("/api/v1/inventories",json={"player_id":a["player_id"]},headers={"X-Vaultforge-CSRF":"0"})).status_code==403
                    assert (await client.post("/api/v1/inventories",json={"player_id":a["player_id"]})).status_code==201

                    # CLI Bearer token has its own revocable session.
                    token=(await client.post("/api/v1/auth/token",json={"username":names[0],"password":PASSWORD})).json()["access_token"]
                    class Socket:
                        def __init__(self, origin):
                            self.headers={"authorization":"Bearer "+token, "origin":origin}
                            self.cookies={}
                            self.closed=None
                        async def close(self,code): self.closed=code
                    streamed=[]
                    async def capture(socket, player_id, **kwargs):
                        streamed.append((player_id,kwargs))
                    monkeypatch.setattr(event_module,"stream_events",capture)
                    from uuid import UUID
                    rejected=Socket("https://evil.example")
                    await event_module.websocket(rejected)
                    assert rejected.closed==1008
                    rejected=Socket(ORIGIN)
                    await event_module.websocket(rejected,UUID(b["player_id"]))
                    assert rejected.closed==1008
                    accepted=Socket(ORIGIN)
                    await event_module.websocket(accepted)
                    assert streamed[0][0]==UUID(a["player_id"]) and streamed[0][1]["private_only"] is True
                    assert await streamed[0][1]["still_valid"]()
                    bearer_headers={"Authorization":"Bearer "+token}
                    assert (await client.post("/api/v1/auth/logout",headers=bearer_headers)).status_code==200
                    assert not await streamed[0][1]["still_valid"]()
                    assert (await client.get("/api/v1/auth/me",headers=bearer_headers)).status_code==401

                    admin_token=(await client.post("/api/v1/auth/token",json={"username":admin.username,"password":PASSWORD})).json()["access_token"]
                    admin_headers={"Authorization":"Bearer "+admin_token}
                    assert (await client.get("/api/v1/players/"+b["player_id"],headers=admin_headers)).status_code==200
                    currency="g"+suffix
                    assert (await client.post("/api/v1/economy/currencies",headers=admin_headers,json={"code":currency,"name":"Test gold"})).status_code==201
                    # Admin can grant; regular players can create their own wallets and transfer only from their own.
                    wallet_ids=[]
                    for account in accounts:
                        r=await client.post("/api/v1/economy/wallets",headers=admin_headers,json={"player_id":account["player_id"],"currency_code":currency})
                        assert r.status_code==201,r.text
                        wallet_ids.append(r.json()["id"])
                    wa,wb=wallet_ids
                    assert (await client.post("/api/v1/economy/credit",headers=admin_headers,json={"wallet_id":wa,"amount":50,"idempotency_key":str(uuid4())})).status_code==201
                    await client.post("/api/v1/auth/login",json={"username":names[0],"password":PASSWORD})
                    recipient=(await client.get("/api/v1/economy/recipients",params={"player_id":b["player_id"]})).json()
                    assert recipient==[{"id":wb,"currency_code":currency}]
                    assert (await client.get("/api/v1/economy/wallets/"+wb)).status_code==404
                    assert (await client.post("/api/v1/economy/transfer",json={"source_wallet_id":wb,"target_wallet_id":wa,"amount":1,"idempotency_key":str(uuid4())})).status_code==404
                    transfer=await client.post("/api/v1/economy/transfer",json={"source_wallet_id":wa,"target_wallet_id":wb,"amount":10,"idempotency_key":str(uuid4())})
                    assert transfer.status_code in (200,201),transfer.text
                    assert (await client.get("/api/v1/economy/wallets/"+wa)).json()["balance"]==40
                    assert (await client.post("/api/v1/auth/logout")).status_code==200
                    assert (await client.get("/api/v1/auth/me")).status_code==401
            finally:
                app.dependency_overrides.clear()
                if outer.is_active: await outer.rollback()
    finally:
        await engine.dispose()
