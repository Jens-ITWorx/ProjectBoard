// @vitest-environment jsdom
import {act, cleanup, fireEvent, render, screen} from "@testing-library/react";
import {useState} from "react";
import {MemoryRouter} from "react-router";
import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import {I18nProvider, type Lang} from "../i18n";
import {
  Combobox,
  Dialog,
  DueDate,
  Input,
  PriorityBadge,
  RelativeTime,
  Select,
  StatusBadge,
  Tabs,
  ToastProvider,
  useToast,
} from ".";

afterEach(cleanup);
const wrap = (node: React.ReactNode, lang: Lang = "en") =>
  render(
    <MemoryRouter>
      <I18nProvider initial={lang}>
        <ToastProvider timeout={1000}>{node}</ToastProvider>
      </I18nProvider>
    </MemoryRouter>,
  );

describe("badges", () => {
  it("show status as text and icon, not colour alone", () => {
    const {container} = wrap(
      <>
        <StatusBadge status="in_progress" />
        <StatusBadge status="done" />
      </>,
    );
    expect(screen.getByText("In progress")).toBeTruthy();
    expect(screen.getByText("Done")).toBeTruthy();
    expect(container.querySelectorAll(".tag svg").length).toBe(2);
  });
  it("translate status and priority", () => {
    wrap(
      <>
        <StatusBadge status="cancelled" />
        <PriorityBadge priority="high" />
      </>,
      "nl",
    );
    expect(screen.getByText("Geannuleerd")).toBeTruthy();
    expect(screen.getByText("Hoog")).toBeTruthy();
  });
  it("show unknown values as sent", () => {
    wrap(<StatusBadge status="weird" />);
    expect(screen.getByText("weird")).toBeTruthy();
  });
});

describe("fields", () => {
  it("link label, hint and error to the control", () => {
    wrap(
      <>
        <Input label="Key" hint="2–12 capitals" error="Too short" />
        <Select label="Status">
          <option>a</option>
        </Select>
      </>,
    );
    const input = screen.getByLabelText("Key");
    expect(input.getAttribute("aria-invalid")).toBe("true");
    const described = input
      .getAttribute("aria-describedby")!
      .split(" ")
      .map(id => document.getElementById(id)!.textContent);
    expect(described).toEqual(["2–12 capitals", "Too short"]);
    expect(screen.getByLabelText("Status").tagName).toBe("SELECT");
  });
  it("keep a hidden label accessible", () => {
    wrap(<Input label="Search tasks" hideLabel placeholder="Search tasks" />);
    expect(screen.getByLabelText("Search tasks").getAttribute("placeholder")).toBe("Search tasks");
  });
});

