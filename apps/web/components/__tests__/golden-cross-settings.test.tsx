import { render, screen } from "@testing-library/react";

import {
  GoldenCrossSettings,
  goldenCrossSettingsError,
} from "@/components/golden-cross-settings";

describe("GoldenCrossSettings", () => {
  it("requires the fast SMA to be lower than the slow SMA", () => {
    render(
      <GoldenCrossSettings
        idPrefix="test"
        fastValue="200"
        slowValue="50"
        onFastChange={() => undefined}
        onSlowChange={() => undefined}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Fast SMA must be lower than slow SMA.",
    );
    expect(goldenCrossSettingsError("20", "50")).toBeNull();
  });
});
