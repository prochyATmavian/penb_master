/* Deterministic adapter tests. These are not a live DEKSOFT E2E run. */
const assert = require("node:assert/strict");
const { test, before } = require("node:test");
let rawExecutor;
let executor;
const defaultContext = {
  target_case_id: "Synthetic Test",
  preconditions: [{ selector: "test-case-title", text: "Synthetic Test" }],
};
before(async () => {
  ({ DeksoftCuaExecutor: rawExecutor } = await import("./cua_executor.js"));
  executor = { ...rawExecutor, applySection: (tab, actions, options = {}) => rawExecutor.applySection(tab, actions, { ...defaultContext, ...options }) };
});

class Element {
  constructor(selector, label, value, options = {}) {
    this.selector = selector;
    this.label = label;
    this.value = value;
    this.type = options.type ?? "text";
    this.tagName = options.tag ?? "INPUT";
    this.model = options.model ?? selector;
    this.visible = options.visible ?? true;
    this.disabled = options.disabled ?? false;
    this.readOnly = options.readonly ?? false;
    this.checked = options.checked ?? false;
    this.options = options.options ?? [];
    this.attributes = options.attributes ?? {};
    this.innerText = options.text ?? label;
    this.id = "";
    this.name = "";
    this.dropWrite = false;
  }
  getClientRects() {
    let ancestor = this;
    while (ancestor) {
      if (!ancestor.visible) return [];
      ancestor = ancestor.parentElement;
    }
    return [{}];
  }
  getBoundingClientRect() { return this.bbox ?? { x: 10, y: 10, width: 100, height: 20 }; }
  hasAttribute(name) { return Object.hasOwn(this.attributes, name) || name === "ng-model"; }
  getAttribute(name) { return Object.hasOwn(this.attributes, name) ? this.attributes[name] : name === "ng-model" ? this.model : null; }
  closest() { return { innerText: this.label + " m²", querySelector: () => ({ innerText: this.label }) }; }
}

