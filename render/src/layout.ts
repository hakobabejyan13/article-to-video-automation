// Box sizes per visual type, and the fitted text for each box. Generic: the same
// layout is used for every article; the scenes JSON only fills it.
import {fitText, Fitted} from './fit';
import type {Frame} from './theme';
import type {SceneProps, TextItem} from './types';

export type DataKind = 'big_number' | 'bar_chart' | 'price_cards';
export type Kind = 'title' | 'disclosure' | 'outro' | 'bullets' | 'quote' | DataKind;

export const DATA_KINDS: Kind[] = ['big_number', 'bar_chart', 'price_cards'];

// Data scenes: every label and value fitted to its box. Values use equal-width digits
// so a count-up never grows past the box of the final value.
// `direction` is 'row' in landscape and 'column' (items stacked) in vertical videos.
export type DataLayout =
  | {type: 'big_number'; direction: 'row' | 'column'; colW: number; gap: number; cols: {label: Fitted; value: Fitted}[]}
  | {
      type: 'bar_chart';
      labelW: number;
      valueW: number;
      barMaxW: number;
      rowH: number;
      barH: number;
      gap: number;
      rows: {label: Fitted; value: Fitted; scale: number}[];
    }
  | {
      type: 'price_cards';
      direction: 'row' | 'column';
      cardW: number;
      cardH: number;
      gap: number;
      cards: {label: Fitted; value: Fitted}[];
    };

export type SceneLayout = {
  kind: Kind;
  align: 'center' | 'left';
  headline: Fitted | null;
  quotes: Fitted[];
  subs: Fitted[];
  bullets: Fitted[];
  data: DataLayout | null;
  tag: Fitted | null;
  frame: Frame;
};

const GAP = 28;
const ICON_H = 120; // icon plus its gap

type Box = {width: number; height: number; maxSize: number; weight: number};

const kindOf = (s: SceneProps): Kind => {
  const t = s.visual.type;
  if (t === 'card') {
    return (s.visual.variant as Kind) ?? 'title';
  }
  if (t === 'bullets' || t === 'quote') {
    return t;
  }
  if (t === 'big_number' || t === 'bar_chart' || t === 'price_cards') {
    return t;
  }
  throw new Error(`Scene ${s.id}: unknown visual type "${t}"`);
};

// Data scenes draw their icon left of the headline, which leaves the height for the data.
export const INLINE_ICON = 92;
export const INLINE_ICON_GAP = 32;

// Box sizes were made for a 1640 px wide content area; a narrower frame caps them.
const specFor = (kind: Kind, f: Frame): {headline: Box; sub: Box; quote: Box} => {
  const W = f.contentW;
  const w = (x: number) => Math.min(x, W);
  const box = (width: number, height: number, maxSize: number, weight: number): Box => ({
    width: w(width),
    height,
    maxSize,
    weight,
  });
  switch (kind) {
    case 'title':
      return {headline: box(1500, 340, 120, 700), sub: box(1400, 170, 56, 400), quote: box(1400, 300, 72, 600)};
    case 'outro':
      return {headline: box(1500, 340, 112, 700), sub: box(1400, 170, 56, 400), quote: box(1400, 300, 72, 600)};
    case 'disclosure':
      // The panel draws 80 px of padding on each side.
      return {
        headline: box(Math.min(1360, W - 160), 200, 88, 700),
        sub: box(Math.min(1360, W - 160), 250, 64, 400),
        quote: box(Math.min(1360, W - 160), 250, 64, 600),
      };
    case 'bullets':
      return {headline: box(W, 200, 88, 700), sub: box(W, 110, 46, 400), quote: box(W, 200, 60, 600)};
    case 'quote':
      return {headline: box(1500, 160, 72, 700), sub: box(1400, 120, 46, 400), quote: box(1500, 440, 84, 600)};
    default:
      return {
        headline: box(W - INLINE_ICON - INLINE_ICON_GAP, 180, 84, 700),
        sub: box(W, 100, 46, 400),
        quote: box(W, 200, 60, 600),
      };
  }
};

