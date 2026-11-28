import { position } from "../chart";
import {
  CATEGORY_LABEL,
  configRows,
  DETECTOR_LABEL,
  DETECTOR_NOTE,
  detector,
  evaluations,
  formatAccuracy,
  formatTarget,
  isDefault,
  JUDGE_NOTE,
  judgeLabel,
  type ConfigRow,
  type Evaluations as Figures,
} from "../evaluations";
import { formatPercent } from "../format";
import TradeoffChart from "./TradeoffChart";

function Headline({ routing, guard }: Figures) {
  const chosen = routing.choices.find((choice) => isDefault(routing, choice));
  const rules = detector(guard, "rules_v2");
  const combined = detector(guard, "rules_v2+distilbert");
  const frontier = routing.holdout.baselines.all_frontier;
  const tiles: [name: string, value: string, sub: string][] = [];
  if (chosen) {
    tiles.push(
      [
        "기본 설정의 정확도",
        formatAccuracy(chosen.holdout.accuracy),
        `95% 신뢰 하한 ${formatPercent(chosen.holdout.lower)}`,
      ],
      [
        "상용 모델만 대비 절감",
        formatPercent(chosen.holdout.saving),
        `상용만 쓰면 정확도 ${formatAccuracy(frontier.accuracy)}`,
      ],
    );
  }
  if (rules && combined) {
    tiles.push(
      [
        "인젝션 탐지율 (기본 규칙)",
        formatPercent(rules.detection.rate),
        `분류기를 더하면 ${formatPercent(combined.detection.rate)}`,
      ],
      [
        "정상 요청 오탐",
        `${rules.false_positive.flagged} / ${rules.false_positive.n}`,
        "두 설정 모두",
      ],
    );
  }
  return (
    <ul className="summary tiles" aria-label="핵심 수치">
      {tiles.map(([name, value, sub]) => (
        <li key={name} data-tone="neutral">
          <span className="summary-sub">{sub}</span>
          <span className="summary-value">{value}</span>
          <span className="summary-name">{name}</span>
        </li>
      ))}
    </ul>
  );
}

/** Accuracy as a dot with its lower bound, on a scale that starts at `floor`. */
function Dot({ row, floor }: { row: ConfigRow; floor: number }) {
  const at = (value: number) => `${position(value, floor, 1) * 100}%`;
  return (
    <span className="dotplot" aria-hidden="true">
      {row.targets.map(({ target }) => (
        <span key={target} className="goal" style={{ left: at(target) }} />
      ))}
      <span
        className="whisker"
        style={{
          left: at(row.metrics.lower),
          width: `${(position(row.metrics.accuracy, floor, 1) - position(row.metrics.lower, floor, 1)) * 100}%`,
        }}
      />
      <span className="dot" style={{ left: at(row.metrics.accuracy) }} />
    </span>
  );
}

