import '@fontsource/inter/400.css';
import '@fontsource/inter/500.css';
import '@fontsource/inter/600.css';
import '@fontsource/inter/700.css';
import React, {useEffect, useMemo, useState} from 'react';
import {AbsoluteFill, Html5Audio, Sequence, cancelRender, continueRender, delayRender, staticFile} from 'remotion';
import {layoutScene} from './layout';
import {SceneView} from './scenes/SceneView';
import {COLORS, FONT, frameOf, type Frame} from './theme';
import type {VideoProps} from './types';

// One burned-in caption: white text on a dark band, centred above the bottom edge.
const CaptionView: React.FC<{text: string; frame: Frame}> = ({text, frame}) => (
  <AbsoluteFill style={{justifyContent: 'flex-end', alignItems: 'center', paddingBottom: frame.captionBottom}}>
    <div
      style={{
        maxWidth: frame.contentW,
        padding: '10px 26px',
        borderRadius: 14,
        background: 'rgba(11, 18, 32, 0.78)',
        color: COLORS.text,
        fontSize: frame.captionSize,
        fontWeight: 600,
        lineHeight: 1.25,
        textAlign: 'center',
      }}
      data-testid="caption"
    >
      {text}
    </div>
  </AbsoluteFill>
);

const WEIGHTS = [400, 500, 600, 700];

export const Main: React.FC<VideoProps> = (props) => {
  const [handle] = useState(() => delayRender('Loading the Inter font'));
  const [ready, setReady] = useState(false);
  const sample = useMemo(
    () => [...props.scenes.flatMap((s) => [...s.onScreen.map((t) => t.text), s.sourceTag ?? '',
      ...(s.visual.items ?? []).flatMap((i) => [i.label, i.value])]),
      ...(props.captions ?? []).map((c) => c.text)].join(' ') || 'Aa',
    [props.scenes, props.captions],
  );
  const captions = props.captions ?? [];
  const frame = useMemo(
    () => frameOf(props.width, props.height, captions.length > 0),
    [props.width, props.height, captions.length],
  );

  useEffect(() => {
    Promise.all(WEIGHTS.map((w) => document.fonts.load(`${w} 40px ${FONT}`, sample)))
      .then(() => {
        setReady(true);
        continueRender(handle);
      })
      .catch((err) => cancelRender(err));
  }, [handle, sample]);

  // Lay out every scene once, before any frame is drawn: a text that cannot fit
  // fails the whole render at once, naming its scene.
  const layouts = useMemo(() => {
    if (!ready) {
      return null;
    }
    try {
      return props.scenes.map((s) => layoutScene(s, props.minFontPx, frame));
    } catch (err) {
      cancelRender(err);
      return null;
    }
  }, [ready, props.scenes, props.minFontPx, frame]);

  return (
    <AbsoluteFill style={{background: `linear-gradient(135deg, ${COLORS.bgFrom}, ${COLORS.bgTo})`, fontFamily: FONT}}>
      {layouts
        ? props.scenes.map((scene, i) => (
            <Sequence key={scene.id} from={scene.from} durationInFrames={scene.durationInFrames} name={`Scene ${scene.id}`}>
              <SceneView scene={scene} layout={layouts[i]} />
              {scene.audio ? <Html5Audio src={staticFile(scene.audio)} /> : null}
            </Sequence>
          ))
        : null}
      {layouts
        ? captions.map((c, i) => (
            <Sequence key={`c${i}`} from={c.from} durationInFrames={c.durationInFrames} name={`Caption ${i + 1}`}>
              <CaptionView text={c.text} frame={frame} />
            </Sequence>
          ))
        : null}
    </AbsoluteFill>
  );
};
