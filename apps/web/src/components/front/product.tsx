"use client";

import { useEffect, useReducer, useRef, useState } from "react";
import { Note } from "@/components/letter/note";
import { Stage } from "@/components/letter/stage";
import { PAGES, slabTop } from "@/components/shell/nav";
import { Mark } from "@/components/shell/logo";
import { isCalm, watch } from "./motion";
import {
  CHECK_IN,
  LETTER_KEYS,
  LETTERS,
  LISTS,
  NOTHING_YET,
  type LetterKey,
  type ListKey,
  type Moment,
  type Row,
  type Screen,
} from "./sample";
import { Words } from "./words";

/** The app's own hold, and its toast with a note. */
const HOLD = 10_000;
const HOLD_SHOWN = 6200;
const NOTE = 2600;
const LEAVE = 250;

type Toast = { n: number; mark: "held" | "next"; text: string; ms: number; leaving?: boolean };
type State = {
  screen: Screen;
  way: "in" | "out" | "";
  /** Moves so far: every one is half a turn of the diamond in the rail. */
  moves: number;
  /** Approved, the one on hold included. */
  gone: LetterKey[];
  held: { letter: LetterKey; ms: number } | null;
  toast: Toast | null;
  toasts: number;
};
type Action =
  | { do: "go"; to: Screen }
  | { do: "approve"; ms: number }
  | { do: "say"; text: string }
  | { do: "undo" | "sent" | "leave" | "left" | "reset" };

const START: State = { screen: "today", way: "", moves: 0, gone: [], held: null, toast: null, toasts: 0 };

const isLetter = (screen: Screen): screen is LetterKey => screen in LETTERS;
const listOf = (screen: Screen): ListKey => (isLetter(screen) ? "today" : screen);

function step(state: State, action: Action): State {
  switch (action.do) {
    case "go":
      if (action.to === state.screen) return state;
      return {
        ...state,
        screen: action.to,
        way: isLetter(action.to) ? "in" : isLetter(state.screen) && action.to === "today" ? "out" : "",
        moves: state.moves + (listOf(action.to) === listOf(state.screen) ? 0 : 1),
      };
    case "approve": {
      const letter = state.screen;
      if (!isLetter(letter) || state.gone.includes(letter)) return state;
      const n = state.toasts + 1;
      return {
        ...state,
        gone: [...state.gone, letter],
        held: { letter, ms: action.ms },
        toast: { n, mark: "held", text: `Approved, for ${LETTERS[letter].short}`, ms: action.ms },
        toasts: n,
      };
    }
    case "undo":
      return {
        ...state,
        gone: state.gone.filter((letter) => letter !== state.held?.letter),
        held: null,
        toast: state.toast && { ...state.toast, leaving: true },
      };
    case "sent":
      return { ...state, held: null };
    case "say": {
      const n = state.toasts + 1;
      return { ...state, toast: { n, mark: "next", text: action.text, ms: NOTE }, toasts: n };
    }
    case "leave":
      return { ...state, toast: state.toast && { ...state.toast, leaving: true } };
    case "left":
      return { ...state, toast: null };
    case "reset":
      return { ...START, moves: state.moves + 1, toasts: state.toasts };
  }
}

const NUMBERS = ["No", "One", "Two", "Three"];

function titleOf(screen: ListKey, left: number): string {
  if (screen === "today") {
    return left ? `${NUMBERS[left]} thing${left > 1 ? "s need" : " needs"} you` : "Nothing needs you";
  }
  if (screen === "approvals") {
    return left ? `${NUMBERS[left]} letter${left > 1 ? "s" : ""} to approve` : "Nothing to approve";
  }
  return LISTS[screen].title;
}

/** The app in a window, with a sample workspace in it. It opens a letter and
 *  approves it by itself until somebody else takes over. */
