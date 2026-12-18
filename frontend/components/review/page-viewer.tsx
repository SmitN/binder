"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ImageOff, Loader2, Maximize2, MapPinOff, RotateCw, ZoomIn, ZoomOut } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { type Rect } from "@/lib/format";
import { usePageImage } from "@/lib/hooks";
import { cn } from "@/lib/utils";

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];

function ToolButton({ label, kbd, onClick, children }: { label: string; kbd?: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button variant="ghost" size="icon-sm" aria-label={label} onClick={onClick}>
          {children}
        </Button>
      </TooltipTrigger>
      <TooltipContent>
        {label}
        {kbd && <span className="ml-2 opacity-70">{kbd}</span>}
      </TooltipContent>
    </Tooltip>
  );
}

export interface ViewerControls {
  zoomIn: () => void;
  zoomOut: () => void;
  fit: () => void;
  rotate: () => void;
}

/**
 * One page image with zoom / fit-width / rotate (view-only) and an optional
 * highlight of the selected field's bbox_norm region.
 */
export function PageViewer({
  pageIds,
  pageIndex,
  onPageIndex,
  highlight,
  locationUnavailable = false,
  controlsRef,
}: {
  pageIds: string[];
  pageIndex: number;
  onPageIndex: (i: number) => void;
  highlight: Rect | null;
  /** The selected field has no usable bbox, so nothing can be highlighted. */
  locationUnavailable?: boolean;
  controlsRef?: React.MutableRefObject<ViewerControls | null>;
}) {
  const pageId = pageIds[pageIndex];
  const { url, error } = usePageImage(pageId);
  const [natural, setNatural] = useState<{ w: number; h: number } | null>(null);
  const [zoom, setZoom] = useState<number | "fit">("fit");
  const [rotation, setRotation] = useState(0);
  const scrollRef = useRef<HTMLDivElement>(null);
  const [box, setBox] = useState({ w: 0, h: 0 });
  const highlightRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setBox({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    setBox({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    setNatural(null);
  }, [pageId]);

  const rotated = rotation % 180 !== 0;
  const pad = 32;
  // Width of the (unrotated) image in CSS px.
  let imgW = 0;
  if (natural) {
    if (zoom === "fit") {
      const avail = Math.max(box.w - pad, 100);
      imgW = rotated ? avail * (natural.w / natural.h) : avail;
    } else {
      imgW = natural.w * zoom * 0.5; // 200-DPI renders: 1x ≈ 100 DPI on screen
    }
  }
  const imgH = natural ? imgW * (natural.h / natural.w) : 0;
  const outerW = rotated ? imgH : imgW;
  const outerH = rotated ? imgW : imgH;

  // Keep the highlighted region in view.
  useEffect(() => {
    if (highlight && highlightRef.current) {
      highlightRef.current.scrollIntoView({ block: "center", inline: "center", behavior: "smooth" });
    }
  }, [highlight, url, imgW, rotation]);

  const currentZoom = zoom === "fit" ? (natural ? imgW / (natural.w * 0.5) : 1) : zoom;
  const controls: ViewerControls = {
    zoomIn: () => setZoom(ZOOMS.find((z) => z > currentZoom + 0.01) ?? ZOOMS[ZOOMS.length - 1]),
    zoomOut: () => setZoom([...ZOOMS].reverse().find((z) => z < currentZoom - 0.01) ?? ZOOMS[0]),
    fit: () => setZoom("fit"),
    rotate: () => setRotation((r) => (r + 90) % 360),
  };
  if (controlsRef) controlsRef.current = controls;

  return (
    <div className="flex h-full min-h-0">
      {pageIds.length > 1 && (
        <Thumbnails pageIds={pageIds} active={pageIndex} onSelect={onPageIndex} />
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex h-10 shrink-0 items-center gap-1 border-b bg-card px-2">
          <ToolButton label="Zoom out" kbd="-" onClick={controls.zoomOut}>
            <ZoomOut aria-hidden />
          </ToolButton>
          <span className="tabular w-12 text-center text-xs text-muted-foreground" aria-live="polite">
            {Math.round(currentZoom * 100)}%
          </span>
          <ToolButton label="Zoom in" kbd="+" onClick={controls.zoomIn}>
            <ZoomIn aria-hidden />
          </ToolButton>
          <Button
            variant={zoom === "fit" ? "secondary" : "ghost"}
            size="sm"
            className="h-7"
            onClick={controls.fit}
            aria-pressed={zoom === "fit"}
          >
            <Maximize2 aria-hidden /> Fit width
          </Button>
          <ToolButton label="Rotate view 90°" kbd="r" onClick={controls.rotate}>
            <RotateCw aria-hidden />
          </ToolButton>
          {locationUnavailable && (
            <span
              className="ml-2 inline-flex items-center gap-1 truncate rounded-md border bg-muted px-2 py-0.5 text-xs text-muted-foreground"
              role="status"
            >
              <MapPinOff className="h-3.5 w-3.5 shrink-0" aria-hidden />
              Location not available for this field
            </span>
          )}
          <span className="ml-auto shrink-0 pr-1 text-xs text-muted-foreground">
            Page <span className="tabular">{pageIndex + 1}</span> of <span className="tabular">{pageIds.length}</span>
          </span>
        </div>
        <div ref={scrollRef} className="relative min-h-0 flex-1 overflow-auto bg-slate-200/70">
          {error ? (
            <div className="flex h-full flex-col items-center justify-center gap-2 text-sm text-muted-foreground">
              <ImageOff className="h-6 w-6" aria-hidden />
              {error.status === 404 ? "Page image not found." : "Couldn't load the page image."}
            </div>
          ) : (
            <div className="flex min-h-full min-w-full items-start justify-center p-4" style={{ width: outerW ? outerW + pad : undefined }}>
              {!url && (
                <div className="flex h-64 items-center justify-center text-sm text-muted-foreground">
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden /> Loading page…
                </div>
              )}
              {url && (
                <div className="relative shrink-0" style={{ width: outerW || undefined, height: outerH || undefined }}>
                  <div
                    className="absolute left-1/2 top-1/2 bg-white shadow-md"
                    style={{
                      width: imgW || undefined,
                      height: imgH || undefined,
                      transform: `translate(-50%, -50%) rotate(${rotation}deg)`,
                    }}
                  >
                    {/* eslint-disable-next-line @next/next/no-img-element -- blob: object URL, next/image can't help */}
                    <img
                      src={url}
                      alt={`Page ${pageIndex + 1} of the document`}
                      className={cn("block h-full w-full select-none", !natural && "invisible")}
                      draggable={false}
                      onLoad={(e) => setNatural({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
                    />
                    {highlight && natural && (
                      <div
                        ref={highlightRef}
                        aria-hidden
                        className="pointer-events-none absolute rounded-sm border-2 border-primary bg-primary/15 ring-4 ring-primary/20"
                        style={{
                          left: `${highlight.x * 100}%`,
                          top: `${highlight.y * 100}%`,
                          width: `${highlight.w * 100}%`,
                          height: `${highlight.h * 100}%`,
                        }}
                      />
                    )}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function Thumbnails({ pageIds, active, onSelect }: { pageIds: string[]; active: number; onSelect: (i: number) => void }) {
  return (
    <nav aria-label="Pages" className="w-24 shrink-0 space-y-2 overflow-y-auto border-r bg-card p-2">
      {pageIds.map((id, i) => (
        <Thumb key={id} pageId={id} index={i} active={i === active} onClick={() => onSelect(i)} />
      ))}
    </nav>
  );
}

function Thumb({ pageId, index, active, onClick }: { pageId: string; index: number; active: boolean; onClick: () => void }) {
  const { url } = usePageImage(pageId);
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={active ? "page" : undefined}
      aria-label={`Page ${index + 1}`}
      className={cn(
        "block w-full overflow-hidden rounded border-2 bg-white transition-colors",
        active ? "border-primary" : "border-transparent hover:border-input",
      )}
    >
      {url ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={url} alt="" className="block w-full" />
      ) : (
        <div className="aspect-[8.5/11] w-full animate-pulse bg-muted" />
      )}
      <span className="tabular block bg-card py-0.5 text-center text-[11px] text-muted-foreground">{index + 1}</span>
    </button>
  );
}
