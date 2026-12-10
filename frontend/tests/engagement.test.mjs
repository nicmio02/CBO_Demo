// Checks for the sales signals in src/engagement.js.
//
//     node --test frontend/tests/
import assert from "node:assert/strict";
import test from "node:test";

import {
  actionCount,
  daysSince,
  engagementFlags,
  rollupByCompany,
  trendOf,
} from "../src/engagement.js";

const NOW = Date.parse("2026-10-29T12:00:00Z");
const daysAgo = (n) => new Date(NOW - n * 24 * 60 * 60 * 1000).toISOString();

function row(current, previous, extra = {}) {
  return {
    current: { active_days: 0, ...current },
    previous: { active_days: 0, ...previous },
    first_active_at: daysAgo(200),
    last_active_at: daysAgo(1),
    ...extra,
  };
}

test("actionCount leaves out logins and corrections", () => {
  assert.equal(actionCount({ uploads: 2, analyses: 3, reports: 1, corrections: 9, active_days: 4 }), 6);
});

test("rising needs both the minimum and the factor", () => {
  const flags = (cur, prev) => engagementFlags(row(cur, prev), { days: 30, now: NOW }).rising;
  assert.equal(flags({ uploads: 6 }, { uploads: 3 }), true);
  assert.equal(flags({ uploads: 6 }, { uploads: 4 }), false);
  assert.equal(flags({ uploads: 4 }, {}), false);
  assert.equal(flags({ uploads: 5 }, {}), true);
});

test("quiet when activity stopped or nothing for three weeks", () => {
  const dropped = row({}, { active_days: 3 }, { last_active_at: daysAgo(10) });
  assert.equal(engagementFlags(dropped, { days: 7, now: NOW }).quiet, true);
  const idle = row({}, {}, { last_active_at: daysAgo(22) });
  assert.equal(engagementFlags(idle, { days: 7, now: NOW }).quiet, true);
  const steady = row({ active_days: 2 }, { active_days: 3 }, { last_active_at: daysAgo(2) });
  assert.equal(engagementFlags(steady, { days: 7, now: NOW }).quiet, false);
  const never = row({}, {}, { first_active_at: null, last_active_at: null });
  assert.equal(engagementFlags(never, { days: 7, now: NOW }).quiet, false);
});

test("new when the first event falls in the window", () => {
  const fresh = row({ uploads: 1 }, {}, { first_active_at: daysAgo(5) });
  assert.equal(engagementFlags(fresh, { days: 7, now: NOW }).isNew, true);
  assert.equal(engagementFlags(fresh, { days: 7, now: NOW + 3 * 86400000 }).isNew, false);
});

test("trend and daysSince", () => {
  assert.equal(trendOf(3, 1), "up");
  assert.equal(trendOf(1, 3), "down");
  assert.equal(trendOf(2, 2), "flat");
  assert.equal(daysSince(daysAgo(3), NOW), 3);
  assert.equal(daysSince(null, NOW), null);
});

test("company rollup sums counts and keeps the busiest active days", () => {
  const rows = [
    { company_id: "c1", company_name: "Acme", ...row({ active_days: 2, uploads: 1 }, {}, { last_active_at: daysAgo(4) }) },
    { company_id: "c1", company_name: "Acme", ...row({ active_days: 5, uploads: 2 }, {}, { last_active_at: daysAgo(1), first_active_at: daysAgo(300) }) },
    { company_id: "c2", company_name: "Other", ...row({}, {}) },
  ];
  const [acme, other] = rollupByCompany(rows);
  assert.equal(acme.accounts.length, 2);
  assert.equal(acme.current.uploads, 3);
  assert.equal(acme.current.active_days, 5);
  assert.equal(acme.last_active_at, daysAgo(1));
  assert.equal(acme.first_active_at, daysAgo(300));
  assert.equal(other.company_name, "Other");
});
