import { describe, expect, it } from "vitest";
import {
  ANSWERED_HOLD_MS,
  BLOCKED_HOLD_MS,
  FLOW_EDGES,
  INTRO_SCENES,
  introFrame,
  LOOP_TICKS,
  STILL_TICK,
  TICK_MS,
} from "./intro";

const frames = Array.from({ length: LOOP_TICKS }, (_, tick) => introFrame(tick));

describe("intro animation", () => {
  it("starts with the first request at the app, on no line yet", () => {
    expect(introFrame(0)).toMatchObject({ reached: 1, travelling: null, decided: false });
    expect(introFrame(0).scene.id).toBe("easy");
  });

  it("walks every scene's whole path, one line at a time, and rests only at its end", () => {
    for (const scene of INTRO_SCENES) {
      const own = frames.filter((frame) => frame.scene.id === scene.id);
      const lines = own.flatMap((frame) => frame.travelling ?? []);
      expect(lines).toEqual(scene.path.slice(1).map((_, index) => index));
      expect(own.slice(0, -1).map((frame) => frame.ms)).toEqual(own.slice(1).map(() => TICK_MS));
      expect(own.at(-1)).toMatchObject({
        reached: scene.path.length,
        travelling: null,
        decided: true,
        // the blocked request stays longer: its verdict shows only then
        ms: scene.id === "attack" ? BLOCKED_HOLD_MS : ANSWERED_HOLD_MS,
      });
    }
  });

  it("moves only along lines that are drawn", () => {
    const drawn = FLOW_EDGES.map(([from, to]) => `${from}-${to}`);
    for (const { path } of INTRO_SCENES) {
      path.slice(1).forEach((to, index) => expect(drawn).toContain(`${path[index]}-${to}`));
    }
  });

  it("starts over after the last scene", () => {
    expect(introFrame(LOOP_TICKS)).toEqual(introFrame(0));
  });

  it("has a still frame that shows one finished request", () => {
    const frame = introFrame(STILL_TICK);
    expect(frame.reached).toBe(frame.scene.path.length);
    expect(frame.decided).toBe(true);
  });
});
