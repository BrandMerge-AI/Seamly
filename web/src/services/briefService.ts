import { AgentMessage, MaterialsDrawerState } from '../types/agent';

/** The fields Seamly needs to place a sponsor product into an already-filmed creator video. */
export interface PlacementBrief {
  product: string | null;
  surface: string | null;
  safety: string | null;
  audience: string | null;
  timing: string | null;
  isFestival: boolean;
  /** Product + surface are the minimum the Studio needs; the rest get safe defaults. */
  ready: boolean;
  missing: Array<'product' | 'surface' | 'safety' | 'audience' | 'timing'>;
  /** One-paragraph Romanian request, prefilled into /studio. */
  text: string;
}

// Phrase-level patterns: each match is the slot value itself, not the whole sentence.
// (?<!\p{L}) instead of \b because JS \b is ASCII-only and never fires before ă/î/ș.
const NOUN = String.raw`[\p{L}\d][\p{L}\d-]*`;
const PRODUCT_RE = new RegExp(
  String.raw`(?<!\p{L})(sticl[ăa]|doz[ăa]|cutie|can[ăa]|pahar|ambalaj|pachet|logo|produs|băutur[ăa]|telefon|laptop|parfum|cremă|snack|baton|brățar[ăa]|merch)\p{L}*(?:\s+(?:de|cu)\s+${NOUN})?`,
  'iu'
);
const SURFACE_WORDS = String.raw`(?:pervaz|mas[ăa]|masa|birou|raft|perete|scen[ăa]|fundal|bucătări|blat|noptier|canapea|tricou|hanorac|șapc|mân[ăa]|mâna|ecran|banner|steag|ușă|frigider|dulap|podea)\p{L}*`;
const SURFACE_RE = new RegExp(
  String.raw`(?<!\p{L})(?:(?:pe|lângă|în|la|sub|deasupra)\s+(?:${NOUN}\s+)?)?${SURFACE_WORDS}(?:\s+(?:din|de|al|a)\s+${NOUN}|\s+\p{L}+(?:ului|ei|lor))?`,
  'iu'
);
const SAFETY_RE = /(?<!\p{L})(?:fără|evit\p{L}*|nu vreau|nu apar\p{L}*|exclude\p{L}*)\s+[^,.;!?\n]+/iu;
const AUDIENCE_RE =
  /(?<!\p{L})(?:(?:public|audien\p{L}*|target)\s*:?\s*[^,.;!?\n]+|\d{2}\s*[-–]\s*\d{2}\s*(?:de\s+)?ani|gen ?z|adolescen\p{L}*|studen\p{L}*)/iu;
const TIMING_RE =
  /(\d{1,2}:\d{2}(?:\s*[-–]\s*\d{1,2}:\d{2})?|(?<!\p{L})(?:primele|ultimele)\s+\d+\s+secunde|(?<!\p{L})(?:la\s+)?(?:începutul|finalul|intro|outro)(?:\s+clipului)?|(?<!\p{L})(?:tot\s+clipul|toat[ăa]\s+durata))/iu;

function lowerFirst(s: string): string {
  return s.charAt(0).toLowerCase() + s.slice(1);
}

function find(text: string, re: RegExp): string | null {
  return re.exec(text)?.[0].trim() ?? null;
}

export function extractPlacementBrief(
  messages: AgentMessage[],
  materials: MaterialsDrawerState
): PlacementBrief {
  const userText = messages
    .filter((m) => m.sender === 'user')
    .map((m) => m.content)
    .join('\n');
  const item = materials.physicalItems[0];
  const product = item ? item.name.trim() : find(userText, PRODUCT_RE);
  const surface = find(userText, SURFACE_RE) ?? (item?.notes?.trim() || null);
  const safety = find(userText, SAFETY_RE);
  const audience = find(userText, AUDIENCE_RE);
  const marker = materials.timeMarkers[0];
  const timing = marker ? [marker.label, marker.notes].filter(Boolean).join(' — ') : find(userText, TIMING_RE);
  const isFestival = /festival|beach,?\s*please/i.test(userText);

  const missing = (
    [
      ['product', product],
      ['surface', surface],
      ['safety', safety],
      ['audience', audience],
      ['timing', timing],
    ] as const
  )
    .filter(([, v]) => !v)
    .map(([k]) => k);

  const ready = Boolean(product && surface);
  const style = materials.lookPreferences.visualStyle.trim();

  const parts = [
    `Plasare de produs în videoclipul deja filmat al creatorului: ${product ? lowerFirst(product) : 'produsul sponsorului'}${
      surface ? `, ${lowerFirst(surface)}` : ''
    }`,
    `Moment în video: ${timing ? lowerFirst(timing) : 'cadrele în care suprafața e vizibilă clar'}`,
    audience ? `Public: ${lowerFirst(audience)}` : null,
    `Brand safety: ${safety ? lowerFirst(safety) : 'audit standard (fără conținut sensibil în cadru)'}`,
    style ? `Stil vizual: ${style}` : null,
    'Produsul rămâne fix pe suprafață, cu lumină, umbre și ocluzie corecte',
  ].filter(Boolean);

  return {
    product,
    surface,
    safety,
    audience,
    timing,
    isFestival,
    ready,
    missing,
    text: `${parts.join('. ')}.`,
  };
}