function fakeTab(elements, { scrollingRoot = null, onScroll = null, onRefresh = null } = {}) {
  const calls = [];
  let focused = null;
  const caseTitle = new Element("test-case-title", "", null, { tag: "DIV", text: "Synthetic Test" });
  const allElements = [...elements];
  for (const element of elements) {
    let ancestor = element.parentElement;
    while (ancestor) {
      if (!allElements.includes(ancestor)) allElements.push(ancestor);
      ancestor = ancestor.parentElement;
    }
  }
  function lookup(selector) {
    if (selector === "test-case-title") return [caseTitle];
    if (selector === "input,select,textarea") return elements.filter(e => ["INPUT", "SELECT", "TEXTAREA"].includes(e.tagName));
    const direct = allElements.filter(e => e.selector === selector);
    if (direct.length) return direct;
    const tokenPattern = /([a-z][a-z0-9-]*)?\[([a-z][a-z0-9-]*)="((?:\\[a-f0-9]{1,6}\s?|\\.|[^"\\])*)"\]/gu;
    const tokens = [...selector.matchAll(tokenPattern)];
    if (!tokens.length || selector.replace(tokenPattern, "").trim()) return [];
    const decode = value => {
      let result = "";
      for (let index = 0; index < value.length; index++) {
        if (value[index] !== "\\") { result += value[index]; continue; }
        index++;
        const hex = /^[a-f0-9]{1,6}/iu.exec(value.slice(index));
        if (hex) {
          result += String.fromCodePoint(parseInt(hex[0], 16));
          index += hex[0].length - 1;
          if (/\s/u.test(value[index + 1] ?? "")) index++;
        } else result += value[index] ?? "";
      }
      return result;
    };
    const matchesToken = (element, token) => (!token[1] || element.tagName.toLowerCase() === token[1]) && String(element.getAttribute(token[2])) === decode(token[3]);
    return allElements.filter(element => {
      if (!matchesToken(element, tokens[tokens.length - 1])) return false;
      let ancestor = element.parentElement;
      for (let index = tokens.length - 2; index >= 0; index--) {
        while (ancestor && !matchesToken(ancestor, tokens[index])) ancestor = ancestor.parentElement;
        if (!ancestor) return false;
        ancestor = ancestor.parentElement;
      }
      return true;
    });
  }
  return {
    calls,
    async getAXState(options) {
      assert.deepEqual(options, { emit: false });
      if (onRefresh) onRefresh();
      return "Rendered state refreshed";
    },
    async scroll(point, direction, pages) {
      calls.push(["scroll", point, direction, pages]);
      if (onScroll) onScroll(point, direction, pages);
    },
    async getScreenshot() {
      calls.push(["screenshot"]);
      for (const field of elements) if (field.afterScreenshot) field.afterScreenshot();
      return new Uint8Array();
    },
    async click([x, y]) {
      calls.push(["nativeClick", x, y]);
      focused = elements.find(field => {
        const rect = field.getBoundingClientRect();
        return field.visible && x >= rect.x && x <= rect.x + rect.width && y >= rect.y && y <= rect.y + rect.height;
      });
      if (!focused) throw new Error("No native target");
      if (focused.type === "checkbox") focused.checked = !focused.checked;
      if (focused.tagName === "BUTTON" && focused.afterClick) focused.afterClick();
    },
    async pressKey(index, key) {
      calls.push(["nativeKey", index, key]);
      if (focused?.tagName === "SELECT") {
        const enabled = focused.options.filter(option => !option.disabled);
        let selectedIndex = enabled.findIndex(option => option.selected);
        if (key === "Home") selectedIndex = 0;
        if (key === "Down") selectedIndex = Math.min(selectedIndex + 1, enabled.length - 1);
        if (["Home", "Down"].includes(key)) {
          for (const option of focused.options) option.selected = option === enabled[selectedIndex];
          focused.value = enabled[selectedIndex].value;
        }
      }
    },
    async paste(index, text, options) {
      calls.push(["nativePaste", index, text, options]);
      if (!focused) throw new Error("No native focus");
      focused.value = text;
    },
    playwright: {
      async evaluate(fn, arg) {
        const oldDocument = global.document;
        const oldStyle = global.getComputedStyle;
        const oldWindow = global.window;
        global.document = { querySelectorAll: lookup, scrollingElement: scrollingRoot };
        global.getComputedStyle = element => ({ visibility: "visible", overflowX: "visible", overflowY: "visible", ...element.style });
        global.window = { innerWidth: 1000, innerHeight: 800 };
        try { return fn(arg); }
        finally { global.document = oldDocument; global.getComputedStyle = oldStyle; global.window = oldWindow; }
      },
      locator(selector) {
        const field = lookup(selector)[0];
        return {
          async fill(value) {
            calls.push(["fill", selector, value]);
            if (field.fail) throw new Error("Injected driver failure");
            if (!field.dropWrite) field.value = value;
            if (field.afterFill) field.afterFill();
          },
          async press(key) { calls.push(["press", selector, key]); },
          async setChecked(value) {
            calls.push(["setChecked", selector, value]);
            if (field.fail) throw new Error("Injected driver failure");
            field.checked = value;
          },
          async selectOption({ value }) {
            calls.push(["selectOption", selector, value]);
            if (field.fail) throw new Error("Injected driver failure");
            field.value = value;
            for (const option of field.options) option.selected = option.value === value;
          },
          async click() {
            calls.push(["click", selector]);
            if (field.fail) throw new Error("Injected click failure");
            if (field.afterClick) field.afterClick();
          },
        };
      },
    },
  };
}

function action(overrides = {}) {
  return { key: "zone.area", section: "zone", object_id: "z1", selector: "area", label: "Plocha", control: "number", value: "25", unit: "m2", enum_options: [], ...overrides };
}

test("inspection excludes hidden/password values and marks duplicate selectors", async () => {
  const tab = fakeTab([
    new Element("area", "Plocha", "20"),
    new Element("other", "Jiná plocha", "30", { model: "area" }),
    new Element("secret", "Password", "do-not-return", { type: "password" }),
    new Element("hidden", "Hidden", "do-not-return", { visible: false }),
  ]);
  const capture = await executor.inspectRenderedForm(tab);
  assert.equal(capture.fields.length, 2);
  assert.equal(capture.fields[0].selector_unique, false);
  assert.equal(capture.persistence_verified, false);
  assert.ok(!JSON.stringify(capture).includes("do-not-return"));
});

test("fills a numeric text control and performs immediate readback only", async () => {
  const tab = fakeTab([new Element("area", "Plocha", "20")]);
  const receipt = await executor.applySection(tab, [action()]);
  assert.deepEqual(tab.calls, [["fill", "area", "25"], ["press", "area", "Tab"]]);
  assert.equal(receipt.fields[0].value, "25");
  assert.equal(receipt.fields[0].unit_check, "binding_contract");
  assert.equal(receipt.stage, "applied");
  assert.equal(receipt.persistence_verified, false);
  assert.equal(receipt.calculation_performed, false);
});

