import { Children, isValidElement, useEffect, useId, useRef, useState } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import { createPortal } from "react-dom";

import { WorkspaceIcon } from "./WorkspaceIcon";

type Option = { value: string; children: ReactNode; disabled?: boolean };
type Props = {
  children: ReactNode;
  value?: string;
  defaultValue?: string;
  onValueChange?: (value: string) => void;
  name?: string;
  id?: string;
  disabled?: boolean;
  required?: boolean;
  "aria-label"?: string;
};

export function WorkspaceSelect({
  children, value, defaultValue, onValueChange, name, id, disabled, required, "aria-label": label,
}: Props) {
  const listId = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const popup = useRef<HTMLDivElement>(null);
  const typeahead = useRef({ text: "", at: 0 });
  const [stored, setStored] = useState(defaultValue);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState<string | null>(null);
  const options = Children.toArray(children).flatMap((child) =>
    isValidElement<Option>(child) && child.type === "option" ? [child.props] : []);
  const enabled = options.filter((option) => !option.disabled);
  const selected = value ?? stored ?? enabled[0]?.value ?? "";
  const current = options.find((option) => option.value === selected);
  const activeIndex = options.findIndex((option) => option.value === active);
  const supportsPopover = typeof HTMLElement !== "undefined" && "showPopover" in HTMLElement.prototype;

  function close() {
    if (popup.current?.matches(":popover-open")) popup.current.hidePopover();
    setOpen(false);
  }

  function position() {
    const list = popup.current;
    const button = trigger.current;
    if (!list || !button) return;
    const box = button.getBoundingClientRect();
    const below = window.innerHeight - box.bottom - 12;
    const above = box.top - 12;
    const flip = below < 180 && above > below;
    list.style.left = `${box.left}px`;
    list.style.width = `${box.width}px`;
    list.style.maxHeight = `${Math.min(290, Math.max(0, flip ? above : below))}px`;
    list.style.top = flip ? "auto" : `${box.bottom + 5}px`;
    list.style.bottom = flip ? `${window.innerHeight - box.top + 5}px` : "auto";
  }

  function show(option = current?.disabled ? enabled[0] : current ?? enabled[0]) {
    if (!option || !popup.current || disabled) return;
    position();
    if (!popup.current.matches(":popover-open")) popup.current.showPopover();
    setActive(option.value);
    setOpen(true);
  }

  useEffect(() => {
    if (!open || activeIndex < 0) return;
    const item = popup.current?.children[activeIndex];
    item?.scrollIntoView({ block: "nearest" });
  }, [open, activeIndex]);

  useEffect(() => {
    if (!open) return;
    window.addEventListener("scroll", position, true);
    window.addEventListener("resize", position);
    return () => {
      window.removeEventListener("scroll", position, true);
      window.removeEventListener("resize", position);
    };
  }, [open]);

  useEffect(() => {
    if (disabled && popup.current?.matches(":popover-open")) {
      popup.current.hidePopover();
    }
  }, [disabled]);

  function choose(next: string) {
    setStored(next);
    onValueChange?.(next);
    close();
  }

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    const { key } = event;
    if (key === "Escape" && open) {
      event.preventDefault();
      close();
      return;
    }
    if ((key === "Enter" || key === " ") && open) {
      event.preventDefault();
      if (active !== null) choose(active);
      return;
    }
    if (["ArrowDown", "ArrowUp", "Home", "End"].includes(key)) {
      event.preventDefault();
      const at = enabled.findIndex((option) => option.value === active);
      const option = key === "Home" ? enabled[0] : key === "End" ? enabled.at(-1)
        : !open ? current?.disabled ? enabled[0] : current ?? enabled[0]
        : enabled[Math.max(0, Math.min(enabled.length - 1, at + (key === "ArrowDown" ? 1 : -1)))];
      show(option);
      return;
    }
    if (key.length !== 1 || key === " " || event.metaKey || event.ctrlKey || event.altKey) return;
    const now = Date.now();
    const text = (now - typeahead.current.at < 650 ? typeahead.current.text : "") + key.toLowerCase();
    typeahead.current = { text, at: now };
    const match = enabled.find((option) => Children.toArray(option.children).join("").trim().toLowerCase().startsWith(text));
    if (match) {
      event.preventDefault();
      show(match);
    }
  }

  if (!supportsPopover) return (
    <select id={id} name={name} aria-label={label} value={selected} required={required} disabled={disabled}
      onChange={(event) => choose(event.target.value)}>{children}</select>
  );

  return (
    <span className="workspace-select">
      <button id={id} ref={trigger} type="button" className="workspace-select-trigger" role="combobox"
        aria-label={label} aria-expanded={open} aria-controls={listId} aria-required={required}
        aria-activedescendant={open && activeIndex >= 0 ? `${listId}-${activeIndex}` : undefined}
        disabled={disabled} onClick={() => open ? close() : show()} onKeyDown={onKeyDown} onBlur={close}>
        <span>{current?.children ?? "Choose an option"}</span>
        <WorkspaceIcon name="chevron" />
      </button>
      {required ? <select hidden aria-hidden="true" tabIndex={-1} name={name} value={selected}
        required={required} disabled={disabled} onChange={(event) => choose(event.target.value)}
        onInvalid={(event) => {
          event.preventDefault();
          trigger.current?.focus();
          show();
        }}>{children}</select> : name && <input type="hidden" name={name} value={selected} disabled={disabled} />}
      {createPortal(<div id={listId} ref={popup} className="workspace-select-options" popover="auto" role="listbox"
        aria-label={label ?? "Options"} onToggle={() => setOpen(!!popup.current?.matches(":popover-open"))}>
        {options.map((option, index) => (
          <div key={option.value} id={`${listId}-${index}`} role="option" aria-selected={option.value === selected}
            aria-disabled={option.disabled} data-active={option.value === active}
            onMouseDown={(event) => event.preventDefault()} onClick={(event) => {
              event.preventDefault();
              if (!option.disabled) choose(option.value);
            }}>
            {option.children}
          </div>
        ))}
      </div>, document.body)}
    </span>
  );
}
