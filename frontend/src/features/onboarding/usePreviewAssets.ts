import { useEffect, useState } from "react";

import type { AssetNames } from "./buildBrandJson";
import { type AssetRole, assetUrl, type OnboardingDetail } from "./onboardingApi";
import { MAX_ASSET_BYTES } from "./previewProtocol";

const ROLES: AssetRole[] = ["logo", "iconmark", "favicon"];
// the only pictures the frame takes (an .ico is not one of them; a page does not draw the favicon anyway)
const MIME: Record<string, string> = { ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp", ".svg": "image/svg+xml" };

/** What brand.json calls each uploaded file (`logo.png`), as the server names it. */
export function assetNames(assets: OnboardingDetail["assets"]): AssetNames {
  const names: AssetNames = {};
  for (const role of ROLES) if (assets[role].present) names[role] = `${role}${assets[role].suffix === ".jpeg" ? ".jpg" : assets[role].suffix}`;
  return names;
}

function toDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

/**
 * The person's uploaded pictures as data URLs, keyed by the path brand.json uses (`/logo.png`), for the preview frame.
 * Each is read from the panel's own API (the signed-in session) once per draft version; one over 900 KB, or one that
 * cannot be read, is left out (the frame then draws the page without it).
 */
export function usePreviewAssets(detail: OnboardingDetail, enabled: boolean): Record<string, string> {
  const [urls, setUrls] = useState<Record<string, string>>({});
  const names = assetNames(detail.assets);
  const key = ROLES.map((role) => `${role}:${names[role] ?? ""}:${detail.assets[role].size}`).join("|") + `@${detail.version}`;

  useEffect(() => {
    if (!enabled) return;
    let current = true;
    void (async () => {
      const found: Record<string, string> = {};
      for (const role of ROLES) {
        const name = names[role];
        if (!name || !(detail.assets[role].suffix in MIME) || detail.assets[role].size > MAX_ASSET_BYTES) continue;
        try {
          const response = await fetch(assetUrl(detail.id, role), { credentials: "same-origin", cache: "no-store" });
          if (!response.ok) continue;
          const blob = await response.blob();
          if (blob.size > MAX_ASSET_BYTES) continue;
          if (blob.type !== MIME[detail.assets[role].suffix]) continue; // the server names the type; anything else is not drawn
          found[`/${name}`] = await toDataUrl(blob);
        } catch {
          // a picture that cannot be read is simply not drawn
        }
      }
      if (current) setUrls(found);
    })();
    return () => { current = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` is the whole input of this effect
  }, [key, enabled]);

  return urls;
}
