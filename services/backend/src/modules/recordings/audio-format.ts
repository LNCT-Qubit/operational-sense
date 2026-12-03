/**
 * Upload-time audio checks: normalise the Content-Type, map it to a safe file extension WE choose (never the
 * client's filename, so there is no path-traversal surface), and sniff the file header so non-audio files
 * are rejected while any valid audio container is accepted even if the browser guessed a different audio/* type.
 */
interface Format { ext: string; mime: string; sniff: (b: Buffer) => boolean }

const ascii = (b: Buffer, start: number, text: string) =>
  b.length >= start + text.length && b.toString('latin1', start, start + text.length) === text;

function hasMp3Sync(b: Buffer): boolean {
  if (ascii(b, 0, 'ID3')) return true;
  const limit = Math.min(b.length - 1, 4096);
  for (let i = 0; i < limit; i++) {
    if (b[i] === 0xff && (b[i + 1] & 0xe0) === 0xe0) return true;
  }
  return false;
}

const WAV: Format = { ext: 'wav', mime: 'audio/wav', sniff: (b) => ascii(b, 0, 'RIFF') && ascii(b, 8, 'WAVE') };
const FLAC: Format = { ext: 'flac', mime: 'audio/flac', sniff: (b) => ascii(b, 0, 'fLaC') };
const OGG: Format = { ext: 'ogg', mime: 'audio/ogg', sniff: (b) => ascii(b, 0, 'OggS') };
const MP3: Format = { ext: 'mp3', mime: 'audio/mpeg', sniff: hasMp3Sync };
const WEBM: Format = { ext: 'webm', mime: 'audio/webm', sniff: (b) => b.length > 3 && b[0] === 0x1a && b[1] === 0x45 && b[2] === 0xdf && b[3] === 0xa3 };
const M4A: Format = { ext: 'm4a', mime: 'audio/mp4', sniff: (b) => ascii(b, 4, 'ftyp') };
const AAC: Format = { ext: 'aac', mime: 'audio/aac', sniff: (b) => ascii(b, 0, 'ADIF') || (b.length > 1 && b[0] === 0xff && (b[1] & 0xf0) === 0xf0) || ascii(b, 4, 'ftyp') };
const AMR: Format = { ext: 'amr', mime: 'audio/amr', sniff: (b) => ascii(b, 0, '#!AMR') };

const ALL_FORMATS: readonly Format[] = [WAV, FLAC, OGG, MP3, WEBM, M4A, AAC, AMR];

export const KNOWN_FORMATS: Readonly<Record<string, Format>> = {
  'audio/wav': WAV, 'audio/x-wav': WAV, 'audio/wave': WAV,
  'audio/mpeg': MP3, 'audio/mp3': MP3,
  'audio/flac': FLAC, 'audio/x-flac': FLAC,
  'audio/ogg': OGG, 'audio/opus': OGG,
  'audio/webm': WEBM,
  'audio/mp4': M4A, 'audio/m4a': M4A, 'audio/x-m4a': M4A,
  'audio/aac': AAC, 'audio/x-aac': AAC,
  'audio/amr': AMR,
};

/** "audio/webm;codecs=opus" -> "audio/webm" */
export function normalizeMime(contentType: string | undefined): string | null {
  if (!contentType) return null;
  const base = contentType.split(';')[0].trim().toLowerCase();
  return /^audio\/[a-z0-9.+-]+$/.test(base) ? base : null;
}

export type AudioCheck =
  | { ok: true; mime: string; ext: string }
  | { ok: false; reason: 'NOT_AUDIO' | 'NOT_ALLOWED' | 'CONTENT_MISMATCH'; mime: string | null };

export function checkAudio(contentType: string | undefined, body: Buffer, allowed: ReadonlySet<string>): AudioCheck {
  const mime = normalizeMime(contentType);
  if (!mime) return { ok: false, reason: 'NOT_AUDIO', mime: null };
  const fmt = KNOWN_FORMATS[mime];
  if (!allowed.has(mime) || !fmt) return { ok: false, reason: 'NOT_ALLOWED', mime };
  if (fmt.sniff(body)) return { ok: true, mime, ext: fmt.ext };

  // Browser file pickers or MediaRecorder sometimes label a container with a different audio/* MIME.
  // If the bytes match another valid audio container, accept it using the detected format.
  const detected = ALL_FORMATS.find((f) => f.sniff(body));
  if (detected) return { ok: true, mime: detected.mime, ext: detected.ext };

  return { ok: false, reason: 'CONTENT_MISMATCH', mime };
}
