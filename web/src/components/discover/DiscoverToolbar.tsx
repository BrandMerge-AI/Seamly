import React, { useId } from 'react';
import { motion } from 'framer-motion';
import { Search, RotateCcw, ArrowDownWideNarrow } from 'lucide-react';

export interface ChipGroup {
  label: string;
  value: string; // 'all' = no filter
  options: { value: string; label: string }[];
  onChange: (v: string) => void;
}

interface Props {
  searchLabel: string;
  placeholder: string;
  search: string;
  onSearch: (v: string) => void;
  groups: ChipGroup[];
  sort: string;
  sortOptions: { value: string; label: string }[];
  onSort: (v: string) => void;
  count: string;
  onReset: () => void;
  dirty: boolean;
}

const Chips: React.FC<{ group: ChipGroup }> = ({ group }) => {
  const id = useId();
  const all = [{ value: 'all', label: 'Toate' }, ...group.options];
  return (
    <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
      <span id={id} className="text-xs font-semibold uppercase tracking-wider text-[var(--dim)] sm:w-24 shrink-0">{group.label}</span>
      <div role="group" aria-labelledby={id} className="flex gap-1.5 overflow-x-auto pb-1 -mb-1 [scrollbar-width:none]">
        {all.map(o => {
          const active = group.value === o.value;
          return (
            <button
              key={o.value}
              type="button"
              aria-pressed={active}
              onClick={() => group.onChange(o.value)}
              className={`relative shrink-0 min-h-[36px] px-3.5 rounded-full text-[0.8rem] font-medium transition-colors ${active ? 'text-white' : 'text-[var(--muted)] hover:text-white'}`}
            >
              {active && (
                <motion.span
                  layoutId={`chip-${id}`}
                  className="absolute inset-0 rounded-full border border-[color-mix(in_srgb,var(--pink)_55%,transparent)] bg-[color-mix(in_srgb,var(--pink)_18%,transparent)]"
                  transition={{ type: 'spring', stiffness: 420, damping: 34 }}
                />
              )}
              <span className="relative">{o.label}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
};

export const DiscoverToolbar: React.FC<Props> = p => {
  const searchId = useId();
  const sortId = useId();
  return (
    <div className="glass rounded-[22px] p-4 sm:p-5 flex flex-col gap-4">
      <div className="flex flex-col gap-3 md:flex-row md:items-center">
        <label htmlFor={searchId} className="sr-only">{p.searchLabel}</label>
        <div className="relative flex-1">
          <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-[var(--dim)]" aria-hidden="true" />
          <input id={searchId} type="search" className="input pl-10" placeholder={p.placeholder} value={p.search} onChange={e => p.onSearch(e.target.value)} />
        </div>
        <div className="flex items-center gap-2">
          <ArrowDownWideNarrow className="h-4 w-4 text-[var(--dim)]" aria-hidden="true" />
          <label htmlFor={sortId} className="sr-only">Sortează</label>
          <select id={sortId} className="input !w-auto pr-8 cursor-pointer" value={p.sort} onChange={e => p.onSort(e.target.value)}>
            {p.sortOptions.map(o => <option key={o.value} value={o.value} className="bg-[#0d0d14]">{o.label}</option>)}
          </select>
        </div>
      </div>
      {p.groups.map(g => <Chips key={g.label} group={g} />)}
      <div className="flex items-center justify-between gap-3 border-t border-[var(--line)] pt-3">
        <p className="text-sm text-[var(--muted)]" aria-live="polite">{p.count}</p>
        <button type="button" onClick={p.onReset} disabled={!p.dirty} className="inline-flex items-center gap-1.5 min-h-[36px] px-3 rounded-full text-sm text-[var(--muted)] hover:text-white disabled:opacity-40 disabled:pointer-events-none">
          <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" /> Resetează
        </button>
      </div>
    </div>
  );
};
