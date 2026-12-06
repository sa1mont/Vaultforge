"""Optional browser smoke test, deterministic fake API; never contacts a real Vaultforge DB.

Run after npm run build:
  python -m pip install playwright
  python -m playwright install chromium
  python tests/browser_smoke.py
Set CHROMIUM_EXECUTABLE for a system browser. Optional PREVIEW_PATH saves a screenshot.
"""
import json
import os
import threading
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
if not (DIST / "index.html").exists():
    raise SystemExit("Build the frontend first (npm run build).")

def uid():
    return str(uuid4())

def stamp():
    return datetime.now(timezone.utc).isoformat()

alice, bob, alice_bag, bob_bag, ore, coal, ingot, alice_wallet, bob_wallet, listing_id, recipe_id = [uid() for _ in range(11)]
players = [
    {"id": alice, "username": "artisan", "created_at": stamp(), "inventory": {"id": alice_bag, "kind": "bag", "capacity": 20}},
    {"id": bob, "username": "forge_vendor", "created_at": stamp(), "inventory": {"id": bob_bag, "kind": "bag", "capacity": 20}},
]
items = [
    {"id": ore, "code": "iron_ore", "name": "Железная руда", "rarity": "common", "max_stack": 100, "attributes": {}},
    {"id": coal, "code": "coal", "name": "Уголь", "rarity": "common", "max_stack": 100, "attributes": {}},
    {"id": ingot, "code": "iron_ingot", "name": "Железный слиток", "rarity": "rare", "max_stack": 100, "attributes": {}},
]
def stack(item, index, quantity):
    return {"id": uid(), "item_template_id": item["id"], "slot_index": index, "quantity": quantity,
            **{k:item[k] for k in ("code","name","rarity","max_stack")}}
inventories = {
    alice_bag: {"id": alice_bag, "player_id": alice, "kind":"bag", "capacity":20, "used_slots":3,
                "slots":[stack(items[0],0,32),stack(items[1],2,12),stack(items[2],4,4)]},
    bob_bag: {"id": bob_bag, "player_id": bob, "kind":"bag", "capacity":20, "used_slots":1,
              "slots":[stack(items[0],0,12)]},
}
wallets = [{"id":alice_wallet,"player_id":alice,"currency_code":"gold","balance":1250,"version":1},
           {"id":bob_wallet,"player_id":bob,"currency_code":"gold","balance":200,"version":1}]
listings = [{"id":listing_id,"seller_player_id":bob,"seller_wallet_id":bob_wallet,"source_inventory_id":bob_bag,
             "item_template_id":ore,"currency_code":"gold","initial_quantity":5,"remaining_quantity":5,
             "price_per_unit":10,"status":"active","created_at":stamp()}]
recipes = [{"id":recipe_id,"code":"smelt_iron","name":"Плавка железа","duration_seconds":5,
            "inputs":[{"item_template_id":ore,"quantity":3},{"item_template_id":coal,"quantity":1}],
            "outputs":[{"item_template_id":ingot,"quantity":1}],"created_at":stamp()}]
jobs=[]
events=[{"id":uid(),"event_type":kind,"schema_version":1,"aggregate_type":"inventory","aggregate_id":alice_bag,
         "player_ids":[alice],"occurred_at":stamp(),"payload":{},"published_at":stamp(),"attempt_count":1,
         "next_attempt_at":None,"last_error":None} for kind in ["inventory.changed","crafting.completed","economy.transaction","player.created"]]
requests=[]
fail_craft_once=True
session_user=None
admin_account={"id":uid(),"username":"admin","player_id":alice,"role":"admin"}
player_account={"id":uid(),"username":"artisan","player_id":alice,"role":"player"}

