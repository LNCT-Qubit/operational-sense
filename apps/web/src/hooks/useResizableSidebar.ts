import { useCallback, useEffect, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from 'react';

const STORAGE_KEY = 'opsense_sidebar_width';
const DEFAULT_WIDTH = 264;
const MIN_WIDTH = 215;
const MAX_WIDTH = 440;

function clampWidth(value: number): number {
  return Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, Math.round(value)));
}

function readStoredWidth(): number {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_WIDTH;
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? clampWidth(parsed) : DEFAULT_WIDTH;
  } catch {
    return DEFAULT_WIDTH;
  }
}

export function useResizableSidebar() {
  const [sidebarWidth, setSidebarWidth] = useState<number>(readStoredWidth);
  const [resizing, setResizing] = useState(false);

  const commitWidth = useCallback((next: number) => {
    const clamped = clampWidth(next);
    setSidebarWidth(clamped);
    try {
      window.localStorage.setItem(STORAGE_KEY, String(clamped));
    } catch {
      // Ignore storage failures
    }
  }, []);

  useEffect(() => {
    if (!resizing) return;
    const prevUserSelect = document.body.style.userSelect;
    document.body.style.userSelect = 'none';

    const onMove = (e: globalThis.PointerEvent) => {
      commitWidth(e.clientX);
    };
    const onUp = () => setResizing(false);

    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
    return () => {
      document.body.style.userSelect = prevUserSelect;
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
    };
  }, [resizing, commitWidth]);

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    setResizing(true);
  };

  const onDoubleClick = () => commitWidth(DEFAULT_WIDTH);

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'ArrowLeft') {
      e.preventDefault();
      commitWidth(sidebarWidth - 16);
    } else if (e.key === 'ArrowRight') {
      e.preventDefault();
      commitWidth(sidebarWidth + 16);
    } else if (e.key === 'Home') {
      e.preventDefault();
      commitWidth(DEFAULT_WIDTH);
    }
  };

  return {
    sidebarWidth,
    resizing,
    shellStyle: { '--sidebar-width': `${sidebarWidth}px` } as CSSProperties,
    resizerProps: {
      role: 'separator' as const,
      'aria-orientation': 'vertical' as const,
      'aria-label': 'Resize navigation sidebar',
      'aria-valuemin': MIN_WIDTH,
      'aria-valuemax': MAX_WIDTH,
      'aria-valuenow': sidebarWidth,
      tabIndex: 0,
      title: 'Drag to resize sidebar (double-click to reset)',
      onPointerDown,
      onDoubleClick,
      onKeyDown,
    },
  };
}