export function Product() {
  const frame = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const page = useRef<HTMLDivElement>(null);
  const [state, act] = useReducer(step, START);
  const [live, setLive] = useState(false);
  /** What the show is pointing at or pressing. */
  const [shown, setShown] = useState<"row" | "yes" | null>(null);
  const taken = useRef(false);

  function take() {
    taken.current = true;
    setLive(true);
    setShown(null);
  }

  const { screen, gone, held, toast } = state;

  useEffect(() => {
    if (!held) return;
    const timer = window.setTimeout(() => act({ do: "sent" }), held.ms);
    return () => window.clearTimeout(timer);
  }, [held]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(
      () => act({ do: toast.leaving ? "left" : "leave" }),
      toast.leaving ? LEAVE : toast.ms,
    );
    return () => window.clearTimeout(timer);
  }, [toast]);

  // As in the app: a new page starts at its top, and so does the keyboard.
  const was = useRef(screen);
  useEffect(() => {
    if (was.current === screen) return;
    was.current = screen;
    scroller.current!.scrollTop = 0;
    if (taken.current) page.current!.focus({ preventScroll: true });
  }, [screen]);

  useEffect(() => {
    if (isCalm()) return;
    const box = frame.current!;
    let near = false;
    let at = 0;
    let left = 0;
    const show: [number, () => void][] = [
      [2400, () => setShown("row")],
      [420, () => (setShown(null), act({ do: "go", to: "quote" }))],
      [2600, () => setShown("yes")],
      [170, () => (setShown(null), act({ do: "approve", ms: HOLD_SHOWN }))],
      [2300, () => act({ do: "go", to: "today" })],
      [3000, () => act({ do: "go", to: "leads" })],
      [2600, () => act({ do: "go", to: "money" })],
      [2800, () => act({ do: "reset" })],
    ];
    left = show[0][0];
    const stop = watch(box, (on) => (near = on), 0.3);
    const timer = window.setInterval(() => {
      if (taken.current) return window.clearInterval(timer);
      if (!near || document.hidden) return;
      left -= 50;
      if (left > 0) return;
      show[at][1]();
      at = (at + 1) % show.length;
      left = show[at][0];
    }, 50);
    return () => {
      stop();
      window.clearInterval(timer);
    };
  }, []);

  const go = (to?: Screen) => ({
    href: "#product",
    onClick: (event: React.MouseEvent) => {
      event.preventDefault();
      if (to) act({ do: "go", to });
      else act({ do: "say", text: "That one works in the demo" });
    },
  });
  const later = () => act({ do: "say", text: "That one works in the demo" });

  const left = LETTER_KEYS.length - gone.length;
  const list = listOf(screen);
  const at = PAGES.findIndex((one) => one.key === list);
  const turn = 45 + state.moves * 180;
  const count = (key: string) => {
    if (key === "approvals") return left ? <span key={left} className="count you">{left}</span> : null;
    return key === "clients" || key === "money" ? <span className="count">1</span> : null;
  };

  return (
    <div
      ref={frame}
      className="f-win"
      role="group"
      aria-label="Clockwork with a sample workspace"
      onPointerDown={take}
      onClick={take}
      onFocus={(event) => {
        if (event.target.matches(":focus-visible")) take();
      }}
    >
      <div className="f-scroll" data-live={live} ref={scroller}>
        <div className="app">
          <div className="rail">
            <a className="logo" {...go("today")}>
              <Mark />
              Clockwork
            </a>
            <button type="button" className="find" aria-label="Find" onClick={later}>
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
                <circle cx="7" cy="7" r="4.7" />
                <path d="M10.5 10.5 14.5 14.5" />
              </svg>
              Find
              <span>
                <kbd>Ctrl</kbd>
                <kbd>K</kbd>
              </span>
            </button>
            <div className="nav">
              <div className="slab" style={{ transform: `translateY(${slabTop(at)}px)` }}>
                <i style={{ transform: `rotate(${turn}deg)` }} />
              </div>
              {PAGES.map(({ key, label, apart }) => (
                <a
                  key={key}
                  data-apart={apart}
                  aria-current={key === list ? "page" : undefined}
                  {...go(key === "settings" ? undefined : key)}
                >
                  {label}
                  {count(key)}
                </a>
              ))}
            </div>
            <a className="me" aria-label="Settings and account" {...go()}>
              <b>MO</b>
              <span>
                <strong>Maya Okonkwo</strong>
                <small>
                  <i className="mark next" />
                  Gmail not connected
                </small>
              </span>
            </a>
          </div>
          <div>
            <Clock moment={isLetter(screen) ? LETTERS[screen].band : LISTS[screen].band} />
            <div className="page" key={screen} ref={page} tabIndex={-1} data-way={state.way} data-still={!state.moves && !state.way}>
              {isLetter(screen) ? (
                <LetterScreen
                  letter={screen}
                  gone={gone}
                  held={held?.letter === screen}
                  pressed={shown === "yes"}
                  approve={() => act({ do: "approve", ms: HOLD })}
                  undo={() => act({ do: "undo" })}
                  go={go}
                  later={later}
                />
              ) : (
                <ListScreen screen={screen} gone={gone} pointed={shown === "row"} go={go} later={later} />
              )}
            </div>
          </div>
          <div className="tabs">
            <div className="slab-foot" style={{ transform: `translateX(${at * 100}%)`, opacity: at > 4 ? 0 : 1 }}>
              <i style={{ transform: `rotate(${turn}deg)` }} />
            </div>
            {PAGES.slice(0, 5).map(({ key, label }) => (
              <a key={key} aria-current={key === list ? "page" : undefined} {...go(key as ListKey)}>
                {label}
                {count(key)}
              </a>
            ))}
          </div>
        </div>
      </div>
      <div className="toasts" role="status">
        {toast && (
          <div key={toast.n} className="toast" data-leaving={toast.leaving}>
            <i className={`mark ${toast.mark}`} />
            <span>{toast.text}</span>
            {toast.mark === "held" && !toast.leaving && (
              <button type="button" onClick={() => act({ do: "undo" })}>
                Undo
              </button>
            )}
            {toast.mark === "held" && <s style={{ animationDuration: `${toast.ms}ms` }} />}
          </div>
        )}
      </div>
    </div>
  );
}

