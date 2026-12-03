import { categoryLabel, type Brief } from "./research";

export function NeedsSummary({ brief }: { brief: Brief }) {
  const extraPreferences = brief.preferences.filter((preference) => !brief.use_cases.includes(preference));
  return <dl className="shopping-needs">
    <div><dt>Product</dt><dd>{brief.category === "other" ? "Not identified" : categoryLabel(brief.category)}</dd></div>
    {brief.min_budget_try !== null && <div><dt>Minimum price</dt><dd>{brief.min_budget_try.toLocaleString()} TL</dd></div>}
    <div><dt>Maximum price</dt><dd>{brief.budget_try === null ? "No maximum set" : brief.budget_try.toLocaleString() + " TL"}</dd></div>
    {brief.min_screen_inches !== null && <div><dt>Minimum screen size</dt><dd>{brief.min_screen_inches} in</dd></div>}
    {!!brief.use_cases.length && <div><dt>Intended use</dt><dd>{brief.use_cases.join(", ")}</dd></div>}
    {!!extraPreferences.length && <div><dt>Preferences</dt><dd>{extraPreferences.join(", ")}</dd></div>}
    {brief.requirements.map((item) => <div key={item.name}>
      <dt>{item.name}</dt>
      <dd>{item.comparison === "at_most" ? "Up to " : item.comparison === "at_least" ? "At least " : ""}{item.value}
        <small className="requirement-priority">{item.required ? "Required" : "Preferred"}</small>
      </dd>
    </div>)}
  </dl>;
}
