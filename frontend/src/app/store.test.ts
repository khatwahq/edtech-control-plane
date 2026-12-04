import { readFrontendFile } from "@/test/files";

// PHASES.md, follow-up of PR 3f, widened in PR 2c: actions carry mutation arguments (passwords, link tokens,
// authenticator codes) and query answers (client contacts), so no build connects the store to the Redux DevTools.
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

  it("are off in development too", async () => {
    expect(await devToolsSetting(true)).toBe(false);
  });

  it("are off in the one store definition", () => {
    const source = readFrontendFile("src/app/store.ts");
    expect(source).toMatch(/devTools:\s*false,/);
    expect(source.match(/configureStore\(/g)).toHaveLength(1);
  });
});