test("whole-batch preflight prevents an earlier write when later label is wrong", async () => {
  const tab = fakeTab([new Element("area", "Plocha", "20"), new Element("volume", "Objem", "50")]);
  await assert.rejects(() => executor.applySection(tab, [action(), action({ key: "zone.volume", selector: "volume", label: "Wrong label" })]), { code: "semantic_label_changed" });
  assert.deepEqual(tab.calls, []);
});

test("ambiguous visible control blocks before mutation", async () => {
  const tab = fakeTab([new Element("area", "Plocha", "20"), new Element("area", "Plocha", "21")]);
  await assert.rejects(() => executor.applySection(tab, [action()]), { code: "ambiguous_or_missing_control" });
  assert.deepEqual(tab.calls, []);
});

test("select requires exact native value and visible label, not numeric coercion", async () => {
  const element = new Element("type", "Typ", "number:1", { tag: "SELECT", type: "select-one", options: [
    { value: "number:1", label: "Stávající", text: "Stávající", selected: true, disabled: false },
    { value: "number:2", label: "Návrhový", text: "Návrhový", selected: false, disabled: false },
  ] });
  const tab = fakeTab([element]);
  const binding = action({ selector: "type", label: "Typ", control: "select", value: "2", choice_label: "Návrhový", enum_options: [{ value: "number:1", label: "Stávající" }, { value: "number:2", label: "Návrhový" }] });
  await assert.rejects(() => executor.applySection(tab, [binding]), { code: "unregistered_choice" });
  assert.deepEqual(tab.calls, []);
  const receipt = await executor.applySection(tab, [{ ...binding, value: "number:2" }]);
  assert.deepEqual(tab.calls, [["selectOption", "type", "number:2"]]);
  assert.equal(receipt.fields[0].choice_label, "Návrhový");
});

test("changed option text blocks even when numeric option value survived", async () => {
  const tab = fakeTab([new Element("type", "Typ", "1", { tag: "SELECT", options: [
    { value: "1", text: "Different meaning", selected: true },
  ] })]);
  await assert.rejects(() => executor.applySection(tab, [action({ selector: "type", label: "Typ", control: "select", value: "1", choice_label: "Stávající", enum_options: [{ value: "1", label: "Stávající" }] })]), { code: "select_options_changed" });
  assert.deepEqual(tab.calls, []);
});

test("explicit empty string clears text; zero and false are not omitted", async () => {
  const tab = fakeTab([new Element("area", "Plocha", "20"), new Element("name", "Název", "Old"), new Element("flag", "Povolit", "", { type: "checkbox", checked: true })]);
  const receipt = await executor.applySection(tab, [action({ value: "0" }), action({ key: "name", selector: "name", label: "Název", control: "text", value: "", unit: null }), action({ key: "flag", selector: "flag", label: "Povolit", control: "checkbox", value: false, unit: null })]);
  assert.equal(receipt.fields[0].value, "0");
  assert.equal(receipt.fields[1].value, "");
  assert.equal(receipt.fields[2].value, false);
});

test("locale decimal readback is normalized without floating-point equality", async () => {
  const tab = fakeTab([new Element("area", "Plocha", "2,500")]);
  const receipt = await executor.applySection(tab, [action({ value: "2.5" })]);
  assert.equal(tab.calls.length, 0);
  assert.equal(receipt.fields[0].value, "2.500");
  const exact = new Element("area", "Plocha", "9007199254740992");
  exact.dropWrite = true;
  await assert.rejects(() => executor.applySection(fakeTab([exact]), [action({ value: "9007199254740993" })]), { code: "immediate_readback_mismatch" });
});

test("new dependent form stops remaining actions with a partial receipt", async () => {
  const first = new Element("area", "Plocha", "20");
  const second = new Element("volume", "Objem", "50");
  const newField = new Element("new", "Nový parametr", "", { visible: false });
  first.afterFill = () => { newField.visible = true; };
  const tab = fakeTab([first, second, newField]);
  await assert.rejects(() => executor.applySection(tab, [action(), action({ key: "zone.volume", selector: "volume", label: "Objem" })]), error => {
    assert.equal(error.code, "form_structure_changed");
    assert.equal(error.details.applied_fields.length, 1);
    assert.equal(error.details.persistence_verified, false);
    return true;
  });
  assert.ok(!tab.calls.some(call => call[1] === "volume"));
});

