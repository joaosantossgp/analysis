import { useState, useEffect, useRef } from "react";

import { whenBridgeReady } from "@/lib/bridge/adapter";
import { StateBanner } from "@/components/feedback/StateBanner";
import { useWorkspaceStatus } from "@/lib/api/updateBase";
import { useLocalDatabaseState } from "@/lib/api/localDatabase";
import { EmptyDatabaseHero } from "@/components/home/EmptyDatabaseHero";
import { HomeEmptyState } from "@/components/home/HomeEmptyState";
import { HomeHeader } from "@/components/home/HomeHeader";
import { showsHomeHero } from "@/lib/localDatabase/runStatus";
import { LocalDatabaseNotice } from "@/components/home/LocalDatabaseNotice";

// Configurable Workspace imports
import { WORKSPACE_REGISTRY } from "@/components/home/WorkspaceRegistry";
import { WorkspaceConfigPanel } from "@/components/home/WorkspaceConfigPanel";

const STORAGE_IDS_KEY = "cvm:home:workspace:items:v4";
const STORAGE_CONFIG_KEY = "cvm:home:workspace:config:v4";

export interface LayoutItem {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  isMinimized: boolean;
  isCompact: boolean;
}

// ─── Grid Math Helpers ────────────────────────────────────────────────────────

export function resolveLayout(items: LayoutItem[], movingItemId?: string): LayoutItem[] {
  // Sort items: the item currently being moved/resized gets highest priority
  const sorted = [...items].sort((a, b) => {
    if (a.id === movingItemId) return -1;
    if (b.id === movingItemId) return 1;
    if (a.y !== b.y) return a.y - b.y;
    return a.x - b.x;
  });

  const resolved: LayoutItem[] = [];

  for (const item of sorted) {
    let currentY = item.y;
    let currentX = item.x;
    
    // Clamp width constraints
    let w = item.w;
    if (w > 3) w = 3;
    if (w < 1) w = 1;

    // Clamp height constraints
    let h = item.h;
    if (h < 2) h = 2; // minimum height is 2 rows for expanded state
    if (h > 6) h = 6; // safety maximum height

    // Ensure it fits within the 3-column boundary
    if (currentX + w > 3) {
      currentX = 3 - w;
      if (currentX < 0) {
        currentX = 0;
        w = 3;
      }
    }

    // Keep shifting down until there are no 2D overlaps
    let iterations = 0;
    while (iterations < 100) {
      iterations++;
      let hasOverlap = false;
      const height = Math.max(1, item.isMinimized ? 1 : h);

      for (const other of resolved) {
        const otherHeight = Math.max(1, other.isMinimized ? 1 : other.h);
        // Check overlap intersection
        const overlapX = currentX < other.x + other.w && currentX + w > other.x;
        const overlapY = currentY < other.y + otherHeight && currentY + height > other.y;

        if (overlapX && overlapY) {
          hasOverlap = true;
          currentY = other.y + otherHeight; // push down below the blocking widget
          break;
        }
      }

      if (!hasOverlap) {
        break;
      }
    }

    resolved.push({
      ...item,
      x: currentX,
      y: currentY,
      w,
      h,
    });
  }

  return resolved;
}

function findFirstEmptySlot(items: LayoutItem[], w: number, h: number): { x: number; y: number } {
  let y = 0;
  while (y < 500) {
    for (let x = 0; x <= 3 - w; x++) {
      let fits = true;
      for (const other of items) {
        const otherHeight = Math.max(1, other.isMinimized ? 1 : other.h);
        const overlapX = x < other.x + other.w && x + w > other.x;
        const overlapY = y < other.y + otherHeight && y + h > other.y;
        if (overlapX && overlapY) {
          fits = false;
          break;
        }
      }
      if (fits) {
        return { x, y };
      }
    }
    y++;
  }
  return { x: 0, y: 0 };
}