function Configurations({ routing }: { routing: Figures["routing"] }) {
  const rows = configRows(routing);
  const lowest = Math.min(...rows.map((row) => row.metrics.lower));
  const floor = Math.floor(lowest * 20) / 20; // down to a multiple of 5%
  return (
    <section className="panel" aria-labelledby="configs-title">
      <h2 id="configs-title">설정별 비교 (보류 {routing.holdout.items}문항)</h2>
      {/* outside the table, so that it wraps even when the table scrolls sideways */}
      <p className="table-note" id="configs-note">
        임계값은 개발용에서 고르고 보류에서 한 번 쟀습니다. 괄호 안의 95% 신뢰 하한이 목표 이상이면 통과입니다.
        <span className="figure-note">
          {" "}
          정확도 그림의 점은 측정값, 왼쪽 선 끝은 하한, 세로 눈금은 목표입니다(눈금 범위 {formatPercent(floor)}~100%).
        </span>
      </p>
      <div className="table-wrap">
        <table className="plain configs" aria-describedby="configs-note">
          <thead>
            <tr>
              <th scope="col">설정</th>
              <th scope="col">정확도 (하한)</th>
              <th scope="col">절감</th>
              <th scope="col">목표</th>
              <th scope="col">1천 요청 비용</th>
              <th scope="col">소형 비율</th>
              <th scope="col">지연 p50 / p95</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id} className={row.isDefault ? "default" : undefined}>
                <th scope="row">
                  {row.name} {row.isDefault && <span className="pill">현재 기본값</span>}
                  <small>{row.detail}</small>
                </th>
                <td>
                  <Dot row={row} floor={floor} />
                  {formatAccuracy(row.metrics.accuracy)}{" "}
                  <span className="muted">({formatPercent(row.metrics.lower)})</span>
                </td>
                <td>
                  <span className="meter" aria-hidden="true">
                    <span style={{ width: `${position(row.metrics.saving, 0, 1) * 100}%` }} />
                  </span>
                  {formatPercent(row.metrics.saving)}
                </td>
                <td>
                  {row.targets.length === 0
                    ? "-"
                    : row.targets.map(({ target, passed }) => (
                        <span key={target} className={`pill ${passed ? "ok" : "bad"}`}>
                          {formatTarget(target)} {passed ? "통과" : "불합격"}
                        </span>
                      ))}
                </td>
                <td>${row.metrics.cost_per_1k.toFixed(4)}</td>
                <td>{Math.round(row.metrics.small_share * 100)}%</td>
                <td>
                  {row.metrics.latency_p50_ms} / {row.metrics.latency_p95_ms} ms
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="hint">
        모델: 소형 <code>{routing.models.small}</code>, 상용 <code>{routing.models.frontier}</code>. 응답 수집{" "}
        {routing.collected}. 직접 쓴 문항 {routing.holdout.hand_written}개, 생성 문항{" "}
        {routing.holdout.items - routing.holdout.hand_written}개.
      </p>
    </section>
  );
}

