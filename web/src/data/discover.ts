// Mock data for the discover pages. Deliberately no prices/budgets: cards show fit, reach and placement type.

export type Niche = 'muzica' | 'tech' | 'lifestyle' | 'food';
export type Platform = 'Instagram' | 'TikTok' | 'YouTube';
export type Zone = 'RO' | 'DACH' | 'UK' | 'EU';
export type Placement = 'Produs pe suprafață' | 'Logo pe haine' | 'Panou / vitrină' | 'Produs în mână';

export const NICHES: { id: Niche; label: string }[] = [
  { id: 'muzica', label: 'Muzică & Festivaluri' },
  { id: 'tech', label: 'Tech & Audio' },
  { id: 'lifestyle', label: 'Lifestyle & Beauty' },
  { id: 'food', label: 'Food & Travel' },
];
export const PLATFORMS: Platform[] = ['Instagram', 'TikTok', 'YouTube'];
export const ZONES: Zone[] = ['RO', 'DACH', 'UK', 'EU'];
export const PLACEMENTS: Placement[] = ['Produs pe suprafață', 'Logo pe haine', 'Panou / vitrină', 'Produs în mână'];

export const nicheLabel = (n: Niche) => NICHES.find(x => x.id === n)?.label ?? n;

export interface BrandCampaign {
  id: string;
  brand: string;
  initials: string;
  gradient: string;
  title: string;
  description: string;
  niche: Niche;
  zones: Zone[];
  platforms: Platform[];
  placement: Placement;
  match: number; // % fit with the logged-in creator's audience
  audience: string; // target reach
  audienceValue: number;
  deadline: string; // ISO date
  aiReady: boolean;
}

