import React from 'react';
import { AbsoluteFill, Audio, interpolate, staticFile } from 'remotion';
import { linearTiming, TransitionSeries, type TransitionPresentation } from '@remotion/transitions';
import { fade } from '@remotion/transitions/fade';
import { slide } from '@remotion/transitions/slide';
import { wipe } from '@remotion/transitions/wipe';
import { Agent, Campaigns, Intro, Magic, Mission, Outro, Platform, Problem, Scop, Studio } from './scenes';

const T = 15; // transition length in frames
export const SCENES: [React.FC, number][] = [
  [Intro, 150], [Mission, 210], [Problem, 180], [Magic, 420], [Platform, 180],
  [Studio, 330], [Agent, 240], [Campaigns, 270], [Scop, 540], [Outro, 210],
];
const TRANSITIONS = [fade(), slide({ direction: 'from-right' }), fade(), wipe({ direction: 'from-bottom' }), slide({ direction: 'from-right' }), slide({ direction: 'from-left' }), fade(), wipe({ direction: 'from-left' }), fade()] as TransitionPresentation<Record<string, unknown>>[];
export const DURATION = SCENES.reduce((s, [, d]) => s + d, 0) - T * (SCENES.length - 1);

// Song offset so its drop (47.75 s) hits the before/after sweep (Magic scene + 30 frames = 17.5 s into the video).
const MUSIC_START = Math.round(30.25 * 30);

export const SeamlyVideo: React.FC = () => (
  <AbsoluteFill>
  <Audio
    src={staticFile('music.mp3')}
    trimBefore={MUSIC_START}
    volume={(f) => interpolate(f, [0, 20, DURATION - 75, DURATION - 5], [0, 0.9, 0.9, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })}
  />
  <TransitionSeries>
    {SCENES.map(([Scene, d], i) => (
      <React.Fragment key={i}>
        <TransitionSeries.Sequence durationInFrames={d}><Scene /></TransitionSeries.Sequence>
        {i < TRANSITIONS.length && <TransitionSeries.Transition presentation={TRANSITIONS[i]} timing={linearTiming({ durationInFrames: T })} />}
      </React.Fragment>
    ))}
  </TransitionSeries>
  </AbsoluteFill>
);
