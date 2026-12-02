import { useEffect, useRef } from 'react';
import { MAX_PANEL_WIDTH, MIN_PANEL_WIDTH } from '../utils/usePanelLayout';

export default function PanelResizeHandle({ side, width, onResize }) {
  const drag = useRef(null);

  useEffect(() => () => {
    if (drag.current) document.body.style.userSelect = drag.current.previousUserSelect;
  }, []);

  function stopDrag(event) {
    if (!drag.current || drag.current.pointerId !== event.pointerId) return;
    document.body.style.userSelect = drag.current.previousUserSelect;
    drag.current = null;
  }

  return <div className={`iv2-resize-handle iv2-resize-${side}`} role="separator" tabIndex={0}
    aria-label={`Resize ${side === 'left' ? 'interview history' : 'interview information'} panel`}
    aria-orientation="vertical" aria-valuemin={MIN_PANEL_WIDTH} aria-valuemax={MAX_PANEL_WIDTH} aria-valuenow={width}
    onPointerDown={(event) => {
      if (event.button !== 0) return;
      event.currentTarget.setPointerCapture(event.pointerId);
      const panel = event.currentTarget.parentElement.querySelector(side === 'left' ? '.iv2-sidebar' : ':scope > .iv2-info-panel');
      drag.current = { pointerId: event.pointerId, startX: event.clientX, width: panel?.getBoundingClientRect().width ?? width, previousUserSelect: document.body.style.userSelect };
      document.body.style.userSelect = 'none';
      event.preventDefault();
    }}
    onPointerMove={(event) => {
      if (!drag.current || drag.current.pointerId !== event.pointerId) return;
      onResize(side, drag.current.width + (event.clientX - drag.current.startX) * (side === 'left' ? 1 : -1));
    }}
    onPointerUp={stopDrag} onPointerCancel={stopDrag} onLostPointerCapture={stopDrag}
    onKeyDown={(event) => {
      if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight' && event.key !== 'Home' && event.key !== 'End') return;
      event.preventDefault();
      const direction = event.key === 'ArrowRight' ? 1 : -1;
      onResize(side, event.key === 'Home' ? MIN_PANEL_WIDTH : event.key === 'End' ? MAX_PANEL_WIDTH : width + direction * (side === 'left' ? 10 : -10));
    }} />;
}