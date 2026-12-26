import { describe, expect, it } from "vitest";
import { enablePush, type PushDeps } from "./push";

const deps = (over: Partial<PushDeps> = {}): PushDeps & { sent: unknown[] } => {
  const sent: unknown[] = [];
  return {
    platform: "android",
    signedIn: true,
    permission: async () => "granted",
    token: async () => "ExponentPushToken[abcdefghijklmnop]",
    register: async (body) => {
      sent.push(body);
    },
    ...over,
    sent,
  };
};

describe("enablePush", () => {
  it("registers the token with the chosen language", async () => {
    const d = deps();
    expect(await enablePush(d, "ne")).toBe("on");
    expect(d.sent).toEqual([{ token: "ExponentPushToken[abcdefghijklmnop]", platform: "android", language: "ne" }]);
  });
  it("does nothing in the browser", async () => {
    const d = deps({ platform: "web" });
    expect(await enablePush(d, "en")).toBe("unsupported");
    expect(d.sent).toHaveLength(0);
  });
  it("needs an account, and does not ask for permission before that", async () => {
    let asked = false;
    const d = deps({ signedIn: false, permission: async () => ((asked = true), "granted") });
    expect(await enablePush(d, "en")).toBe("needs_account");
    expect(asked).toBe(false);
  });
  it("stops when permission is refused", async () => {
    const d = deps({ permission: async () => "denied" });
    expect(await enablePush(d, "en")).toBe("denied");
    expect(d.sent).toHaveLength(0);
  });
  it("reports a failure instead of throwing", async () => {
    expect(await enablePush(deps({ token: async () => { throw new Error("no project id"); } }), "en")).toBe("failed");
  });
});
