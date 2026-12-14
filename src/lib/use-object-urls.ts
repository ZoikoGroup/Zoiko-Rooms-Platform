import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Local preview addresses (blob: URLs) for pictures the person has just taken, one per name ("document", "selfie").
 *
 * A blob URL stays valid until it is revoked. It must be revoked only when its picture is REPLACED, or when the screen is
 * left. Revoking every URL whenever ANY picture changes breaks the pictures still on screen: taking the selfie used to
 * revoke the document's preview, so the document showed a broken image in the final review (ZR identity step 4).
 */
export function useObjectUrls<K extends string>() {
  const [urls, setUrls] = useState<Partial<Record<K, string>>>({});
  const latest = useRef(urls);
  useEffect(() => {
    latest.current = urls;
  }, [urls]);

  // Only when the screen is left: release whatever is still held.
  useEffect(
    () => () => {
      Object.values<string | undefined>(latest.current).forEach((url) => {
        if (url) URL.revokeObjectURL(url);
      });
    },
    [],
  );

  const set = useCallback((kind: K, blob: Blob) => {
    const url = URL.createObjectURL(blob);
    setUrls((current) => {
      const old = current[kind];
      if (old) URL.revokeObjectURL(old); // the replaced picture only
      return { ...current, [kind]: url };
    });
  }, []);

  return [urls, set] as const;
}
