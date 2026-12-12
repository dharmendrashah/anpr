import { useEffect } from "react";

const isTyping = (target: EventTarget | null) => target instanceof HTMLElement && (["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName) || target.isContentEditable);

/**
 * Keys for one-tap answers. While a field has focus only the keys in `whileTyping` work, so typing a
 * plate never answers a question. Keys with Ctrl, Alt or Meta are left to the browser.
 */
export function useCheckKeys(keys: Readonly<Record<string, () => void>>, whileTyping: readonly string[] = []) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.altKey || event.metaKey) return;
      const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
      const action = keys[key];
      if (!action) return;
      if (isTyping(event.target) && !whileTyping.includes(key)) return;
      event.preventDefault();
      action();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [keys, whileTyping]);
}
