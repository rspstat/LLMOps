import { useState, type CSSProperties } from "react";
import { heightPercent, labelledColumns, niceScale, type Scale } from "../chart";

export interface Series {
  key: string; // picks the colour: `.series-<key>`
  label: string;
}

export interface Column {
  id: string;
  label: string; // on the axis
  title: string; // in the tooltip and the table
  values: number[]; // one per series
}

interface Props {
  title: string;
  series: Series[];
  columns: Column[];
  /** `stacked`: the series add up to a whole. `grouped`: they are compared side by side. */
  mode: "stacked" | "grouped";
  whole?: boolean; // counts: no fractional ticks
  formatValue: (value: number) => string;
  formatTick: (scale: Scale) => (value: number) => string;
  note?: string;
}

/** Columns over time with a tooltip on hover and focus, and the same numbers as a table. */
export default function ColumnChart(props: Props) {
  const { title, series, columns, mode, whole, formatValue, formatTick, note } = props;
  const [active, setActive] = useState<number | null>(null);

  const sizes = columns.map(({ values }) =>
    mode === "stacked" ? values.reduce((a, b) => a + b, 0) : Math.max(0, ...values),
  );
  const scale = niceScale(Math.max(0, ...sizes), { whole });
  const tick = formatTick(scale);
  const widestTick = Math.max(...scale.ticks.map((value) => tick(value).length));
  const labelled = labelledColumns(columns.length);
  const filled = columns.filter((_, index) => (sizes[index] ?? 0) > 0);
  const shown = active === null ? null : columns[active];

  return (
    <section className="panel chart" aria-label={title}>
      <header className="chart-head">
        <h2>{title}</h2>
        <ul className="legend">
          {series.map((s) => (
            <li key={s.key}>
              <span className={`swatch series-${s.key}`} aria-hidden="true" />
              {s.label}
            </li>
          ))}
        </ul>
      </header>

      {filled.length === 0 ? (
        <p className="hint">이 기간에는 표시할 값이 없습니다.</p>
      ) : (
        <>
          <div className="plot">
            <div
              className="y-axis"
              style={{ "--chars": widestTick } as CSSProperties}
              aria-hidden="true"
            >
              {scale.ticks.map((value) => (
                <span key={value} style={{ bottom: `${heightPercent(value, scale)}%` }}>
                  {tick(value)}
                </span>
              ))}
            </div>
            <div className="plot-area" onMouseLeave={() => setActive(null)}>
              {scale.ticks.map((value) => (
                <span
                  key={value}
                  className={value === 0 ? "gridline base" : "gridline"}
                  style={{ bottom: `${heightPercent(value, scale)}%` }}
                  aria-hidden="true"
                />
              ))}
              {columns.map((column, index) => {
                const empty = (sizes[index] ?? 0) === 0;
                // The last segment with a value is the data end of the stack: it gets the round cap.
                const cap = column.values.reduce((last, v, i) => (v > 0 ? i : last), -1);
                const spoken = series
                  .map((s, i) => `${s.label} ${formatValue(column.values[i] ?? 0)}`)
                  .join(", ");
                return (
                  <div
                    key={column.id}
                    className={`column ${mode}${active === index ? " active" : ""}`}
                    tabIndex={empty ? -1 : 0}
                    role="img"
                    aria-label={`${column.title}: ${spoken}`}
                    onMouseEnter={() => setActive(index)}
                    onFocus={() => setActive(index)}
                    onBlur={() => setActive(null)}
                  >
                    <div className="marks">
                      {series.map((s, i) => {
                        const value = column.values[i] ?? 0;
                        if (value <= 0 && mode === "stacked") return null;
                        const round = mode === "grouped" || i === cap;
                        return (
                          <span
                            key={s.key}
                            className={`mark series-${s.key}${round ? " cap" : ""}${value > 0 ? "" : " zero"}`}
                            style={{ height: `${heightPercent(value, scale)}%` }}
                          />
                        );
                      })}
                    </div>
                    {labelled.includes(index) && (
                      // Seven labels fit a phone; more than that only every other one does.
                      <span
                        className={`x-label${labelled.length > 7 && labelled.indexOf(index) % 2 === 1 ? " minor" : ""}`}
                        aria-hidden="true"
                      >
                        {column.label}
                      </span>
                    )}
                  </div>
                );
              })}
              {shown && active !== null && (
                <div
                  className={`tooltip${active >= columns.length / 2 ? " left" : ""}`}
                  style={{ "--at": `${((active + 0.5) / columns.length) * 100}%` } as CSSProperties}
                  aria-hidden="true"
                >
                  <strong>{shown.title}</strong>
                  {series.map((s, i) => (
                    <span key={s.key}>
                      <span className={`line-key series-${s.key}`} />
                      <b>{formatValue(shown.values[i] ?? 0)}</b> {s.label}
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>
          <details className="chart-table">
            <summary>표로 보기</summary>
            <div className="table-wrap">
              <table className="plain">
                <caption className="sr-only">{title} (값이 있는 시간대만)</caption>
                <thead>
                  <tr>
                    <th scope="col">시간대</th>
                    {series.map((s) => (
                      <th scope="col" key={s.key}>
                        {s.label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {filled.map((column) => (
                    <tr key={column.id}>
                      <td>{column.title}</td>
                      {series.map((s, i) => (
                        <td key={s.key}>{formatValue(column.values[i] ?? 0)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
      {note && <p className="hint chart-note">{note}</p>}
    </section>
  );
}