export function parseLayoutItems(saved: string | null): LayoutItem[] {
  if (!saved) return [];
  try {
    const parsed = JSON.parse(saved);
    if (!Array.isArray(parsed)) return [];
    
    const validItems: LayoutItem[] = [];
    for (const item of parsed) {
      if (!item || typeof item !== "object") continue;
      const { id, x, y, w, h, isMinimized, isCompact } = item;
      
      // Ignore unknown/unregistered widget IDs
      if (typeof id !== "string" || !WORKSPACE_REGISTRY[id]) {
        continue;
      }
      
      // Parse coordinates and sizes safely
      const parsedX = typeof x === "number" && !Number.isNaN(x) ? x : 0;
      const parsedY = typeof y === "number" && !Number.isNaN(y) ? y : 0;
      const parsedW = typeof w === "number" && !Number.isNaN(w) ? w : 1;
      const parsedH = typeof h === "number" && !Number.isNaN(h) ? h : 2;
      
      // Clamp coordinates and sizes
      const clampedW = Math.min(3, Math.max(1, parsedW));
      const clampedH = Math.min(6, Math.max(2, parsedH));
      const clampedX = Math.min(3 - clampedW, Math.max(0, parsedX));
      const clampedY = Math.max(0, parsedY);
      
      validItems.push({
        id,
        x: clampedX,
        y: clampedY,
        w: clampedW,
        h: clampedH,
        isMinimized: typeof isMinimized === "boolean" ? isMinimized : false,
        isCompact: typeof isCompact === "boolean" ? isCompact : false,
      });
    }
    return resolveLayout(validItems);
  } catch (e) {
    console.error("Failed to parse layout items", e);
    return [];
  }
}

export function parseCardConfigs(saved: string | null): Record<string, any> {
  const defaults = {
    watchlist: { companyIds: [], metric: "mg_ebit" },
    "priority-queue": { universeId: "" },
    "market-price": { cdCvm: 0, ticker: "", companyName: "" },
  };
  if (!saved) return defaults;
  try {
    const parsed = JSON.parse(saved);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      return {
        ...defaults,
        ...parsed,
      };
    }
    return defaults;
  } catch (e) {
    console.error("Failed to parse card configs", e);
    return defaults;
  }
}

/** Rows the grid lays out: up to the last widget, plus spare rows to drop onto while editing. */
export function gridRowCount(items: LayoutItem[], isEditMode: boolean): number {
  const lastRow = items.reduce((max, c) => Math.max(max, c.y + (c.isMinimized ? 1 : c.h)), 0);
  return isEditMode ? Math.max(12, lastRow + 4) : lastRow;
}

export const RECOMMENDED_LAYOUT: LayoutItem[] = [
  { id: "watchlist", x: 0, y: 0, w: 2, h: 2, isMinimized: false, isCompact: false },
  { id: "market-price", x: 2, y: 0, w: 1, h: 2, isMinimized: false, isCompact: false },
];


/** A saved Home value, read for the first render so a saved layout never mounts the empty state. */
function readSaved(key: string): string | null {
  try {
    return globalThis.localStorage?.getItem(key) ?? null;
  } catch (e) {
    console.error("Failed to load workspace layout", e);
    return null;
  }
}

