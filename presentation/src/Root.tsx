import React from 'react';
import { Composition, continueRender, delayRender } from 'remotion';
import { DURATION, SeamlyVideo } from './Video';

// Same fonts as the website (web/index.html); the render waits until they are loaded.
const fontsReady = delayRender('Loading Satoshi + JetBrains Mono');
for (const href of [
  'https://api.fontshare.com/v2/css?f[]=satoshi@400,500,700,900&display=swap',
  'https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@500;600&display=swap',
]) {
  const l = document.createElement('link');
  l.rel = 'stylesheet';
  l.href = href;
  document.head.appendChild(l);
}
Promise.race([
  Promise.all(['900 40px Satoshi', '800 40px Satoshi', '700 40px Satoshi', '500 40px Satoshi', '600 20px "JetBrains Mono"'].map((f) => document.fonts.load(f))),
  new Promise((r) => setTimeout(r, 12000)),
]).then(() => continueRender(fontsReady));

export const Root: React.FC = () => (
  <Composition id="Seamly" component={SeamlyVideo} durationInFrames={DURATION} fps={30} width={1920} height={1080} />
);