test("driver failure does not retry or escalate to injected page mutation", async () => {
  const first = new Element("area", "Plocha", "20");
  first.fail = true;
  const tab = fakeTab([first]);
  await assert.rejects(() => executor.applySection(tab, [action()]), error => {
    assert.equal(error.code, "ui_action_failed");
    assert.equal(error.details.applied_fields.length, 0);
    return true;
  });
  assert.equal(tab.calls.length, 1);
});

test("disabled/read-only controls may be captured but not mutated", async () => {
  const tab = fakeTab([new Element("area", "Plocha", "20", { readonly: true })]);
  assert.equal((await executor.captureSection(tab, [action()])).fields[0].value, "20");
  await assert.rejects(() => executor.applySection(tab, [action()]), { code: "control_not_writable" });
  assert.deepEqual(tab.calls, []);
});

test("visible unit expectation is checked before mutation", async () => {
  const tab = fakeTab([new Element("area", "Plocha", "20")]);
  await assert.rejects(() => executor.applySection(tab, [action({ unit_label: "m³" })]), { code: "unit_label_changed" });
  assert.deepEqual(tab.calls, []);
  const capture = await executor.captureSection(tab, [action({ unit_label: "m²" })]);
  assert.equal(capture.fields[0].unit_check, "visible_label");
});

test("navigation/save/reopen steps require visible pre- and postconditions", async () => {
  const title = new Element("title", "", null, { tag: "DIV", text: "Test copy" });
  const save = new Element("save", "", null, { tag: "BUTTON", text: "Uložit" });
  const status = new Element("status", "", null, { tag: "DIV", text: "Neuloženo" });
  save.afterClick = () => { status.innerText = "Soubor uložen"; };
  const tab = fakeTab([title, save, status]);
  const step = { kind: "save", selector: "save", label: "Uložit", preconditions: [{ selector: "title", text: "Test copy" }], postconditions: [{ selector: "status", text: "Soubor uložen" }] };
  const receipt = await executor.performUiStep(tab, step);
  assert.equal(receipt.visible_postconditions_passed, true);
  assert.equal(receipt.persistence_verified, false);
  await assert.rejects(() => executor.performUiStep(tab, { ...step, preconditions: [] }), { code: "missing_ui_guards" });
  assert.equal(tab.calls.length, 1);
});

test("failed save postcondition is not a successful save receipt", async () => {
  const title = new Element("title", "", null, { tag: "DIV", text: "Test copy" });
  const save = new Element("save", "", null, { tag: "BUTTON", text: "Uložit" });
  const status = new Element("status", "", null, { tag: "DIV", text: "Neuloženo" });
  const tab = fakeTab([title, save, status]);
  await assert.rejects(() => executor.performUiStep(tab, { kind: "save", selector: "save", label: "Uložit", preconditions: [{ selector: "title", text: "Test copy" }], postconditions: [{ selector: "status", text: "Soubor uložen" }] }), { code: "ui_guard_failed" });
  assert.equal(tab.calls.length, 1);
});

const nativeOptions = { native_fallback: { enabled: true, select_all_key: "super+a" } };

test("explicit native fallback captures screenshot and rechecks the unique in-viewport target", async () => {
  const field = new Element("area", "Plocha", "20");
  field.fail = true;
  const tab = fakeTab([field]);
  const receipt = await executor.applySection(tab, [action()], nativeOptions);
  assert.equal(receipt.fields[0].value, "25");
  assert.equal(receipt.fields[0].interaction_method, "native_fallback");
  assert.deepEqual(tab.calls, [
    ["fill", "area", "25"], ["screenshot"], ["nativeClick", 60, 20],
    ["nativeKey", null, "super+a"], ["nativePaste", null, "25", { format: "text" }], ["nativeKey", null, "Tab"],
  ]);
  assert.equal(receipt.persistence_verified, false);
});

test("native fallback refuses out-of-viewport targets instead of guessing scroll coordinates", async () => {
  const field = new Element("area", "Plocha", "20");
  field.fail = true;
  field.bbox = { x: -5, y: 10, width: 100, height: 20 };
  const tab = fakeTab([field]);
  await assert.rejects(() => executor.applySection(tab, [action()], nativeOptions), { code: "native_target_outside_viewport" });
  assert.ok(!tab.calls.some(call => call[0] === "nativeClick" || call[0] === "screenshot"));
});

