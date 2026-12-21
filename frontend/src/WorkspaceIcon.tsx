import type { ReactNode } from "react";

const shapes = {
  tag: <><path d="M3 4h9l9 9-8 8-10-10Z" /><circle cx="8" cy="8.5" r="1.3" /></>,
  camera: <><path d="M3 7h4l2-3h6l2 3h4v13H3Z" /><circle cx="12" cy="13" r="4" /></>,
  brand: <><path d="M5 6h3a4 4 0 0 1 4 4v4m0-2a4 4 0 0 1 4-4h3M5 18h3a4 4 0 0 0 4-4" /><circle cx="4" cy="6" r="1" /><circle cx="4" cy="18" r="1" /><circle cx="20" cy="8" r="1" /></>,
  profile: <><circle cx="12" cy="8" r="3.1" /><path d="M5.5 20v-1.6a4.4 4.4 0 0 1 4.4-4.4h4.2a4.4 4.4 0 0 1 4.4 4.4V20" /></>,
  settings: <><path d="M4 7h5m4 0h7M4 17h9m4 0h3" /><circle cx="11" cy="7" r="2" /><circle cx="15" cy="17" r="2" /></>,
  plus: <path d="M12 5v14M5 12h14" />,
  folder: <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />,
  bookmark: <path d="M6 20V6a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v14l-6-4-6 4z" />,
  chevron: <path d="m9 6 6 6-6 6" />,
  arrowUp: <path d="m6 12 6-6 6 6m-6-6v13" />,
  arrowLeft: <path d="m12 6-6 6 6 6m-6-6h13" />,
  external: <><path d="M14 4h6v6" /><path d="M10 14 20 4" /><path d="M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5" /></>,
  brief: <><path d="M7 3.5h7l4 4V20H7a1 1 0 0 1-1-1V4.5a1 1 0 0 1 1-1Z M14 3.5v4h4M9 11h6m-6 4h6" /></>,
  candidates: <><rect x="9" y="3" width="6" height="5" rx="1.2" /><rect x="2.5" y="15" width="6" height="5" rx="1.2" /><rect x="15.5" y="15" width="6" height="5" rx="1.2" /><path d="M12 8v3.5m-6.5 3.5v-3.5h13V15" /></>,
  compare: <><rect x="4" y="5" width="6" height="14" rx="1.25" /><rect x="14" y="5" width="6" height="14" rx="1.25" /></>,
  decision: <><circle cx="12" cy="12" r="8.5" /><path d="m8.5 12 2.4 2.5 4.6-5" /></>,
  history: <><path d="M4 11a8 8 0 1 1 1.6 5m-2-9v4.5h4.5M12 8v4l3 2" /></>,
  television: <><rect x="3" y="4.5" width="18" height="12" rx="2" /><path d="M8 20h8m-4-3.5V20" /></>,
  laptop: <><path d="M5 16V6a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v10M5 16l-2 3h18l-2-3z" /></>,
  headphones: <><path d="M4 14v-2a8 8 0 0 1 16 0v2" /><rect x="4" y="12" width="4" height="7" rx="1.5" /><rect x="16" y="12" width="4" height="7" rx="1.5" /></>,
  smartphone: <><rect x="7" y="3" width="10" height="18" rx="2" /><path d="M11 17.5h2" /></>,
  trash: <><path d="M4 7h16M9 7V4.5a.5.5 0 0 1 .5-.5h5a.5.5 0 0 1 .5.5V7m-9 0 1 13a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-13M10 11v6m4-6v6" /></>,
} satisfies Record<string, ReactNode>;

export function WorkspaceIcon({ name }: { name: keyof typeof shapes }) {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.65"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {shapes[name]}
    </svg>
  );
}