def serve(route):
    global fail_craft_once, session_user
    from urllib.parse import parse_qs
    req = route.request
    parsed = urlparse(req.url)
    path = parsed.path.removeprefix("/api/v1")
    query = parse_qs(parsed.query)
    player = query.get("player_id",[None])[0]
    if path=="/auth/me":
        return route.fulfill(json=session_user) if session_user else route.fulfill(status=401,json={"detail":"Authentication required"})
    if path=="/auth/login":
        body=req.post_data_json
        session_user=admin_account if body["username"]=="admin" else player_account
        return route.fulfill(json=session_user)
    if path=="/auth/logout":
        session_user=None
        return route.fulfill(json={"status":"logged_out"})
    if session_user is None:
        return route.fulfill(status=401,json={"detail":"Authentication required"})
    if path in ("/events/queue","/crafting/queue") and session_user["role"]!="admin":
        return route.fulfill(status=403,json={"detail":"Administrator role required"})
    if req.method == "POST":
        body=req.post_data_json
        requests.append((path,body))
        if path.endswith("/move"):
            inv=inventories[path.split("/")[2]]
            src=next(s for s in inv["slots"] if s["slot_index"]==body["source_slot"])
            src["quantity"]-=body["quantity"]
            inv["slots"].append({**src,"id":uid(),"slot_index":body["target_slot"],"quantity":body["quantity"]})
            inv["used_slots"]=len(inv["slots"])
            return route.fulfill(json={"source":inv,"target":inv})
        if path.endswith("/buy"):
            listings[0]["remaining_quantity"]-=body["quantity"]
            wallets[0]["balance"]-=body["quantity"]*10; wallets[1]["balance"]+=body["quantity"]*10
            next(s for s in inventories[alice_bag]["slots"] if s["item_template_id"]==ore)["quantity"]+=body["quantity"]
            return route.fulfill(json={"replayed":False,"listing":listings[0]})
        if path=="/economy/transfer":
            wallets[0]["balance"]-=body["amount"]; wallets[1]["balance"]+=body["amount"]
            return route.fulfill(json={"replayed":False})
        if path=="/crafting/jobs":
            if fail_craft_once:
                fail_craft_once=False
                return route.fulfill(status=503,json={"detail":"simulated timeout"})
            jobs.append({"id":uid(),"player_id":alice,"recipe_id":recipe_id,"source_inventory_id":alice_bag,
                         "output_inventory_id":alice_bag,"settled_inventory_id":None,"batch_size":body["batch_size"],
                         "duration_seconds":5,"status":"pending","started_at":stamp(),
                         "ready_at":(datetime.now(timezone.utc)+timedelta(seconds=5)).isoformat(),
                         "finished_at":None,"inputs":recipes[0]["inputs"],"outputs":recipes[0]["outputs"],
                         "next_attempt_at":stamp(),"auto_attempts":0,"last_auto_error":None})
            return route.fulfill(json={"replayed":False,"job":jobs[-1]})
        # No unexpected endpoint is allowed to mutate anything.
        return route.fulfill(status=400,json={"detail":"unexpected test POST: "+path})
    data=None
    if path=="/players": data=players if session_user["role"]=="admin" else [p for p in players if p["id"]==session_user["player_id"]]
    elif path=="/players/directory": data=[{"id":p["id"],"username":p["username"]} for p in players]
    elif path=="/economy/recipients": data=[{"id":w["id"],"currency_code":w["currency_code"]} for w in wallets if w["player_id"]==player]
    elif path=="/items": data=items
    elif path=="/economy/currencies": data=[{"code":"gold","name":"Gold"}]
    elif path=="/crafting/recipes": data=recipes
    elif path=="/crafting/jobs": data=[j for j in jobs if j["player_id"]==player]
    elif path=="/marketplace/listings":
        seller=query.get("seller_player_id",[None])[0]
        data=[l for l in listings if seller is None or l["seller_player_id"]==seller]
    elif path=="/inventories":
        data=[{k:i[k] for k in ("id","kind","capacity","player_id")} for i in inventories.values() if i["player_id"]==player]
    elif path.startswith("/inventories/"): data=inventories[path.split("/")[2]]
    elif path=="/economy/wallets": data=[w for w in wallets if w["player_id"]==player]
    elif path.endswith("/ledger"): data=[]
    elif path=="/events": data=events if player in [None,alice] else []
    elif path=="/crafting/queue": data={"pending":len(jobs),"waiting":len(jobs),"due":0,"leased":0,"retry_waiting":0}
    elif path=="/events/queue": data={"pending":0,"due":0,"leased":0,"retry_waiting":0,"published":len(events)}
    if data is None: return route.fulfill(status=404,json={"detail":"unexpected test GET: "+path})
    route.fulfill(json=data)

class SPA(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):super().__init__(*args,directory=str(DIST),**kwargs)
    def do_GET(self):
        if not (DIST / urlparse(self.path).path.lstrip("/")).is_file():self.path="/index.html"
        super().do_GET()
    def log_message(self,*args):pass