test("native fallback refuses a target moved during screenshot capture", async () => {
  const field = new Element("area", "Plocha", "20");
  field.fail = true;
  field.afterScreenshot = () => { field.bbox = { x: 30, y: 10, width: 100, height: 20 }; };
  const tab = fakeTab([field]);
  await assert.rejects(() => executor.applySection(tab, [action()], nativeOptions), { code: "native_target_moved" });
  assert.ok(!tab.calls.some(call => call[0] === "nativeClick"));
});

test("native fallback rechecks the semantic label after screenshot", async () => {
  const field = new Element("area", "Plocha", "20");
  field.fail = true;
  field.afterScreenshot = () => { field.label = "Objem"; };
  const tab = fakeTab([field]);
  await assert.rejects(() => executor.applySection(tab, [action()], nativeOptions), { code: "semantic_label_changed" });
  assert.ok(!tab.calls.some(call => call[0] === "nativeClick"));
});

test("native select navigation uses only captured enabled option order", async () => {
  const field = new Element("type", "Typ", "number:1", { tag: "SELECT", type: "select-one", options: [
    { value: "", text: "", disabled: true, selected: false },
    { value: "number:1", text: "Stávající", disabled: false, selected: true },
    { value: "number:2", text: "Návrhový", disabled: false, selected: false },
  ] });
  field.fail = true;
  const tab = fakeTab([field]);
  const receipt = await executor.applySection(tab, [action({ selector: "type", label: "Typ", control: "select", value: "number:2", choice_label: "Návrhový", enum_options: [{ value: "number:1", label: "Stávající" }, { value: "number:2", label: "Návrhový" }] })], nativeOptions);
  assert.equal(receipt.fields[0].choice_label, "Návrhový");
  assert.equal(tab.calls.filter(call => call[0] === "nativeKey" && call[2] === "Down").length, 1);
});

test("native checkbox fallback toggles only after an observed mismatch", async () => {
  const field = new Element("flag", "Povolit", "", { type: "checkbox", checked: true });
  field.fail = true;
  const tab = fakeTab([field]);
  const receipt = await executor.applySection(tab, [action({ selector: "flag", label: "Povolit", control: "checkbox", value: false })], nativeOptions);
  assert.equal(receipt.fields[0].value, false);
  assert.equal(tab.calls.filter(call => call[0] === "nativeClick").length, 1);
  assert.equal(tab.calls.filter(call => call[0] === "nativePaste").length, 0);
});

test("native fallback requires the platform select-all chord and cannot enable itself", async () => {
  const field = new Element("area", "Plocha", "20");
  field.fail = true;
  const tab = fakeTab([field]);
  await assert.rejects(() => executor.applySection(tab, [action()], { native_fallback: { enabled: true } }), { code: "native_fallback_not_configured" });
  assert.ok(!tab.calls.some(call => call[0] === "nativeClick"));
});

test("a target case and visible context precondition are mandatory before writing", async () => {
  const tab = fakeTab([new Element("area", "Plocha", "20")]);
  await assert.rejects(() => rawExecutor.applySection(tab, [action()]), { code: "missing_target_case" });
  await assert.rejects(() => rawExecutor.applySection(tab, [action()], { target_case_id: "Synthetic Test" }), { code: "missing_ui_guards" });
  await assert.rejects(() => executor.applySection(tab, [action()], { preconditions: [{ selector: "test-case-title", text: "A different case" }] }), { code: "ui_guard_failed" });
  assert.deepEqual(tab.calls, []);
});

test("navigation native fallback still checks context, fresh target and save postcondition", async () => {
  const save = new Element("save", "", null, { tag: "BUTTON", text: "Uložit" });
  save.fail = true;
  const status = new Element("status", "", null, { tag: "DIV", text: "Neuloženo" });
  status.bbox = { x: 10, y: 100, width: 100, height: 20 };
  save.afterClick = () => { status.innerText = "Soubor uložen"; };
  const tab = fakeTab([save, status]);
  const receipt = await executor.performUiStep(tab, { kind: "save", selector: "save", label: "Uložit", preconditions: defaultContext.preconditions, postconditions: [{ selector: "status", text: "Soubor uložen" }] }, nativeOptions);
  assert.equal(receipt.interaction_method, "native_fallback");
  assert.equal(receipt.persistence_verified, false);
  assert.deepEqual(tab.calls, [["click", "save"], ["screenshot"], ["nativeClick", 60, 20]]);
});

