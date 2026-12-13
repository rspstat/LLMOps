import { useRef, useState } from "react";
import { SCENARIOS, type Scenario } from "../scenarios";
import { SendIcon } from "./Icons";

interface Props {
  pending: boolean;
  canSend: boolean;
  onSend: (prompt: string) => void;
  onScenario: (scenario: Scenario) => void;
}

export default function PromptPanel({ pending, canSend, onSend, onScenario }: Props) {
  const [prompt, setPrompt] = useState("");
  const field = useRef<HTMLTextAreaElement>(null);
  const ready = canSend && !pending && prompt.trim() !== "";

  return (
    <section className="panel prompt-panel" aria-labelledby="prompt-title">
      <h2 id="prompt-title">질문 보내기</h2>
      <div className="field">
        <label className="field-label" htmlFor="prompt">
          질문
        </label>
        {/* one box holding the text and, bottom right, the send button */}
        <div
          className="composer"
          onClick={(event) => {
            if (event.target === event.currentTarget) field.current?.focus();
          }}
        >
          <textarea
            id="prompt"
            ref={field}
            value={prompt}
            onChange={(event) => setPrompt(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && ready) {
                onSend(prompt);
              }
            }}
            rows={4}
            placeholder="무엇이든 물어보세요 (Ctrl+Enter로 전송)"
          />
          <button
            type="button"
            className="primary send"
            disabled={!ready}
            onClick={() => onSend(prompt)}
            aria-label={pending ? "답을 기다리는 중" : "보내기"}
            title="보내기 (Ctrl+Enter)"
          >
            {pending ? <span className="spinner" aria-hidden="true" /> : <SendIcon />}
          </button>
        </div>
      </div>

      <h3>예시 요청</h3>
      <div className="chips">
        {SCENARIOS.map((scenario) => (
          <button
            key={scenario.id}
            type="button"
            className="chip"
            data-kind={scenario.kind}
            disabled={pending || (!canSend && scenario.apiKey === undefined)}
            onClick={() => {
              setPrompt(scenario.prompt); // show in the box what is being sent
              onScenario(scenario);
            }}
          >
            <span className="chip-dot" aria-hidden="true" />
            {scenario.label}
          </button>
        ))}
      </div>
      {!canSend && (
        <p className="hint">키를 입력하면 보낼 수 있습니다. 틀린 키 예시는 키 없이도 보낼 수 있습니다.</p>
      )}
    </section>
  );
}
