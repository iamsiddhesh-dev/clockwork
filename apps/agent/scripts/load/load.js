// What k6 sends to the load stack. run.py picks the scenario.
//
//   reads     RATE page reads a second for SECONDS, across the workspaces
//   messages  MESSAGES client replies, one to each conversation, as fast as
//             ten senders can post them; each queues one agent run

import http from 'k6/http';
import { check } from 'k6';
import exec from 'k6/execution';

const API = __ENV.API || 'http://api:8000';
const FAKE = __ENV.FAKE || 'http://fake:9000';
const PAGES = ['/summary', '/overview', '/approvals', '/threads'];

const SCENARIOS = {
  reads: {
    executor: 'constant-arrival-rate',
    rate: Number(__ENV.RATE || 10),
    timeUnit: '1s',
    duration: `${__ENV.SECONDS || 30}s`,
    preAllocatedVUs: 50,
    maxVUs: 400,
  },
  messages: {
    executor: 'shared-iterations',
    iterations: Number(__ENV.MESSAGES || 100),
    vus: 10,
    maxDuration: '10m',
  },
};

export const options = {
  scenarios: { [__ENV.SCENARIO]: SCENARIOS[__ENV.SCENARIO] },
  summaryTrendStats: ['med', 'p(95)', 'p(99)', 'max'],
};

// The metrics as JSON, for run.py.
export function handleSummary(data) {
  return { stdout: JSON.stringify(data.metrics) };
}

export function setup() {
  return http.get(`${FAKE}/targets`).json();
}

export default function (targets) {
  const n = exec.scenario.iterationInTest;
  const who = targets[n % targets.length];
  const params = { headers: { Authorization: `Bearer ${who.token}`, 'Content-Type': 'application/json' } };
  if (__ENV.SCENARIO === 'messages') {
    const thread = who.threads[Math.floor(n / targets.length) % who.threads.length];
    const body = JSON.stringify({ body: 'Sounds good. Could you start on Monday?' });
    check(http.post(`${API}/threads/${thread}/messages`, body, params), { ok: (r) => r.status === 202 });
  } else {
    const page = PAGES[Math.floor(n / targets.length) % PAGES.length];
    check(http.get(`${API}${page}`, { ...params, tags: { name: page } }), { ok: (r) => r.status === 200 });
  }
}