test("unsupported action control types cannot reach a browser mutation", async () => {
  const tab = fakeTab([new Element("area", "Plocha", "20")]);
  await assert.rejects(() => executor.applySection(tab, [action({ control: "other" })]), { code: "invalid_binding" });
  assert.deepEqual(tab.calls, []);
});

function scrollContainer(rect, contentHeight, parent = null) {
  const element = new Element("scroll", "", null, { tag: "DIV" });
  element.bbox = rect;
  element.scrollHeight = contentHeight;
  element.clientHeight = rect.height;
  element.scrollTop = 0;
  element.style = { overflowY: "auto" };
  element.parentElement = parent;
  return element;
}

test("reveal uses only bounded CUA scrolls with screenshots and fresh rendered layout", async () => {
  const container = scrollContainer({ x: 0, y: 0, width: 500, height: 300 }, 1200);
  const field = new Element("area", "Plocha", "20");
  field.bbox = { x: 50, y: 650, width: 100, height: 20 };
  field.parentElement = container;
  const tab = fakeTab([field], { onScroll(point, direction, pages) {
    const movement = (direction === "down" ? 1 : -1) * pages * container.clientHeight;
    container.scrollTop += movement;
    field.bbox.y -= movement;
  } });
  const receipt = await executor.revealBinding(tab, action(), { preconditions: defaultContext.preconditions, max_scrolls: 5 });
  assert.equal(receipt.status, "revealed");
  assert.equal(receipt.persistence_verified, false);
  assert.equal(receipt.scrolls.length, 2);
  assert.equal(tab.calls.filter(call => call[0] === "screenshot").length, 2);
  assert.ok(tab.calls.every(call => ["screenshot", "scroll"].includes(call[0])));
  assert.ok(receipt.bbox.y + receipt.bbox.height <= 300);
});

test("reveal scrolls the visible outer container before an offscreen inner one", async () => {
  const outer = scrollContainer({ x: 0, y: 0, width: 800, height: 500 }, 2000);
  const inner = scrollContainer({ x: 100, y: 600, width: 400, height: 200 }, 400, outer);
  const field = new Element("area", "Plocha", "20");
  field.bbox = { x: 120, y: 900, width: 100, height: 20 };
  field.parentElement = inner;
  const tab = fakeTab([field], { onScroll([x, y], direction, pages) {
    const useInner = x >= inner.bbox.x && x <= inner.bbox.x + inner.bbox.width && y >= inner.bbox.y && y <= inner.bbox.y + inner.bbox.height;
    const target = useInner ? inner : outer;
    const movement = (direction === "down" ? 1 : -1) * pages * target.clientHeight;
    target.scrollTop += movement;
    field.bbox.y -= movement;
    if (!useInner) inner.bbox.y -= movement;
  } });
  const receipt = await executor.revealBinding(tab, action(), { preconditions: defaultContext.preconditions, max_scrolls: 6 });
  assert.equal(receipt.status, "revealed");
  assert.equal(receipt.scrolls.length, 2);
  assert.ok(outer.scrollTop > 0 && inner.scrollTop > 0);
});

test("reveal stops after a no-op scroll instead of retrying indefinitely", async () => {
  const container = scrollContainer({ x: 0, y: 0, width: 500, height: 300 }, 1200);
  const field = new Element("area", "Plocha", "20");
  field.bbox = { x: 50, y: 650, width: 100, height: 20 };
  field.parentElement = container;
  const tab = fakeTab([field]);
  await assert.rejects(() => executor.revealBinding(tab, action(), { preconditions: defaultContext.preconditions, max_scrolls: 5 }), { code: "reveal_no_progress" });
  assert.equal(tab.calls.filter(call => call[0] === "scroll").length, 1);
});

test("reveal honors its scroll budget", async () => {
  const container = scrollContainer({ x: 0, y: 0, width: 500, height: 300 }, 5000);
  const field = new Element("area", "Plocha", "20");
  field.bbox = { x: 50, y: 3000, width: 100, height: 20 };
  field.parentElement = container;
  const tab = fakeTab([field], { onScroll(point, direction, pages) {
    container.scrollTop += pages * 300;
    field.bbox.y -= pages * 300;
  } });
  await assert.rejects(() => executor.revealBinding(tab, action(), { preconditions: defaultContext.preconditions, max_scrolls: 1 }), { code: "reveal_scroll_limit" });
  assert.equal(tab.calls.filter(call => call[0] === "scroll").length, 1);
});

