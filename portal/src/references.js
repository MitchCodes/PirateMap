export function references(config, group, name) {
  const refs = [];
  if (group === "backends")
    for (const [id, r] of Object.entries(config.routes))
      if (r.backend === name) refs.push(`Route ${id}`);
  if (group === "routes") {
    for (const [id, c] of Object.entries(config.categories))
      if (c.routes.includes(name)) refs.push(`Category ${id}`);
    for (const field of ["route", "fallback_route"])
      if (config.classifier[field] === name) refs.push(`Classifier ${field}`);
  }
  if (group === "categories")
    for (const field of [
      "default_category",
      "image_category",
      "escalation_category",
    ])
      if (config[field] === name) refs.push(field);
  return refs;
}
export function rename(config, group, oldName, newName) {
  if (!/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$/.test(newName))
    throw Error(
      "Use a name of 1–80 letters, numbers, dots, dashes or underscores.",
    );
  if (newName === oldName) return config;
  if (config[group][newName]) throw Error("That name is already used.");
  const c = structuredClone(config);
  c[group] = Object.fromEntries(
    Object.entries(c[group]).map(([k, v]) => [k === oldName ? newName : k, v]),
  );
  if (group === "backends")
    for (const r of Object.values(c.routes))
      if (r.backend === oldName) r.backend = newName;
  if (group === "routes") {
    for (const cat of Object.values(c.categories))
      cat.routes = cat.routes.map((r) => (r === oldName ? newName : r));
    for (const field of ["route", "fallback_route"])
      if (c.classifier[field] === oldName) c.classifier[field] = newName;
  }
  if (group === "categories")
    for (const field of [
      "default_category",
      "image_category",
      "escalation_category",
    ])
      if (c[field] === oldName) c[field] = newName;
  return c;
}
export function move(items, from, to) {
  const copy = [...items];
  if (to < 0 || to >= copy.length) return copy;
  copy.splice(to, 0, copy.splice(from, 1)[0]);
  return copy;
}
export function comparableBenchmarks(models) {
  if (models.length < 2) return [];
  const key = (b) =>
    JSON.stringify([
      b.source,
      b.name,
      b.version,
      b.unit,
      b.higher_is_better,
      b.configuration,
      b.dataset_sha256,
    ]);
  // A shared local dataset is explicit evidence; unknown public run settings are not.
  const eligible = (b) =>
    b.score !== null &&
    b.score !== undefined &&
    (b.dataset_sha256 || (b.version && b.configuration));
  return models[0].benchmarks
    .filter(eligible)
    .map((b) => ({
      name: b.name,
      unit: b.unit,
      scores: models.map(
        (m) =>
          m.benchmarks.find((x) => eligible(x) && key(x) === key(b))?.score,
      ),
    }))
    .filter((row) => row.scores.every((x) => x !== undefined));
}
