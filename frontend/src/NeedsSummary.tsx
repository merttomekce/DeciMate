import { categoryLabel, type Brief } from "./research";

export function NeedsSummary({ brief }: { brief: Brief }) {
  return <dl className="shopping-needs">
    <div><dt>Product</dt><dd>{brief.category === "other" ? "Not identified" : categoryLabel(brief.category)}</dd></div>
    {brief.min_budget_try !== null && <div><dt>Minimum price</dt><dd>{brief.min_budget_try.toLocaleString()} TL</dd></div>}
    <div><dt>Maximum price</dt><dd>{brief.budget_try === null ? "No maximum set" : brief.budget_try.toLocaleString() + " TL"}</dd></div>
    {brief.min_screen_inches !== null && <div><dt>Minimum screen size</dt><dd>{brief.min_screen_inches} in</dd></div>}
    {!!brief.preferences.length && <div><dt>Preferences</dt><dd>{brief.preferences.join(", ")}</dd></div>}
  </dl>;
}