test("reveal does not scroll without context proof or a visible scrollable ancestor", async () => {
  const field = new Element("area", "Plocha", "20");
  field.bbox = { x: 50, y: 1200, width: 100, height: 20 };
  const tab = fakeTab([field]);
  await assert.rejects(() => executor.revealBinding(tab, action()), { code: "missing_ui_guards" });
  await assert.rejects(() => executor.revealBinding(tab, action(), { preconditions: defaultContext.preconditions }), { code: "reveal_not_scrollable" });
  assert.deepEqual(tab.calls, []);
});

test("reveal blocks unsupported horizontal clipping", async () => {
  const container = scrollContainer({ x: 0, y: 0, width: 500, height: 300 }, 1200);
  const field = new Element("area", "Plocha", "20");
  field.bbox = { x: 450, y: 650, width: 100, height: 20 };
  field.parentElement = container;
  const tab = fakeTab([field]);
  await assert.rejects(() => executor.revealBinding(tab, action(), { preconditions: defaultContext.preconditions }), { code: "reveal_horizontal_required" });
  assert.deepEqual(tab.calls, []);
});

test("reveal rechecks layout after its screenshot before scrolling", async () => {
  const container = scrollContainer({ x: 0, y: 0, width: 500, height: 300 }, 1200);
  const field = new Element("area", "Plocha", "20");
  field.bbox = { x: 50, y: 650, width: 100, height: 20 };
  field.parentElement = container;
  field.afterScreenshot = () => { field.bbox.y += 100; container.scrollTop += 10; };
  const tab = fakeTab([field]);
  await assert.rejects(() => executor.revealBinding(tab, action(), { preconditions: defaultContext.preconditions }), { code: "reveal_layout_changed" });
  assert.equal(tab.calls.filter(call => call[0] === "scroll").length, 0);
});

test("native fallback refuses a control clipped by a scroll container even inside viewport", async () => {
  const container = scrollContainer({ x: 0, y: 0, width: 500, height: 200 }, 1200);
  const field = new Element("area", "Plocha", "20");
  field.bbox = { x: 50, y: 300, width: 100, height: 20 };
  field.parentElement = container;
  field.fail = true;
  const tab = fakeTab([field]);
  await assert.rejects(() => executor.applySection(tab, [action()], nativeOptions), { code: "native_target_clipped" });
  assert.equal(tab.calls.filter(call => call[0] === "nativeClick").length, 0);
});

test("reveal refreshes the CUA DOM cache after every scroll before measuring progress", async () => {
  const container = scrollContainer({ x: 0, y: 0, width: 500, height: 300 }, 1200);
  const field = new Element("area", "Plocha", "20");
  field.bbox = { x: 50, y: 650, width: 100, height: 20 };
  field.parentElement = container;
  let pendingMovement = 0;
  let refreshes = 0;
  const tab = fakeTab([field], {
    onScroll(point, direction, pages) { pendingMovement += (direction === "down" ? 1 : -1) * pages * 300; },
    onRefresh() {
      refreshes++;
      container.scrollTop += pendingMovement;
      field.bbox.y -= pendingMovement;
      pendingMovement = 0;
    },
  });
  const receipt = await executor.revealBinding(tab, action(), { preconditions: defaultContext.preconditions, max_scrolls: 5 });
  assert.equal(receipt.status, "revealed");
  assert.equal(receipt.scrolls.length, 2);
  assert.ok(refreshes >= 1 + receipt.scrolls.length * 2);
});

test("readback refuses a driver without the supported rendered-state refresh", async () => {
  const tab = fakeTab([new Element("area", "Plocha", "20")]);
  delete tab.getAXState;
  await assert.rejects(() => executor.applySection(tab, [action()]), { code: "state_refresh_unavailable" });
  assert.deepEqual(tab.calls, []);
});

test("blank current numeric fields are mismatches and accept prepared decimal or zero", async () => {
  for (const preparedValue of ["0.2", "0"]) {
    const tab = fakeTab([new Element("area", "Plocha", "")]);
    const receipt = await executor.applySection(tab, [action({ value: preparedValue })]);
    assert.equal(receipt.fields[0].value, preparedValue);
    assert.ok(tab.calls.some(call => call[0] === "fill" && call[2] === preparedValue));
  }
});

