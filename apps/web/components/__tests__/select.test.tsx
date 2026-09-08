import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Select } from "@/components/ui/select";

describe("Select", () => {
  it("keeps labels, native-like change callbacks, and empty options working", () => {
    const onChange = vi.fn();
    const onValueChange = vi.fn();

    render(
      <>
        <label htmlFor="universe">Universe</label>
        <Select
          id="universe"
          defaultValue="nse-500"
          onChange={onChange}
          onValueChange={onValueChange}
        >
          <option value="">No universe selected</option>
          <option value="nse-500">NSE 500</option>
        </Select>
      </>,
    );

    const trigger = screen.getByLabelText("Universe");
    expect(trigger).toHaveRole("combobox");
    expect(trigger).toHaveTextContent("NSE 500");

    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    fireEvent.keyDown(
      screen.getByRole("option", { name: "No universe selected" }),
      { key: "Enter" },
    );

    expect(onValueChange).toHaveBeenCalledWith("");
    expect(onChange.mock.calls[0]?.[0].target.value).toBe("");
    expect(trigger).toHaveTextContent("No universe selected");
  });
});
