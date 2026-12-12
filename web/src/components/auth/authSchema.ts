import { z } from 'zod';

export type AuthMode = 'login' | 'cont';
export type FieldErrors = Partial<Record<'name' | 'company' | 'email' | 'password' | 'terms', string>>;

const email = z.string().trim().min(1, 'Introdu adresa de email.').regex(/^[^\s@]+@[^\s@]+\.[^\s@]+$/, 'Introdu o adresă de email validă.');

export const PW_RULES = [
  { key: 'len', label: 'Minim 8 caractere', test: (v: string) => v.length >= 8 },
  { key: 'upper', label: 'O literă mare', test: (v: string) => /[A-Z]/.test(v) },
  { key: 'digit', label: 'O cifră', test: (v: string) => /\d/.test(v) },
] as const;

const loginSchema = z.object({
  email,
  password: z.string().min(6, 'Introdu parola (minim 6 caractere).'),
});

const signupSchema = (brand: boolean) =>
  z.object({
    name: z.string().trim().min(2, 'Completează numele tău.'),
    company: brand ? z.string().trim().min(2, 'Completează numele companiei, brandului sau festivalului.') : z.string().optional(),
    email,
    password: z.string().refine(v => PW_RULES.every(r => r.test(v)), 'Parola trebuie să aibă minim 8 caractere, o literă mare și o cifră.'),
    terms: z.boolean().refine(Boolean, 'Trebuie să accepți Termenii și condițiile pentru a crea contul.'),
  });

export interface AuthValues { name: string; company: string; email: string; password: string; terms: boolean }

/** Returns {} when valid, otherwise the first Romanian message per field. */
export const validateAuth = (mode: AuthMode, brand: boolean, values: AuthValues): FieldErrors => {
  const res = (mode === 'login' ? loginSchema : signupSchema(brand)).safeParse(values);
  const errors: FieldErrors = {};
  if (!res.success) for (const issue of res.error.issues) {
    const key = issue.path[0] as keyof FieldErrors;
    errors[key] ??= issue.message;
  }
  return errors;
};