test("an invalid numeric post-write value fails readback after the attempted write", async () => {
  const field = new Element("area", "Plocha", "not-a-number");
  field.dropWrite = true;
  const tab = fakeTab([field]);
  await assert.rejects(() => executor.applySection(tab, [action({ value: "0.2" })]), { code: "immediate_readback_mismatch" });
  assert.deepEqual(tab.calls, [["fill", "area", "0.2"], ["press", "area", "Tab"]]);
});

function repeatedModelRows(titles, attributeSets = []) {
  return titles.map((title, index) => {
    const row = new Element("row-" + index, "", null, { tag: "TR", attributes: { title, ...attributeSets[index] } });
    const field = new Element("field-" + index, "Plocha", String(10 + index), { model: "value.zones[zone][1]" });
    field.parentElement = row;
    return { row, field };
  });
}

test("repeated child models are scoped only to observed unique nearest row titles", async () => {
  const rows = repeatedModelRows([
    "SYNTHETIC stěna U025 (Orientace S, Sklon 90°)",
    "SYNTHETIC stěna U025 (Orientace J, Sklon 90°)",
  ]);
  const tab = fakeTab(rows.map(row => row.field));
  const capture = await executor.inspectRenderedForm(tab);
  assert.equal(capture.fields.length, 2);
  for (const field of capture.fields) {
    assert.equal(field.selector_available, true);
    assert.equal(field.selector_unique, true);
    assert.equal(field.selector_reason, "unique_observed_ancestor");
    assert.equal(field.selector_scope.attribute, "title");
    assert.ok(field.selector.startsWith('tr[title="SYNTHETIC stěna U025'));
  }
  assert.notEqual(capture.fields[0].selector, capture.fields[1].selector);
  await executor.applySection(tab, [action({ selector: capture.fields[0].selector, value: "25" })]);
  assert.equal(rows[0].field.value, "25");
  assert.equal(rows[1].field.value, "11");
});

test("duplicate row titles leave repeated controls unavailable and raw matching stops", async () => {
  const rows = repeatedModelRows(["Duplicitní stěna", "Duplicitní stěna"]);
  const tab = fakeTab(rows.map(row => row.field));
  const capture = await executor.inspectRenderedForm(tab);
  for (const field of capture.fields) {
    assert.equal(field.selector, null);
    assert.equal(field.selector_available, false);
    assert.equal(field.selector_unique, false);
    assert.equal(field.selector_reason, "no_unique_observed_scope");
  }
  await assert.rejects(() => executor.applySection(tab, [action({ selector: capture.fields[0].unscoped_selector })]), { code: "ambiguous_or_missing_control" });
  assert.deepEqual(tab.calls, []);
});

test("unique observed data identifiers can scope rows when their titles are duplicated", async () => {
  const rows = repeatedModelRows(["Stěna", "Stěna"], [{ "data-row-id": "surface-N" }, { "data-row-id": "surface-S" }]);
  const tab = fakeTab(rows.map(row => row.field));
  const capture = await executor.inspectRenderedForm(tab);
  assert.equal(capture.fields[0].selector_scope.attribute, "data-row-id");
  assert.equal(capture.fields[0].selector_scope.value, "surface-N");
  assert.ok(capture.fields.every(field => field.selector_unique));
});

test("scoped selectors escape quotes, backslashes and line breaks in observed titles", async () => {
  const rows = repeatedModelRows(['Sever "quoted" \\ appendix\nŽluťoučký', "Jih"]);
  const tab = fakeTab(rows.map(row => row.field));
  const capture = await executor.inspectRenderedForm(tab);
  const binding = action({ selector: capture.fields[0].selector, value: "0" });
  assert.ok(binding.selector.includes('\\"quoted\\"'));
  assert.ok(binding.selector.includes("\\\\ appendix\\a Žluťoučký"));
  await executor.applySection(tab, [binding]);
  assert.equal(rows[0].field.value, "0");
  assert.equal(rows[1].field.value, "11");
});

test("a changed scoped row title blocks before writing another repeated object", async () => {
  const rows = repeatedModelRows(["Sever", "Jih"]);
  const tab = fakeTab(rows.map(row => row.field));
  const capture = await executor.inspectRenderedForm(tab);
  rows[0].row.attributes.title = "Jih";
  await assert.rejects(() => executor.applySection(tab, [action({ selector: capture.fields[0].selector })]), { code: "ambiguous_or_missing_control" });
  assert.deepEqual(tab.calls, []);
});
