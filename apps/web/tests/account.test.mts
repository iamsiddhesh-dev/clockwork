// Whose token a call carries when a browser changes hands. Run by `npm test`.
import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

type Account = typeof import("../src/lib/account");

Object.assign(globalThis, { window: globalThis });

let signedInAs = "first";
let answer: Promise<void> = Promise.resolve();
globalThis.fetch = async () => {
  const who = signedInAs;
  await answer;
  return Response.json({
    access_token: who,
    expires_at: Date.now() / 1000 + 3600,
    user_id: who,
    supabase_url: "",
    supabase_key: "",
  });
};

let opened = 0;
/** A tab of its own: a second copy of the module, with its own memory. */
const openTab = (): Promise<Account> =>
  import(new URL(`../src/lib/account.ts?tab=${++opened}`, import.meta.url).href);

beforeEach(() => {
  signedInAs = "first";
  answer = Promise.resolve();
});

test("a token asked for before logging out is not kept when it arrives after", async () => {
  const tab = await openTab();
  let arrive = () => {};
  answer = new Promise((resolve) => (arrive = resolve));
  const asked = tab.accessToken();
  tab.forgetToken();
  arrive();
  await assert.rejects(asked, tab.SignedOut);

  signedInAs = "second";
  assert.equal(await tab.accessToken(), "second");
});

test("logging out in one tab is known in the others", async () => {
  const [one, two] = [await openTab(), await openTab()];
  await one.accessToken();
  two.forgetToken();
  signedInAs = "second";
  assert.equal(await two.accessToken(), "second");
  await new Promise((resolve) => setTimeout(resolve, 100));
  assert.equal(await one.accessToken(), "second");
});