describe("combobox", () => {
  const options = [
    {value: "a", label: "AL-1 Alpha"},
    {value: "b", label: "AL-2 Beta"},
    {value: "c", label: "AL-3 Gamma"},
  ];
  function Harness() {
    const [value, setValue] = useState<string[]>([]);
    return <Combobox label="Prerequisites" options={options} value={value} onChange={setValue} />;
  }
  it("does not submit its form while an open lookup has no matches", () => {
    const submit = vi.fn();
    const choose = vi.fn();
    function Lookup() {
      const [items, setItems] = useState<typeof options>([]);
      return (
        <form onSubmit={submit}>
          <Combobox label="Parent" options={items} value={[]} onChange={choose} />
          <button type="button" onClick={() => setItems(options)}>
            Receive results
          </button>
          <button type="submit">Save relations</button>
        </form>
      );
    }
    wrap(<Lookup />);
    const input = screen.getByRole("combobox", {name: "Parent"});
    fireEvent.focus(input);
    fireEvent.keyDown(input, {key: "ArrowDown"});
    expect(fireEvent.keyDown(input, {key: "Enter"})).toBe(false);
    expect(submit).not.toHaveBeenCalled();
    expect(choose).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", {name: "Receive results"}));
    expect(fireEvent.keyDown(input, {key: "Enter"})).toBe(false);
    expect(choose).toHaveBeenCalledExactlyOnceWith(["a"]);
  });

  it("puts a list without anything to pick away on Enter, so the next Enter reaches the form (PB-2103)", () => {
    wrap(<Combobox label="Parent" options={[]} value={[]} onChange={() => {}} />);
    const input = screen.getByRole("combobox", {name: "Parent"});
    fireEvent.focus(input);
    expect(screen.getByRole("listbox")).toBeTruthy();
    expect(fireEvent.keyDown(input, {key: "Enter"})).toBe(false);
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(input.getAttribute("aria-expanded")).toBe("false");
    // Not prevented: the browser submits the form.
    expect(fireEvent.keyDown(input, {key: "Enter"})).toBe(true);
    // Typing starts a new search.
    fireEvent.change(input, {target: {value: "x"}});
    expect(screen.getByRole("listbox")).toBeTruthy();
  });

  it.each([
    {updated: [options[1], options[0], options[2]], highlighted: "AL-2 Beta", chosen: ["b"]},
    {updated: [options[0], options[2]], highlighted: null, chosen: null},
  ])(
    "keeps the active option tied to its value after a result refresh ($highlighted)",
    ({updated, highlighted, chosen}) => {
      const choose = vi.fn();
      function Lookup() {
        const [items, setItems] = useState(options);
        return (
          <>
            <Combobox label="Parent" options={items} value={[]} onChange={choose} />
            <button type="button" onClick={() => setItems(updated)}>
              Receive results
            </button>
          </>
        );
      }
      wrap(<Lookup />);
      const input = screen.getByRole("combobox", {name: "Parent"});
      fireEvent.focus(input);
      fireEvent.keyDown(input, {key: "ArrowDown"});
      expect(screen.getByRole("option", {selected: true}).textContent).toBe("AL-2 Beta");

      fireEvent.click(screen.getByRole("button", {name: "Receive results"}));
      expect(screen.queryByRole("option", {selected: true})?.textContent ?? null).toBe(highlighted);
      fireEvent.keyDown(input, {key: "Enter"});
      if (chosen) expect(choose).toHaveBeenCalledExactlyOnceWith(chosen);
      else expect(choose).not.toHaveBeenCalled();
    },
  );

  it("filters, picks with the keyboard and removes chips", () => {
    wrap(<Harness />);
    const input = screen.getByRole("combobox", {name: "Prerequisites"});
    fireEvent.focus(input);
    fireEvent.change(input, {target: {value: "ga"}});
    expect(screen.getAllByRole("option").map(o => o.textContent)).toEqual(["AL-3 Gamma"]);
    fireEvent.keyDown(input, {key: "Enter"});
    expect(screen.getByText("AL-3 Gamma").closest(".chip")).toBeTruthy();
    fireEvent.keyDown(input, {key: "ArrowDown"});
    fireEvent.keyDown(input, {key: "ArrowDown"});
    fireEvent.keyDown(input, {key: "Enter"});
    expect(screen.getAllByRole("listitem").map(li => li.textContent)).toEqual(["AL-2 Beta", "AL-3 Gamma"]);
    fireEvent.click(screen.getByRole("button", {name: "Remove AL-3 Gamma"}));
    fireEvent.keyDown(input, {key: "Backspace"});
    expect(screen.queryByRole("listitem")).toBeNull();
  });
});

describe("dialog", () => {
  it("has a labelled title and a close button", () => {
    const onClose = vi.fn();
    wrap(
      <Dialog title="Delete milestone" onClose={onClose}>
        Sure?
      </Dialog>,
    );
    const dialog = document.querySelector("dialog")!;
    expect(document.getElementById(dialog.getAttribute("aria-labelledby")!)!.textContent).toBe("Delete milestone");
    fireEvent.click(screen.getByRole("button", {name: "Close", hidden: true}));
    expect(onClose).toHaveBeenCalled();
  });
});

