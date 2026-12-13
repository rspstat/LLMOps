import { useCallback, useMemo, useRef, useState, type FormEvent } from "react";
import { sendChat } from "./api";
import { completeFromTrace } from "./trace";
import Dashboard from "./components/Dashboard";
import Evaluations from "./components/Evaluations";
import HistoryTable from "./components/HistoryTable";
import { LogoMark } from "./components/Icons";
import Intro from "./components/Intro";
import KeyField from "./components/KeyField";
import Pipeline from "./components/Pipeline";
import PromptPanel from "./components/PromptPanel";
import ResultCard from "./components/ResultCard";
import SavingsCard from "./components/SavingsCard";
import SummaryBar from "./components/SummaryBar";
import ThemeToggle from "./components/ThemeToggle";
import { useTheme } from "./hooks/useTheme";
import type { Scenario } from "./scenarios";
import { summarize } from "./summary";
import type { HistoryEntry } from "./types";

type View = "playground" | "dashboard" | "evaluations";

const VIEWS: [View, string][] = [
  ["playground", "요청 보내기"],
  ["dashboard", "대시보드"],
  ["evaluations", "평가 결과"],
];

export default function App() {
  const [theme, toggleTheme] = useTheme();
  const [intro, setIntro] = useState(true); // the first screen, drawn over the app
  const [view, setView] = useState<View>("playground");
  const [apiKey, setApiKey] = useState("");
  const [reload, setReload] = useState(0); // bumped when Enter in the key field asks for the figures
  const [history, setHistory] = useState<HistoryEntry[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [pending, setPending] = useState(false);
  const [arriving, setArriving] = useState<{ prompt: string; text: string } | null>(null);
  const nextId = useRef(1);

  const summary = useMemo(() => summarize(history), [history]);
  const selected = history.find((entry) => entry.id === selectedId) ?? null;

  async function submit(prompt: string, key: string) {
    setPending(true);
    let outcome = await sendChat(key, prompt, {
      onText: (text) => setArriving({ prompt, text }),
    });
    if (outcome.ok && outcome.info.live) outcome = await completeFromTrace(key, outcome);
    const id = nextId.current++;
    setHistory((entries) => [...entries, { id, prompt, outcome }]);
    setSelectedId(id);
    setArriving(null);
    setPending(false);
  }

  const leaveIntro = useCallback(() => {
    setView("playground");
    setIntro(false);
    window.scrollTo(0, 0);
  }, []);

  function submitKey(event: FormEvent) {
    event.preventDefault();
    if (view === "dashboard") setReload((count) => count + 1);
  }

  return (
    <>
      {intro && <Intro theme={theme} onToggleTheme={toggleTheme} onEnter={leaveIntro} />}

      {/* Inert under the intro, so the keyboard cannot reach what is not seen. */}
      <div inert={intro}>
        <header className="topbar">
          <div className="container">
            <div className="topbar-row">
              <button type="button" className="brand" title="처음 화면" onClick={() => setIntro(true)}>
                <span className="logo">
                  <LogoMark />
                </span>
                LLMOps Gateway
              </button>
              <form className="keyform" onSubmit={submitKey}>
                <KeyField value={apiKey} onChange={setApiKey} />
              </form>
              <ThemeToggle theme={theme} onToggle={toggleTheme} />
            </div>
            <nav className="tabs" aria-label="화면">
              {VIEWS.map(([value, label]) => (
                <button type="button" key={value} aria-pressed={view === value} onClick={() => setView(value)}>
                  {label}
                </button>
              ))}
            </nav>
          </div>
        </header>

        <main className="container">
          {/* Hidden, not removed, so switching tabs keeps what was sent and shown. */}
          <div hidden={view !== "playground"}>
            <div className="page-head">
              <div>
                <h1>요청 보내기</h1>
                <p>질문 하나가 입력 가드 → 라우팅 → 모델 호출 → 출력 가드를 거치는 과정을 보여 줍니다.</p>
              </div>
            </div>
            <div className="grid">
              <div className="col">
                <PromptPanel
                  pending={pending}
                  canSend={apiKey !== ""}
                  onSend={(prompt) => void submit(prompt, apiKey)}
                  onScenario={(scenario: Scenario) =>
                    void submit(scenario.prompt, scenario.apiKey ?? apiKey)
                  }
                />
              </div>
              <div className="col">
                <Pipeline outcome={selected?.outcome ?? null} pending={pending} />
                <div className="result-slot">
                  <ResultCard
                    key={selectedId ?? "none"}
                    apiKey={apiKey}
                    prompt={selected?.prompt ?? null}
                    outcome={selected?.outcome ?? null}
                    pending={pending}
                    arriving={arriving}
                  />
                </div>
              </div>
            </div>

            <SavingsCard summary={summary} />
            <SummaryBar summary={summary} />
            <HistoryTable entries={history} selectedId={selectedId} onSelect={setSelectedId} />
          </div>

          <div hidden={view !== "dashboard"}>
            <Dashboard active={view === "dashboard"} apiKey={apiKey} reload={reload} />
          </div>

          {view === "evaluations" && <Evaluations />}
        </main>
      </div>
    </>
  );
}