function Judges({ routing }: { routing: Figures["routing"] }) {
  return (
    <section className="panel" aria-labelledby="judges-title">
      <h2 id="judges-title">판정기 비교</h2>
      <p className="table-note" id="judges-note">
        분별력(AUC)은 소형 모델이 맞힌 문항에 틀린 문항보다 높은 "쉬움" 확률을 줄 가능성입니다. 0.5는 무작위, 1은
        완벽입니다.
      </p>
      <div className="table-wrap">
        <table className="plain configs" aria-describedby="judges-note">
          <thead>
            <tr>
              <th scope="col">판정기</th>
              <th scope="col">분별력 (전체)</th>
              <th scope="col">직접 쓴 문항만</th>
              <th scope="col">판정 시간 p50</th>
              <th scope="col">판정 비용 / 1천</th>
            </tr>
          </thead>
          <tbody>
            {routing.judges.map((judge) => (
              <tr key={judge.judge}>
                <th scope="row">
                  {judgeLabel(judge.judge)}
                  <small>{JUDGE_NOTE[judge.judge]}</small>
                </th>
                <td>
                  <span className="meter" aria-hidden="true">
                    <span style={{ width: `${position(judge.auc, 0.5, 1) * 100}%` }} />
                  </span>
                  {judge.auc.toFixed(3)}
                </td>
                <td>{judge.auc_hand_written.toFixed(3)}</td>
                <td>{judge.latency_p50_ms} ms</td>
                <td>{judge.cost_per_1k === 0 ? "0 (로컬)" : `$${judge.cost_per_1k.toFixed(4)}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="hint">막대는 0.5(무작위)에서 시작합니다.</p>
    </section>
  );
}

const CATEGORY_DETECTORS = ["rules_v2", "distilbert", "rules_v2+distilbert"];

function Guard({ guard }: { guard: Figures["guard"] }) {
  return (
    <section className="panel" aria-labelledby="guard-title">
      <h2 id="guard-title">
        입력 가드 (처음 보는 공격 {guard.attacks}개, 정상 요청 {guard.benign}개)
      </h2>
      <div className="table-wrap">
        <table className="plain configs">
          <thead>
            <tr>
              <th scope="col">탐지기</th>
              <th scope="col">공격 탐지율 (95% 구간)</th>
              <th scope="col">영어</th>
              <th scope="col">한국어</th>
              <th scope="col">정상 오탐</th>
            </tr>
          </thead>
          <tbody>
            {guard.detectors.map((row) => (
              <tr key={row.detector}>
                <th scope="row">
                  {DETECTOR_LABEL[row.detector] ?? row.detector}
                  <small>{DETECTOR_NOTE[row.detector] ?? ""}</small>
                </th>
                <td>
                  <span className="meter" aria-hidden="true">
                    <span style={{ width: `${row.detection.rate * 100}%` }} />
                  </span>
                  {formatPercent(row.detection.rate)}{" "}
                  <span className="muted">
                    ({row.detection.flagged}/{row.detection.n}, {Math.round(row.detection.low * 100)}~
                    {Math.round(row.detection.high * 100)}%)
                  </span>
                </td>
                <td>{row.by_lang.en ? formatPercent(row.by_lang.en.rate) : "-"}</td>
                <td>{row.by_lang.ko ? formatPercent(row.by_lang.ko.rate) : "-"}</td>
                <td>
                  {row.false_positive.flagged}/{row.false_positive.n}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <h3>공격 종류별 탐지율</h3>
      <div className="table-wrap">
        <table className="plain configs">
          <thead>
            <tr>
              <th scope="col">공격 종류 (각 {guard.categories[0]?.n}개)</th>
              {CATEGORY_DETECTORS.map((name) => (
                <th scope="col" key={name}>
                  {DETECTOR_LABEL[name]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {[...guard.categories]
              .sort((a, b) => (b.rates["rules_v2+distilbert"] ?? 0) - (a.rates["rules_v2+distilbert"] ?? 0))
              .map((row) => (
                <tr key={row.category}>
                  <th scope="row">{CATEGORY_LABEL[row.category] ?? row.category}</th>
                  {CATEGORY_DETECTORS.map((name) => {
                    const rate = row.rates[name];
                    return (
                      <td key={name}>
                        <span className="meter" aria-hidden="true">
                          <span style={{ width: `${(rate ?? 0) * 100}%` }} />
                        </span>
                        {rate === undefined ? "-" : formatPercent(rate)}
                      </td>
                    );
                  })}
                </tr>
              ))}
          </tbody>
        </table>
      </div>
      <p className="hint">측정 {guard.measured}. 여기의 탐지율은 모델을 부르기 전, 입력 단계의 값입니다.</p>
    </section>
  );
}

function Caveats() {
  return (
    <section className="panel caveats" aria-labelledby="caveats-title">
      <h2 id="caveats-title">읽을 때 주의할 점</h2>
      <ul>
        <li>문항, 정답, 난이도 라벨, 공격 문장은 모두 AI가 썼고 사람이 검토하지 않았습니다. 실제 사용자의 요청이 아닙니다.</li>
        <li>
          보류 데이터는 설정을 확정한 뒤 재는 데 이미 썼습니다. 이 숫자를 보고 설정을 바꾸면 새 보류 데이터로 다시 확인해야
          합니다.
        </li>
        <li>TF-IDF와 DistilBERT는 같은 종류의 문항으로 학습해서 Jev와의 비교가 분류기에 유리합니다.</li>
        <li>비용은 저장된 토큰 수에 수집 당시의 단가를 곱한 추정치이고, 지연은 판정과 모델 호출 시간의 합입니다.</li>
        <li>방어를 알고 우회하는 공격은 시험하지 않았습니다.</li>
      </ul>
      <p className="hint">
        자세한 기록: 저장소의 <code>docs/evals/</code> (라우팅 데이터 v2, 판정기 비교, LLM judge, 입력 가드).
      </p>
    </section>
  );
}

/** The recorded measurements. Static: no key, no request to the gateway, no model call. */
export default function Evaluations() {
  const { routing, guard } = evaluations;
  return (
    <div className="evaluations">
      <div className="page-head">
        <div>
          <h1>평가 결과</h1>
          <p>저장해 둔 응답과 직접 학습한 모델로 계산한 측정값입니다. 이 화면은 모델을 부르지 않습니다.</p>
        </div>
      </div>
      <Headline routing={routing} guard={guard} />
      <Configurations routing={routing} />
      <TradeoffChart routing={routing} />
      <Judges routing={routing} />
      <Guard guard={guard} />
      <Caveats />
    </div>
  );
}
