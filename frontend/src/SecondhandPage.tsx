import { apiFetch, demo } from "./demo";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { imageStatus, providerLabel, type ModelStatus } from "./agentModel";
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
export type Listing = Draft & {
  photo?: string;
  id: string;
  mine: boolean;
  shared?: boolean;
  published: string;
  condition: string;
  price: number;
};
type Results = { items: Listing[]; more: boolean };
const empty: Draft = { title: "", category: null, brand: "", model_code: "", description: "", attributes: [] };
const money = new Intl.NumberFormat("tr-TR", { style: "currency", currency: "TRY", maximumFractionDigits: 0 });

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await apiFetch("/api/listings" + path, options);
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
  const scale = Math.min(1, (demo ? 1280 : 1600) / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  return canvas.toDataURL("image/jpeg", demo ? 0.82 : 0.9);
}

// Adapted from Hackathon-26 AISellModal's camera/gallery and editable draft flow.
type PhotoModel = {
  vision: ModelStatus | null;
  separate: boolean;
  refreshVision: () => void;
};

function SellForm({ vision, separate, refreshVision, settingsUrl, onPublish }: PhotoModel & {
  settingsUrl: string;
  onPublish: (id: string) => void;
}) {
  const gallery = useRef<HTMLInputElement>(null);
  const camera = useRef<HTMLInputElement>(null);
  const [photo, setPhoto] = useState("");
  const [draft, setDraft] = useState(empty);
  const [condition, setCondition] = useState("");
  const [price, setPrice] = useState("");
  const [shared, setShared] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [analyzed, setAnalyzed] = useState(false);

  const [autoDraft, setAutoDraft] = useState(true);
  const modelId = vision?.connected && vision.image_support === "supported" ? vision.connection_id : null;

  async function analyze(preview: string) {
    if (!modelId) return;
    setError("");
    setBusy("Reading the product photo…");
    try {
      const result = await post<Draft>(`/analyze?connection_id=${encodeURIComponent(modelId)}`, { photo: preview.split(",")[1] });
      setDraft(result);
      setAnalyzed(true);
    } catch (err) {
      setError(problem(err));
      refreshVision();
    } finally { setBusy(""); }
  }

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
      setShared(false);
      if (autoDraft && modelId) await analyze(preview);
    } catch (err) { setError(problem(err)); }
    finally { setBusy(""); }
  }

  async function publish(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft.category || !condition) return setError("Choose a category and condition before saving.");
    setError("");
    setBusy(shared ? "Publishing…" : "Saving…");
    try {
      const { id } = await post<{ id: string }>("", {
        photo: photo.split(",")[1], offer: { ...draft, condition, price: Number(price) }, shared: !demo && shared,
      });
      onPublish(id);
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
        {modelId ? <>
          <label className="check">
            <input type="checkbox" checked={autoDraft} onChange={event => setAutoDraft(event.target.checked)} />
            Draft automatically when I choose a photo
          </label>
          <p className="muted">
            {autoDraft ? <>Choosing a photo sends it to your {separate ? "vision" : "primary"} model <strong>{vision?.model}</strong>
              {" "}({vision?.mode === "cloud" ? providerLabel(vision.provider) : "local endpoint"}).</>
              : "Photos stay on this device until you request a draft or publish."}
            {" "}<a href={settingsUrl}>Model settings</a>
          </p>
        </> : <p className="muted">
          Image input {imageStatus(vision).toLowerCase()}. Enter details manually or <a href={settingsUrl}>check model settings</a>.
        </p>}
        {modelId && photo && !analyzed && !busy && draft === empty &&
          <button type="button" onClick={() => void analyze(photo)}>Draft from this photo</button>}
        {photo && <small className="muted">Replacing the photo resets the draft.</small>}
        {busy && <p role="status">{busy}</p>}
        {error && <p role="alert" className="error">{error}</p>}
      </div>
      {!photo || busy.startsWith("Reading") ? <div className="sell-guide">
        <h2>Review your listing</h2>
        <p>Check the brand, model and visible features. Add any defects, choose the condition and set your asking price.</p>
        <p className="muted">{demo ? "Only you can see this demo listing." : "Listings are saved to your account by default."}</p>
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
        {!demo && <label className="check"><input type="checkbox" checked={shared}
          onChange={event => setShared(event.target.checked)} />Share on the Second Hand marketplace</label>}
        <small className="muted">{demo ? "This demo saves your photo and details in this browser only." : shared
          ? "Other shoppers can see the photo and details. The listing may appear in their research."
          : "Only your account can see the photo and details."}</small>
        <button className="primary" type="submit" disabled={!!busy}>{demo ? "Save demo listing" : shared ? "Publish listing" : "Save private listing"}</button>
      </div>}
    </fieldset>
  </form>;
}

type Library = {
  recent: { id: string; title: string; category: Category }[];
  saved: Listing[];
};