export const BRAND_CAMPAIGNS: BrandCampaign[] = [
  { id: 'beach-please', brand: 'Beach, Please! Festival', initials: 'BP', gradient: 'linear-gradient(135deg,#e7239c,#ff8a00)', title: 'Festival Pass & Backstage', description: 'Brățara și logo-ul Beach, Please! inserate în clipurile tale din culise și de pe plajă, fără refilmare.', niche: 'muzica', zones: ['RO', 'EU'], platforms: ['Instagram', 'TikTok'], placement: 'Logo pe haine', match: 94, audience: '250K', audienceValue: 250, deadline: '2027-07-09', aiReady: true },
  { id: 'selly', brand: 'Selly', initials: 'SE', gradient: 'linear-gradient(135deg,#ffd200,#e7239c)', title: 'Beach, Please! Vlog Crew', description: 'Merch-ul Selly x Beach, Please! pe tine în vlogurile din culise și de pe plajă, urmărit cadru cu cadru.', niche: 'muzica', zones: ['RO'], platforms: ['YouTube', 'TikTok'], placement: 'Logo pe haine', match: 92, audience: '500K', audienceValue: 500, deadline: '2027-07-20', aiReady: true },
  { id: 'aerosound', brand: 'AeroSound Audio', initials: 'AS', gradient: 'linear-gradient(135deg,#23e76e,#0ea5e9)', title: 'Creator Launch Review', description: 'Căștile noise-cancelling apar pe biroul tău în review-urile deja filmate.', niche: 'tech', zones: ['RO', 'DACH'], platforms: ['TikTok', 'YouTube'], placement: 'Produs pe suprafață', match: 89, audience: '180K', audienceValue: 180, deadline: '2027-07-02', aiReady: true },
  { id: 'glowbotanica', brand: 'GlowBotanica Lab', initials: 'GB', gradient: 'linear-gradient(135deg,#f59e0b,#e7239c)', title: 'Morning Glow Series', description: 'Serul apare pe raftul din baie în rutinele de dimineață, în lumina naturală a clipului.', niche: 'lifestyle', zones: ['RO', 'UK'], platforms: ['Instagram'], placement: 'Produs pe suprafață', match: 81, audience: '90K', audienceValue: 90, deadline: '2027-06-18', aiReady: true },
  { id: 'global-records', brand: 'Global Records', initials: 'GR', gradient: 'linear-gradient(135deg,#8e2de2,#4a00e0)', title: 'Artist Backstage', description: 'Logo-ul Global Records pe haine și pe panourile din fundal în clipurile de concert și de studio.', niche: 'muzica', zones: ['RO', 'EU'], platforms: ['TikTok', 'Instagram'], placement: 'Panou / vitrină', match: 77, audience: '420K', audienceValue: 420, deadline: '2027-08-14', aiReady: true },
  { id: 'vidra-productions', brand: 'Vidra Productions', initials: 'VP', gradient: 'linear-gradient(135deg,#00c6ff,#0072ff)', title: 'Aftermovie Storyteller', description: 'Identitatea Vidra Productions pe ecranele de scenă în cadrele tale de la concerte și din aftermovie.', niche: 'muzica', zones: ['RO', 'EU'], platforms: ['YouTube', 'Instagram'], placement: 'Panou / vitrină', match: 72, audience: '130K', audienceValue: 130, deadline: '2027-09-05', aiReady: false },
  { id: 'bistrobox', brand: 'BistroBox Urban', initials: 'BB', gradient: 'linear-gradient(135deg,#ff512f,#dd2476)', title: '15-Min Tasting Drop', description: 'Cutia de degustare pe masa din bucătărie, cu ocluzie corectă când treci prin cadru.', niche: 'food', zones: ['RO', 'UK'], platforms: ['TikTok'], placement: 'Produs pe suprafață', match: 68, audience: '75K', audienceValue: 75, deadline: '2027-07-10', aiReady: true },
  { id: 'nordwear', brand: 'Nordwear Studio', initials: 'NW', gradient: 'linear-gradient(135deg,#23e76e,#e7239c)', title: 'Streetwear Drop', description: 'Logo-ul brodat pe hanorac în vlogurile urbane, urmărit cadru cu cadru.', niche: 'lifestyle', zones: ['DACH', 'UK'], platforms: ['YouTube', 'Instagram'], placement: 'Logo pe haine', match: 85, audience: '210K', audienceValue: 210, deadline: '2027-06-30', aiReady: true },
  { id: 'pixelforge', brand: 'PixelForge Gaming', initials: 'PF', gradient: 'linear-gradient(135deg,#6366f1,#23e76e)', title: 'Setup Showcase', description: 'Mouse-ul și mousepad-ul apar pe setup-ul tău în clipurile de gameplay și tech.', niche: 'tech', zones: ['EU', 'UK'], platforms: ['YouTube', 'TikTok'], placement: 'Produs pe suprafață', match: 91, audience: '300K', audienceValue: 300, deadline: '2027-08-01', aiReady: true },
];

export type Tier = 'nano' | 'micro' | 'mid';
export const TIERS: { id: Tier; label: string }[] = [
  { id: 'nano', label: 'Nano (1K–15K)' },
  { id: 'micro', label: 'Micro (15K–75K)' },
  { id: 'mid', label: 'Mid-tier (75K+)' },
];

export interface Creator {
  id: string;
  name: string;
  handle: string;
  initials: string;
  gradient: string;
  city: string;
  zone: Zone;
  niche: Niche;
  tier: Tier;
  followers: string;
  followersValue: number; // thousands
  engagement: number; // %
  match: number;
  bio: string;
  platforms: Platform[];
  placements: Placement[]; // surfaces that show up often in their videos
  aiPlacements: number;
}

