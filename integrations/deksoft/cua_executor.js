/*
 * DEKSOFT rendered-form executor, v1.
 * Import the named DeksoftCuaExecutor export; pass an already selected CUA Tab.
 * It has no file, network, credential, Angular-scope or hidden-state access.
 * Current DOM readback is deliberately NOT evidence of persistence.
 */
var DeksoftCuaExecutor = (() => {
  const VERSION = "deksoft-cua-executor/v1";
  class ExecutorError extends Error {
    constructor(code, message, details = {}) {
      super(message);
      this.name = "DeksoftExecutorError";
      this.code = code;
      this.details = details;
    }
  }
  const normalizeLabel = value => String(value ?? "").normalize("NFC").replace(/\s+/gu, " ").trim();
  const now = () => new Date().toISOString();

  // Standalone function: CUA serializes it into a read-only rendered DOM scope.
  function inspectDOM({ selector, include_layout = false }) {
    const norm = value => String(value ?? "").normalize("NFC").replace(/\s+/gu, " ").trim();
    const escapeAttribute = value => String(value).replace(/\0/g, "\ufffd").replace(/\\/g, "\\\\")
      .replace(/"/g, '\\"').replace(/\n/g, "\\a ").replace(/\r/g, "\\d ").replace(/\f/g, "\\c ");
    const rendered = element => {
      const style = getComputedStyle(element);
      return element.getClientRects().length && style.visibility !== "hidden" &&
        style.visibility !== "collapse" && style.opacity !== "0" && element.type !== "password" && element.type !== "hidden";
    };
    const renderedMatches = candidate => Array.from(document.querySelectorAll(candidate)).filter(rendered);
    return Array.from(document.querySelectorAll(selector)).filter(rendered).map(element => {
      const tag = element.tagName.toUpperCase();
      const modelAttribute = element.hasAttribute("ng-model") ? "ng-model" :
        element.hasAttribute("data-ng-model") ? "data-ng-model" : null;
      const model = modelAttribute ? element.getAttribute(modelAttribute) : null;
      let suggestedSelector = null;
      if (model) suggestedSelector = tag.toLowerCase() + "[" + modelAttribute + '="' + escapeAttribute(model) + '"]';
      else if (element.id) suggestedSelector = '[id="' + escapeAttribute(element.id) + '"]';
      else if (element.name) suggestedSelector = tag.toLowerCase() + '[name="' + escapeAttribute(element.name) + '"]';
      const unscopedSelector = suggestedSelector;
      let selectorUnique = false;
      let selectorScope = null;
      if (suggestedSelector) {
        const matches = renderedMatches(suggestedSelector);
        selectorUnique = matches.length === 1 && matches[0] === element;
        if (!selectorUnique) {
          const ancestorAttributes = ["id", "data-testid", "data-test-id", "data-object-id", "data-row-id",
            "data-zone-id", "data-surface-id", "data-element-id", "data-id", "data-key", "data-uid", "title"];
          let ancestor = element.parentElement;
          while (ancestor && !selectorUnique) {
            for (const attribute of ancestorAttributes) {
              const value = ancestor.getAttribute(attribute);
              if (value === null || value === "") continue;
              const ancestorTag = /^[a-z][a-z0-9-]*$/.test(ancestor.tagName.toLowerCase()) ? ancestor.tagName.toLowerCase() : "";
              const ancestorSelector = ancestorTag + "[" + attribute + '="' + escapeAttribute(value) + '"]';
              const ancestorMatches = renderedMatches(ancestorSelector);
              if (ancestorMatches.length !== 1 || ancestorMatches[0] !== ancestor) continue;
              const scopedSelector = ancestorSelector + " " + unscopedSelector;
              const scopedMatches = renderedMatches(scopedSelector);
              if (scopedMatches.length === 1 && scopedMatches[0] === element) {
                suggestedSelector = scopedSelector;
                selectorUnique = true;
                selectorScope = { selector: ancestorSelector, attribute, value };
                break;
              }
            }
            ancestor = ancestor.parentElement;
          }
        }
      }
      if (!selectorUnique) suggestedSelector = null;
      const row = element.closest("tr");
      const label = row?.querySelector("td")?.innerText ??
        element.getAttribute("aria-label") ?? element.getAttribute("title") ?? "";
      const type = element.type ?? "";
      const control = tag === "SELECT" ? "select" : type === "checkbox" ? "checkbox" :
        type === "number" ? "number" : (tag === "INPUT" || tag === "TEXTAREA") ? "text" : "other";
      const options = tag === "SELECT" ? Array.from(element.options).map(option => ({
        value: option.value, label: norm(option.text), selected: option.selected, disabled: option.disabled,
      })) : [];
      const rect = element.getBoundingClientRect();
      const viewport = { width: window.innerWidth, height: window.innerHeight };
      let layout = {};
      if (include_layout) {
        const toRect = box => ({ x: box.x, y: box.y, width: box.width, height: box.height });
        const intersect = (a, b) => {
          const x = Math.max(a.x, b.x), y = Math.max(a.y, b.y);
          const right = Math.min(a.x + a.width, b.x + b.width);
          const bottom = Math.min(a.y + a.height, b.y + b.height);
          return right > x && bottom > y ? { x, y, width: right - x, height: bottom - y } : null;
        };
        const clips = [];
        const contexts = [];
        let ancestor = element.parentElement;
        const scrollingRoot = document.scrollingElement;
        while (ancestor) {
          const ancestorStyle = getComputedStyle(ancestor);
          const box = toRect(ancestor.getBoundingClientRect());
          const overflowY = ancestorStyle.overflowY;
          const overflowX = ancestorStyle.overflowX;
          const clipsContent = /^(auto|scroll|overlay|hidden|clip)$/.test(overflowY) ||
            /^(auto|scroll|overlay|hidden|clip)$/.test(overflowX);
          const clipIndex = clips.length;
          if (clipsContent && box.width > 0 && box.height > 0) clips.push(box);
          const canScroll = /^(auto|scroll|overlay)$/.test(overflowY) && ancestor.scrollHeight > ancestor.clientHeight + 1;
          if (canScroll && ancestor !== scrollingRoot) {
            contexts.push({
              kind: "ancestor", bbox: box, clip_index: clipIndex,
              scroll_top: ancestor.scrollTop, scroll_height: ancestor.scrollHeight,
              client_height: ancestor.clientHeight,
            });
          }
          ancestor = ancestor.parentElement;
        }
        const viewportRect = { x: 0, y: 0, width: viewport.width, height: viewport.height };
        if (scrollingRoot && scrollingRoot.scrollHeight > scrollingRoot.clientHeight + 1) {
          contexts.push({ kind: "document", bbox: viewportRect, clip_index: clips.length,
            scroll_top: scrollingRoot.scrollTop, scroll_height: scrollingRoot.scrollHeight,
            client_height: scrollingRoot.clientHeight });
        }
        for (const context of contexts) {
          let hitRect = intersect(context.bbox, viewportRect);
          for (const outerClip of clips.slice(context.clip_index + 1)) {
            if (hitRect) hitRect = intersect(hitRect, outerClip);
          }
          context.hit_rect = hitRect;
        }
        let visibleClip = viewportRect;
        for (const clip of clips) if (visibleClip) visibleClip = intersect(visibleClip, clip);
        layout = { clip_rects: clips, visible_clip: visibleClip, scroll_contexts: contexts };
      }
      return {
        selector: suggestedSelector, selector_unique: selectorUnique, selector_available: selectorUnique,
        selector_scope: selectorScope, unscoped_selector: unscopedSelector,
        selector_reason: selectorUnique ? (selectorScope ? "unique_observed_ancestor" : "unique_control") : "no_unique_observed_scope",
        tag, type, control, model_attribute: modelAttribute, model,
        label: norm(label), row_text: norm(row?.innerText ?? ""),
        value: control === "checkbox" ? element.checked : element.value ?? null,
        choice_label: options.find(option => option.selected)?.label ?? null,
        options, disabled: Boolean(element.disabled), readonly: Boolean(element.readOnly),
        bbox: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
        viewport, ...layout,
        semantic_text: norm(element.getAttribute("aria-label") || element.getAttribute("title") || element.innerText || ""),
      };
    });
  }

  async function readMatches(tab, selector, includeLayout = false) {
    if (typeof selector !== "string" || !selector.trim() || selector.length > 2000) {
      throw new ExecutorError("invalid_selector", "A concrete observed CSS selector is required.");
    }
    try {
      return await tab.playwright.evaluate(inspectDOM, { selector, include_layout: includeLayout });
    } catch (error) {
      throw new ExecutorError("dom_read_failed", "The rendered form could not be read; no lower-level fallback was attempted.", {
        selector, cause: String(error.message ?? error),
      });
    }
  }

  async function refreshRenderedState(tab) {
    if (typeof tab.getAXState !== "function") {
      throw new ExecutorError("state_refresh_unavailable", "The supported CUA state refresh is required before trusting rendered readback.");
    }
    await tab.getAXState({ emit: false });
  }

  async function inspectRenderedForm(tab) {
    await refreshRenderedState(tab);
    const fields = await readMatches(tab, "input,select,textarea");
    const counts = new Map();
    for (const field of fields) counts.set(field.selector, (counts.get(field.selector) ?? 0) + 1);
    return {
      schema_version: "deksoft-rendered-form/v1", executor_version: VERSION, observed_at: now(),
      persistence_verified: false,
      fields: fields.map(field => ({ ...field, selector_unique: field.selector_unique === true && field.selector !== null && counts.get(field.selector) === 1 })),
    };
  }

  function decimalText(value) {
    let text = String(value).trim();
    if (/^[+-]?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[,.]\d+)?(?:[eE][+-]?\d+)?$/u.test(text)) {
      text = text.replace(/[ \u00a0\u202f]/gu, "");
    }
    text = text.replace(",", ".");
    const match = /^([+-]?)(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(text);
    if (!match || !(match[2] || match[3]) || text.length > 1200) {
      throw new ExecutorError("non_numeric_value", "A finite decimal number was expected.", { value });
    }
    const exponent = Number(match[4] ?? 0) - (match[3] ?? "").length;
    if (!Number.isSafeInteger(exponent) || Math.abs(exponent) > 10000) {
      throw new ExecutorError("non_numeric_value", "Decimal exponent is outside the supported input range.", { value });
    }
    return text;
  }

  function canonicalDecimal(value) {
    const text = decimalText(value);
    const match = /^([+-]?)(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(text);
    let digits = (match[2] + (match[3] ?? "")).replace(/^0+/, "");
    if (!digits) return "0";
    let exponent = Number(match[4] ?? 0) - (match[3] ?? "").length;
    while (digits.endsWith("0")) { digits = digits.slice(0, -1); exponent++; }
    return (match[1] === "-" ? "-" : "") + digits + "e" + exponent;
  }

  async function observeBinding(tab, binding, { writable = false, include_layout = false } = {}) {
    if (!["text", "number", "select", "checkbox"].includes(binding.control) || typeof binding.label !== "string") {
      throw new ExecutorError("invalid_binding", "A registered control type and visible-label string are required.", { key: binding.key });
    }
    const matches = await readMatches(tab, binding.selector, include_layout);
    if (matches.length !== 1) {
      throw new ExecutorError("ambiguous_or_missing_control", "The binding must match exactly one visible control.", {
        key: binding.key, selector: binding.selector, visible_matches: matches.length,
      });
    }
    const field = matches[0];
    if (normalizeLabel(field.label) !== normalizeLabel(binding.label)) {
      throw new ExecutorError("semantic_label_changed", "The visible Czech field label differs from the registered binding.", {
        key: binding.key, expected: binding.label, observed: field.label,
      });
    }
    const compatible = binding.control === field.control ||
      (binding.control === "number" && field.control === "text" && field.tag === "INPUT");
    if (!compatible) {
      throw new ExecutorError("control_changed", "The rendered control type differs from the registered binding.", {
        key: binding.key, expected: binding.control, observed: field.control,
      });
    }
    if (writable && (field.disabled || field.readonly)) {
      throw new ExecutorError("control_not_writable", "A disabled or read-only field cannot be filled.", { key: binding.key });
    }
    if (binding.unit_label && !normalizeLabel(field.row_text).includes(normalizeLabel(binding.unit_label))) {
      throw new ExecutorError("unit_label_changed", "The expected visible unit label is missing.", { key: binding.key });
    }
    if (binding.control === "select") {
      if (!Array.isArray(binding.enum_options) || !binding.enum_options.length) {
        throw new ExecutorError("unregistered_select_options", "A select field requires observed native values and visible labels.", { key: binding.key });
      }
      for (const expected of binding.enum_options) {
        const observed = field.options.filter(option => option.value === expected.value &&
          normalizeLabel(option.label) === normalizeLabel(expected.label));
        if (observed.length !== 1) {
          throw new ExecutorError("select_options_changed", "A registered option is missing or ambiguous.", { key: binding.key, option: expected });
        }
      }
    }
    return field;
  }

  function checkDesiredValue(action, field) {
    if (action.control === "checkbox" && typeof action.value !== "boolean") {
      throw new ExecutorError("invalid_checkbox_value", "Checkbox values must be booleans.", { key: action.key });
    }
    if (action.control === "number") decimalText(action.value);
    if (action.control === "text" && typeof action.value !== "string") {
      throw new ExecutorError("invalid_text_value", "Text values must be explicit strings, including an explicit empty string to clear.", { key: action.key });
    }
    if (action.control === "select") {
      const selected = field.options.filter(option => option.value === action.value && !option.disabled &&
        normalizeLabel(option.label) === normalizeLabel(action.choice_label));
      const registered = action.enum_options.filter(option => option.value === action.value &&
        normalizeLabel(option.label) === normalizeLabel(action.choice_label));
      if (selected.length !== 1 || registered.length !== 1) {
        throw new ExecutorError("unregistered_choice", "The desired native option and Czech label must be explicitly registered.", { key: action.key });
      }
    }
  }

  function valueMatches(action, field) {
    if (action.control === "number") {
      const expected = canonicalDecimal(action.value);
      try { return expected === canonicalDecimal(field.value); }
      catch (error) {
        if (error instanceof ExecutorError && error.code === "non_numeric_value") return false;
        throw error;
      }
    }
    if (action.control === "checkbox") return action.value === field.value;
    if (action.control === "select") return action.value === field.value &&
      normalizeLabel(action.choice_label) === normalizeLabel(field.choice_label);
    return action.value === field.value;
  }

  function captureField(binding, field, observedAt) {
    return {
      key: binding.key, section: binding.section, object_id: binding.object_id,
      selector: binding.selector, label: field.label, control: binding.control,
      value: binding.control === "number" ? decimalText(field.value) : field.value,
      raw_value: field.value, unit: binding.unit ?? null, choice_label: field.choice_label,
      observed_at: observedAt,
      unit_check: binding.unit_label ? "visible_label" : "binding_contract",
      ...(binding.unit_label ? { unit_label: binding.unit_label } : {}),
    };
  }

  async function captureSection(tab, bindings) {
    if (!Array.isArray(bindings)) throw new ExecutorError("invalid_bindings", "Expected a binding array.");
    await refreshRenderedState(tab);
    const fields = [];
    for (const binding of bindings) {
      const observed = await observeBinding(tab, binding);
      fields.push(captureField(binding, observed, now()));
    }
    return {
      schema_version: "deksoft-rendered-section/v1", executor_version: VERSION,
      observed_at: now(), persistence_verified: false, fields,
    };
  }

  const structureSignature = snapshot => JSON.stringify(snapshot.fields.map(field => ({
    selector: field.selector, label: field.label, tag: field.tag, control: field.control,
    disabled: field.disabled, readonly: field.readonly,
    options: field.options.map(option => ({ value: option.value, label: option.label, disabled: option.disabled })),
  })));

  function requireNativeTargetInViewport(field, key) {
    const b = field.bbox;
    const v = field.viewport;
    if (!b || !v || ![b.x, b.y, b.width, b.height, v.width, v.height].every(Number.isFinite) ||
        b.width <= 0 || b.height <= 0 || b.x < 0 || b.y < 0 ||
        b.x + b.width > v.width || b.y + b.height > v.height) {
      throw new ExecutorError("native_target_outside_viewport", "Scroll and inspect the current UI before using native input; no coordinate guess was made.", { key, bbox: b, viewport: v });
    }
    if (field.visible_clip !== undefined) {
      const clip = field.visible_clip;
      if (!clip || b.x < clip.x || b.y < clip.y || b.x + b.width > clip.x + clip.width || b.y + b.height > clip.y + clip.height) {
        throw new ExecutorError("native_target_clipped", "Reveal the control inside its rendered scroll container before using native input.", { key, bbox: b, visible_clip: clip });
      }
    }
  }

  async function writeNativeFallback(tab, action, config) {
    if (!config || config.enabled !== true || !config.select_all_key) {
      throw new ExecutorError("native_fallback_not_configured", "Native fallback requires explicit opt-in and the platform select-all chord.");
    }
    await refreshRenderedState(tab);
    const before = await observeBinding(tab, action, { writable: true, include_layout: true });
    checkDesiredValue(action, before);
    if (valueMatches(action, before)) return "already_equal_after_driver_error";
    requireNativeTargetInViewport(before, action.key);
    // The host captures the screenshot, then the rendered target is re-read.
    await tab.getScreenshot();
    await refreshRenderedState(tab);
    const current = await observeBinding(tab, action, { writable: true, include_layout: true });
    requireNativeTargetInViewport(current, action.key);
    if (["x", "y", "width", "height"].some(key => Math.abs(current.bbox[key] - before.bbox[key]) > 1)) {
      throw new ExecutorError("native_target_moved", "The target moved during screenshot capture; inspect it again before continuing.", { key: action.key });
    }
    checkDesiredValue(action, current);
    if (valueMatches(action, current)) return "already_equal_after_screenshot";
    let selectSteps = null;
    if (action.control === "select") {
      const enabled = current.options.filter(option => !option.disabled);
      selectSteps = enabled.findIndex(option => option.value === action.value &&
        normalizeLabel(option.label) === normalizeLabel(action.choice_label));
      if (selectSteps < 0 || selectSteps > (config.max_select_steps ?? 100)) {
        throw new ExecutorError("native_select_steps_unavailable", "The captured native option order cannot be reached within the explicit step budget.", { key: action.key });
      }
    }
    await tab.click([current.bbox.x + current.bbox.width / 2, current.bbox.y + current.bbox.height / 2]);
    if (action.control === "select") {
      await tab.pressKey(null, "Home");
      for (let index = 0; index < selectSteps; index++) await tab.pressKey(null, "Down");
      await tab.pressKey(null, "Return");
      await tab.pressKey(null, "Tab");
    } else if (action.control !== "checkbox") {
      await tab.pressKey(null, config.select_all_key);
      await tab.paste(null, action.control === "number" ? decimalText(action.value) : action.value, { format: "text" });
      await tab.pressKey(null, "Tab");
    }
    await refreshRenderedState(tab);
    return "native_fallback";
  }

  async function applySection(tab, actions, options = {}) {
    if (!Array.isArray(actions) || !actions.length) {
      throw new ExecutorError("empty_actions", "An explicit non-empty action array is required.");
    }
    if (typeof options.target_case_id !== "string" || !options.target_case_id.trim()) {
      throw new ExecutorError("missing_target_case", "An explicit target case identifier and visible context guards are required before writing.");
    }
    await refreshRenderedState(tab);
    await assertTextGuards(tab, options.preconditions);
    const keys = new Set();
    // Validate the whole currently visible batch before its first mutation.
    for (const action of actions) {
      if (!action.key || keys.has(action.key)) throw new ExecutorError("duplicate_key", "Action keys must be unique.");
      keys.add(action.key);
      checkDesiredValue(action, await observeBinding(tab, action, { writable: true }));
    }
    const initial = await inspectRenderedForm(tab);
    const initialStructure = structureSignature(initial);
    const applied = [];
    for (const action of actions) {
      try {
        await assertTextGuards(tab, options.preconditions);
        const field = await observeBinding(tab, action, { writable: true });
        checkDesiredValue(action, field);
        let interactionMethod = "already_equal";
        if (!valueMatches(action, field)) {
          const locator = tab.playwright.locator(action.selector);
          try {
            if (action.control === "checkbox") await locator.setChecked(action.value);
            else if (action.control === "select") await locator.selectOption({ value: action.value });
            else {
              await locator.fill(action.control === "number" ? decimalText(action.value) : action.value);
              await locator.press("Tab");
            }
            await refreshRenderedState(tab);
            interactionMethod = "playwright";
          } catch (driverError) {
            if (options.native_fallback?.enabled !== true) throw driverError;
            interactionMethod = await writeNativeFallback(tab, action, options.native_fallback);
          }
        }
        const observed = await observeBinding(tab, action);
        if (!valueMatches(action, observed)) {
          throw new ExecutorError("immediate_readback_mismatch", "The visible value did not retain the requested input.", {
            key: action.key, expected: action.value, observed: observed.value,
          });
        }
        applied.push({ ...captureField(action, observed, now()), interaction_method: interactionMethod });
        const current = await inspectRenderedForm(tab);
        if (structureSignature(current) !== initialStructure) {
          throw new ExecutorError("form_structure_changed", "The visible form changed; capture and review new bindings before continuing.", { key: action.key });
        }
      } catch (error) {
        const wrapped = error instanceof ExecutorError ? error :
          new ExecutorError("ui_action_failed", "The UI action failed; no coordinate or page-script fallback was attempted.", { cause: String(error.message ?? error) });
        wrapped.details = { ...wrapped.details, applied_fields: applied, pending_key: action.key, persistence_verified: false };
        throw wrapped;
      }
    }
    return {
      schema_version: "deksoft-apply-receipt/v1", executor_version: VERSION, stage: "applied",
      target_case_id: options.target_case_id,
      observed_at: now(), fields: applied, persistence_verified: false,
      calculation_performed: false, csn_parity: false,
    };
  }

  async function assertTextGuards(tab, guards) {
    if (!Array.isArray(guards) || !guards.length) throw new ExecutorError("missing_ui_guards", "Explicit visible pre/postconditions are required.");
    for (const guard of guards) {
      const matches = await readMatches(tab, guard.selector);
      if (matches.length !== 1 || normalizeLabel(matches[0].semantic_text) !== normalizeLabel(guard.text)) {
        throw new ExecutorError("ui_guard_failed", "A visible UI pre/postcondition was not met.", { selector: guard.selector, expected: guard.text });
      }
    }
  }

  function revealState(field) {
    const b = field.bbox;
    const clip = field.visible_clip ?? null;
    return { bbox: b, viewport: field.viewport, visible_clip: clip,
      scroll_contexts: field.scroll_contexts ?? [] };
  }

  function planRevealScroll(field) {
    const b = field.bbox;
    const clip = field.visible_clip;
    if (clip && b.x >= clip.x && b.y >= clip.y && b.x + b.width <= clip.x + clip.width && b.y + b.height <= clip.y + clip.height) return null;
    if (clip && (b.x < clip.x || b.x + b.width > clip.x + clip.width)) {
      throw new ExecutorError("reveal_horizontal_required", "Only vertical reveal is supported; inspect horizontal clipping explicitly.", revealState(field));
    }
    const heightCapacity = Math.min(field.viewport.height, ...(field.clip_rects ?? []).map(rect => rect.height));
    if (b.height > heightCapacity) {
      throw new ExecutorError("reveal_target_too_large", "The control is taller than the available rendered clipping region.", revealState(field));
    }
    for (const context of field.scroll_contexts ?? []) {
      const hit = context.hit_rect;
      if (!hit || hit.width < 12 || hit.height < 12) continue;
      const direction = b.y < hit.y ? "up" : b.y + b.height > hit.y + hit.height ? "down" : null;
      if (!direction) continue;
      const maxTop = Math.max(0, context.scroll_height - context.client_height);
      if (direction === "up" ? context.scroll_top <= 0 : context.scroll_top >= maxTop - 1) continue;
      const distance = direction === "up" ? hit.y - b.y : b.y + b.height - hit.y - hit.height;
      return {
        kind: context.kind, direction,
        point: [hit.x + hit.width / 2, hit.y + hit.height / 2],
        pages: Math.min(0.8, Math.max(0.15, distance / hit.height)),
        context_bbox: context.bbox, hit_rect: hit, scroll_top: context.scroll_top,
      };
    }
    throw new ExecutorError("reveal_not_scrollable", "No visible scrollable ancestor can reveal this control in the required direction.", revealState(field));
  }

  async function revealBinding(tab, binding, options = {}) {
    const maxScrolls = options.max_scrolls ?? 8;
    if (!Number.isInteger(maxScrolls) || maxScrolls < 1 || maxScrolls > 20) {
      throw new ExecutorError("invalid_scroll_budget", "max_scrolls must be an integer from 1 to 20.");
    }
    await refreshRenderedState(tab);
    await assertTextGuards(tab, options.preconditions);
    const scrolls = [];
    const seen = new Set();
    for (let index = 0; index <= maxScrolls; index++) {
      await assertTextGuards(tab, options.preconditions);
      const field = await observeBinding(tab, binding, { include_layout: true });
      const state = revealState(field);
      const signature = JSON.stringify(state);
      if (seen.has(signature)) throw new ExecutorError("reveal_no_progress", "Scrolling did not reveal the registered control; inspect the page before continuing.", { ...state, scrolls });
      seen.add(signature);
      const proposed = planRevealScroll(field);
      if (!proposed) {
        return { schema_version: "deksoft-reveal-receipt/v1", executor_version: VERSION,
          status: "revealed", key: binding.key, selector: binding.selector,
          observed_at: now(), scrolls, ...state, persistence_verified: false };
      }
      if (index === maxScrolls) throw new ExecutorError("reveal_scroll_limit", "The bounded reveal budget was reached.", { ...state, scrolls });
      await tab.getScreenshot();
      await refreshRenderedState(tab);
      await assertTextGuards(tab, options.preconditions);
      const fresh = await observeBinding(tab, binding, { include_layout: true });
      const confirmed = planRevealScroll(fresh);
      if (!confirmed) continue;
      if (JSON.stringify(confirmed) !== JSON.stringify(proposed)) {
        throw new ExecutorError("reveal_layout_changed", "The rendered scroll target changed during screenshot capture; inspect it again.", { proposed, confirmed, scrolls });
      }
      try { await tab.scroll(confirmed.point, confirmed.direction, confirmed.pages); }
      catch (error) { throw new ExecutorError("reveal_scroll_failed", "The supported CUA scroll action failed; no page-script fallback was attempted.", { cause: String(error.message ?? error), scrolls }); }
      await refreshRenderedState(tab);
      const after = await observeBinding(tab, binding, { include_layout: true });
      scrolls.push({ direction: confirmed.direction, point: confirmed.point, pages: confirmed.pages,
        before: state, after: revealState(after), observed_at: now() });
    }
    throw new ExecutorError("reveal_scroll_limit", "The bounded reveal budget was reached.", { scrolls });
  }

  async function performUiStep(tab, step, options = {}) {
    if (!["navigate", "save", "reopen"].includes(step.kind)) {
      throw new ExecutorError("invalid_ui_step", "Only declared navigation, save and reopen clicks are supported.");
    }
    if (typeof step.label !== "string" || !step.label.trim()) {
      throw new ExecutorError("invalid_ui_step", "A non-empty observed action label is required.");
    }
    await refreshRenderedState(tab);
    await assertTextGuards(tab, step.preconditions);
    const matches = await readMatches(tab, step.selector);
    if (matches.length !== 1 || normalizeLabel(matches[0].semantic_text) !== normalizeLabel(step.label)) {
      throw new ExecutorError("ui_action_target_changed", "The UI action target differs from its observed label.");
    }
    let interactionMethod = "playwright";
    try { await tab.playwright.locator(step.selector).click(); }
    catch (error) {
      if (options.native_fallback?.enabled !== true) {
        throw new ExecutorError("ui_action_failed", "The UI click failed; no lower-level fallback was attempted.", { cause: String(error.message ?? error) });
      }
      await assertTextGuards(tab, step.preconditions);
      const before = await readMatches(tab, step.selector, true);
      if (before.length !== 1 || normalizeLabel(before[0].semantic_text) !== normalizeLabel(step.label)) {
        throw new ExecutorError("ui_action_target_changed", "The native UI action target no longer matches the observed label.");
      }
      requireNativeTargetInViewport(before[0], step.selector);
      await tab.getScreenshot();
      await refreshRenderedState(tab);
      const current = await readMatches(tab, step.selector, true);
      if (current.length !== 1 || normalizeLabel(current[0].semantic_text) !== normalizeLabel(step.label)) {
        throw new ExecutorError("ui_action_target_changed", "The native UI action target changed during screenshot capture.");
      }
      requireNativeTargetInViewport(current[0], step.selector);
      if (["x", "y", "width", "height"].some(key => Math.abs(current[0].bbox[key] - before[0].bbox[key]) > 1)) {
        throw new ExecutorError("native_target_moved", "The UI action target moved during screenshot capture.");
      }
      await tab.click([current[0].bbox.x + current[0].bbox.width / 2, current[0].bbox.y + current[0].bbox.height / 2]);
      interactionMethod = "native_fallback";
    }
    await refreshRenderedState(tab);
    await assertTextGuards(tab, step.postconditions);
    return { schema_version: "deksoft-ui-step/v1", kind: step.kind, selector: step.selector,
      label: step.label, observed_at: now(), visible_postconditions_passed: true,
      interaction_method: interactionMethod, persistence_verified: false };
  }

  return { VERSION, ExecutorError, inspectRenderedForm, revealBinding, applySection, captureSection, performUiStep };
})();

export { DeksoftCuaExecutor };
