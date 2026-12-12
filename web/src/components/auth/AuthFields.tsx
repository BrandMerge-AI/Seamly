import React, { useState } from 'react';
import { motion } from 'framer-motion';
import { Check, Eye, EyeOff } from 'lucide-react';
import type { UserRole } from '../../types/agent';
import { PW_RULES } from './authSchema';

export const RoleSwitch: React.FC<{ role: UserRole; onChange: (r: UserRole) => void }> = ({ role, onChange }) => (
  <div role="radiogroup" aria-label="Tipul contului" className="grid grid-cols-2 p-1 rounded-full border border-[var(--line)] bg-white/[.03]">
    {(['creator', 'brand'] as const).map(r => {
      const checked = role === r;
      return (
        <button
          key={r}
          type="button"
          role="radio"
          aria-checked={checked}
          onClick={() => onChange(r)}
          onKeyDown={e => { if (['ArrowLeft', 'ArrowRight'].includes(e.key)) { e.preventDefault(); onChange(r === 'creator' ? 'brand' : 'creator'); } }}
          tabIndex={checked ? 0 : -1}
          className={`relative min-h-[40px] rounded-full text-sm font-semibold transition-colors ${checked ? 'text-white' : 'text-[var(--muted)] hover:text-white'}`}
        >
          {checked && <motion.span layoutId="role-pill" className="absolute inset-0 rounded-full" style={{ background: 'var(--grad)', opacity: 0.9 }} transition={{ type: 'spring', stiffness: 420, damping: 34 }} />}
          <span className="relative">{r === 'creator' ? 'Creator' : 'Firmă / Brand'}</span>
        </button>
      );
    })}
  </div>
);

interface FieldProps extends React.InputHTMLAttributes<HTMLInputElement> {
  id: string;
  label: React.ReactNode;
  error?: string;
  icon?: React.ReactNode;
  aside?: React.ReactNode;
  after?: React.ReactNode;
}

export const Field: React.FC<FieldProps> = ({ id, label, error, icon, aside, after, children, ...input }) => (
  <div className="flex flex-col gap-1.5">
    <div className="flex items-center justify-between gap-2">
      <label htmlFor={id} className="text-sm font-medium">{label}</label>
      {aside}
    </div>
    <div className="relative">
      {icon && <span className="absolute left-3.5 top-1/2 -translate-y-1/2 text-[var(--dim)] [&_svg]:h-4 [&_svg]:w-4" aria-hidden="true">{icon}</span>}
      <input
        id={id}
        aria-invalid={Boolean(error)}
        aria-describedby={error ? `${id}-err` : undefined}
        className={`input ${icon ? 'pl-10' : ''} ${children ? 'pr-12' : ''} ${error ? '!border-[color-mix(in_srgb,var(--pink)_70%,transparent)]' : ''}`}
        {...input}
      />
      {children}
    </div>
    {after}
    {error && <p id={`${id}-err`} role="alert" className="text-xs text-[#ff7ac6]">{error}</p>}
  </div>
);

export const PasswordField: React.FC<Omit<FieldProps, 'type'> & { showRules?: boolean; value: string }> = ({ showRules, value, ...props }) => {
  const [visible, setVisible] = useState(false);
  return (
    <Field
      {...props}
      value={value}
      type={visible ? 'text' : 'password'}
      after={showRules && (
        <ul aria-label="Cerințe parolă" className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
          {PW_RULES.map(r => {
            const ok = r.test(value);
            return (
              <li key={r.key} className={`inline-flex items-center gap-1 transition-colors ${ok ? 'text-[var(--green)]' : 'text-[var(--dim)]'}`}>
                <Check className={`h-3 w-3 transition-opacity ${ok ? 'opacity-100' : 'opacity-30'}`} aria-hidden="true" />
                {r.label}<span className="sr-only">{ok ? ' — îndeplinit' : ' — neîndeplinit'}</span>
              </li>
            );
          })}
        </ul>
      )}
    >
      <button
        type="button"
        onClick={() => setVisible(v => !v)}
        aria-label={visible ? 'Ascunde parola' : 'Arată parola'}
        aria-pressed={visible}
        className="absolute right-1.5 top-1/2 -translate-y-1/2 h-9 w-9 grid place-items-center rounded-full text-[var(--muted)] hover:text-white hover:bg-white/5"
      >
        {visible ? <EyeOff className="h-4 w-4" aria-hidden="true" /> : <Eye className="h-4 w-4" aria-hidden="true" />}
      </button>
    </Field>
  );
};
