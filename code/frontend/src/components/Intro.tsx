import {
  useEffect,
  useState,
  type ComponentType,
  type CSSProperties,
  type PointerEvent,
  type SVGProps,
} from "react";
import { FLOW_EDGES, introFrame, STILL_TICK, TICK_MS, type FlowNode, type IntroFrame } from "../intro";
import type { Theme } from "../theme";
import { ChipIcon, LogoMark, ReplyIcon, RouteIcon, SendIcon, ShieldIcon } from "./Icons";
import ThemeToggle from "./ThemeToggle";

const LEAVE_MS = 380; // the fade out, as long as the transition of .intro
const RADIUS = 28;

interface Place {
  x: number;
  y: number;
  label: string;
  caption: string;
  Icon: ComponentType<SVGProps<SVGSVGElement>>;
}

/** Where each stage sits in the 920 x 272 drawing. */
const PLACES: Record<FlowNode, Place> = {
  app: { x: 50, y: 126, label: "앱", caption: "OpenAI SDK", Icon: SendIcon },
  guard: { x: 205, y: 126, label: "입력 가드", caption: "인젝션 · 개인정보", Icon: ShieldIcon },
  router: { x: 370, y: 126, label: "라우터", caption: "난이도 판정", Icon: RouteIcon },
  small: { x: 540, y: 46, label: "소형 모델", caption: "쉬운 요청", Icon: ChipIcon },
  frontier: { x: 540, y: 198, label: "상용 모델", caption: "어려운 요청", Icon: ChipIcon },
  output: { x: 710, y: 126, label: "출력 가드", caption: "유출 검사", Icon: ShieldIcon },
  response: { x: 868, y: 126, label: "응답", caption: "경로 · 비용", Icon: ReplyIcon },
};

/** A straight line between stages on one row, an S curve between rows. */
function linePath(from: Place, to: Place): string {
  const [x1, x2] = [from.x + RADIUS, to.x - RADIUS];
  const middle = (x1 + x2) / 2;
  return `M${x1} ${from.y} C${middle} ${from.y} ${middle} ${to.y} ${x2} ${to.y}`;
}

const delay = (step: number) => ({ "--d": step }) as CSSProperties;

function Flow({ scene, reached, travelling, decided }: IntroFrame) {
  return (
    <svg
      className="intro-flow"
      viewBox="0 0 920 272"
      role="img"
      aria-label="요청이 입력 가드, 라우터, 소형 또는 상용 모델, 출력 가드를 거쳐 응답이 되는 흐름"
    >
      {FLOW_EDGES.map(([from, to]) => {
        const at = scene.path.indexOf(from);
        const used = at >= 0 && scene.path[at + 1] === to;
        // Nothing is decided before the guard, so the first line is never coloured.
        const tone = used && at >= 1 && at + 1 >= scene.colourFrom ? scene.tone : "neutral";
        const d = linePath(PLACES[from], PLACES[to]);
        return (
          <g key={`${from}-${to}`} data-tone={tone}>
            <path className="flow-line" d={d} data-passed={(used && at < reached - 1) || undefined} />
            {used && travelling === at && (
              <path key={scene.id} className="flow-beam" d={d} pathLength={1} />
            )}
          </g>
        );
      })}

      {(Object.keys(PLACES) as FlowNode[]).map((id) => {
        const { x, y, label, caption, Icon } = PLACES[id];
        const at = scene.path.indexOf(id);
        const lit = at >= 0 && at < reached;
        const current = at === reached - 1 && travelling === null;
        return (
          <g
            key={id}
            className="flow-node"
            transform={`translate(${x} ${y})`}
            data-tone={lit && at >= scene.colourFrom ? scene.tone : "neutral"}
            data-lit={lit || undefined}
            data-skipped={(decided && at < 0) || undefined}
          >
            {current && <circle key={scene.id} className="flow-ripple" r={RADIUS} />}
            <circle className="flow-disc" r={RADIUS} />
            <Icon className="flow-icon" x={-12} y={-12} width={24} height={24} />
            <text className="flow-label" y={RADIUS + 22}>
              {label}
            </text>
            <text className="flow-caption" y={RADIUS + 40}>
              {caption}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

interface Props {
  theme: Theme;
  onToggleTheme: () => void;
  onEnter: () => void;
}

/** The first screen. A click anywhere, or Enter, moves on to the request screen. */
export default function Intro({ theme, onToggleTheme, onEnter }: Props) {
  const [still] = useState(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const [tick, setTick] = useState(still ? STILL_TICK : 0);
  const [leaving, setLeaving] = useState(false);
  const frame = introFrame(tick);

  useEffect(() => {
    if (still) return;
    const timer = setInterval(() => setTick((value) => value + 1), TICK_MS);
    return () => clearInterval(timer);
  }, [still]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      // A focused button reacts to Enter by itself, and the theme button must not move on.
      if (event.key === "Enter" && !(event.target instanceof HTMLButtonElement)) setLeaving(true);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (!leaving) return;
    const timer = setTimeout(onEnter, LEAVE_MS);
    return () => clearTimeout(timer);
  }, [leaving, onEnter]);

  /** Moves the soft light with the pointer, without rendering the page again. */
  function follow(event: PointerEvent<HTMLDivElement>) {
    event.currentTarget.style.setProperty("--mx", `${event.clientX}px`);
    event.currentTarget.style.setProperty("--my", `${event.clientY}px`);
  }

  return (
    <div
      className={`intro${leaving ? " leaving" : ""}`}
      onClick={() => setLeaving(true)}
      onPointerMove={follow}
    >
      <div className="intro-grid" aria-hidden="true" />

      <div className="intro-bar container">
        <span className="brand">
          <span className="logo">
            <LogoMark />
          </span>
          LLMOps Gateway
        </span>
        <span onClick={(event) => event.stopPropagation()}>
          <ThemeToggle theme={theme} onToggle={onToggleTheme} />
        </span>
      </div>

      <section className="intro-body" aria-label="소개">
        <h1 className="intro-title">
          <span className="rise" style={delay(0)}>
            모든 질문에 가장 비싼 모델이
          </span>
          <span className="rise" style={delay(1)}>
            필요하지는 않습니다
          </span>
        </h1>
        <p className="intro-lead rise" style={delay(2)}>
          난이도에 맞는 모델로 보내고, 위험한 입력은 모델 앞에서 막고,{" "}
          <br />
          모든 요청의 경로와 비용을 기록하는 LLM 게이트웨이입니다.
        </p>

        <div className="intro-stage rise" style={delay(3)}>
          <p key={frame.scene.id} className="intro-prompt">
            {frame.scene.prompt}
          </p>
          <Flow {...frame} />
          <p className="intro-verdict" data-tone={frame.scene.tone} data-shown={frame.decided}>
            {frame.scene.verdict}
          </p>
        </div>

        <div className="intro-actions rise" style={delay(4)}>
          <button type="button" className="primary intro-cta">
            요청 보내기
            <span className="intro-arrow" aria-hidden="true">
              →
            </span>
          </button>
          <p className="intro-hint">화면을 클릭하거나 Enter를 누르세요</p>
        </div>
      </section>
    </div>
  );
}