type Go = (to?: Screen) => { href: string; onClick: (event: React.MouseEvent) => void };

const NOW = "46.4%";
const DATES: [number, string][] = [
  [0, "Dec 18"],
  [2, "20"],
  [4, "22"],
  [8, "26"],
  [10, "28"],
  [12, "30"],
];
const TICKS = Array.from({ length: 113 }, (_, i) => i);

/** The band, standing still: this morning in the middle of two weeks. */
function Clock({ moment }: { moment: Moment }) {
  return (
    <div className="band" aria-hidden="true">
      <div className="rule">
        {TICKS.map((i) => (
          <i
            key={i}
            className={i % 8 ? (i % 2 ? "tick f-fine" : "tick") : "tick day"}
            style={{ left: `${(i / 112) * 100}%` }}
          />
        ))}
        {DATES.map(([day, name]) => (
          <div
            key={day}
            className={`date${day ? "" : " edge"}${day % 4 ? " f-fine" : ""}`}
            style={{ left: `${(day / 14) * 100}%` }}
          >
            {name}
          </div>
        ))}
        <div className="now-line" style={{ left: NOW }} />
        <div className="date now" style={{ left: NOW }}>
          Now
        </div>
        {moment.past && (
          <span className="moment" data-dim="true" style={{ left: "9%" }}>
            <i className="mark done" />
          </span>
        )}
        <span className="moment" style={{ left: NOW }}>
          <i className={`mark ${moment.mark ?? "you"}`} />
        </span>
        <div className="moment-label" style={{ left: NOW }}>
          <span key={moment.label + moment.when}>
            {moment.label}
            <small>{moment.when}</small>
          </span>
        </div>
      </div>
    </div>
  );
}

function ListScreen({
  screen,
  gone,
  pointed,
  go,
  later,
}: {
  screen: ListKey;
  gone: LetterKey[];
  pointed: boolean;
  go: Go;
  later: () => void;
}) {
  const { say, groups, button } = LISTS[screen];
  const waiting = screen === "today" || screen === "approvals";

  function rowsOf(rows: Row[]): Row[] {
    if (rows[0] === NOTHING_YET) return gone.includes("quote") ? [CHECK_IN] : rows;
    if (waiting) return rows.filter((row) => !row.opens || !gone.includes(row.opens));
    return rows.map((row) =>
      row.opens && gone.includes(row.opens) ? { ...row, mark: "done", what: row.then ?? row.what } : row,
    );
  }

  return (
    <>
      <header className="head">
        <div>
          <h3 className="title">{titleOf(screen, LETTER_KEYS.length - gone.length)}</h3>
          <p className="say">{say}</p>
        </div>
        {button && (
          <button type="button" className="btn" onClick={later}>
            {button}
          </button>
        )}
      </header>
      <div>
        {groups.map(({ name, link, rows: all }) => {
          const rows = rowsOf(all);
          if (!rows.length) return null;
          return (
            <div key={name}>
              <h4 className="group">
                {name}
                {link && <a {...go(link)}>See what was done</a>}
              </h4>
              {rows.map((row) => {
                const inside = (
                  <>
                    <i className={`mark ${row.mark}`} />
                    <strong>{row.name}</strong>
                    <span className="what">{row.what}</span>
                    <span className={row.late ? "amount late" : "amount"}>{row.amount}</span>
                    <span className="when">{row.when}</span>
                    <i className="go" />
                  </>
                );
                if (row.name === NOTHING_YET.name) return <div key={row.name} className="line">{inside}</div>;
                return (
                  <a
                    key={row.name}
                    className="line"
                    data-shown={(pointed && row.opens === "quote") || undefined}
                    {...go(row.opens)}
                  >
                    {inside}
                  </a>
                );
              })}
            </div>
          );
        })}
      </div>
    </>
  );
}

