// Sales signals for the admin Activity tab, computed from the per-account
// totals of GET /api/admin/engagement. Pure functions: no React, no fetches.

export const ENGAGEMENT_WINDOWS = [7, 30, 90];

// Rising: at least this many actions now, and at least this factor more than
// the previous period of the same length.
export const RISING_MIN_ACTIONS = 5;
export const RISING_FACTOR = 2;
// Going quiet: active on at least this many days last period and none now, or
// nothing at all for this many days after having been active.
export const QUIET_MIN_PREVIOUS_DAYS = 3;
export const QUIET_IDLE_DAYS = 21;

const DAY_MS = 24 * 60 * 60 * 1000;

export const ENGAGEMENT_COUNTERS = [
  "active_days",
  "uploads",
  "analyses",
  "samples_analysed",
  "reprocesses",
  "merges",
  "corrections",
  "reports",
  "projects",
];

// Things a customer does on purpose. Logins and corrections are left out: a
// login fires on every page load, and corrections follow from analyses.
export function actionCount(period = {}) {
  return (
    (period.uploads || 0) +
    (period.analyses || 0) +
    (period.reprocesses || 0) +
    (period.merges || 0) +
    (period.reports || 0)
  );
}

export function trendOf(current = 0, previous = 0) {
  if (current > previous) {
    return "up";
  }
  if (current < previous) {
    return "down";
  }
  return "flat";
}

function toTime(value) {
  const time = value ? new Date(value).getTime() : NaN;
  return Number.isFinite(time) ? time : null;
}

export function engagementFlags(row, { days, now = Date.now() }) {
  const current = actionCount(row.current);
  const previous = actionCount(row.previous);
  const lastActive = toTime(row.last_active_at);
  const firstActive = toTime(row.first_active_at);

  const rising = current >= RISING_MIN_ACTIONS && current >= RISING_FACTOR * previous;
  const droppedOff =
    (row.previous?.active_days || 0) >= QUIET_MIN_PREVIOUS_DAYS && (row.current?.active_days || 0) === 0;
  const idle = lastActive !== null && now - lastActive > QUIET_IDLE_DAYS * DAY_MS;
  const isNew = firstActive !== null && now - firstActive <= days * DAY_MS;

  return { rising, quiet: droppedOff || idle, isNew };
}

export function daysSince(value, now = Date.now()) {
  const time = toTime(value);
  return time === null ? null : Math.max(0, Math.floor((now - time) / DAY_MS));
}

function emptyPeriod() {
  return Object.fromEntries(ENGAGEMENT_COUNTERS.map((name) => [name, 0]));
}

// Sum account rows into one row per company. Active days take the busiest
// account rather than the sum, so two colleagues on the same day count once
// at most; it is a lower bound, not an exact company figure.
export function rollupByCompany(rows) {
  const companies = new Map();
  for (const row of rows) {
    const id = row.company_id || "none";
    if (!companies.has(id)) {
      companies.set(id, {
        key: `company:${id}`,
        company_id: row.company_id,
        company_name: row.company_name,
        accounts: [],
        first_active_at: null,
        last_active_at: null,
        current: emptyPeriod(),
        previous: emptyPeriod(),
      });
    }
    const company = companies.get(id);
    company.accounts.push(row);
    for (const period of ["current", "previous"]) {
      for (const name of ENGAGEMENT_COUNTERS) {
        const value = row[period]?.[name] || 0;
        company[period][name] =
          name === "active_days" ? Math.max(company[period][name], value) : company[period][name] + value;
      }
    }
    const last = toTime(row.last_active_at);
    if (last !== null && (toTime(company.last_active_at) ?? -Infinity) < last) {
      company.last_active_at = row.last_active_at;
    }
    const first = toTime(row.first_active_at);
    if (first !== null && (toTime(company.first_active_at) ?? Infinity) > first) {
      company.first_active_at = row.first_active_at;
    }
  }
  return Array.from(companies.values());
}