export function useListingLibrary(active: boolean, search: string | null) {
  const [items, setItems] = useState<Library>({ recent: [], saved: [] });
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const listing = new URLSearchParams(search ?? "").get("listing");

  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    const { signal } = controller;
    async function load() {
      setLoading(true);
      setError("");
      try {
        if (listing) {
          const result = await apiFetch("/api/listings/" + encodeURIComponent(listing) + "/library/view", { method: "PUT", signal });
          if (!result.ok && result.status !== 404) throw new Error("Could not update listing history.");
        }
        const next = await request<Library>("/library", { signal });
        if (!signal.aborted) setItems(next);
      } catch (err) {
        if (!signal.aborted) setError(problem(err));
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    }
    void load();
    return () => controller.abort();
  }, [active, listing]);

  async function toggle(item: Listing) {
    const action = items.saved.some(other => item.id === other.id) ? "remove" : "save";
    setSaving(true);
    try {
      await request("/" + item.id + "/library/" + action, { method: "PUT" });
      setError("");
      setItems(previous => ({
        ...previous,
        saved: action === "save" ? [item, ...previous.saved.filter(other => other.id !== item.id)]
          : previous.saved.filter(other => other.id !== item.id),
      }));
    } catch (err) {
      setError(problem(err));
    } finally {
      setSaving(false);
    }
  }

  return { ...items, loading, saving, error, toggle };
}

function ListingComparison({ items, href }: { items: Listing[]; href: (id: string) => string }) {
  const [selection, setSelection] = useState<string[] | null>(null);
  const selected = selection ? items.filter(item => selection.includes(item.id)) : items.slice(0, 3);
  const features = new Map<string, string>();
  for (const item of selected) {
    for (const attr of item.attributes) features.set(attr.name.trim().toLowerCase(), attr.name);
  }
  const rows: [string, (item: Listing) => string][] = [
    ["Asking price", item => money.format(item.price)],
    ["Condition", item => item.condition],
    ["Category", item => categoryLabel(item.category!)],
    ["Brand", item => item.brand],
    ["Model", item => item.model_code],
    ["Description and defects", item => item.description],
  ];
  for (const [key, name] of features) {
    rows.push([name, item => item.attributes.find(attr => attr.name.trim().toLowerCase() === key)?.value ?? ""]);
  }
  return <>
    <p className="muted">Compare up to three saved listings. Details come from sellers and are unverified.</p>
    <div className="compare-picks">{items.map(item => {
      const checked = selected.includes(item);
      return <label key={item.id} className="check">
        <input type="checkbox" checked={checked} disabled={!checked && selected.length >= 3}
          onChange={() => setSelection((checked ? selected.filter(s => s !== item) : [...selected, item]).map(s => s.id))} />
        {item.title}
      </label>;
    })}</div>
    {selected.length > 0 && <div className="table-scroll" tabIndex={0} aria-label="Second Hand feature comparison">
      <table>
        <thead><tr><th scope="col">Feature</th>{selected.map(item =>
          <th scope="col" key={item.id}><a href={href(item.id)}>{item.title}</a></th>)}</tr></thead>
        <tbody>{rows.map(([label, value], i) =>
          <tr key={i}><th scope="row">{label}</th>{selected.map(item =>
            <td key={item.id}>{value(item) || "Not provided"}</td>)}</tr>)}</tbody>
      </table>
    </div>}
  </>;
}

