/**
 * Source markers the model sometimes copies into its answer text, e.g.
 * "【citation:kb:10:23】", "【source: kb:3:1】" or "[source: kb:3:1]". Sources are shown
 * separately, so these are removed before an answer is shown or read aloud.
 */
const MARKERS = [/\s*【[^】\n]{0,80}】/g, /\s*\[(?:citation|source)s?:\s*kb:\d+:\d+(?:\s*,\s*kb:\d+:\d+)*\]/gi, /\s*\(source:\s*kb:\d+:\d+\)/gi];

export function stripCitationMarkers(text: string): string {
  let out = text;
  for (const re of MARKERS) out = out.replace(re, "");
  return out;
}
