import assert from "node:assert/strict";
import test from "node:test";
import { partitionConfigs, displayMCPUrl, prepareConfigSave, loadSavedConfigs, savedConfigState, removeSavedConfig } from "../.test-build/mcpConfigPolicy.js";

const policy = { allowedOrigins: ["https://approved.example"], unsafeLocal: false };
const saved = {
  allowed: { transport: "sse", url: "https://approved.example/sse?token=SENTINEL" },
  stdio: { transport: "stdio", command: "python", args: [] },
  private: { transport: "sse", url: "http://127.0.0.1/sse" },
  other: { transport: "sse", url: "https://unapproved.example/sse" },
  malformed: { transport: "sse" },
};

test("mixed saved configs activate only policy-compatible entries", () => {
  const result = partitionConfigs(saved, policy);
  assert.deepEqual(Object.keys(result.allowed), ["allowed"]);
  assert.deepEqual(Object.keys(result.quarantined), ["stdio", "private", "other", "malformed"]);
  assert.deepEqual(saved.stdio.args, []);
});

test("pending policy quarantines every saved entry", () => {
  assert.deepEqual(partitionConfigs(saved, null).allowed, {});
  assert.equal(Object.keys(partitionConfigs(saved, null).quarantined).length, 5);
});

test("quarantined entries can be removed or replaced without losing active entries", () => {
  const { allowed, quarantined } = partitionConfigs(saved, policy);
  delete quarantined.private;
  const replaced = partitionConfigs({ ...quarantined, ...allowed, stdio: saved.allowed }, policy);
  assert.deepEqual(Object.keys(replaced.allowed).sort(), ["allowed", "stdio"]);
  assert.deepEqual(Object.keys(replaced.quarantined), ["other", "malformed"]);
});

test("local opt-in and eight-server limit are explicit", () => {
  assert.equal(Object.keys(partitionConfigs(saved, { ...policy, unsafeLocal: true }).allowed).length, 4);
  const many = Object.fromEntries(Array.from({ length: 9 }, (_, index) => [String(index), saved.allowed]));
  assert.equal(Object.keys(partitionConfigs(many, policy).allowed).length, 8);
  assert.equal(Object.keys(partitionConfigs(many, policy).quarantined).length, 1);
});

test("display masks complete query, fragment and credentials", () => {
  const shown = displayMCPUrl("https://user:SENTINEL@approved.example/sse?token=SENTINEL#SENTINEL");
  assert.equal(shown, "https://approved.example/sse?[hidden]#[hidden]");
  assert.equal(displayMCPUrl("invalid SENTINEL"), "Invalid URL");
  assert.equal(displayMCPUrl("file:///SENTINEL"), "Invalid URL");
});

test("saving nine named legacy entries preserves all eight active servers", () => {
  const legacy = Object.fromEntries(Array.from({ length: 9 }, (_, index) => [`server-${index + 1}`, saved.allowed]));
  const loaded = loadSavedConfigs(legacy, policy);
  assert.deepEqual(Object.keys(loaded.allowed), Array.from({ length: 8 }, (_, index) => `server-${index + 1}`));
  assert.deepEqual(Object.keys(loaded.quarantined), ["server-9"]);
  const checked = prepareConfigSave(loaded.allowed, loaded.quarantined, loaded.allowed, policy);
  assert.deepEqual(checked, loaded);
  assert.deepEqual(loadSavedConfigs(savedConfigState(checked), policy), loaded);
});

test("new numeric names at capacity cannot displace existing active names", () => {
  const active = Object.fromEntries(Array.from({ length: 8 }, (_, index) => [`server-${index + 1}`, saved.allowed]));
  const checked = prepareConfigSave(active, {}, { ...active, 0: saved.allowed }, policy);
  assert.deepEqual(Object.keys(checked.allowed), Object.keys(active));
  assert.deepEqual(Object.keys(checked.quarantined), ["0"]);
  assert.deepEqual(loadSavedConfigs(savedConfigState(checked), policy).allowed, active);
});

test("quarantined entries need explicit activation or replacement at capacity", () => {
  const active = Object.fromEntries(Array.from({ length: 8 }, (_, index) => [`server-${index + 1}`, saved.allowed]));
  const quarantine = { ninth: saved.allowed };
  const fewer = { ...active };
  delete fewer["server-1"];
  const removed = prepareConfigSave(active, quarantine, fewer, policy);
  assert.deepEqual(removed.allowed, fewer);
  assert.deepEqual(loadSavedConfigs(savedConfigState(removed), policy).quarantined, quarantine);
  const replaced = prepareConfigSave(active, quarantine, { ...fewer, ninth: saved.allowed }, policy);
  assert.equal(Object.keys(replaced.allowed).length, 8);
  assert.ok(replaced.allowed.ninth);
  assert.ok(!replaced.allowed["server-1"]);
  assert.deepEqual(replaced.quarantined, {});
});

test("removal during policy outage retains eight active designations after recovery", () => {
  const active = Object.fromEntries(Array.from({ length: 8 }, (_, index) => [`server-${index + 1}`, saved.allowed]));
  const stored = savedConfigState({ allowed: active, quarantined: { ninth: saved.allowed } });
  assert.deepEqual(loadSavedConfigs(stored, null).allowed, {});
  const removed = removeSavedConfig(stored, "ninth", null);
  const unavailable = loadSavedConfigs(removed, null);
  assert.deepEqual(unavailable.allowed, {});
  assert.equal(Object.keys(unavailable.quarantined).length, 8);
  const recovered = loadSavedConfigs(removed, policy);
  assert.deepEqual(recovered.allowed, active);
  assert.deepEqual(recovered.quarantined, {});
  assert.deepEqual(stored.active, active);
  assert.ok(stored.quarantined.ninth);
});

test("removing temporarily blocked active entry preserves every other designation", () => {
  const stored = savedConfigState({ allowed: { first: saved.allowed, second: saved.allowed }, quarantined: { third: saved.allowed } });
  const recovered = loadSavedConfigs(removeSavedConfig(stored, "first", null), policy);
  assert.deepEqual(Object.keys(recovered.allowed), ["second"]);
  assert.deepEqual(Object.keys(recovered.quarantined), ["third"]);
});

test("legacy entries cannot be mutated without a policy to establish designations", () => {
  assert.deepEqual(removeSavedConfig(saved, "stdio", null), saved);
  const recovered = loadSavedConfigs(removeSavedConfig(saved, "stdio", policy), policy);
  assert.deepEqual(Object.keys(recovered.allowed), ["allowed"]);
  assert.ok(!recovered.quarantined.stdio);
});
