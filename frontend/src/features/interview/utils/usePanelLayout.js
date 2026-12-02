import { useEffect, useState } from 'react';

const STORAGE_KEY = 'helix-interview-panels';
export const MIN_PANEL_WIDTH = 220;
export const MAX_PANEL_WIDTH = 440;
const defaults = { leftWidth: 280, rightWidth: 300, leftCollapsed: false, rightCollapsed: false };

function readLayout() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY));
    return {
      leftWidth: Number.isFinite(saved?.leftWidth) ? Math.min(MAX_PANEL_WIDTH, Math.max(MIN_PANEL_WIDTH, saved.leftWidth)) : defaults.leftWidth,
      rightWidth: Number.isFinite(saved?.rightWidth) ? Math.min(MAX_PANEL_WIDTH, Math.max(MIN_PANEL_WIDTH, saved.rightWidth)) : defaults.rightWidth,
      leftCollapsed: saved?.leftCollapsed === true,
      rightCollapsed: saved?.rightCollapsed === true,
    };
  } catch {
    return defaults;
  }
}

export default function usePanelLayout(expandHistory = false) {
  const [layout, setLayout] = useState(() => {
    const saved = readLayout();
    return expandHistory ? { ...saved, leftCollapsed: false } : saved;
  });

  useEffect(() => {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(layout)); } catch { return; }
  }, [layout]);

  function resize(side, width) {
    setLayout((current) => {
      const other = side === 'left' ? 'right' : 'left';
      const otherWidth = current[`${other}Collapsed`] ? 0 : Math.min(current[`${other}Width`], (window.innerWidth - 396) / 2);
      const maximum = Math.max(MIN_PANEL_WIDTH, Math.min(MAX_PANEL_WIDTH, window.innerWidth - 396 - otherWidth));
      return { ...current, [`${side}Width`]: Math.round(Math.min(maximum, Math.max(MIN_PANEL_WIDTH, width))) };
    });
  }

  function toggle(side) {
    setLayout((current) => ({ ...current, [`${side}Collapsed`]: !current[`${side}Collapsed`] }));
  }

  return { layout, resize, toggle };
}