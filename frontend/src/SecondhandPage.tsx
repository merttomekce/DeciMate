import { useEffect, useRef, useState, type FormEvent } from "react";

import { categories, categoryLabel, type Category } from "./research";
import { WorkspaceIcon } from "./WorkspaceIcon";
import { WorkspaceSelect } from "./WorkspaceSelect";

const types = categories.filter(([id]) => id !== "other");
type Draft = {
  title: string;
  category: Category | null;
  brand: string;
  model_code: string;
  description: string;
  attributes: { name: string; value: string }[];
};
type Listing = Draft & {
  id: string;
  mine: boolean;
  published: string;
  condition: string;
  price: number;
};
type Results = { items: Listing[]; more: boolean };
const empty: Draft = { title: "", category: null, brand: "", model_code: "", description: "", attributes: [] };
const money = new Intl.NumberFormat("tr-TR", { style: "currency", currency: "TRY", maximumFractionDigits: 0 });

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch("/api/listings" + path, options);
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(typeof data?.detail === "string" ? data.detail : "Could not load listings. Try again.");
  }
  return response.status === 204 ? null as T : response.json();
}

function post<T>(path: string, body: object) {
  return request<T>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

function problem(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong. Please retry.";
}

async function preparePhoto(file: File) {
  if (file.size > 24 * 1024 * 1024) throw new Error("Choose a photo under 24 MB.");
  const bitmap = await createImageBitmap(file).catch(() => {
    throw new Error("Choose a JPEG, PNG or WebP photo.");
  });
  const scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  return canvas.toDataURL("image/jpeg", 0.9);
}

// Adapted from Hackathon-26 AISellModal's camera/gallery and editable draft flow.
function SellForm({ connected, back }: { connected: boolean; back: string }) {
  const gallery = useRef<HTMLInputElement>(null);
  const camera = useRef<HTMLInputElement>(null);
  const [photo, setPhoto] = useState("");
  const [draft, setDraft] = useState(empty);
  const [condition, setCondition] = useState("");
  const [price, setPrice] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [analyzed, setAnalyzed] = useState(false);

  async function choose(file?: File) {
    if (!file) return;
    setError("");
    setBusy("Preparing photo…");
    try {
      const preview = await preparePhoto(file);
      setPrice("");
      setPhoto(preview);
      setDraft(empty);
      setAnalyzed(false);
      setCondition("");
      if (connected) {
        setBusy("Reading the product photo…");
        const result = await post<Draft>("/analyze", { photo: preview.split(",")[1] });
        setDraft(result);
        setAnalyzed(true);
      }
    } catch (err) { setError(problem(err)); }
    finally { setBusy(""); }
  }

  async function publish(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft.category || !condition) return setError("Choose a category and condition before publishing.");
    setError("");
    setBusy("Publishing…");
    try {
      const { id } = await post<{ id: string }>("", {
        photo: photo.split(",")[1], offer: { ...draft, condition, price: Number(price) },
      });
      window.location.assign(back + (back.includes("?") ? "&" : "?") + "listing=" + id);
    } catch (err) { setError(problem(err)); setBusy(""); }
  }

  function textField(key: "title" | "brand" | "model_code", label: string, maxLength: number) {
    return <label>{label}<input required={key === "title"} maxLength={maxLength} value={draft[key]}
      onChange={e => setDraft({ ...draft, [key]: e.target.value })} /></label>;
  }

  return <form onSubmit={publish}>
    <fieldset disabled={!!busy} className="sell-layout">
      <div className="sell-photo">
        {photo ? <img src={photo} alt="Listing preview" /> :
          <div className="photo-guide"><WorkspaceIcon name="camera" />
            <h2>Show the whole product</h2>
            <p>Use natural light and keep the model label in focus. Leave personal details out of the frame.</p>
          </div>}
        <input ref={gallery} hidden type="file" accept="image/jpeg,image/png,image/webp"
          onChange={e => { void choose(e.target.files?.[0]); e.target.value = ""; }} />
        <input ref={camera} hidden type="file" accept="image/*" capture="environment"
          onChange={e => { void choose(e.target.files?.[0]); e.target.value = ""; }} />
        <div className="actions">
          <button type="button" className={photo ? "" : "primary"} onClick={() => gallery.current?.click()}>
            {photo ? "Replace photo" : "Choose photo"}</button>
          <button type="button" onClick={() => camera.current?.click()}><WorkspaceIcon name="camera" />Take photo</button>
        </div>
        <p className="muted">{connected ? "Choosing a photo sends it to your connected model for a draft." :
          <>Enter details yourself or <a href="/settings">connect a vision model</a> before choosing a photo.</>}</p>
        {photo && <small className="muted">Replacing the photo resets the draft.</small>}
        {busy && <p role="status">{busy}</p>}
        {error && <p role="alert" className="error">{error}</p>}
      </div>
      {!photo || busy.startsWith("Reading") ? <div className="sell-guide">
        <h2>Review before publishing</h2>
        <p>Check the brand, model and visible features. Add any defects, choose the condition and set your asking price.</p>
        <p className="muted">Only published items appear in other shoppers’ research.</p>
      </div> :
      <div className="sell-fields">
        <h2>{analyzed ? "Check the photo details" : "Product details"}</h2>
        {textField("title", "Listing title", 120)}
        <div className="fields">
          <label>Category<WorkspaceSelect required value={draft.category ?? ""} aria-label="Category" disabled={!!busy}
            onValueChange={value => setDraft({ ...draft, category: value as Category })}>
            <option value="" disabled>Choose category</option>
            {types.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </WorkspaceSelect></label>
          <label>Condition<WorkspaceSelect required value={condition} aria-label="Condition" disabled={!!busy} onValueChange={setCondition}>
            <option value="" disabled>Choose condition</option>
            {["Like new", "Good", "Fair", "Needs repair"].map(value => <option key={value} value={value}>{value}</option>)}
          </WorkspaceSelect></label>
        </div>
        <div className="fields">{textField("brand", "Brand", 60)}{textField("model_code", "Model code", 80)}</div>
        <label>Description and defects<textarea rows={3} maxLength={800} value={draft.description}
          onChange={e => setDraft({ ...draft, description: e.target.value })} /></label>
        {draft.attributes.map((a, i) => <div className="feature-row" key={i}>
          {(["name", "value"] as const).map(key => <input key={key} aria-label={"Feature " + (i + 1) + " " + key}
            placeholder={key === "name" ? "Feature" : "Value"} value={a[key]} required maxLength={key === "name" ? 60 : 240}
            onChange={e => setDraft({ ...draft, attributes: draft.attributes.map((item, j) =>
              i === j ? { ...item, [key]: e.target.value } : item) })} />)}
          <button type="button" onClick={() => setDraft({ ...draft, attributes: draft.attributes.filter((_, j) => j !== i) })}>Remove</button>
        </div>)}
        {draft.attributes.length < 12 && <button className="subtle-action" type="button" onClick={() =>
          setDraft({ ...draft, attributes: [...draft.attributes, { name: "", value: "" }] })}>
          <WorkspaceIcon name="plus" />Add feature</button>}
        <label>Asking price (TL)<input name="price" type="number" inputMode="numeric" min="1" max="100000000"
          value={price} onChange={e => setPrice(e.target.value)} required /></label>
        <small className="muted">The photo and details will be visible to other shoppers and may appear in their AI conversations.</small>
        <button className="primary" type="submit" disabled={!!busy}>Publish listing</button>
      </div>}
    </fieldset>
  </form>;
}

export function SecondhandPage({ signedIn, connected, chatUrl }: { signedIn: boolean; connected: boolean; chatUrl: string }) {
  const params = new URLSearchParams(location.search);
  const listing = params.get("listing");
  const selling = signedIn && params.has("sell");
  const base = "/secondhand" + new URL(chatUrl, location.href).search;
  const link = (suffix: string) => base + (base.includes("?") ? "&" : "?") + suffix;
  const [category, setCategory] = useState("");
  const [mine, setMine] = useState(false);
  const [offset, setOffset] = useState(0);
  const [results, setResults] = useState<Results | null>(null);
  const [error, setError] = useState("");
  const [removing, setRemoving] = useState(false);

  useEffect(() => {
    if (selling) return;
    const controller = new AbortController();
    setResults(null);
    setError("");
    const query = new URLSearchParams({ offset: String(offset), mine: String(mine) });
    if (category) query.set("category", category);
    if (listing) query.set("listing", listing);
    request<Results>("?" + query, { signal: controller.signal }).then(setResults).catch(err => {
      if (!controller.signal.aborted) setError(problem(err));
    });
    return () => controller.abort();
  }, [category, listing, mine, offset, selling]);

  async function withdraw(id: string) {
    if (!window.confirm("Withdraw this listing and remove its photo?")) return;
    setRemoving(true);
    try {
      await request<null>("/" + id, { method: "DELETE" });
      location.assign(base);
    } catch (err) { setError(problem(err)); setRemoving(false); }
  }

  return <div className="shortlist-page market">
    <header className="shortlist-heading">
      <div><h1>{selling ? "Sell a product" : "Second-hand"}</h1>
        {!selling && !listing && <p className="muted">Listings from DeciMate members appear alongside store offers in your research.</p>}
      </div>
      <div className="actions">
        <a className="action-link" href={selling || listing ? base : chatUrl}><WorkspaceIcon name="arrowLeft" />
          {selling || listing ? "All listings" : "Research"}</a>
        {listing && <a href={chatUrl} className="action-link">Research</a>}
        {!selling && !listing && <a className="action-link sell-link" href={signedIn ? link("sell=1") : "/login?next=secondhand"}>
          <WorkspaceIcon name="tag" />{signedIn ? "Sell a product" : "Sign in to sell"}</a>}
      </div>
    </header>
    {selling ? <SellForm connected={connected} back={base} /> : <>
      {!listing && <div className="market-filters">
        <WorkspaceSelect aria-label="Filter category" value={category} onValueChange={v => { setOffset(0); setCategory(v); }}>
          <option value="">All categories</option>
          {types.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </WorkspaceSelect>
        {signedIn && <label className="check"><input type="checkbox" checked={mine}
          onChange={e => { setOffset(0); setMine(e.target.checked); }} />My listings</label>}
      </div>}
      {error && <p role="alert" className="error">{error}</p>}
      {!results && !error && <p role="status">Loading listings…</p>}
      {results && !results.items.length && <div className="market-empty">
        <WorkspaceIcon name="tag" /><h2>{listing ? "This listing is no longer available" : "No listings here yet"}</h2>
        {!listing && <p className="muted">{category || mine ? "Try another filter." :
          "Have a device to sell? Start with a photo and check the details before posting."}</p>}
      </div>}
      {results?.items.map(item => <article className={"offer" + (listing ? " offer-detail" : "")} key={item.id}>
        <a href={link("listing=" + item.id)}><img loading="lazy" src={"/api/listings/" + item.id + "/photo"} alt={item.title} /></a>
        <div>
          <small className="muted">{categoryLabel(item.category!)} / {item.condition}</small>
          <h2>{listing ? item.title : <a href={link("listing=" + item.id)}>{item.title}</a>}</h2>
          <p className="offer-price">{money.format(item.price)}</p>
          {listing && <>
            <p>{[item.brand, item.model_code].filter(Boolean).join(" ")}</p>
            <p>{item.description}</p>
            <dl>{item.attributes.map((feature, i) => <div key={i}><dt>{feature.name}</dt><dd>{feature.value}</dd></div>)}</dl>
            <p className="muted">Seller details published {new Date(item.published).toLocaleDateString()}. Specifications are unverified.</p>
            {item.mine && <button disabled={removing} onClick={() => void withdraw(item.id)}>Withdraw listing</button>}
          </>}
        </div>
      </article>)}
      <div className="actions">
        {offset > 0 && <button onClick={() => setOffset(offset - 24)}>Previous</button>}
        {results?.more && <button onClick={() => setOffset(offset + 24)}>Next</button>}
      </div>
    </>}
  </div>;
}
