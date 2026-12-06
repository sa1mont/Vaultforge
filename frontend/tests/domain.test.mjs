import test from 'node:test'
import assert from 'node:assert/strict'
import { slotItems, materialTotal, craftRequirements, craftAllowed, commandPayload, websocketUrl, isDomainEvent, RecentIds, validMaterials, remainingSeconds, integer } from '../src/lib/domain.ts'

const ore='ore', coal='coal', ingot='ingot'
const inventory={id:'bag',player_id:'p',kind:'bag',capacity:4,used_slots:3,slots:[{slot_index:0,item_template_id:ore,quantity:4},{slot_index:2,item_template_id:ore,quantity:5},{slot_index:3,item_template_id:coal,quantity:2}]}
const recipe={id:'recipe',duration_seconds:5,inputs:[{item_template_id:ore,quantity:3},{item_template_id:coal,quantity:1}],outputs:[{item_template_id:ingot,quantity:1}]}
test('slot indices represent empty slots and stacks',()=>{const slots=slotItems(inventory);assert.equal(slots.length,4);assert.equal(slots[1].stack,undefined);assert.equal(slots[2].stack.quantity,5)})
test('material totals span slots',()=>assert.equal(materialTotal(inventory,ore),9))
test('craft batch validates materials and duration',()=>{assert.equal(craftAllowed(recipe,2,inventory),true);assert.equal(craftAllowed(recipe,3,inventory),false);assert.equal(craftAllowed(recipe,0,inventory),false);assert.equal(craftAllowed({...recipe,duration_seconds:50000},2,inventory),false)})
test('requirements are scaled',()=>assert.deepEqual(craftRequirements(recipe,2,inventory).map(x=>[x.required,x.available]),[[6,9],[2,2]]))
test('recipe material validation rejects duplicates and fractional quantity',()=>{assert.equal(validMaterials(recipe.inputs),true);assert.equal(validMaterials([recipe.inputs[0],recipe.inputs[0]]),false);assert.equal(validMaterials([{item_template_id:ore,quantity:1.5}]),false)})
test('idempotent retry keeps request body and key',()=>{const body={quantity:2};const request=commandPayload(body,'first-key');assert.deepEqual(request,{quantity:2,idempotency_key:'first-key'});assert.deepEqual(body,{quantity:2})})
test('WebSocket uses same origin including HTTPS and player filter',()=>{assert.equal(websocketUrl('http://localhost:8080','p'),'ws://localhost:8080/api/v1/events/ws?player_id=p');assert.equal(websocketUrl('https://example.test',null),'wss://example.test/api/v1/events/ws')})
test('validate event contract',()=>{assert.equal(isDomainEvent({schema_version:1,id:'a',aggregate_id:'b',aggregate_type:'inventory',occurred_at:'date',event_type:'inventory.changed',player_ids:['p'],payload:{}}),true);assert.equal(isDomainEvent({id:'a'}),false)})
test('bounded dedup cache',()=>{const seen=new RecentIds(2);assert.equal(seen.remember('a'),true);assert.equal(seen.remember('a'),false);seen.remember('b');seen.remember('c');assert.equal(seen.remember('a'),true)})
test('ready deadline only estimates countdown',()=>{const now=Date.parse('2026-12-06T10:00:00Z');assert.equal(remainingSeconds('2026-12-06T10:00:01Z',now),1);assert.equal(remainingSeconds('2026-12-06T09:59:00Z',now),0)})
test('safe integer validation',()=>{assert.equal(integer(2,1,3),true);assert.equal(integer('2',1,3),false);assert.equal(integer(1.5,1,3),false)})
