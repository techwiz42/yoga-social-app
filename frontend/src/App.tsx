import { useEffect, useState } from "react";
import { api, ApiError, type Me } from "./api";
import { Health } from "./pages/Health";
import { Inbox } from "./pages/Inbox";
import { Review } from "./pages/Review";
import { Search } from "./pages/Search";
import { ClassPost } from "./pages/ClassPost";
import { Settings } from "./pages/Settings";

type Tab = "review" | "classpost" | "search" | "inbox" | "settings" | "health";

export function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [tab, setTab] = useState<Tab>("review");
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    api
      .me()
      .then((user) => {
        setMe(user);
        setPaused(user.posting_paused);
      })
      .catch((error: unknown) => {
        setMe(error instanceof ApiError && error.status === 401 ? null : undefined);
      });
  }, []);

  if (me === undefined) return <main className="shell"><p>Loading…</p></main>;
  if (me === null) {
    return (
      <main className="shell login">
        <h1>Studio posts</h1>
        <p>Sign-in was not accepted. Reload the page and enter your email and password.</p>
      </main>
    );
  }

  async function togglePause() {
    const next = !paused;
    await api.saveSettings({ posting_paused: next });
    setPaused(next);
  }

  const tabs: [Tab, string][] = [
    ["review", "Review"],
    ["classpost", "New class post"],
    ["search", "Search"],
    ["inbox", "Inbox"],
    ["settings", "Settings"],
    ...(me.role === "owner" ? ([["health", "Health"]] as [Tab, string][]) : []),
  ];

  return (
    <main className="shell">
      <header className="topbar">
        <nav>
          {tabs.map(([id, label]) => (
            <button key={id} className={tab === id ? "tab active" : "tab"} onClick={() => setTab(id)}>
              {label}
            </button>
          ))}
        </nav>
        <div className="who">
          <span>{me.email}</span>
        </div>
      </header>
      <div className={paused ? "pause-banner paused" : "pause-banner"}>
        <span>{paused ? "Posting is paused. Drafts still run; nothing publishes or auto-replies." : "Posting is on."}</span>
        <button onClick={togglePause}>{paused ? "Resume posting" : "Pause all posting"}</button>
      </div>
      {tab === "review" && <Review role={me.role} />}
      {tab === "classpost" && <ClassPost />}
      {tab === "search" && <Search />}
      {tab === "inbox" && <Inbox />}
      {tab === "settings" && <Settings role={me.role} />}
      {tab === "health" && me.role === "owner" && <Health paused={paused} />}
    </main>
  );
}
