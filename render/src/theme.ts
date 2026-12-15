// Look of every video. Generic: nothing here belongs to one article.
export const FONT = 'Inter';
export const COLORS = {
  bgFrom: '#0B1220',
  bgTo: '#16233F',
  text: '#F8FAFC',
  sub: '#CBD5E1',
  muted: '#94A3B8',
  accent: '#5EEAD4',
  panel: 'rgba(148, 163, 184, 0.10)',
  panelBorder: 'rgba(94, 234, 212, 0.45)',
};
export const LINE_HEIGHT = 1.2;

// The frame every scene is laid out in, from the video size. Landscape keeps the
// original 1920x1080 measures; vertical (1080x1920) gets narrower margins and leaves
// room at the bottom for the captions and the phone apps' own buttons.
export type Frame = {
  width: number;
  height: number;
  vertical: boolean;
  marginX: number;
  contentW: number; // width available for text
  contentH: number; // height available between the top and bottom padding
  padTop: number;
  padBottom: number;
  tagBottom: number; // the source tag's distance from the bottom edge
  captionBottom: number; // the burned-in captions' distance from the bottom edge
  captionSize: number;
};

export const frameOf = (width: number, height: number, captions = false): Frame => {
  const vertical = height > width;
  const marginX = vertical ? 80 : 140;
  const padTop = vertical ? 200 : 110;
  const tagBottom = vertical ? 300 : 64;
  const captionBottom = vertical ? 400 : 150;
  const captionSize = vertical ? 52 : 44;
  // Room under the content for the tag, and for two caption lines when they are on.
  const padBottom = captions ? captionBottom + Math.round(captionSize * 2.6) + 20 : tagBottom + 106;
  return {
    width,
    height,
    vertical,
    marginX,
    contentW: width - 2 * marginX,
    contentH: height - padTop - padBottom - 40,
    padTop,
    padBottom,
    tagBottom,
    captionBottom,
    captionSize,
  };
};
export const FADE_FRAMES = 8;
