import { WorkspaceSelect } from "./WorkspaceSelect";
import { useRef, useState } from "react";

import { categories, type Brief, type Category, type Requirement } from "./research";

type DraftItem = Requirement & { id: number };

export function NeedsEditor({ brief, version, busy, categoryLocked, onSave, onCancel }: {
  brief: Brief;
  version: number;
  busy: boolean;
  categoryLocked: boolean;
  onSave: (brief: Brief, version: number) => Promise<boolean>;
  onCancel: () => void;
}) {
  const originalVersion = useRef(version);
  const nextId = useRef(brief.requirements.length);
  const [items, setItems] = useState<DraftItem[]>(() => brief.requirements.map((item, id) => ({ ...item, id })));
  const [validation, setValidation] = useState("");
  const stale = originalVersion.current !== version;

  function update(id: number, values: Partial<Requirement>) {
    setItems((current) => current.map((item) => item.id === id ? { ...item, ...values } : item));
  }

  return (
    <form className="needs-editor" onSubmit={async (event) => {
      event.preventDefault();
      const data = new FormData(event.currentTarget);
      const optionalNumber = (name: string) => data.get(name) ? Number(data.get(name)) : null;
      const list = (name: string) => [...new Set(String(data.get(name) ?? "").split(/\r?\n/).map((item) => item.trim()).filter(Boolean))];
      const floor = optionalNumber("floor");
      const ceiling = optionalNumber("ceiling");
      const uses = list("use-cases");
      const preferences = list("preferences");
      const requirements = items.map(({ name, value, required, comparison }) => ({
        name: name.trim(), value: value.trim(), required, comparison,
      }));
      if (floor !== null && ceiling !== null && floor > ceiling) {
        setValidation("Enter a maximum price at least as high as the minimum.");
        return;
      }
      if (uses.length > 12 || preferences.length > 12 || [...uses, ...preferences].some((line) => line.length > 240)) {
        setValidation("Use up to 12 lines per field, with 240 characters per line.");
        return;
      }
      if (requirements.some((item) => !item.name || !item.value) ||
          new Set(requirements.map((item) => item.name.toLocaleLowerCase())).size !== requirements.length) {
        setValidation("Give each additional need a distinct name and a value.");
        return;
      }
      setValidation("");
      await onSave({
        category: categoryLocked ? brief.category : String(data.get("category")) as Category,
        min_budget_try: floor, budget_try: ceiling, min_screen_inches: optionalNumber("screen"),
        use_cases: uses, preferences, requirements,
      }, originalVersion.current);
    }}>
      <fieldset disabled={busy || stale}>
        <div className="needs-editor-basics">
          <label>Product
            <input
              name="category"
              type="text"
              list="decimate-category-suggestions"
              defaultValue={brief.category}
              disabled={categoryLocked}
              maxLength={80}
              required
              placeholder="e.g. mechanical keyboard, foundation, laptop"
            />
            <datalist id="decimate-category-suggestions">
              {categories.filter(([value]) => value !== "other").map(([value, label]) =>
                <option key={value} value={value}>{label}</option>)}
              <option value="mechanical keyboard">Mechanical keyboard</option>
              <option value="gaming keyboard">Gaming keyboard</option>
              <option value="foundation">Foundation</option>
              <option value="mascara">Mascara</option>
              <option value="lipstick">Lipstick</option>
              <option value="skincare moisturizer">Skincare moisturizer</option>
            </datalist>
          </label>
          <label>Minimum price (TL)<input name="floor" type="number" min={1} max={100000000} defaultValue={brief.min_budget_try ?? ""} /></label>
          <label>Maximum price (TL)<input name="ceiling" type="number" min={1} max={100000000} defaultValue={brief.budget_try ?? ""} /></label>
          <label>Minimum screen (in)<input name="screen" type="number" min={0.1} max={200} step="any" defaultValue={brief.min_screen_inches ?? ""} /></label>
          <label>Intended use<textarea name="use-cases" rows={2} defaultValue={brief.use_cases.join("\n")} placeholder="One use per line" /></label>
          <label>Other preferences<textarea name="preferences" rows={2} defaultValue={brief.preferences.join("\n")} placeholder="One preference per line" /></label>
        </div>
        <div className="section-head needs-item-heading">
          <h3>Additional needs</h3>
          <button type="button" disabled={items.length >= 20} onClick={() => {
            const id = nextId.current++;
            setItems((current) => [...current, { id, name: "", value: "", required: false, comparison: "match" }]);
          }}>Add a need</button>
        </div>
        {items.map((item, index) => (
          <fieldset className="needs-editor-item" key={item.id}>
            <legend>{item.name.trim() || "New need"}</legend>
            <label>Name<input maxLength={60} required value={item.name} placeholder="Color, width, RAM…" onChange={(event) =>
              update(item.id, { name: event.target.value })} /></label>
            <label>Value<input maxLength={240} required value={item.value} placeholder="Black, 120 cm, 16 GB…" onChange={(event) =>
              update(item.id, { value: event.target.value })} /></label>
            <label>Condition<WorkspaceSelect value={item.comparison} onValueChange={(value) =>
              update(item.id, { comparison: value as Requirement["comparison"] })}>
              <option value="match">Matches</option><option value="at_most">At most</option><option value="at_least">At least</option>
            </WorkspaceSelect></label>
            <label>Priority<WorkspaceSelect value={item.required ? "required" : "preferred"} onValueChange={(value) =>
              update(item.id, { required: value === "required" })}>
              <option value="preferred">Preferred</option><option value="required">Required</option>
            </WorkspaceSelect></label>
            <button className="subtle-action" type="button" aria-label={"Remove need " + (item.name || (index + 1))}
              onClick={() => setItems((current) => current.filter((entry) => entry.id !== item.id))}>Remove</button>
          </fieldset>
        ))}
      </fieldset>
      {stale && <p className="notice" role="status">The conversation updated these requirements. Cancel and reopen to edit the latest version.</p>}
      {validation && <p role="alert" className="error">{validation}</p>}
      <div className="actions">
        <button className="primary" type="submit" disabled={busy || stale}>Save and update results</button>
        <button type="button" disabled={busy} onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}
