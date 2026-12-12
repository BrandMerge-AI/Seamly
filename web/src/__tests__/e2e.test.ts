import { describe, expect, it } from 'vitest';
import { conversationKey, createKeys, decryptText, deriveSecrets, encryptText, openPrivateKey, safetyCode } from '../lib/e2e';

describe('chat end-to-end encryption', () => {
  it('two accounts read each other, nobody else does, the server never gets the password', async () => {
    const ana = await deriveSecrets('Ana@Test.ro', 'Parola123');
    const same = await deriveSecrets('ana@test.ro ', 'Parola123');
    const wrong = await deriveSecrets('ana@test.ro', 'Parola124');
    expect(ana.loginKey).toBe(same.loginKey); // email case/space does not matter
    expect(ana.loginKey).not.toContain('Parola123');
    expect(wrong.loginKey).not.toBe(ana.loginKey);

    const a = await createKeys(ana.wrapKey);
    const b = await createKeys((await deriveSecrets('brand@test.ro', 'Alta1234')).wrapKey);
    const eve = await createKeys(wrong.wrapKey);
    await expect(openPrivateKey(wrong.wrapKey, a.encryptedPrivateKey)).rejects.toBeTruthy(); // wrong password
    const aPriv = await openPrivateKey(same.wrapKey, a.encryptedPrivateKey);

    const kA = await conversationKey(aPriv, b.publicKey, 7);
    const kB = await conversationKey(b.privateKey, a.publicKey, 7);
    const msg = await encryptText(kA, 'Salut! Sticla în mână, la 0:12 ✅');
    expect(msg).toMatch(/^e2e1:[^:]+:[^:]+$/);
    expect(msg).not.toContain('Salut');
    expect(await decryptText(kB, msg)).toBe('Salut! Sticla în mână, la 0:12 ✅');
    expect(await decryptText(await conversationKey(eve.privateKey, a.publicKey, 7), msg)).toBeNull();
    expect(await decryptText(await conversationKey(b.privateKey, a.publicKey, 8), msg)).toBeNull(); // other chat
    expect(await decryptText(kB, msg.slice(0, -4) + 'AAAA')).toBeNull(); // tampered
    expect(await safetyCode(a.publicKey, b.publicKey)).toBe(await safetyCode(b.publicKey, a.publicKey));
  }, 30000);
});