function LetterScreen({
  letter: key,
  gone,
  held,
  pressed,
  approve,
  undo,
  go,
  later,
}: {
  letter: LetterKey;
  gone: LetterKey[];
  held: boolean;
  pressed: boolean;
  approve: () => void;
  undo: () => void;
  go: Go;
  later: () => void;
}) {
  const letter = LETTERS[key];
  const at = LETTER_KEYS.indexOf(key);
  const beside = (by: number) => LETTER_KEYS[(at + by + LETTER_KEYS.length) % LETTER_KEYS.length];
  const approved = gone.includes(key);
  const next = LETTER_KEYS.find((one) => !gone.includes(one));
  const mark = held ? "held" : approved ? "done" : "you";

  // The button that was pressed is gone: the keyboard moves to what took its place.
  const foot = useRef<HTMLDivElement>(null);
  const pressing = useRef(false);
  useEffect(() => {
    if (pressing.current) foot.current?.querySelector("button")?.focus({ preventScroll: true });
    pressing.current = false;
  }, [approved]);

  return (
    <>
      <div className="back">
        <a className="btn quiet" {...go("today")}>
          Today
        </a>
        <div>
          <span>
            {at + 1} of {LETTER_KEYS.length}
          </span>
          <a className="btn" aria-label="Previous letter" {...go(beside(-1))} />
          <a className="btn" aria-label="Next letter" {...go(beside(1))} />
        </div>
      </div>
      <div className="who">
        <div>
          <h3 className="title">{letter.name}</h3>
          <p className="say">{letter.about}</p>
        </div>
        <span className="big">
          {letter.big}
          {letter.of && <small>{letter.of}</small>}
        </span>
      </div>
      {letter.stage && <Stage deal={{ stage: "qualified" }} action={letter.stage} paid={false} mark={mark} />}
      <div className="two">
        <div>
          <article className="letter" data-editing="false">
            <div className="letter-to">
              <h2>{approved ? `${letter.kind}, approved` : letter.kind}</h2>
              <span>{letter.to}</span>
            </div>
            <div className="letter-text">
              <Words text={letter.text} />
            </div>
            <div className="letter-foot" ref={foot} onClickCapture={() => (pressing.current = true)}>
              {approved ? (
                <>
                  <i className={`mark ${mark}`} />
                  <span>Approved</span>
                  {held && (
                    <button type="button" className="btn quiet" onClick={undo}>
                      Undo<kbd>Z</kbd>
                    </button>
                  )}
                  <a className="btn ink end" {...go(next ?? "today")}>
                    {next ? `Next: ${LETTERS[next].short}` : "Back to Today"}
                  </a>
                </>
              ) : (
                <>
                  <button type="button" className="btn yes" data-pressed={pressed} onClick={approve}>
                    <i />
                    Approve<kbd>A</kbd>
                  </button>
                  <button type="button" className="btn" onClick={later}>
                    Edit<kbd>E</kbd>
                  </button>
                  <button type="button" className="btn quiet end" onClick={later}>
                    Reject<kbd>R</kbd>
                  </button>
                </>
              )}
            </div>
          </article>
          <h2 className="group">{letter.before.title}</h2>
          {letter.before.items.map(({ who, when, text }) => (
            <div className="said" key={who}>
              <div>
                <h3>{who}</h3>
                {when && <time>{when}</time>}
              </div>
              <Words text={text} />
            </div>
          ))}
        </div>
        <aside className="notes">
          {letter.notes.map(({ title, say }) => (
            <Note key={title} title={title}>
              {say}
            </Note>
          ))}
        </aside>
      </div>
    </>
  );
}
