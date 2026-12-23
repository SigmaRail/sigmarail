import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { LearnContent, LearnEntry, LearnTopic, LearnTour, LearnTourStep } from "./types";
import { findTopic } from "./specContent";
import { useNarrow } from "./narrow";

type KeyValueStore = Pick<Storage, "getItem" | "setItem" | "removeItem">;

export type LearnApi = {
  /** Learn mode, which is the sidecar being open: targets outline on hover and open their topic on click. */
  enabled: boolean;
  setEnabled: (on: boolean) => void;
  /** The sidecar's ✕: Learn off, and focus goes back to where it came from. */
  turnOff: () => void;
  /** Whether this user has seen the sidecar's intro; remembered per user. */
  introSeen: boolean;
  markIntroSeen: () => void;
  /** Whether this user has added a field to Universe from a rule; remembered per user. */
  addFieldSeen: boolean;
  markAddFieldSeen: () => void;
  /** Moves focus to the sidecar's heading. */
  requestFocus: () => void;
  topic: (id: string) => LearnTopic | undefined;
  /** The topic open in the sidecar, or null when it is closed. */
  entry: LearnEntry | null;
  open: (topic: string, value?: string) => void;
  /** Fills in the value of the open topic, e.g. from the target a tour step spotlights. */
  setValue: (value: string | undefined) => void;
  close: () => void;
  back: () => void;
  forward: () => void;
  canBack: boolean;
  canForward: boolean;
  tours: LearnTour[];
  /** The running tour and its step index, or null. */
  activeTour: { tour: LearnTour; step: number } | null;
  activeStep: LearnTourStep | null;
  startTour: (id: string, step?: number) => void;
  /** The step a tour was left on, so it can be resumed; null when never started or finished. */
  savedStep: (id: string) => number | null;
  nextStep: () => void;
  prevStep: () => void;
  /** Leaves the tour; it can be resumed from the same step later. */
  skipTour: () => void;
  /** Changes when a topic was opened from the keyboard, so the sidecar takes focus. */
  focusRequest: number;
  /** Opens a topic from the keyboard: the sidecar takes focus, and gives it back to `origin` on close. */
  openFromKeyboard: (topic: string, value: string | undefined, origin: HTMLElement) => void;
  /** Below 900px, where Learn is a bar and a help modal instead of the sidecar (#849). */
  narrow: boolean;
  /**
   * Explains one topic. From 900px up it opens the sidecar, which is Learn on; below, it opens
   * the help modal and leaves Learn mode as it was. Focus goes back to `origin` on close.
   */
  explain: (topic: string, value?: string, origin?: HTMLElement | null) => void;
  /** The help modal is showing: below 900px, with a topic open or a tour running. */
  modalOpen: boolean;
  /** Closes the help modal: a running tour pauses, and Learn mode stays as it was. */
  closeModal: () => void;
  /**
   * The element focus goes back to once the modal has gone, or null (crossing to the sidecar
   * focuses its heading instead). Taking it clears it.
   */
  takeRestoreFocus: () => HTMLElement | null;
};

const NO_TOURS: LearnTour[] = [];

/** The key marking the help modal's history entry (LearnModal.tsx). */
const MODAL_HISTORY_KEY = "learnModal";

/** A tour step's identity across pages that offer more or fewer steps. */
function stepKey(step: LearnTourStep): string {
  return `${step.target}|${step.topic}`;
}

const LearnContext = createContext<LearnApi | null>(null);

export type LearnProviderProps = {
  content: LearnContent;
  tours?: LearnTour[];
  /** Whose setting this is: Learn mode and tour progress are remembered per user. */
  userId?: string | null;
  /** The signed-in user isn't known yet: nothing is read or written until it is. */
  userPending?: boolean;
  /** The current route, so a tour step navigates only when its route differs. */
  route?: string;
  navigate?: (route: string) => void;
  /** Where the setting is kept; defaults to the browser's local storage. */
  storage?: KeyValueStore | null;
  /** Start with Learn mode on, ignoring the stored setting (Storybook). */
  initialEnabled?: boolean;
  children: ReactNode;
};

