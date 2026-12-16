import { flushSync } from "react-dom";

type Motion = "forward" | "back" | "open" | "close" | "search" | "example";
let active: ViewTransition | undefined;
let entrance: Animation | undefined;

// A mode switch has its own reversible slide. Finish any page snapshot before it starts.
export function stopPageMotion() {
  entrance?.cancel();
  active?.skipTransition();
  active = undefined;
  delete document.documentElement.dataset.pageMotion;
}

export async function changePage(motion: Motion, update: () => void) {
  stopPageMotion();
  if (!matchMedia("(prefers-reduced-motion: no-preference)").matches) {
    update();
    return;
  }
  if (!document.startViewTransition) {
    flushSync(update);
    const content = document.querySelector(".settings-stage, .mode-stage:not([hidden])");
    const translate = motion === "forward" ? "24px 0" : motion === "back" ? "-24px 0" :
      motion === "close" ? "0 -16px" : "0 16px";
    entrance = content?.animate([{ opacity: .15, translate }, { opacity: 1, translate: "0 0" }],
      { duration: 350, easing: "cubic-bezier(.19,.84,.25,1)" });
    return;
  }

  const root = document.documentElement;
  root.dataset.pageMotion = motion;
  const transition = document.startViewTransition(() => flushSync(update));
  active = transition;
  // A skipped transition still commits its update, including during rapid navigation.
  void transition.ready.catch(() => {});
  void transition.finished.finally(() => {
    if (active === transition) {
      active = undefined;
      delete root.dataset.pageMotion;
    }
  });
  // Wait for the UI commit only. Discovery needn't wait for the animation.
  await transition.updateCallbackDone;
}
