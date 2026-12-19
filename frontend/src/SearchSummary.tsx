import { categoryLabel, type Brief, type Requirement } from "./research";

const number = new Intl.NumberFormat("en-US");
const clean = (value: string) => value.replaceAll("_", " ").trim().replace(/\s+/g, " ");
const key = (value: string) => clean(value).toLowerCase();
const label = (value: string) => clean(value).replace(/^./, c => c.toUpperCase());

function budget({ min_budget_try: min, budget_try: max }: Brief) {
  if (min !== null && max !== null) return `${number.format(min)}–${number.format(max)} TL`;
  if (max !== null) return `Up to ${number.format(max)} TL`;
  if (min !== null) return `At least ${number.format(min)} TL`;
  return "";
}

// Suppress only matching bounds. A ceiling or exact size can add information to a minimum.
function repeatsBound(item: Requirement, brief: Brief) {
  const name = key(item.name);
  const value = key(item.value);
  if (/^(screen|screen size|screen inches|display size|min screen inches)$/.test(name)) {
    const inches = value.match(/^(?:at least |min )?(\d+(?:\.\d+)?)\s*(?:inches|inch|in|"|″)?$/);
    return !!inches && Number(inches[1]) === brief.min_screen_inches &&
      (item.comparison === "at_least" || (item.comparison === "match" && /^(at least|min) /.test(value)));
  }
  if (/^(budget|budget try|price|price try|min budget|max budget)$/.test(name)) {
    const amount = value.match(/^(?:up to |at least )?(?:₺\s*)?(\d+(?:[,. ]\d{3})*)\s*(?:tl|try|₺)?$/);
    if (!amount) return false;
    const limit = Number(amount[1].replace(/\D/g, ""));
    if (item.comparison === "at_most" || value.startsWith("up to ")) return limit === brief.budget_try;
    if (item.comparison === "at_least" || value.startsWith("at least ")) return limit === brief.min_budget_try;
  }
  return false;
}

function describe(item: Requirement) {
  const value = clean(item.value);
  const prefix = item.comparison === "at_most" ? "up to " : item.comparison === "at_least" ? "at least " : "";
  return `${label(item.name)}: ${value.toLowerCase().startsWith(prefix) ? "" : prefix}${value}`;
}

function searchRows(brief: Brief) {
  const rows = new Map<string, string[]>();
  function add(title: string, value: string) {
    if (!value.trim()) return;
    const values = rows.get(title) ?? [];
    if (!values.some(v => key(v) === key(value))) rows.set(title, [...values, value]);
  }
  add("Product", brief.category === "other" ? "Not specified" : categoryLabel(brief.category));
  add("Budget", budget(brief));
  if (brief.min_screen_inches !== null) add("Screen size", `At least ${brief.min_screen_inches} inches`);

  const uses = new Set(brief.use_cases.map(key));
  const target = brief.preferences.find(text => /^Prefer a price around [\d,]+ TL$/i.test(text));
  if (target) add("Target price", target.replace(/^Prefer a price around /i, "Around "));
  function repeatsSize(text: string) {
    const inches = key(text).match(/^(\d+(?:\.\d+)?)\s*(?:inches|inch|in|"|″)$/);
    return inches && Number(inches[1]) === brief.min_screen_inches;
  }
  for (const text of brief.use_cases) {
    if (!repeatsSize(text)) add("Used for", label(text));
  }

  for (const item of brief.requirements) {
    if (item.required && !repeatsBound(item, brief)) add("Must have", describe(item));
  }
  for (const text of brief.preferences) {
    if (uses.has(key(text)) || text === target || repeatsSize(text)) continue;
    add("Nice to have", label(text));
  }
  for (const item of brief.requirements) {
    if (!item.required && !repeatsBound(item, brief)) add("Nice to have", describe(item));
  }
  return rows;
}

export function SearchSummary({ brief }: { brief: Brief }) {
  const rows = searchRows(brief);
  return (
    <dl className="search-summary needs-groups">
      {Array.from(rows, ([title, values]) => (
        <div key={title}>
          <dt>{title}</dt>
          <dd>{values.map(value => <span key={value}>{value}</span>)}</dd>
        </div>
      ))}
    </dl>
  );
}