export const layoutScene = (s: SceneProps, minFontPx: number, frame: Frame): SceneLayout => {
  const kind = kindOf(s);
  const spec = specFor(kind, frame);
  const BULLET_W = frame.contentW - 110; // room for the number badge
  const TAG: Box = {width: frame.contentW, height: 80, maxSize: 30, weight: 500};
  const fit = (t: TextItem | string, box: Box, label: string, minSize = minFontPx) =>
    fitText({text: typeof t === 'string' ? t : t.text, ...box, minSize, sceneId: s.id, label});
  const of = (role: string) => s.onScreen.filter((t) => t.role === role);

  const heads = of('headline');
  // A second headline is drawn as a sub line rather than dropped.
  const headline = heads.length ? fit(heads[0], spec.headline, 'headline') : null;
  const subs = [...heads.slice(1), ...of('sub')].map((t, i) => fit(t, spec.sub, `sub line ${i + 1}`));
  const quotes = of('quote').map((t, i) => fit(t, spec.quote, `quote ${i + 1}`));

  const isData = DATA_KINDS.includes(kind);
  const used =
    (s.visual.icon && !isData ? ICON_H : 0) +
    (headline ? spec.headline.height + GAP : 0) +
    subs.length * (spec.sub.height + GAP) +
    quotes.length * (spec.quote.height + GAP);
  const rest = Math.max(0, frame.contentH - used);

  const bulletTexts = of('bullet');
  const bulletH = bulletTexts.length ? (rest - GAP * (bulletTexts.length - 1)) / bulletTexts.length : 0;
  const bullets = bulletTexts.map((t, i) =>
    fit(t, {width: BULLET_W, height: Math.min(bulletH, 200), maxSize: 60, weight: 500}, `bullet ${i + 1}`),
  );

  const data = isData ? layoutData(s, kind as DataKind, rest, minFontPx, frame) : null;

  const tag = s.sourceTag ? fit(s.sourceTag, TAG, 'source tag', Math.min(minFontPx, 24)) : null;

  return {
    kind,
    align: kind === 'bullets' || isData ? 'left' : 'center',
    headline,
    quotes,
    subs,
    bullets,
    data,
    tag,
    frame,
  };
};

const layoutData = (s: SceneProps, kind: DataKind, rest: number, minFontPx: number, frame: Frame): DataLayout => {
  const W = frame.contentW;
  const direction = frame.vertical ? 'column' : 'row';
  const items = s.visual.items ?? [];
  const n = items.length;
  if (n === 0) {
    throw new Error(`Scene ${s.id}: a ${kind} scene has no items`);
  }
  const fit = (text: string, box: Box, label: string, tabular = false) =>
    fitText({text, ...box, minSize: minFontPx, sceneId: s.id, label, tabular});

  if (kind === 'bar_chart') {
    const scale = s.visual.scale ?? [];
    if (scale.length !== n || scale.some((x) => !(x >= 0 && x <= 1))) {
      throw new Error(`Scene ${s.id}: the bar lengths are missing or wrong in the props; run --from render`);
    }
    const gap = 12;
    // 460 + 320 of 1640 px in landscape; the same shares of a narrower frame.
    const labelW = Math.round((W * 460) / 1640);
    const valueW = Math.round((W * 320) / 1640);
    const rowH = Math.min(frame.vertical ? 150 : 112, (rest - gap * (n - 1)) / n);
    const barMaxW = W - labelW - 36 - 24 - valueW;
    return {
      type: 'bar_chart',
      labelW,
      valueW,
      barMaxW,
      rowH,
      barH: Math.max(18, Math.min(64, Math.round(rowH * 0.6))),
      gap,
      rows: items.map((it, i) => ({
        label: fit(it.label, {width: labelW, height: rowH, maxSize: 46, weight: 500}, `bar ${i + 1} label`),
        value: fit(it.value, {width: valueW, height: rowH, maxSize: 52, weight: 700}, `bar ${i + 1} value`, true),
        scale: scale[i],
      })),
    };
  }

  if (kind === 'price_cards') {
    const gap = frame.vertical ? 28 : 40;
    const cardW = frame.vertical ? W : Math.min(620, Math.floor((W - gap * (n - 1)) / n));
    const cardH = frame.vertical ? Math.min(320, Math.floor((rest - gap * (n - 1)) / n)) : Math.min(420, rest);
    const inner = cardW - 2 * 44;
    const labelH = 120;
    return {
      type: 'price_cards',
      direction,
      cardW,
      cardH,
      gap,
      cards: items.map((it, i) => ({
        label: fit(it.label, {width: inner, height: labelH, maxSize: 44, weight: 600}, `card ${i + 1} label`),
        value: fit(it.value, {width: inner, height: cardH - 88 - labelH - 24, maxSize: 96, weight: 700}, `card ${i + 1} value`, true),
      })),
    };
  }

  const gap = frame.vertical ? 48 : 72;
  const colW = frame.vertical ? W : Math.floor((W - gap * (n - 1)) / n);
  const each = frame.vertical ? Math.floor((rest - gap * (n - 1)) / n) : rest; // height for one item
  const valueH = Math.min(260, Math.floor(each * 0.58));
  const labelH = Math.min(160, each - valueH - 20);
  return {
    type: 'big_number',
    direction,
    colW,
    gap,
    cols: items.map((it, i) => ({
      value: fit(it.value, {width: colW, height: valueH, maxSize: 200, weight: 700}, `number ${i + 1} value`, true),
      label: fit(it.label, {width: colW, height: labelH, maxSize: 52, weight: 500}, `number ${i + 1} label`),
    })),
  };
};