describe("drawer keyboard", () => {
  it("leaves a filled text field on the first Escape and closes on the next", () => {
    const onClose = vi.fn();
    wrap(
      <Dialog title="Edit" onClose={onClose}>
        <Input label="Title" defaultValue="Draft" />
      </Dialog>,
    );
    const dialog = document.querySelector("dialog")!;
    const field = screen.getByLabelText("Title");
    field.focus();
    const first = fireEvent.keyDown(field, {key: "Escape"});
    expect(first).toBe(false); // default prevented: the dialog does not cancel
    expect(document.activeElement).not.toBe(field); // focus moves to the dialog (jsdom has no open dialog to focus)
    expect(fireEvent.keyDown(dialog, {key: "Escape"})).toBe(true);
    fireEvent(dialog, new Event("cancel", {cancelable: true}));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("tabs", () => {
  function Harness() {
    const [tab, setTab] = useState<"a" | "b" | "c">("a");
    return (
      <Tabs
        label="Sections"
        active={tab}
        onChange={setTab}
        tabs={[
          {id: "a", label: "Alpha"},
          {id: "b", label: "Beta", badge: "1/2"},
          {id: "c", label: "Gamma"},
        ]}
      >
        Panel {tab}
      </Tabs>
    );
  }
  it("uses one tab stop, arrow keys and labelled panels", () => {
    wrap(<Harness />);
    const tabs = screen.getAllByRole("tab");
    expect(tabs.map(x => x.tabIndex)).toEqual([0, -1, -1]);
    tabs[0].focus();
    fireEvent.keyDown(tabs[0], {key: "ArrowLeft"});
    expect(document.activeElement).toBe(screen.getByRole("tab", {name: "Gamma"}));
    fireEvent.keyDown(document.activeElement!, {key: "Home"});
    fireEvent.keyDown(document.activeElement!, {key: "ArrowRight"});
    const beta = screen.getByRole("tab", {name: /Beta/});
    expect(beta.getAttribute("aria-selected")).toBe("true");
    expect(screen.getByRole("tabpanel", {name: /Beta/}).textContent).toBe("Panel b");
  });
});

describe("toast", () => {
  it("announces and disappears", () => {
    vi.useFakeTimers();
    function Trigger() {
      const show = useToast();
      return <button onClick={() => show("Plan saved")}>go</button>;
    }
    wrap(<Trigger />);
    fireEvent.click(screen.getByText("go"));
    expect(screen.getByRole("status").textContent).toContain("Plan saved");
    act(() => {
      vi.advanceTimersByTime(1100);
    });
    expect(screen.getByRole("status").textContent).not.toContain("Plan saved");
    vi.useRealTimers();
  });
});

describe("toast with an action (PB-2103)", () => {
  const undo = vi.fn();
  function Trigger() {
    const show = useToast();
    return <button onClick={() => show("Card moved", {action: {label: "Undo", run: undo}})}>go</button>;
  }
  const wait = (ms: number) => act(() => void vi.advanceTimersByTime(ms));
  const shown = () => !!screen.queryByText("Card moved");
  beforeEach(() => {
    vi.useFakeTimers();
    undo.mockClear();
    wrap(<Trigger />);
    screen.getByText("go").focus();
    fireEvent.click(screen.getByText("go"));
  });
  afterEach(() => void vi.useRealTimers());

  it("disappears by itself after twice the usual time", () => {
    wait(1900);
    expect(shown()).toBe(true);
    wait(200);
    expect(shown()).toBe(false);
  });
  it("stays while it is pointed at", () => {
    const toast = screen.getByText("Card moved").parentElement!;
    fireEvent.mouseEnter(toast);
    wait(60_000);
    expect(shown()).toBe(true);
    fireEvent.mouseLeave(toast);
    wait(1900);
    expect(shown()).toBe(true);
    wait(200);
    expect(shown()).toBe(false);
  });
  it("stays while it has focus, and gives focus back once it is used", () => {
    const button = screen.getByRole("button", {name: "Undo"});
    act(() => button.focus());
    wait(60_000);
    expect(shown()).toBe(true);
    fireEvent.click(button);
    expect(shown()).toBe(false);
    expect(undo).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(screen.getByText("go"));
  });
  it("goes on counting when focus leaves it", () => {
    act(() => screen.getByRole("button", {name: "Undo"}).focus());
    act(() => screen.getByText("go").focus());
    wait(2100);
    expect(shown()).toBe(false);
  });
});

describe("dates", () => {
  it("show relative time with the exact time as tooltip", () => {
    vi.useFakeTimers({now: new Date("2026-12-10T12:00:00Z"), toFake: ["Date"]});
    wrap(<RelativeTime value="2026-12-10T11:00:00Z" />, "nl");
    const time = document.querySelector("time")!;
    expect(time.textContent).toBe("1 uur geleden");
    expect(time.getAttribute("title")).toMatch(/10 dec 2026.*12:00/);
    vi.useRealTimers();
  });
  it("mark overdue deadlines with text", () => {
    vi.useFakeTimers({now: new Date("2026-12-10T12:00:00Z"), toFake: ["Date"]});
    wrap(
      <>
        <DueDate value="2026-12-01" />
        <DueDate value={null} empty />
        <DueDate value={null} />
      </>,
    );
    expect(document.body.textContent?.match(/No deadline/g)).toHaveLength(1);
    expect(document.body.textContent).toContain("1 Dec 2026 · overdue");
    expect(document.body.textContent).toContain("No deadline");
    vi.useRealTimers();
  });
});

describe("dialog focus", () => {
  it("keeps an autofocused field focused and returns focus to the opener", () => {
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
      this.open = true;
    };
    HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
      this.open = false;
    };
    // Like a browser, showModal() moves focus to the first focusable element.
    const showModal = vi.spyOn(HTMLDialogElement.prototype, "showModal").mockImplementation(function (
      this: HTMLDialogElement,
    ) {
      this.open = true;
      this.querySelector<HTMLElement>("button")?.focus();
    });
    function Opener() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button onClick={() => setOpen(true)}>Open</button>
          {open && (
            <Dialog title="Search" onClose={() => setOpen(false)}>
              <input aria-label="Query" data-autofocus />
            </Dialog>
          )}
        </>
      );
    }
    wrap(<Opener />);
    const opener = screen.getByRole("button", {name: "Open"});
    opener.focus();
    fireEvent.click(opener);
    expect(document.activeElement).toBe(screen.getByLabelText("Query"));
    fireEvent.click(screen.getByRole("button", {name: "Close"}));
    expect(document.activeElement).toBe(opener);
    showModal.mockRestore();
  });
});
