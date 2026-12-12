import { readFileSync, existsSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const publicDir = fileURLToPath(new URL("../public", import.meta.url));

describe("install files", () => {
  const manifest = JSON.parse(readFileSync(join(publicDir, "manifest.webmanifest"), "utf8"));

  it("declares an installable standalone app at the site root", () => {
    expect(manifest.start_url).toBe("/");
    expect(manifest.scope).toBe("/");
    expect(manifest.display).toBe("standalone");
    expect(manifest.name).toBeTruthy();
    expect(manifest.short_name).toBeTruthy();
  });

  it("lists icons that exist, including a maskable icon", () => {
    const icons: { src: string; sizes: string; purpose?: string }[] = manifest.icons;
    expect(icons.map((i) => i.sizes)).toEqual(expect.arrayContaining(["192x192", "512x512"]));
    expect(icons.some((i) => i.purpose === "maskable")).toBe(true);
    for (const icon of icons) {
      expect(existsSync(join(publicDir, icon.src))).toBe(true);
    }
  });

  it("ships the service worker the page registers", () => {
    expect(existsSync(join(publicDir, "sw.js"))).toBe(true);
  });
});
