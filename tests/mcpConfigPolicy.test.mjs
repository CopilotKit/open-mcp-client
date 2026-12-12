import assert from "node:assert/strict";
import test from "node:test";
import { partitionConfigs, displayMCPUrl } from "../.test-build/mcpConfigPolicy.js";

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
