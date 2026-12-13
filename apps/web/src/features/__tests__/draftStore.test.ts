import 'fake-indexeddb/auto';
import { describe, expect, it } from 'vitest';
import { deleteDraft, getDraftById, getDrafts, saveDraft } from '../draftStore';

describe('Offline IndexedDB draft persistence (Sprint 2 + Sprint 3 fields)', () => {
  it('persists audio blob, taxonomy, measurements, outcome, and caseId across reloads', async () => {
    const draftId = crypto.randomUUID();
    const caseId = crypto.randomUUID();
    const audioBlob = new Blob([new Uint8Array([1, 2, 3, 4])], { type: 'audio/webm' });

    await saveDraft({
      id: draftId,
      date: '2026-12-13T01:00:00.000Z',
      recordedAt: '2026-12-13T01:00:00.000Z',
      mode: 'Voice',
      duration: 5200,
      durationMs: 5200,
      audio: audioBlob,
      audioType: 'audio/webm',
      equipmentClassId: 'EQ-COMP',
      equipment: 'Atlas Copco GA-37',
      subsystem: 'Cooling & Oil System',
      symptom: 'High discharge temperature',
      operatingCondition: 'Ambient 42 C',
      observation: 'External cooler fins clogged with dust',
      measurements: { temp_c: '98', pressure: '7.2 bar' },
      cause: 'Fouled external cooler fins',
      action: 'Cleaned fins with compressed air',
      parts: '',
      safety: 'Verified normal operating temp 74 C',
      observedOutcome: 'RESOLVED',
      caseId,
      attachments: [],
      syncStatus: 'pending',
    });

    const loaded = await getDraftById(draftId);
    expect(loaded).not.toBeNull();
    expect(loaded?.equipmentClassId).toBe('EQ-COMP');
    expect(loaded?.subsystem).toBe('Cooling & Oil System');
    expect(loaded?.measurements).toEqual({ temp_c: '98', pressure: '7.2 bar' });
    expect(loaded?.observedOutcome).toBe('RESOLVED');
    expect(loaded?.caseId).toBe(caseId);
    expect(loaded?.syncStatus).toBe('pending');
    expect(loaded?.audio?.size).toBe(4);

    const list = await getDrafts();
    expect(list.some((d) => d.id === draftId)).toBe(true);

    await deleteDraft(draftId);
  });
});
