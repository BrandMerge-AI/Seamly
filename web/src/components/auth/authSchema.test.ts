import { describe, expect, it } from 'vitest';
import { validateAuth } from './authSchema';

const base = { name: '', company: '', email: '', password: '', terms: false };

describe('validateAuth', () => {
  it('login needs a valid email and a 6+ char password', () => {
    expect(validateAuth('login', false, base)).toMatchObject({ email: 'Introdu adresa de email.', password: expect.any(String) });
    expect(validateAuth('login', false, { ...base, email: 'a@b', password: '123456' }).email).toBe('Introdu o adresă de email validă.');
    expect(validateAuth('login', false, { ...base, email: 'ana@exemplu.ro', password: '123456' })).toEqual({});
  });

  it('brand sign-up also needs the company, a strong password and terms', () => {
    const errs = validateAuth('cont', true, { ...base, name: 'Ana', email: 'ana@exemplu.ro', password: 'parola12' });
    expect(Object.keys(errs).sort()).toEqual(['company', 'password', 'terms']);
    expect(validateAuth('cont', false, { ...base, name: 'Ana', email: 'ana@exemplu.ro', password: 'Parola12', terms: true })).toEqual({});
  });
});