export function SecondhandPage({ signedIn, vision, separate, refreshVision, base, search, library, settingsUrl, navigate }: PhotoModel & {
  signedIn: boolean;
  base: string;
  search: string;
  library: ReturnType<typeof useListingLibrary>;
  settingsUrl: string;
  navigate: (url: string) => void;
}) {
  const params = new URLSearchParams(search);
  const listing = params.get("listing");
  const selling = signedIn && params.has("sell");
  const comparing = params.get("view") === "compare";
  const shortlist = params.get("view") === "shortlist";
  const collection = shortlist || comparing;
  const link = (suffix: string) => base + (base.includes("?") ? "&" : "?") + suffix;
  const [category, setCategory] = useState("");
  const [mine, setMine] = useState(false);
  const [offset, setOffset] = useState(0);
  const [results, setResults] = useState<Results | null>(null);
  const [error, setError] = useState("");
  const [removing, setRemoving] = useState(false);

  useEffect(() => {
    if (selling || collection) {
      setError("");
      return;
    }
    const controller = new AbortController();
    setResults(null);
    setError("");
    const query = new URLSearchParams(listing ? { listing } : { offset: String(offset), mine: String(mine) });
    if (category && !listing) query.set("category", category);
    request<Results>("?" + query, { signal: controller.signal }).then(setResults).catch(err => {
      if (!controller.signal.aborted) setError(problem(err));
    });
    return () => controller.abort();
  }, [category, listing, mine, offset, selling, collection]);

  async function withdraw(id: string) {
    if (!window.confirm("Withdraw this listing and remove its photo?")) return;
    setRemoving(true);
    try {
      await request<null>("/" + id, { method: "DELETE" });
      navigate(base);
    } catch (err) { setError(problem(err)); }
    finally { setRemoving(false); }
  }

  const visible = collection ? library.saved : results?.items;
  const offerLink = (id: string) => link("listing=" + encodeURIComponent(id));
  const heading = selling ? "Sell a product" : comparing ? "Feature Comparison" : shortlist ? "Shortlist" : "Second Hand";

  return <div className="shortlist-page market">
    <header className="shortlist-heading">
      <div>{collection && <small className="muted">Second Hand</small>}<h1>{heading}</h1>
        {!selling && !listing && !collection && <p className="muted">{demo ? "Explore sample listings or add a listing in this browser." : "Browse listings shared by DeciMate members. Sign in to see your own listings."}</p>}
      </div>
      <div className="actions">
        {shortlist && <a className="action-link" href={link("view=compare")}>Feature Comparison</a>}
        {comparing && <a className="action-link" href={link("view=shortlist")}>Shortlist</a>}
        {(selling || listing || collection) && <a className="action-link" href={base}><WorkspaceIcon name="arrowLeft" />All listings</a>}
        {!selling && !listing && !collection && <a className="action-link sell-link" href={signedIn ? link("sell=1") : "/login?next=secondhand"}>
          <WorkspaceIcon name="tag" />{signedIn ? "Sell a product" : "Sign in to sell"}</a>}
      </div>
    </header>
    {selling ? <SellForm vision={vision} separate={separate} refreshVision={refreshVision} settingsUrl={settingsUrl} onPublish={id => navigate(offerLink(id))} /> : <>
      {!listing && !collection && <div className="market-filters">
        <WorkspaceSelect aria-label="Filter category" value={category} onValueChange={v => { setOffset(0); setCategory(v); }}>
          <option value="">All categories</option>
          {types.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </WorkspaceSelect>
        {signedIn && <label className="check"><input type="checkbox" checked={mine}
          onChange={e => { setOffset(0); setMine(e.target.checked); }} />My listings</label>}
      </div>}
      {error && <p role="alert" className="error">{error}</p>}
      {library.error && <p role="alert" className="error">{library.error}</p>}
      {(collection ? library.loading && !visible?.length : !results && !error) && <p role="status">Loading listings…</p>}
      {collection && !library.loading && !library.error && !visible?.length && <div className="market-empty">
        <WorkspaceIcon name="bookmark" /><h2>No saved listings yet</h2>
        <p>Save a second-hand listing to review it here and compare its features.</p>
        <a className="action-link" href={base}>Browse listings</a>
      </div>}
      {!collection && results && !results.items.length && <div className="market-empty">
        <WorkspaceIcon name="tag" /><h2>{listing ? "This listing is no longer available" : "No listings here yet"}</h2>
        {!listing && <p className="muted">{category || mine ? "Try another filter." :
          "Have a device to sell? Start with a photo and check the details before posting."}</p>}
      </div>}
      {comparing && library.saved.length > 0 && <ListingComparison items={library.saved} href={offerLink} />}
      {!comparing && visible?.map(item => <article className={"offer" + (listing ? " offer-detail" : "")} key={item.id}>
        <a href={link("listing=" + item.id)}>{demo && !item.photo ?
          <span className="demo-thumbnail" aria-label={item.title}><WorkspaceIcon name={item.category === "laptop" ? "laptop" : "television"} /></span> :
          <img loading="lazy" src={demo ? "data:image/jpeg;base64," + item.photo : "/api/listings/" + item.id + "/photo"} alt={item.title} />}</a>
        <div>
          <small className="muted">{categoryLabel(item.category!)} / {item.condition}{!demo && item.mine && (item.shared ? " / Shared" : " / Private")}</small>
          <h2>{listing ? item.title : <a href={link("listing=" + item.id)}>{item.title}</a>}</h2>
          <p className="offer-price">{money.format(item.price)}</p>
          <button className="subtle-action" disabled={library.loading || library.saving}
            aria-pressed={library.saved.some(saved => saved.id === item.id)} onClick={() => void library.toggle(item)}>
            <WorkspaceIcon name="bookmark" />
            {library.saved.some(saved => saved.id === item.id) ? "Remove from shortlist" : "Add to shortlist"}
          </button>
          {listing && <>
            <p>{[item.brand, item.model_code].filter(Boolean).join(" ")}</p>
            <p>{item.description}</p>
            <dl>{item.attributes.map((feature, i) => <div key={i}><dt>{feature.name}</dt><dd>{feature.value}</dd></div>)}</dl>
            <p className="muted">Listing added {new Date(item.published).toLocaleDateString()}. Specifications are unverified.</p>
            {item.mine && <button disabled={removing} onClick={() => void withdraw(item.id)}>Withdraw listing</button>}
          </>}
        </div>
      </article>)}
      {!collection && !listing && <div className="actions">
        {offset > 0 && <button onClick={() => setOffset(offset - 24)}>Previous</button>}
        {results?.more && <button onClick={() => setOffset(offset + 24)}>Next</button>}
      </div>}
    </>}
  </div>;
}
