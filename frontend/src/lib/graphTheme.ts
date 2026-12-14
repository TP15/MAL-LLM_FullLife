// Colours for cytoscape graphs, read from the CSS tokens so graphs follow the theme (D-064).
// Cytoscape ignores the alpha of colour strings, so translucent colours are blended over the card
// colour here and passed as opaque rgb.

type RGB = [number, number, number];

function hslVar(name: string): RGB | null {
  const raw = getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
  const m = raw.match(/^(-?[\d.]+)\s+([\d.]+)%\s+([\d.]+)%$/);
  if (!m) return null;
  const h = Number(m[1]) / 360;
  const s = Number(m[2]) / 100;
  const l = Number(m[3]) / 100;
  if (s === 0) return [l * 255, l * 255, l * 255];
  const q = l < 0.5 ? l * (1 + s) : l + s - l * s;
  const p = 2 * l - q;
  const ch = (t: number) => {
    const x = t < 0 ? t + 1 : t > 1 ? t - 1 : t;
    if (x < 1 / 6) return p + (q - p) * 6 * x;
    if (x < 1 / 2) return q;
    if (x < 2 / 3) return p + (q - p) * (2 / 3 - x) * 6;
    return p;
  };
  return [ch(h + 1 / 3) * 255, ch(h) * 255, ch(h - 1 / 3) * 255];
}

function token(name: string, alpha = 1): string {
  const fg = hslVar(name);
  if (!fg) return "#888";
  const bg = hslVar("card") ?? [0, 0, 0];
  const mix = fg.map((c, i) => Math.round(c * alpha + bg[i] * (1 - alpha)));
  return `rgb(${mix.join(", ")})`;
}

export function graphColors() {
  return {
    text: token("foreground"),
    muted: token("muted-foreground"),
    line: token("muted-foreground", 0.45),
    lineStrong: token("foreground", 0.75),
    node: token("surface-elevated"),
    nodeBorder: token("muted-foreground", 0.7),
    ground: token("card"),
    group: token("muted", 0.5),
    groupBorder: token("border"),
    accent: token("primary"),
    accentSoft: token("primary", 0.18),
    danger: token("error"),
    dangerSoft: token("error", 0.2),
    ok: token("ok"),
  };
}
