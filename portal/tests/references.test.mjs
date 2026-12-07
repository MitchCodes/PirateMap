import { test } from "node:test";
import assert from "node:assert/strict";
import {
  rename,
  references,
  move,
  comparableBenchmarks,
} from "../src/references.js";
const config = {
  backends: { paid: {} },
  routes: { fast: { backend: "paid" } },
  categories: { simple: { routes: ["fast"] } },
  classifier: { route: "fast", fallback_route: null },
  default_category: "simple",
  image_category: "simple",
  escalation_category: "simple",
};
test("renames repair all references without mutating the draft", () => {
  const c = rename(
    rename(
      rename(config, "backends", "paid", "api"),
      "routes",
      "fast",
      "quick",
    ),
    "categories",
    "simple",
    "general",
  );
  assert.equal(c.routes.quick.backend, "api");
  assert.equal(c.classifier.route, "quick");
  assert.deepEqual(c.categories.general.routes, ["quick"]);
  assert.equal(c.image_category, "general");
  assert.ok(config.routes.fast);
});
test("only compare explicitly compatible evaluations", () => {
  const a = {
    source: "local",
    name: "routing",
    unit: "fraction",
    dataset_sha256: "same",
    score: 0.9,
  };
  assert.equal(
    comparableBenchmarks([
      { benchmarks: [a] },
      { benchmarks: [{ ...a, score: 0.8 }] },
    ]).length,
    1,
  );
  assert.equal(
    comparableBenchmarks([
      { benchmarks: [a] },
      { benchmarks: [{ ...a, dataset_sha256: "different" }] },
    ]).length,
    0,
  );
  assert.equal(
    comparableBenchmarks([
      { benchmarks: [{ ...a, dataset_sha256: null }] },
      { benchmarks: [a] },
    ]).length,
    0,
  );
});
test("deletion references and accessible reorder", () => {
  assert.deepEqual(references(config, "routes", "fast"), [
    "Category simple",
    "Classifier route",
  ]);
  assert.deepEqual(move(["a", "b", "c"], 2, 0), ["c", "a", "b"]);
  assert.deepEqual(move(["a"], 0, -1), ["a"]);
  assert.throws(() => rename(config, "routes", "fast", "bad/name"));
});
