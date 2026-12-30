import test from 'node:test';
import assert from 'node:assert/strict';
import { hoursFor } from '../dist/markets.js';

const h = 3600000;
const now = Date.parse("2026-10-24T23:39Z");
const start = Date.parse("2026-10-24T23:00Z");
const zone = {
  eligible: true, issuedAt: "2026-10-24T13:00Z", expiresAt: "2026-10-25T11:00Z",
  published: [[start-h, 50], [start, -3], [start+h, 0], [start+3*h, 82]],
  estimates: [[start+h, 100], [start+2*h, 65], [start+3*h, 50], [start+4*h,-5], [start+72*h, 1]]
};

test("actuals win, even zero or negative, and no price is invented for an auction gap", () => {
  const values = hoursFor(zone, now);
  assert.equal(values.length,72);
  assert.deepEqual(values.slice(0,5).map(v=>v.value),[-3,0,undefined,82,-5]);
  assert.equal(values[2].kind,"missing");
  assert.equal(values[3].kind,"published");
  assert.equal(values[4].kind,"estimate");
  assert.equal(values.at(-1).time,start+71*h);
  assert.equal(hoursFor(zone,now+h).at(-1).value,1);
});

test("ineligible, expired and future-issued estimates are hidden even in a cached response", () => {
  for (const change of [{eligible:false},{expiresAt:new Date(now).toISOString()},
      {issuedAt:new Date(now+1).toISOString()}, {published:[]}, {expiresAt:null}]) {
    assert.ok(hoursFor({...zone,...change},now).every(v=>v.kind!=="estimate"));
  }
});

test("the 72-hour slider keeps both hours across the autumn clock change", () => {
  const result = hoursFor(zone,now);
  assert.equal(new Set(result.map(v=>v.time)).size,72);
  const local = time => new Intl.DateTimeFormat("en-GB",{hour:"numeric",timeZone:"Europe/Berlin"}).format(time);
  assert.equal(local(result[1].time),local(result[2].time));
  assert.equal(result[2].time-result[1].time,h);
});
