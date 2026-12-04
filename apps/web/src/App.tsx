import { useMemo, useState, type FormEvent } from "react";
import { createApi } from "./api/client";
import { ApiContext } from "./ApiContext";
import { Overview } from "./pages/Overview";
import { Review } from "./pages/Review";
import { Training } from "./pages/Training";

const TOKEN_KEY = "anpr-hub-token";
const PAGES = { review: "Review", overview: "Overview", training: "Training" } as const;
type Page = keyof typeof PAGES;

export function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem(TOKEN_KEY) ?? "");
  const [page, setPage] = useState<Page>("review");
  const api = useMemo(() => createApi(() => token), [token]);

  if (!token) return <Login onToken={(value) => { sessionStorage.setItem(TOKEN_KEY, value); setToken(value); }} />;

  return (
    <ApiContext.Provider value={api}>
      <div className="mx-auto max-w-7xl p-4">
        <header className="mb-4 flex items-center gap-4 border-b border-slate-800 pb-3">
          <h1 className="text-lg font-semibold">ANPR training hub</h1>
          <nav className="flex gap-2">
            {(Object.keys(PAGES) as Page[]).map((key) => (
              <button
                key={key}
                type="button"
                aria-current={page === key ? "page" : undefined}
                onClick={() => setPage(key)}
                className={`rounded px-3 py-1 text-sm ${page === key ? "bg-slate-200 text-slate-900" : "bg-slate-800"}`}
              >
                {PAGES[key]}
              </button>
            ))}
          </nav>
          <button
            type="button"
            className="ml-auto text-sm text-slate-400"
            onClick={() => { sessionStorage.removeItem(TOKEN_KEY); setToken(""); }}
          >
            Sign out
          </button>
        </header>
        {page === "review" && <Review />}
        {page === "overview" && <Overview />}
        {page === "training" && <Training />}
      </div>
    </ApiContext.Provider>
  );
}

function Login({ onToken }: { onToken: (token: string) => void }) {
  const [value, setValue] = useState("");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (value.trim()) onToken(value.trim());
  };
  return (
    <form onSubmit={submit} className="mx-auto mt-24 max-w-sm space-y-3 p-4">
      <h1 className="text-lg font-semibold">ANPR training hub</h1>
      <label className="block text-sm">
        <span className="mb-1 block text-slate-400">Access token</span>
        <input className="w-full rounded bg-slate-800 p-2" type="password" autoFocus value={value} onChange={(e) => setValue(e.target.value)} />
      </label>
      <button className="w-full rounded bg-emerald-600 py-2 font-medium" type="submit">Sign in</button>
    </form>
  );
}
