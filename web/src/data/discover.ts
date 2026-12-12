// Mock campaign data for the brands page (creators and companies come from the platform API, see platform.ts). Deliberately no prices/budgets: cards show fit, reach and placement type.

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
  { id: 'oppo', brand: 'OPPO', initials: 'OP', gradient: 'linear-gradient(135deg,#23e76e,#0ea5e9)', title: 'Festival Camera Review', description: 'Telefonul OPPO pe biroul sau rucsacul tău în review-urile și vlogurile de festival deja filmate.', niche: 'tech', zones: ['RO', 'EU'], platforms: ['TikTok', 'YouTube'], placement: 'Produs pe suprafață', match: 89, audience: '180K', audienceValue: 180, deadline: '2027-07-02', aiReady: true },
  { id: 'essence', brand: 'Essence', initials: 'ES', gradient: 'linear-gradient(135deg,#f59e0b,#e7239c)', title: 'Festival Glow Routine', description: 'Produsele Essence pe raftul din baie sau din cort în rutinele de pregătire pentru festival, în lumina naturală a clipului.', niche: 'lifestyle', zones: ['RO', 'EU'], platforms: ['Instagram', 'TikTok'], placement: 'Produs pe suprafață', match: 81, audience: '90K', audienceValue: 90, deadline: '2027-06-18', aiReady: true },
  { id: 'global-records', brand: 'Global Records', initials: 'GR', gradient: 'linear-gradient(135deg,#8e2de2,#4a00e0)', title: 'Artist Backstage', description: 'Logo-ul Global Records pe haine și pe panourile din fundal în clipurile de concert și de studio.', niche: 'muzica', zones: ['RO', 'EU'], platforms: ['TikTok', 'Instagram'], placement: 'Panou / vitrină', match: 77, audience: '420K', audienceValue: 420, deadline: '2027-08-14', aiReady: true },
  { id: 'vidra-productions', brand: 'Vidra Productions', initials: 'VP', gradient: 'linear-gradient(135deg,#00c6ff,#0072ff)', title: 'Aftermovie Storyteller', description: 'Identitatea Vidra Productions pe ecranele de scenă în cadrele tale de la concerte și din aftermovie.', niche: 'muzica', zones: ['RO', 'EU'], platforms: ['YouTube', 'Instagram'], placement: 'Panou / vitrină', match: 72, audience: '130K', audienceValue: 130, deadline: '2027-09-05', aiReady: false },
  { id: 'takis', brand: 'Takis', initials: 'TK', gradient: 'linear-gradient(135deg,#6d28d9,#ff512f)', title: 'Spicy Challenge', description: 'Punga de Takis ținută în mână în clipurile de challenge și din camping, cu ocluzie corectă pe degete.', niche: 'food', zones: ['RO'], platforms: ['TikTok'], placement: 'Produs în mână', match: 68, audience: '75K', audienceValue: 75, deadline: '2027-07-10', aiReady: true },
  { id: 'fashion-days', brand: 'Fashion Days', initials: 'FD', gradient: 'linear-gradient(135deg,#23e76e,#e7239c)', title: 'Festival Outfit Drop', description: 'Logo-ul Fashion Days pe tricoul sau hanoracul din vlogurile de festival, urmărit cadru cu cadru.', niche: 'lifestyle', zones: ['RO', 'EU'], platforms: ['YouTube', 'Instagram'], placement: 'Logo pe haine', match: 85, audience: '210K', audienceValue: 210, deadline: '2027-06-30', aiReady: true },
  { id: 'emag', brand: 'eMAG', initials: 'eM', gradient: 'linear-gradient(135deg,#0066ff,#e7239c)', title: 'Setup Showcase', description: 'Cutia eMAG și gadgeturile tale apar pe setup în clipurile de unboxing, gaming și tech.', niche: 'tech', zones: ['RO'], platforms: ['YouTube', 'TikTok'], placement: 'Produs pe suprafață', match: 91, audience: '300K', audienceValue: 300, deadline: '2027-08-01', aiReady: true },
  { id: 'coca-cola', brand: 'Coca-Cola', initials: 'CC', gradient: 'linear-gradient(135deg,#e41e26,#ff8a00)', title: 'Refresh pe plajă', description: 'Sticla de Coca-Cola în mână sau pe masă în clipurile de pe plajă și din fața scenei, cu lumina scenei.', niche: 'food', zones: ['RO', 'EU'], platforms: ['Instagram', 'TikTok'], placement: 'Produs în mână', match: 93, audience: '450K', audienceValue: 450, deadline: '2027-07-07', aiReady: true },
  { id: 'lidl', brand: 'Lidl', initials: 'LI', gradient: 'linear-gradient(135deg,#0050aa,#ffd200)', title: 'Camping Picnic Kit', description: 'Punga Lidl cu gustări pe masa din camping în vlogurile de festival, fixă când camera se mișcă.', niche: 'food', zones: ['RO'], platforms: ['YouTube', 'Instagram'], placement: 'Produs pe suprafață', match: 87, audience: '260K', audienceValue: 260, deadline: '2027-07-05', aiReady: true },
  { id: 'orange', brand: 'Orange', initials: 'OR', gradient: 'linear-gradient(135deg,#ff7900,#e7239c)', title: 'Conectat la festival', description: 'Logo-ul Orange pe ecranele și bannerele din fundal în cadrele de la concerte și din zona de chill.', niche: 'tech', zones: ['RO'], platforms: ['TikTok', 'Instagram'], placement: 'Panou / vitrină', match: 79, audience: '320K', audienceValue: 320, deadline: '2027-07-12', aiReady: true },
  { id: 'old-spice', brand: 'Old Spice', initials: 'OS', gradient: 'linear-gradient(135deg,#b91c1c,#0ea5e9)', title: 'Fresh după concert', description: 'Deodorantul Old Spice pe raftul din cort sau din baie în clipurile de pregătire și after-party.', niche: 'lifestyle', zones: ['RO', 'EU'], platforms: ['TikTok', 'YouTube'], placement: 'Produs pe suprafață', match: 74, audience: '140K', audienceValue: 140, deadline: '2027-07-15', aiReady: true },
];

export const formatDeadline = (iso: string) =>
  new Date(iso).toLocaleDateString('ro-RO', { day: '2-digit', month: 'short' });
