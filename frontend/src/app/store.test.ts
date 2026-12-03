import { readFrontendFile } from "@/test/files";

// PHASES.md, follow-up of PR 3f: mutation arguments (passwords, link tokens) travel in actions, so a production build
// must never connect the store to the Redux DevTools extension.
const options = vi.hoisted(() => [] as { devTools?: unknown }[]);

vi.mock("@reduxjs/toolkit", async (importOriginal) => {
  const toolkit = await importOriginal<typeof import("@reduxjs/toolkit")>();
  return {
    ...toolkit,
    configureStore: ((settings: Parameters<typeof toolkit.configureStore>[0]) => {
      options.push(settings as { devTools?: unknown });
      return toolkit.configureStore(settings);
    }) as typeof toolkit.configureStore,
  };
});

describe("Redux DevTools", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    options.length = 0;
  });

  async function devToolsSetting(dev: boolean) {
    vi.stubEnv("DEV", dev);
    const { makeStore } = await import("./store");
    options.length = 0;
    makeStore();
    expect(options).toHaveLength(1);
    return options[0]!.devTools;
  }

  it("are off in a production build", async () => {
    expect(await devToolsSetting(false)).toBe(false);
  });

  it("are on only in development", async () => {
    expect(await devToolsSetting(true)).toBe(true);
  });

  it("are tied to the build mode in the one store definition", () => {
    const source = readFrontendFile("src/app/store.ts");
    expect(source).toMatch(/devTools:\s*import\.meta\.env\.DEV\b/);
    expect(source.match(/configureStore\(/g)).toHaveLength(1);
  });
});