export function HomePage() {
  const [bridgeReady, setBridgeReady] = useState(false);
  const [activeCards, setActiveCards] = useState<LayoutItem[]>(() => parseLayoutItems(readSaved(STORAGE_IDS_KEY)));
  const [cardConfigs, setCardConfigs] = useState<Record<string, any>>(() => parseCardConfigs(readSaved(STORAGE_CONFIG_KEY)));
  const [isConfigOpen, setIsConfigOpen] = useState(false);
  const [isEditMode, setIsEditMode] = useState(false);
  const [focusedCardId, setFocusedCardId] = useState<string | null>(null);
  const [showClearConfirm, setShowClearConfirm] = useState(false);
  const [windowWidth, setWindowWidth] = useState(typeof window !== "undefined" ? window.innerWidth : 1024);

  useEffect(() => {
    const handleResize = () => setWindowWidth(window.innerWidth);
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, []);

  const isSmallScreen = windowWidth < 768;

  // Dragging states
  const [activeDragId, setActiveDragId] = useState<string | null>(null);
  const [dragCurrentPos, setDragCurrentPos] = useState({ x: 0, y: 0 });
  const [dragStartSize, setDragStartSize] = useState({ w: 0, h: 0 });
  const [dragSnapPreview, setDragSnapPreview] = useState<{ x: number; y: number } | null>(null);

  const gridRef = useRef<HTMLDivElement>(null);

  // Keep track of active window listeners to avoid leaks if unmounted during interaction
  const activeListenersRef = useRef<{
    mousemove?: (e: MouseEvent) => void;
    mouseup?: (e: MouseEvent) => void;
  }>({});

  const cleanupListeners = () => {
    if (activeListenersRef.current.mousemove) {
      window.removeEventListener("mousemove", activeListenersRef.current.mousemove);
      activeListenersRef.current.mousemove = undefined;
    }
    if (activeListenersRef.current.mouseup) {
      window.removeEventListener("mouseup", activeListenersRef.current.mouseup);
      activeListenersRef.current.mouseup = undefined;
    }
  };

  // 1. Wait for the bridge; the saved layout and configuration are already in state
  useEffect(() => {
    let cancelled = false;
    whenBridgeReady().then(() => {
      if (!cancelled) setBridgeReady(true);
    });

    return () => {
      cancelled = true;
      cleanupListeners();
    };
  }, []);

  // 2. Persist configurations to localStorage
  useEffect(() => {
    if (bridgeReady) {
      try {
        localStorage.setItem(STORAGE_IDS_KEY, JSON.stringify(activeCards));
      } catch (e) {
        console.error("Failed to save layout items", e);
      }
    }
  }, [activeCards, bridgeReady]);

  useEffect(() => {
    if (bridgeReady) {
      try {
        localStorage.setItem(STORAGE_CONFIG_KEY, JSON.stringify(cardConfigs));
      } catch (e) {
        console.error("Failed to save card configs", e);
      }
    }
  }, [cardConfigs, bridgeReady]);

  // 3. Status checks and diagnostics summary using the shared status hook
  const { health, browserReason } = useWorkspaceStatus(bridgeReady);
  const localDatabase = useLocalDatabaseState();
  const databaseEmpty = showsHomeHero(localDatabase.data);

  // 4. Toggle Card Visibility (places in the first available gap)
  const handleToggleCard = (id: string) => {
    setActiveCards((prev) => {
      const exists = prev.some((x) => x.id === id);
      if (exists) {
        return prev.filter((x) => x.id !== id);
      } else {
        const cardDef = WORKSPACE_REGISTRY[id];
        const defaultW = cardDef.defaultSize === "large" ? 3 : cardDef.defaultSize === "medium" ? 2 : 1;
        const defaultH = cardDef.defaultSize === "large" ? 3 : 2;
        const { x, y } = findFirstEmptySlot(prev, defaultW, defaultH);
        
        const newItem: LayoutItem = {
          id,
          x,
          y,
          w: defaultW,
          h: defaultH,
          isMinimized: false,
          isCompact: false,
        };
        return resolveLayout([...prev, newItem], id);
      }
    });
  };

  // 5. Toggle Compact/Minimized states
  const handleToggleProperty = (id: string, property: "isCompact" | "isMinimized") => {
    setActiveCards((prev) => {
      const updated = prev.map((item) =>
        item.id === id ? { ...item, [property]: !item[property] } : item
      );
      return resolveLayout(updated, id);
    });
  };

  // 6. Update individual card configs
  const handleUpdateConfig = (cardId: string, newConfig: any) => {
    setCardConfigs((prev) => ({
      ...prev,
      [cardId]: newConfig,
    }));
  };

  // 7. Reset Workspace Layout
  const handleClearLayoutOnly = () => {
    setActiveCards([]);
    setShowClearConfirm(false);
  };

  const handleClearLayoutAndConfigs = () => {
    setActiveCards([]);
    setCardConfigs({
      watchlist: { companyIds: [], metric: "mg_ebit" },
      "priority-queue": { universeId: "" },
      "market-price": { cdCvm: 0, ticker: "", companyName: "" },
    });
    setShowClearConfirm(false);
  };

  // 8. Custom Mouse-based drag-and-drop repositioning
  const handleDragHeaderMouseDown = (
    mouseDownEvent: React.MouseEvent,
    id: string
  ) => {
    if (!isEditMode || isSmallScreen) return;

    const target = mouseDownEvent.target as HTMLElement;
    
    // Only allow dragging if clicking on the card's header/drag area
    const header = target.closest("header");
    if (!header) return;

    // Abort if the user clicked on a control button, link, or input inside the header
    if (
      target.closest("button") ||
      target.closest("a") ||
      target.closest("input") ||
      target.closest("select")
    ) {
      return;
    }

    mouseDownEvent.preventDefault();
    document.body.style.cursor = "grabbing";

    const gridEl = gridRef.current;
    if (!gridEl) return;

    const cardEl = mouseDownEvent.currentTarget.closest(".group\\/card");
    if (!cardEl) return;

    const rect = cardEl.getBoundingClientRect();
    const gridRect = gridEl.getBoundingClientRect();

    // Mouse offsets relative to the top-left of the card itself
    const offsetX = mouseDownEvent.clientX - rect.left;
    const offsetY = mouseDownEvent.clientY - rect.top;

    setActiveDragId(id);
    setDragStartSize({ w: rect.width, h: rect.height });
    
    // Initial absolute coordinates relative to the grid container
    const initialPosX = rect.left - gridRect.left;
    const initialPosY = rect.top - gridRect.top;
    setDragCurrentPos({ x: initialPosX, y: initialPosY });

    const targetItem = activeCards.find((c) => c.id === id);
    if (targetItem) {
      setDragSnapPreview({ x: targetItem.x, y: targetItem.y });
    }

    cleanupListeners();

    const handleMouseMove = (moveEvent: MouseEvent) => {
      const gEl = gridRef.current;
      if (!gEl) return;

      const gRect = gEl.getBoundingClientRect();
      
      // Compute raw mouse positions relative to container
      const currentX = moveEvent.clientX - gRect.left - offsetX;
      const currentY = moveEvent.clientY - gRect.top - offsetY;

      setDragCurrentPos({ x: currentX, y: currentY });

      // Snapping math: 3 columns, 136px vertical increments (120px height + 16px gap)
      const colWidth = gRect.width / 3;
      const rowHeight = 136;

      const item = activeCards.find((c) => c.id === id);
      if (!item) return;

      const snapX = Math.min(3 - item.w, Math.max(0, Math.round(currentX / colWidth)));
      const snapY = Math.max(0, Math.round(currentY / rowHeight));

      setDragSnapPreview({ x: snapX, y: snapY });
    };

    const handleMouseUp = (upEvent: MouseEvent) => {
      cleanupListeners();
      document.body.style.cursor = "";

      const gEl = gridRef.current;
      if (!gEl) {
        setActiveDragId(null);
        setDragSnapPreview(null);
        return;
      }

      const gRect = gEl.getBoundingClientRect();
      const finalX = upEvent.clientX - gRect.left - offsetX;
      const finalY = upEvent.clientY - gRect.top - offsetY;

      const colWidth = gRect.width / 3;
      const rowHeight = 136;

      const item = activeCards.find((c) => c.id === id);
      if (item) {
        const snapX = Math.min(3 - item.w, Math.max(0, Math.round(finalX / colWidth)));
        const snapY = Math.max(0, Math.round(finalY / rowHeight));

        setActiveCards((prev) => {
          const updated = prev.map((c) =>
            c.id === id ? { ...c, x: snapX, y: snapY } : c
          );
          return resolveLayout(updated, id);
        });
      }

      setActiveDragId(null);
      setDragSnapPreview(null);
    };

    activeListenersRef.current.mousemove = handleMouseMove;
    activeListenersRef.current.mouseup = handleMouseUp;

    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
  };

  // 10. Resize handlers (Width: snaps to 3 column segments. Height: snaps to 120px row increments)
  const handleResizeWidthMouseDown = (
    mouseDownEvent: React.MouseEvent,
    id: string,
    currentColSpan: number
  ) => {
    mouseDownEvent.stopPropagation();
    mouseDownEvent.preventDefault();
    document.body.style.cursor = "col-resize";

    const startX = mouseDownEvent.clientX;
    const gEl = gridRef.current;
    const gridColWidth = gEl ? gEl.getBoundingClientRect().width / 3 : 320;

    cleanupListeners();

    const handleMouseMove = (moveEvent: MouseEvent) => {
      const deltaX = moveEvent.clientX - startX;
      const step = Math.round(deltaX / gridColWidth);
      let nextColSpan = currentColSpan + step;
      if (nextColSpan < 1) nextColSpan = 1;
      if (nextColSpan > 3) nextColSpan = 3;

      if (nextColSpan !== currentColSpan) {
        setActiveCards((prev) => {
          const updated = prev.map((item) =>
            item.id === id ? { ...item, w: nextColSpan } : item
          );
          return resolveLayout(updated, id);
        });
      }
    };

    const handleMouseUp = () => {
      cleanupListeners();
      document.body.style.cursor = "";
    };

    activeListenersRef.current.mousemove = handleMouseMove;
    activeListenersRef.current.mouseup = handleMouseUp;

    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
  };

  const handleResizeHeightMouseDown = (
    mouseDownEvent: React.MouseEvent,
    id: string,
    currentRowSpan: number
  ) => {
    mouseDownEvent.stopPropagation();
    mouseDownEvent.preventDefault();
    document.body.style.cursor = "row-resize";

    const startY = mouseDownEvent.clientY;
    const gridRowHeight = 136; // 120px height + 16px gap

    cleanupListeners();

    const handleMouseMove = (moveEvent: MouseEvent) => {
      const deltaY = moveEvent.clientY - startY;
      const step = Math.round(deltaY / gridRowHeight);
      let nextRowSpan = currentRowSpan + step;
      if (nextRowSpan < 2) nextRowSpan = 2; // minimum height
      if (nextRowSpan > 6) nextRowSpan = 6; // maximum height

      if (nextRowSpan !== currentRowSpan) {
        setActiveCards((prev) => {
          const updated = prev.map((item) =>
            item.id === id ? { ...item, h: nextRowSpan } : item
          );
          return resolveLayout(updated, id);
        });
      }
    };

    const handleMouseUp = () => {
      cleanupListeners();
      document.body.style.cursor = "";
    };

    activeListenersRef.current.mousemove = handleMouseMove;
    activeListenersRef.current.mouseup = handleMouseUp;

    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
  };

  const activeCardIds = activeCards.map((c) => c.id);
  const hasWidgets = activeCards.length > 0;
  const numGridRows = gridRowCount(activeCards, isEditMode);
  const completeness = health && !databaseEmpty ? `${health.pct.toFixed(1)}%` : "—";
  const gaps = health && !databaseEmpty ? String(health.missing_cells) : "—";
  // With no widgets, the download hero leads on an empty database; otherwise the empty state fills the screen.
  const showEmptyState = !hasWidgets && !databaseEmpty;
  const openWidgets = () => setIsConfigOpen(true);
  const loadRecommended = () => setActiveCards(resolveLayout(RECOMMENDED_LAYOUT));

  return (
    <section className="flex min-h-full flex-col gap-4">
      {browserReason ? (
        <StateBanner variant="browser-only" message={browserReason} />
      ) : null}

      {showEmptyState ? null : (
        <HomeHeader
          completeness={completeness}
          gaps={gaps}
          hasWidgets={hasWidgets}
          isEditMode={isEditMode}
          onAddWidget={openWidgets}
          onToggleEdit={() => setIsEditMode(!isEditMode)}
          onReset={() => setShowClearConfirm(true)}
        />
      )}

      <LocalDatabaseNotice />

      {databaseEmpty ? (
        <EmptyDatabaseHero
          onLoadRecommended={loadRecommended}
          onChooseWidgets={() => {
            setIsConfigOpen(true);
            setIsEditMode(true);
          }}
        />
      ) : null}

      {showEmptyState ? (
        <HomeEmptyState
          completeness={completeness}
          gaps={gaps}
          onAddWidget={openWidgets}
          onLoadRecommended={loadRecommended}
        />
      ) : null}

      {/* Main Grid Area */}
      {!hasWidgets ? null : (
        <div
          ref={gridRef}
          className="relative w-full"
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(3, minmax(0, 1fr))",
            gridAutoRows: "120px",
            gap: "16px",
            minHeight: `${numGridRows * 120 + (numGridRows - 1) * 16}px`,
          }}
        >
          {/* 10.1 Background grid cells grid layout (Only in Edit Mode) */}
          {isEditMode && (
            <div
              className="absolute inset-0 grid grid-cols-3 gap-4 pointer-events-none"
              style={{ gridAutoRows: "120px" }}
            >
              {Array.from({ length: numGridRows }).map((_, y) =>
                [0, 1, 2].map((x) => (
                  <div
                    key={`${x}-${y}`}
                    className="border border-dashed border-zinc-800/10 rounded"
                  />
                ))
              )}
            </div>
          )}

          {/* 10.2 Snap indicator zone (Dashed border where card will land) */}
          {activeDragId && dragSnapPreview && (
            (() => {
              const item = activeCards.find((c) => c.id === activeDragId);
              if (!item) return null;
              return (
                <div
                  className="absolute border-2 border-dashed border-orange-500/40 bg-orange-500/5 rounded transition-all duration-75 z-sticky"
                  style={{
                    gridColumnStart: dragSnapPreview.x + 1,
                    gridColumnEnd: dragSnapPreview.x + 1 + item.w,
                    gridRowStart: dragSnapPreview.y + 1,
                    gridRowEnd: dragSnapPreview.y + 1 + (item.isMinimized ? 1 : item.h),
                  }}
                />
              );
            })()
          )}

          {/* 10.3 Workspace Widgets */}
          {activeCards.map((item) => {
            const cardDef = WORKSPACE_REGISTRY[item.id];
            if (!cardDef) return null;

            const CardComponent = cardDef.component;
            const config = cardConfigs[item.id];
            const isDragging = activeDragId === item.id;

            const headerControls = (
              <div className="flex items-center gap-1.5 font-mono text-3xs text-zinc-500">
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    handleToggleProperty(item.id, "isCompact");
                  }}
                  className={`rounded border px-1 py-0.5 transition-colors ${
                    item.isCompact
                      ? "border-orange-500 bg-orange-500/10 text-orange-400"
                      : "border-zinc-850 bg-zinc-900 hover:text-zinc-350"
                  }`}
                  title="Toggle Compact Style"
                >
                  ☰
                </button>
                {!item.isMinimized && (
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      setFocusedCardId(item.id);
                    }}
                    className="rounded border border-zinc-850 bg-zinc-900 px-1 py-0.5 hover:text-orange-400 transition-colors"
                    title="Maximize Focus Mode"
                  >
                    ↗
                  </button>
                )}
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    handleToggleProperty(item.id, "isMinimized");
                  }}
                  className="rounded border border-zinc-850 bg-zinc-900 px-1 py-0.5 hover:text-zinc-355 transition-colors"
                  title={item.isMinimized ? "Restore widget" : "Minimize widget"}
                >
                  {item.isMinimized ? "⛶" : "_"}
                </button>
              </div>
            );

            // Absolute styling when actively dragging
            const dragStyle: React.CSSProperties = isDragging
              ? {
                  position: "absolute",
                  left: dragCurrentPos.x,
                  top: dragCurrentPos.y,
                  width: dragStartSize.w,
                  height: dragStartSize.h,
                  zIndex: 1000,
                  pointerEvents: "none",
                  opacity: 0.8,
                  boxShadow: "var(--shadow-overlay)",
                }
              : isSmallScreen
                ? {
                    gridColumn: "span 3",
                    height: item.isMinimized ? "40px" : `${(item.isMinimized ? 1 : item.h) * 120 + ((item.isMinimized ? 1 : item.h) - 1) * 16}px`,
                  }
                : {
                    gridColumnStart: item.x + 1,
                    gridColumnEnd: item.x + 1 + item.w,
                    gridRowStart: item.y + 1,
                    gridRowEnd: item.y + 1 + (item.isMinimized ? 1 : item.h),
                  };

            return (
              <div
                key={item.id}
                data-card-id={item.id}
                onMouseDown={(e) => handleDragHeaderMouseDown(e, item.id)}
                onDoubleClick={(e) => {
                  const target = e.target as HTMLElement;
                  if (target.closest("header") && !target.closest("button") && !target.closest("a") && !target.closest("input") && !target.closest("select")) {
                    setFocusedCardId(item.id);
                  }
                }}
                className={`relative group/card transition-all flex flex-col ${
                  isDragging ? "" : isEditMode ? "[&_header]:cursor-grab" : ""
                } ${isEditMode && !isDragging ? "border border-zinc-800/15 bg-zinc-950/20" : ""}`}
                style={dragStyle}
              >


                <CardComponent
                  config={config}
                  onConfigure={(newCfg) => handleUpdateConfig(item.id, newCfg)}
                  onRemove={() => handleToggleCard(item.id)}
                  isCompact={item.isCompact}
                  isMinimized={item.isMinimized}
                  headerControls={headerControls}
                />

                {/* 2D Resize handles (Visible only in Edit Mode) */}
                {isEditMode && !isDragging && !isSmallScreen && (
                  <>
                    {/* Width Resize Handle (Right border) */}
                    <div
                      draggable={false}
                      onDragStart={(e) => {
                        e.preventDefault();
                        e.stopPropagation();
                      }}
                      onMouseDown={(e) => handleResizeWidthMouseDown(e, item.id, item.w)}
                      className="resize-handle absolute right-0 top-0 bottom-0 w-1.5 hover:w-2.5 bg-transparent hover:bg-orange-500/25 cursor-col-resize z-sticky transition-all rounded-r"
                      title="Drag right edge to resize width"
                    />

                    {/* Height Resize Handle (Bottom border, only if not minimized) */}
                    {!item.isMinimized && (
                      <div
                        draggable={false}
                        onDragStart={(e) => {
                          e.preventDefault();
                          e.stopPropagation();
                        }}
                        onMouseDown={(e) => handleResizeHeightMouseDown(e, item.id, item.h)}
                        className="resize-handle absolute bottom-0 left-0 right-0 h-1.5 hover:h-2.5 bg-transparent hover:bg-orange-500/25 cursor-row-resize z-sticky transition-all rounded-b"
                        title="Drag bottom edge to resize height"
                      />
                    )}
                  </>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* 10.4 Maximized Focus Mode Overlay Modal */}
      {focusedCardId && (
        (() => {
          const item = activeCards.find((c) => c.id === focusedCardId);
          if (!item) return null;
          const cardDef = WORKSPACE_REGISTRY[item.id];
          if (!cardDef) return null;
          const CardComponent = cardDef.component;
          const config = cardConfigs[item.id];

          const focusHeaderControls = (
            <div className="flex items-center gap-1.5 font-mono text-3xs text-zinc-550">
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  handleToggleProperty(item.id, "isCompact");
                }}
                className={`rounded border px-1 py-0.5 transition-colors ${
                  item.isCompact
                    ? "border-orange-500 bg-orange-500/10 text-orange-400"
                    : "border-zinc-850 bg-zinc-900 hover:text-zinc-350"
                }`}
                title="Toggle Compact Style"
              >
                ☰
              </button>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  setFocusedCardId(null);
                }}
                className="rounded border border-zinc-850 bg-zinc-900 px-1.5 py-0.5 text-orange-400 hover:text-orange-300 hover:border-zinc-700 transition-colors"
                title="Exit Focus Mode"
              >
                ↙
              </button>
            </div>
          );

          return (
            <div
              className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/80 backdrop-blur-sm p-4 md:p-12 font-mono"
              onClick={() => setFocusedCardId(null)}
            >
              <div
                className="w-full max-w-5xl h-full max-h-[85vh] bg-zinc-950 border border-zinc-850 rounded-lg shadow-2xl flex flex-col p-2 overflow-hidden"
                onClick={(e) => e.stopPropagation()}
                onDoubleClick={(e) => {
                  const target = e.target as HTMLElement;
                  if (target.closest("header") && !target.closest("button") && !target.closest("a") && !target.closest("input") && !target.closest("select")) {
                    setFocusedCardId(null);
                  }
                }}
              >
                <CardComponent
                  config={config}
                  onConfigure={(newCfg) => handleUpdateConfig(item.id, newCfg)}
                  onRemove={() => {
                    handleToggleCard(item.id);
                    setFocusedCardId(null);
                  }}
                  isCompact={item.isCompact}
                  isMinimized={false}
                  isFocused={true}
                  headerControls={focusHeaderControls}
                />
              </div>
            </div>
          );
        })()
      )}

      {/* Slide-out Config drawer */}
      <WorkspaceConfigPanel
        isOpen={isConfigOpen}
        onClose={() => setIsConfigOpen(false)}
        activeCardIds={activeCardIds}
        onToggleCard={handleToggleCard}
      />

      {showClearConfirm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/80 backdrop-blur-sm p-4 font-mono">
          <div className="w-full max-w-md bg-zinc-950 border border-zinc-850 rounded-lg shadow-2xl p-5 space-y-4">
            <h3 className="text-sm font-semibold uppercase tracking-wider text-zinc-100 border-b border-zinc-900 pb-2">
              ⚠️ Confirm Clear Workspace
            </h3>
            <p className="text-2xs text-zinc-400 leading-relaxed">
              Choose what configurations you would like to reset:
            </p>
            <div className="space-y-2 border-y border-zinc-900 py-3 text-3xs text-zinc-550">
              <div>
                <strong className="text-zinc-300">Clear Layout Only</strong>: Wipes layout coordinates (returning to setup card). Keeps favorite watchlist companies, ticker selections, and universe settings intact.
              </div>
              <div>
                <strong className="text-zinc-300">Clear Layout & Configs</strong>: Full reset. Wipes layout coordinates AND deletes all watchlist selections, active tickers, and filters.
              </div>
            </div>
            <div className="flex flex-col gap-2 pt-2">
              <button
                onClick={handleClearLayoutOnly}
                className="w-full text-center rounded border border-zinc-800 hover:border-zinc-700 bg-zinc-900 hover:text-white text-zinc-300 text-2xs py-2 font-semibold transition-colors uppercase tracking-wide cursor-pointer"
              >
                Clear Layout Only
              </button>
              <button
                onClick={handleClearLayoutAndConfigs}
                className="w-full text-center rounded bg-red-950 border border-red-900/40 hover:bg-red-900 hover:text-white text-red-450 text-2xs py-2 font-semibold transition-colors uppercase tracking-wide cursor-pointer"
              >
                Clear Layout & Configs
              </button>
              <button
                onClick={() => setShowClearConfirm(false)}
                className="w-full text-center rounded border border-zinc-850 hover:border-zinc-800 bg-zinc-950 text-zinc-500 text-2xs py-2 font-semibold transition-colors uppercase tracking-wide cursor-pointer mt-1"
              >
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
