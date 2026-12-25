import React, { useCallback, useEffect, useRef, useState } from "react";

export interface ConfirmPulseResult {
  pulsing: boolean;
  pulseProps: { "data-pulse": string; className: string };
  triggerPulse: () => void;
}

/** Triggers a brief pulse animation on action confirmation buttons. */
export function useConfirmPulse(): ConfirmPulseResult {
  const [pulsing, setPulsing] = useState<boolean>(false);
  const timerRef = useRef<number | null>(null);

  const triggerPulse = useCallback((): void => {
    setPulsing(true);
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
    }
    timerRef.current = window.setTimeout((): void => {
      setPulsing(false);
    }, 260);
  }, []);

  useEffect(() => {
    return (): void => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  return {
    pulsing,
    pulseProps: {
      "data-pulse": pulsing ? "confirmed" : "idle",
      className: "ui-pulse-confirm",
    },
    triggerPulse,
  };
}

/** Morphs height cleanly in place when conditional workflow controls expand. */
export function ExpandMorph({
  open,
  children,
}: {
  open: boolean;
  children: React.ReactNode;
}): React.ReactElement {
  return (
    <div className="ui-expand-morph" data-open={open ? "true" : "false"} aria-hidden={!open}>
      <div className="ui-expand-morph-inner">{children}</div>
    </div>
  );
}

/** Crossfades state icons cleanly with blur and spring motion. */
export function IconCrossfade({
  active,
  whenActive,
  whenIdle,
  label,
}: {
  active: boolean;
  whenActive: React.ReactNode;
  whenIdle: React.ReactNode;
  label: string;
}): React.ReactElement {
  return (
    <span className="ui-icon-morph" aria-label={label}>
      <span className="ui-icon-morph-layer" data-active={active ? "true" : "false"} aria-hidden={!active}>
        {whenActive}
      </span>
      <span className="ui-icon-morph-layer" data-active={!active ? "true" : "false"} aria-hidden={active}>
        {whenIdle}
      </span>
    </span>
  );
}

/** Scroll container with overscroll containment and gentle rubber-band elasticity. */
export function RubberBandScroll({
  children,
  className = "",
  id,
}: {
  children: React.ReactNode;
  className?: string;
  id?: string;
}): React.ReactElement {
  const [stretchPx, setStretchPx] = useState<number>(0);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    return (): void => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  const handleWheel = (ev: React.WheelEvent<HTMLDivElement>): void => {
    const elem = containerRef.current;
    if (!elem) return;
    const atTop = elem.scrollTop <= 0 && ev.deltaY < 0;
    const atBottom = elem.scrollTop + elem.clientHeight >= elem.scrollHeight - 1 && ev.deltaY > 0;
    if (atTop || atBottom) {
      const clamped = Math.max(-12, Math.min(12, -ev.deltaY * 0.1));
      setStretchPx(clamped);
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
      timerRef.current = window.setTimeout((): void => setStretchPx(0), 140);
    }
  };

  return (
    <div
      id={id}
      ref={containerRef}
      onWheel={handleWheel}
      className={`ui-rubber-scroll ${className}`.trim()}
      data-overscroll="rubber-band"
      style={{ transform: stretchPx === 0 ? undefined : `translateY(${stretchPx}px)` }}
    >
      {children}
    </div>
  );
}
