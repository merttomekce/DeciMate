import { categoryLabel, type Brief } from "./research";

export function NeedsSummary({ brief }: { brief: Brief }) {
  const hardReqs = brief.requirements.filter((item) => item.required);
  const prefReqs = brief.requirements.filter((item) => !item.required);
  const extraPreferences = brief.preferences.filter((preference) => !brief.use_cases.includes(preference));

  const formatReq = (item: Brief["requirements"][number]) =>
    `${item.comparison === "at_most" ? "Up to " : item.comparison === "at_least" ? "At least " : ""}${item.value}`;

  return (
    <div className="needs-groups">
      <dl className="shopping-needs">
        <div><dt>Product category</dt><dd>{brief.category === "other" ? "Not identified" : categoryLabel(brief.category)}</dd></div>
        <div>
          <dt>Hard constraints</dt>
          <dd>
            {[
              brief.min_budget_try !== null ? `Min ${brief.min_budget_try.toLocaleString()} TL` : null,
              brief.budget_try !== null ? `Max ${brief.budget_try.toLocaleString()} TL` : "No max budget",
              brief.min_screen_inches !== null ? `Screen ≥ ${brief.min_screen_inches}"` : null,
              ...hardReqs.map((r) => `${r.name}: ${formatReq(r)}`),
            ]
              .filter(Boolean)
              .join(" · ")}
          </dd>
        </div>
        {(brief.use_cases.length > 0 || extraPreferences.length > 0 || prefReqs.length > 0) && (
          <div>
            <dt>Preferences</dt>
            <dd>
              {[
                ...brief.use_cases,
                ...extraPreferences,
                ...prefReqs.map((r) => `${r.name}: ${formatReq(r)}`),
              ].join(" · ")}
            </dd>
          </div>
        )}
      </dl>
    </div>
  );
}