export const CREATORS: Creator[] = [
  { id: 'stefan', name: 'Ștefan Munteanu', handle: '@stefan.tech', initials: 'ȘM', gradient: 'linear-gradient(135deg,#e7239c,#23e76e)', city: 'București', zone: 'RO', niche: 'tech', tier: 'micro', followers: '42K', followersValue: 42, engagement: 7.9, match: 93, bio: 'Review-uri audio și gadget, conținut de festival cu filmare dinamică.', platforms: ['Instagram', 'TikTok'], placements: ['Produs pe suprafață', 'Produs în mână'], aiPlacements: 14 },
  { id: 'lukas', name: 'Lukas Weber', handle: '@lukas.beats', initials: 'LW', gradient: 'linear-gradient(135deg,#8e2de2,#e7239c)', city: 'Berlin', zone: 'DACH', niche: 'muzica', tier: 'micro', followers: '58K', followersValue: 58, engagement: 8.4, match: 88, bio: 'Clubbing, sunet și turnee de muzică electronică în spațiul DACH.', platforms: ['TikTok', 'Instagram'], placements: ['Panou / vitrină', 'Logo pe haine'], aiPlacements: 9 },
  { id: 'elena', name: 'Elena Varga', handle: '@elena.glow', initials: 'EV', gradient: 'linear-gradient(135deg,#f59e0b,#e7239c)', city: 'Cluj-Napoca', zone: 'RO', niche: 'lifestyle', tier: 'micro', followers: '31K', followersValue: 31, engagement: 6.8, match: 84, bio: 'Rutine skincare în lumină naturală și povești autentice de lifestyle.', platforms: ['Instagram'], placements: ['Produs pe suprafață'], aiPlacements: 11 },
  { id: 'maya', name: 'Maya Patel', handle: '@maya.eats', initials: 'MP', gradient: 'linear-gradient(135deg,#ff512f,#dd2476)', city: 'Londra', zone: 'UK', niche: 'food', tier: 'mid', followers: '94K', followersValue: 94, engagement: 5.4, match: 79, bio: 'Street food, produse artizanale și ghiduri urbane prin Marea Britanie.', platforms: ['TikTok', 'YouTube'], placements: ['Produs pe suprafață', 'Produs în mână'], aiPlacements: 6 },
  { id: 'darius', name: 'Darius Pop', handle: '@darius.stage', initials: 'DP', gradient: 'linear-gradient(135deg,#00c6ff,#23e76e)', city: 'Timișoara', zone: 'EU', niche: 'muzica', tier: 'nano', followers: '11K', followersValue: 11, engagement: 9.2, match: 90, bio: 'Comunitate strânsă în jurul concertelor, roadtrip-urilor și muzicii live.', platforms: ['Instagram'], placements: ['Logo pe haine', 'Panou / vitrină'], aiPlacements: 4 },
  { id: 'klara', name: 'Klara Novak', handle: '@klara.setup', initials: 'KN', gradient: 'linear-gradient(135deg,#6366f1,#0ea5e9)', city: 'Praga', zone: 'EU', niche: 'tech', tier: 'mid', followers: '82K', followersValue: 82, engagement: 6.3, match: 86, bio: 'Setup-uri audio-vizuale, workflow creativ și teste de echipamente.', platforms: ['YouTube', 'Instagram'], placements: ['Produs pe suprafață'], aiPlacements: 17 },
  { id: 'ioana', name: 'Ioana Radu', handle: '@ioana.moves', initials: 'IR', gradient: 'linear-gradient(135deg,#23e76e,#f59e0b)', city: 'Iași', zone: 'RO', niche: 'lifestyle', tier: 'nano', followers: '14K', followersValue: 14, engagement: 8.8, match: 82, bio: 'Fitness acasă, vloguri de weekend și haine sport purtate zilnic.', platforms: ['TikTok', 'Instagram'], placements: ['Logo pe haine', 'Produs în mână'], aiPlacements: 3 },
  { id: 'tom', name: 'Tom Fischer', handle: '@tom.roams', initials: 'TF', gradient: 'linear-gradient(135deg,#0072ff,#e7239c)', city: 'Viena', zone: 'DACH', niche: 'food', tier: 'micro', followers: '47K', followersValue: 47, engagement: 5.9, match: 74, bio: 'Cafenele, piețe locale și city-break-uri filmate din mână.', platforms: ['YouTube', 'TikTok'], placements: ['Panou / vitrină', 'Produs pe suprafață'], aiPlacements: 8 },
];

export const formatDeadline = (iso: string) =>
  new Date(iso).toLocaleDateString('ro-RO', { day: '2-digit', month: 'short' });
