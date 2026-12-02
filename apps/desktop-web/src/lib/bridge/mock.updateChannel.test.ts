import { describe, expect, it } from "vitest";

import { fetchUpdateChannel } from "@/lib/api/appStatus";

import { createMockBridge } from "./mock";

describe("mock bridge update channel", () => {
  it("defaults to releases only and reports the newest release as up to date", async () => {
    const bridge = createMockBridge();

    expect(await bridge.get_update_channel!()).toEqual({ channel: "releases" });
    const check = await bridge.check_update!();
    expect(check).toMatchObject({ available: false, status: "up_to_date", channel: "releases", publication_kind: "release" });
    expect(check.checked_at).toBeTruthy();
  });

  it("stores the choice and offers the pre-release on the pre-release channel", async () => {
    const bridge = createMockBridge();

    expect(await bridge.set_update_channel!({ channel: "prereleases" })).toEqual({ ok: true, channel: "prereleases" });
    expect(await bridge.get_update_channel!()).toEqual({ channel: "prereleases" });
    expect(await bridge.check_update!({ force: true })).toMatchObject({
      available: true,
      status: "available",
      channel: "prereleases",
      publication_kind: "pre-release",
      latest_version: "0.30.0-rc.1",
    });
  });

  it("refuses an unknown channel and keeps the choice", async () => {
    const bridge = createMockBridge();

    expect(await bridge.set_update_channel!({ channel: "nightly" })).toMatchObject({ ok: false, channel: "releases" });
    expect(await bridge.get_update_channel!()).toEqual({ channel: "releases" });
  });

  it("reports browser mode outside the desktop app instead of a default channel", async () => {
    expect((await fetchUpdateChannel()).mode).toBe("browser");
  });
});