server=ThreadingHTTPServer(("127.0.0.1",0),SPA)
threading.Thread(target=server.serve_forever,daemon=True).start()
try:
    with sync_playwright() as pw:
        executable=os.getenv("CHROMIUM_EXECUTABLE")
        options={"headless": True, "args":["--no-sandbox"]}
        if executable:options["executable_path"]=executable
        browser=pw.chromium.launch(**options)
        page=browser.new_page(viewport={"width":1440,"height":1000})
        failures=[]
        page.on("pageerror",lambda e:failures.append(str(e)))
        page.route("**/api/v1/**",serve)
        sockets=[]
        def live(ws):
            sockets.append(ws)
            ws.send(json.dumps({"type":"ready","schema_version":1,"resync_required":True}))
        page.route_web_socket("**/api/v1/events/ws**",live)
        base=f"http://127.0.0.1:{server.server_port}"
        page.goto(base)
        expect(page.get_by_role("heading",name="Вход в кузницу")).to_be_visible()
        page.get_by_label("Имя пользователя").fill("admin")
        page.get_by_label("Пароль",exact=True).fill("test password 123")
        page.get_by_role("button",name="Войти",exact=True).click()
        expect(page.get_by_role("heading",name="Кузница artisan")).to_be_visible(timeout=15000)
        expect(page.get_by_text("1 250",exact=True)).to_be_visible()
        expect(page.locator(".connection")).to_have_text("Live")
        if os.getenv("PREVIEW_PATH"):page.screenshot(path=os.environ["PREVIEW_PATH"],full_page=True)
        # Simulate an external change and live invalidation, no client-side delta.
        wallets[0]["balance"]=1300
        sockets[-1].send(json.dumps({"type":"event","event":{k:v for k,v in events[0].items() if k not in ("published_at","attempt_count","next_attempt_at","last_error")}}))
        expect(page.get_by_text("1 300",exact=True)).to_be_visible()
        page.get_by_role("link",name="Инвентарь",exact=False).first.click()
        expect(page.locator(".slot")).to_have_count(20)
        page.locator(".slot").nth(0).click()
        page.get_by_label("Количество",exact=True).fill("2")
        page.get_by_label("Слот назначения").select_option("1")
        page.get_by_role("button",name="Переместить",exact=True).click()
        expect(page.locator(".alert.success")).to_be_visible()
        assert requests[-1][1]["quantity"]==2 and requests[-1][1]["target_slot"]==1
        page.get_by_role("link",name="Торговая площадка").click()
        page.locator(".market-row").first.click()
        page.get_by_role("button",name="Купить",exact=True).click()
        expect(page.locator(".market-row").first).to_contain_text("4 из 5")
        assert requests[-1][1]["idempotency_key"]
        page.get_by_role("link",name="Мастерская").click()
        page.get_by_role("button",name="Запустить крафт").click()
        expect(page.get_by_role("button",name="Повторить с тем же ключом")).to_be_visible()
        before=requests[-1][1]
        page.get_by_role("button",name="Повторить с тем же ключом").click()
        expect(page.locator(".job")).to_have_count(1)
        assert requests[-1][1]==before
        page.get_by_role("link",name="Кошельки").click()
        page.get_by_label("Получатель").select_option(bob)
        expect(page.get_by_label("Кошелёк получателя")).to_have_value(bob_wallet)
        page.get_by_label("Сумма").fill("25")
        page.get_by_role("button",name="Перевести",exact=True).click()
        expect(page.locator(".wallet-card.selected strong")).to_have_text("1 265")
        page.get_by_role("link",name="Журнал событий").click()
        expect(page.locator(".event-row")).to_have_count(4)
        page.locator(".event-toggle").first.click()
        expect(page.locator("pre")).to_be_visible()
        page.get_by_role("link",name="Подготовка данных").click()
        expect(page.get_by_role("heading",name="07 · Конструктор рецептов")).to_be_visible()
        page.get_by_label("Выбор игрока").select_option(bob)
        page.get_by_role("link",name="Обзор").click()
        expect(page.get_by_role("heading",name="Кузница forge_vendor")).to_be_visible()
        expect(page.get_by_text("235",exact=True)).to_be_visible()
        page.set_viewport_size({"width":360,"height":800})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Mobile horizontal overflow"
        page.get_by_role("button",name="Выйти",exact=True).click()
        expect(page.get_by_role("heading",name="Вход в кузницу")).to_be_visible()
        page.get_by_label("Имя пользователя").fill("artisan")
        page.get_by_label("Пароль",exact=True).fill("test password 123")
        page.get_by_role("button",name="Войти",exact=True).click()
        expect(page.get_by_role("heading",name="Кузница artisan")).to_be_visible()
        expect(page.get_by_label("Выбор игрока")).to_be_disabled()
        expect(page.get_by_role("link",name="Подготовка данных")).to_have_count(0)
        page.goto(base+"/setup")
        expect(page.get_by_role("heading",name="Доступ ограничен")).to_be_visible()
        expect(page.get_by_role("heading",name="07 · Конструктор рецептов")).to_have_count(0)
        assert not failures, failures
        browser.close()
        print("Browser smoke OK: login/logout, RBAC UI, 7 pages, live invalidation, player switch, move, buy, idempotent retry, transfer, event details, mobile.")
finally:
    server.shutdown()