function browserStorage(): KeyValueStore | null {
  try {
    return typeof window !== "undefined" ? window.localStorage : null;
  } catch {
    return null;
  }
}

function read(store: KeyValueStore | null, key: string): string | null {
  try {
    return store?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

function write(store: KeyValueStore | null, key: string, value: string | null) {
  try {
    if (value === null) store?.removeItem(key);
    else store?.setItem(key, value);
  } catch {
    // A full or blocked store only loses the remembered setting.
  }
}

/** Holds Learn mode, the sidecar's topic history and the tour position (#684). */
export function LearnProvider({
  content,
  tours = NO_TOURS,
  userId,
  userPending = false,
  route,
  navigate,
  storage,
  initialEnabled,
  children,
}: LearnProviderProps) {
  // Until the signed-in user is known, Learn reads and writes no one's setting, so the anonymous
  // one can't turn Learn on, flash its intro or be marked seen for the wrong user (#712).
  const store = userPending ? null : storage === undefined ? browserStorage() : storage;
  const prefix = `sr-learn:${userPending ? "pending" : (userId ?? "anonymous")}`;
  const [enabled, setEnabledState] = useState<boolean>(
    () => initialEnabled ?? read(store, `${prefix}:on`) === "on",
  );
  const [history, setHistory] = useState<{ entries: LearnEntry[]; index: number }>({ entries: [], index: -1 });
  const [active, setActive] = useState<{ id: string; step: number } | null>(null);
  const [, setSavedTick] = useState(0);
  const [focusRequest, setFocusRequest] = useState(0);
  const [introSeen, setIntroSeen] = useState<boolean>(() => read(store, `${prefix}:intro`) === "seen");
  const [addFieldSeen, setAddFieldSeen] = useState<boolean>(() => read(store, `${prefix}:add-field`) === "seen");
  const origin = useRef<HTMLElement | null>(null);
  const narrow = useNarrow();
  // The help modal was opened (narrow only); it shows while a topic is open.
  const [modal, setModal] = useState(false);

  // A different user (or store) reads its own setting.
  const firstPrefix = useRef(prefix);
  useEffect(() => {
    if (firstPrefix.current === prefix) return;
    firstPrefix.current = prefix;
    // Another user's topic and tour don't carry over.
    setEnabledState(read(store, `${prefix}:on`) === "on");
    setIntroSeen(read(store, `${prefix}:intro`) === "seen");
    setAddFieldSeen(read(store, `${prefix}:add-field`) === "seen");
    setHistory({ entries: [], index: -1 });
    setActive(null);
  }, [prefix, store]);

  const setEnabled = useCallback(
    (on: boolean) => {
      setEnabledState(on);
      write(store, `${prefix}:on`, on ? "on" : "off");
      if (!on) {
        setModal(false);
        setHistory({ entries: [], index: -1 });
        // The tour's step is already stored, so it resumes where it was left.
        setActive(null);
      }
    },
    [prefix, store],
  );

  const open = useCallback((topic: string, value?: string) => {
    setHistory(({ entries, index }) => {
      const current = entries[index];
      if (current && current.topic === topic && current.value === value) return { entries, index };
      const next = [...entries.slice(0, index + 1), { topic, value }];
      return { entries: next, index: next.length - 1 };
    });
  }, []);

  const setValue = useCallback((value: string | undefined) => {
    setHistory(({ entries, index }) => {
      const current = entries[index];
      if (!current || current.value === value) return { entries, index };
      return { entries: entries.map((e, i) => (i === index ? { ...e, value } : e)), index };
    });
  }, []);

  const markIntroSeen = useCallback(() => {
    setIntroSeen(true);
    write(store, `${prefix}:intro`, "seen");
  }, [store, prefix]);

  const markAddFieldSeen = useCallback(() => {
    setAddFieldSeen(true);
    write(store, `${prefix}:add-field`, "seen");
  }, [store, prefix]);

  const requestFocus = useCallback(() => setFocusRequest((n) => n + 1), []);

  const turnOff = useCallback(() => {
    setEnabled(false);
    const back = origin.current;
    origin.current = null;
    if (back?.isConnected) back.focus();
    else if (typeof document !== "undefined") document.querySelector<HTMLElement>("[data-learn-button]")?.focus();
  }, [setEnabled]);

  const close = useCallback(() => {
    setHistory({ entries: [], index: -1 });
    const back = origin.current;
    origin.current = null;
    if (back?.isConnected) back.focus();
  }, []);

  const explain = useCallback(
    (topic: string, value?: string, from?: HTMLElement | null) => {
      if (from) origin.current = from;
      open(topic, value);
      if (narrow) {
        setModal(true);
        setFocusRequest((n) => n + 1);
      } else if (!enabled) {
        setEnabledState(true);
        write(store, `${prefix}:on`, "on");
      }
    },
    [open, narrow, enabled, store, prefix],
  );

  const openFromKeyboard = useCallback(
    (topic: string, value: string | undefined, from: HTMLElement) => {
      if (narrow) {
        explain(topic, value, from);
        return;
      }
      origin.current = from;
      open(topic, value);
      setFocusRequest((n) => n + 1);
    },
    [open, narrow, explain],
  );
  const back = useCallback(() => setHistory((h) => (h.index > 0 ? { ...h, index: h.index - 1 } : h)), []);
  const forward = useCallback(
    () => setHistory((h) => (h.index < h.entries.length - 1 ? { ...h, index: h.index + 1 } : h)),
    [],
  );

  const tourById = useCallback((id: string) => tours.find((t) => t.id === id), [tours]);

  const goTo = useCallback(
    (id: string, step: number) => {
      const tour = tourById(id);
      const target = tour?.steps[step];
      if (!tour || !target) return;
      setActive({ id, step });
      write(store, `${prefix}:tour:${id}`, String(step));
      // The step's target too, so Resume reopens the same step when the page offers more or fewer
      // steps than when it was left (#849 item 16).
      write(store, `${prefix}:tour:${id}:at`, stepKey(target));
      setSavedTick((n) => n + 1);
      open(target.topic);
      if (target.route && target.route !== route) navigate?.(target.route);
    },
    [tourById, store, prefix, open, route, navigate],
  );

  const startTour = useCallback(
    (id: string, step = 0) => {
      setEnabledState(true);
      write(store, `${prefix}:on`, "on");
      goTo(id, step);
    },
    [goTo, store, prefix],
  );

  const savedStep = useCallback(
    (id: string) => {
      const raw = read(store, `${prefix}:tour:${id}`);
      const n = raw === null ? NaN : Number(raw);
      const steps = tourById(id)?.steps ?? [];
      const at = read(store, `${prefix}:tour:${id}:at`);
      if (raw !== null && at !== null) {
        const same = steps.findIndex((step) => stepKey(step) === at);
        if (same >= 0) return same;
      }
      // A step the tour no longer has is forgotten rather than offered.
      return Number.isInteger(n) && n >= 0 && n < steps.length ? n : null;
    },
    [store, prefix, tourById],
  );

  const nextStep = useCallback(() => {
    if (!active) return;
    const tour = tourById(active.id);
    if (!tour) return;
    if (active.step + 1 < tour.steps.length) goTo(active.id, active.step + 1);
    else {
      // Finished: nothing left to resume, and the sidecar goes back to its intro.
      write(store, `${prefix}:tour:${active.id}`, null);
      write(store, `${prefix}:tour:${active.id}:at`, null);
      setSavedTick((n) => n + 1);
      setActive(null);
      setModal(false);
      setHistory({ entries: [], index: -1 });
    }
  }, [active, tourById, goTo, store, prefix]);

  const prevStep = useCallback(() => {
    if (active && active.step > 0) goTo(active.id, active.step - 1);
  }, [active, goTo]);

  // Where focus goes once the modal has gone; the modal restores it after the page stops being
  // inert, since an inert page can't take focus (#850 review item 6).
  const restoreFocus = useRef<HTMLElement | null>(null);
  const takeRestoreFocus = useCallback(() => {
    const el = restoreFocus.current;
    restoreFocus.current = null;
    return el;
  }, []);

  const closeModal = useCallback(() => {
    // × or Back during a tour pauses it: its step is stored, and the bar offers Resume.
    setActive(null);
    setSavedTick((n) => n + 1);
    setModal(false);
    setHistory({ entries: [], index: -1 });
    restoreFocus.current = origin.current;
    origin.current = null;
  }, []);

  const skipTour = useCallback(() => {
    // Below 900px the tour runs in the modal, so skipping it closes the modal as × does (#850 item 3).
    if (narrow) {
      closeModal();
      return;
    }
    setActive(null);
    setSavedTick((n) => n + 1);
  }, [narrow, closeModal]);

  const entry = history.entries[history.index] ?? null;

  // Crossing 900px keeps the topic, its history and the tour step; the surface that now shows
  // them takes focus (#849 item 17).
  const wasNarrow = useRef(narrow);
  useEffect(() => {
    if (wasNarrow.current === narrow) return;
    wasNarrow.current = narrow;
    if (!narrow && modal) {
      // The open modal becomes the sidecar, which is Learn on.
      setModal(false);
      if (!enabled) {
        setEnabledState(true);
        write(store, `${prefix}:on`, "on");
      }
    } else if (narrow && enabled && entry) setModal(true);
    setFocusRequest((n) => n + 1);
  }, [narrow, modal, enabled, entry, store, prefix]);

  // A tour step that changes page pushes its route above the modal's history entry, which then
  // can't be popped when the modal closes. Back later lands on it: it is passed over, so Back
  // still takes one press (#850 review item 1).
  const modalShown = useRef(false);
  useEffect(() => {
    const onPop = (event: PopStateEvent) => {
      if ((event.state ?? {})[MODAL_HISTORY_KEY] && !modalShown.current) window.history.back();
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const activeTour = useMemo(() => {
    const tour = active ? tourById(active.id) : undefined;
    return tour && active ? { tour, step: active.step } : null;
  }, [active, tourById]);

  modalShown.current = narrow && (activeTour != null || (modal && entry != null));

  const api = useMemo<LearnApi>(
    () => ({
      enabled,
      setEnabled,
      turnOff,
      introSeen,
      markIntroSeen,
      addFieldSeen,
      markAddFieldSeen,
      requestFocus,
      topic: (id) => findTopic(content, id),
      entry,
      open,
      setValue,
      close,
      back,
      forward,
      canBack: history.index > 0,
      canForward: history.index < history.entries.length - 1,
      tours,
      activeTour,
      activeStep: activeTour ? activeTour.tour.steps[activeTour.step] ?? null : null,
      startTour,
      savedStep,
      nextStep,
      prevStep,
      skipTour,
      focusRequest,
      openFromKeyboard,
      narrow,
      explain,
      modalOpen: narrow && (activeTour != null || (modal && entry != null)),
      closeModal,
      takeRestoreFocus,
    }),
    [takeRestoreFocus, narrow, explain, modal, entry, closeModal, focusRequest, openFromKeyboard, enabled, setEnabled, turnOff, introSeen, markIntroSeen, addFieldSeen, markAddFieldSeen, requestFocus, content, history, open, setValue, close, back, forward, tours, activeTour, startTour, savedStep, nextStep, prevStep, skipTour],
  );

  return <LearnContext.Provider value={api}>{children}</LearnContext.Provider>;
}

/** The Learn state, or null outside a provider (targets then render as plain controls). */
export function useLearn(): LearnApi | null {
  return useContext(LearnContext);
}
