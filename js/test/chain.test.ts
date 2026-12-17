import { strict as assert } from "node:assert";
import { createHash } from "node:crypto";
import { describe, it } from "node:test";

import { PROVIDERS, buildChain, defaultChain, isUsable, resolveProvider } from "../src/index";

describe("defaultChain", () => {
  it("excludes opt-in catalog entries", () => {
    const names = defaultChain({}).map((provider) => provider.name);
    assert.deepEqual(names, ["groq", "google", "openrouter", "zai", "requesty", "aihubmix", "vercel", "meganova", "sealion", "kado", "inferbase", "hanzo", "bazaarlink"]);
  });
});

describe("buildChain", () => {
  it("keeps caller order and drops providers without a key", () => {
    const chain = buildChain(["openrouter", "mimo", "deepseek"], { DEEPSEEK_API_KEY: "d", OPENROUTER_API_KEY: "o" });
    assert.deepEqual(
      chain.map((provider) => provider.name),
      ["openrouter", "deepseek"],
    );
  });

  it("applies per-provider overrides", () => {
    const [provider] = buildChain(
      [
        {
          name: "openrouter",
          model: "google/gemma-4-31b-it:free",
          headers: { "X-Title": "app" },
          timeoutMs: 120_000,
          extraBody: { reasoning_effort: "low" },
        },
      ],
      { OPENROUTER_API_KEY: "o" },
    );
    assert.equal(provider.model, "google/gemma-4-31b-it:free");
    assert.deepEqual(provider.models, ["google/gemma-4-31b-it:free"]);
    assert.deepEqual(provider.headers, { "X-Title": "app" });
    assert.equal(provider.timeoutMs, 120_000);
    assert.deepEqual(provider.extraBody, { reasoning_effort: "low" });
  });

  it("treats empty env values as missing", () => {
    assert.deepEqual(buildChain(["deepseek"], { DEEPSEEK_API_KEY: "" }), []);
  });
});

describe("keyless providers", () => {
  it("gives every registry entry a key env var or marks it keyless", () => {
    for (const entry of PROVIDERS) assert.ok(entry.key_env || entry.keyless, entry.name);
  });

  it("keeps opt-in keyless entries out of the default chain", () => {
    const names = defaultChain({}).map((provider) => provider.name);
    assert.equal(names.includes("ovh"), false);
    assert.equal(names.includes("kilocode"), false);
    assert.equal(names.includes("aihorde"), false);
  });

  it("keeps keyless providers that have no key", () => {
    const chain = buildChain(["openrouter", "kilocode", "deepseek", "ovh", "aihorde"], {});
    assert.deepEqual(
      chain.map((provider) => provider.name),
      ["kilocode", "ovh", "aihorde"],
    );
    for (const provider of chain) {
      assert.equal(provider.apiKey, undefined);
      assert.equal(provider.keyless, true);
      assert.equal(isUsable(provider), true);
      assert.ok(provider.client);
    }
  });

  it("leaves a keyed provider without a key unusable", () => {
    const provider = resolveProvider("openrouter", {});
    assert.equal(provider.keyless, false);
    assert.equal(isUsable(provider), false);
    assert.equal(provider.client, undefined);
  });

  it("uses a key when one is set", () => {
    assert.equal(resolveProvider("kilocode", { KILOCODE_API_KEY: "primary" }).apiKey, "primary");
    assert.equal(resolveProvider("kilocode", { KILO_API_KEY: "alias" }).apiKey, "alias");
  });

  it("gives a keyless-only provider no key env var", () => {
    const provider = resolveProvider("ovh", { OVH_API_KEY: "ignored" });
    assert.equal(provider.keyEnv, "");
    assert.equal(provider.apiKey, undefined);
    assert.equal(resolveProvider({ name: "ovh", apiKey: "explicit" }, {}).apiKey, "explicit");
  });

  it("lets a spec mark a self-hosted endpoint keyless", () => {
    const spec = { name: "local", baseUrl: "http://localhost:1/v1", model: "m" };
    assert.deepEqual(buildChain([spec], {}), []);
    const [provider] = buildChain([{ ...spec, keyless: true }], {});
    assert.equal(isUsable(provider), true);
    assert.equal(provider.apiKey, undefined);
  });

  it("lets a spec require a key for a keyless registry entry", () => {
    assert.deepEqual(buildChain([{ name: "kilocode", keyless: false }], {}), []);
  });
});

describe("resolveProvider", () => {
  it("accepts the mimo key alias and base URL override", () => {
    const provider = resolveProvider("mimo", { XIAOMI_API_KEY: "x", MIMO_BASE_URL: "https://mimo.example/v1/" });
    assert.equal(provider.apiKey, "x");
    assert.equal(provider.baseUrl, "https://mimo.example/v1");
  });

  it("defaults mimo to the public endpoint", () => {
    assert.equal(resolveProvider("mimo", { MIMO_API_KEY: "m" }).baseUrl, "https://api.xiaomimimo.com/v1");
  });

  it("requires a base URL for unknown providers", () => {
    assert.throws(() => resolveProvider({ name: "nowhere", model: "m", apiKey: "k" }, {}));
    const custom = resolveProvider({ name: "local", baseUrl: "http://localhost:1/v1", model: "m", apiKey: "k" }, {});
    assert.equal(custom.apiKey, "k");
  });
});

describe("key fingerprint field", () => {
  const digest = (key: string) => createHash("sha256").update(key, "utf8").digest("hex");

  it("fills the registry field with the key digest", () => {
    const provider = resolveProvider("kado", { KADO_API_KEY: "sk-one" });
    assert.deepEqual(provider.extraBody, { safety_identifier: digest("sk-one") });
    assert.deepEqual(resolveProvider("kado", { KADO_API_KEY: "sk-one" }).extraBody, provider.extraBody);
    assert.notDeepEqual(resolveProvider("kado", { KADO_API_KEY: "sk-two" }).extraBody, provider.extraBody);
  });

  it("lets a spec override the derived value", () => {
    const spec = { name: "kado", extraBody: { safety_identifier: "per-user", other: 1 } };
    assert.deepEqual(resolveProvider(spec, { KADO_API_KEY: "sk-one" }).extraBody, { safety_identifier: "per-user", other: 1 });
  });

  it("adds nothing without a key or a registry field", () => {
    assert.deepEqual(resolveProvider("kado", {}).extraBody, {});
    assert.deepEqual(resolveProvider("groq", { GROQ_API_KEY: "sk-one" }).extraBody, {});
  });
});
