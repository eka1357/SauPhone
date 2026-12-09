// Sau Phone editorial motion layer using vendored GSAP 3 and SplitText.
// Observes DOM updates made by app.js without modifying or replacing app.js nodes.
// Animates transform, opacity and the result check SVG stroke-dashoffset only.

const prefersReduced =
  window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const gsap = window.gsap;
const SplitText = window.SplitText;

function initMotion() {
  if (prefersReduced || !gsap) return;
  if (SplitText) gsap.registerPlugin(SplitText);

  initHeroEntrance();
  initSpotlightCards();
  observeTiles();
  observeReadback();
  observeResult();
  observePlan();
  observeConversation();
}

// Proof and result motion: subtle and fast (150-300 ms), never bouncy, never looping. Nothing
// starts below FLOOR opacity, so a result, warning or "Needs a check" reason is never hidden, and
// the text is in the DOM before any tween starts (screen readers get it either way).
const FLOOR = 0.4;
const FAST = 0.2;
const RESULT_STATUSES = new Set(["confirmed", "available", "needs_check", "no_stock"]);
const PULSE_COLOR = {
  confirmed: "--green-line",
  available: "--indigo-line",
  needs_check: "--amber-line",
  no_stock: "--line-strong",
};

/** "What the shop confirmed": a short fade and rise, the first time a panel shows. */
function revealProof(panel) {
  const host = panel.closest(".tile") || panel;
  if (!host || host.dataset.proofShown) return;
  host.dataset.proofShown = "1";
  gsap.fromTo(
    panel,
    { opacity: FLOOR, y: 6 },
    { opacity: 1, y: 0, duration: FAST, ease: "power2.out", clearProps: "transform,opacity" },
  );
}

/** A result landed (also Sarvam "Call submitted" -> "Result received"): one outline pulse. */
function pulseResult(tile) {
  const token = PULSE_COLOR[tile.dataset.status];
  if (!token) return;
  const color = getComputedStyle(tile).getPropertyValue(token).trim();
  if (color) tile.style.setProperty("--pulse-color", color);
  gsap.fromTo(
    tile,
    { "--pulse": 1 },
    { "--pulse": 0, duration: 0.3, ease: "power1.out", clearProps: "--pulse" },
  );
}

/** The shop list before "Call these N shops": a gentle stagger, the button is never delayed. */
function observePlan() {
  const plan = document.getElementById("nearbyPlan");
  if (!plan) return;
  const observer = new MutationObserver(() => {
    const items = [...plan.querySelectorAll(".plan-list > li:not([data-shown])")];
    if (!items.length) return;
    for (const item of items) item.dataset.shown = "1";
    gsap.fromTo(
      items,
      { opacity: FLOOR, y: 6 },
      {
        opacity: 1,
        y: 0,
        duration: FAST,
        stagger: 0.03,
        ease: "power2.out",
        clearProps: "transform,opacity",
      },
    );
  });
  observer.observe(plan, { childList: true, subtree: true });
}

/** The full-conversation dialog: a quick fade and rise when it opens. */
function observeConversation() {
  const dialog = document.getElementById("convoDialog");
  if (!dialog) return;
  let wasOpen = dialog.open;
  const observer = new MutationObserver(() => {
    if (dialog.open && !wasOpen) {
      gsap.fromTo(
        dialog,
        { opacity: FLOOR, y: 8 },
        { opacity: 1, y: 0, duration: FAST, ease: "power2.out", clearProps: "transform,opacity" },
      );
      const proof = dialog.querySelector(".proof");
      if (proof) revealProof(proof);
    }
    wasOpen = dialog.open;
  });
  observer.observe(dialog, { attributes: true, attributeFilter: ["open"] });
}

function initHeroEntrance() {
  const ask = document.getElementById("ask");
  if (!ask || ask.hidden) return;

  // Skip hero intro when URL launches directly into a demo or replay
  const params = new URLSearchParams(window.location.search);
  if (params.get("demo") || params.get("replay")) return;

  const title = document.getElementById("askTitle");
  const countNodes = [...ask.querySelectorAll("[data-count]")];
  const blocks = [...ask.querySelectorAll(".kicker, .lead, .beam-wrap, .composer, .metrics, .samples")];

  const run = () => {
    if (ask.hidden) return;

    // 1. React Bits Split Text hero headline using GSAP SplitText
    if (title && SplitText) {
      const split = SplitText.create(title, { type: "words", aria: "auto" });
      if (split.words && split.words.length) {
        gsap.fromTo(
          split.words,
          { opacity: 0, y: 16 },
          {
            opacity: 1,
            y: 0,
            duration: 0.65,
            stagger: 0.045,
            ease: "power3.out",
            clearProps: "transform,opacity",
          },
        );
      }
    }

    // Gentle staggered reveal for hero sections
    if (blocks.length) {
      gsap.fromTo(
        blocks,
        { opacity: 0, y: 12 },
        {
          opacity: 1,
          y: 0,
          duration: 0.5,
          stagger: 0.055,
          delay: 0.12,
          ease: "power2.out",
          clearProps: "transform,opacity",
        },
      );
    }

    // 2. React Bits Count Up for the 8 / 3 / 1 metrics row
    for (const node of countNodes) {
      const target = Number(node.dataset.count);
      if (!Number.isFinite(target) || target <= 0) continue;
      const counter = { value: 0 };
      node.textContent = "0";
      gsap.to(counter, {
        value: target,
        duration: 0.85,
        delay: 0.24,
        ease: "power2.out",
        onUpdate: () => {
          node.textContent = String(Math.round(counter.value));
        },
        onComplete: () => {
          node.textContent = String(target);
        },
      });
    }
  };

  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(run);
  } else {
    run();
  }
}

function initSpotlightCards() {
  const tiles = document.getElementById("tiles");
  if (!tiles) return;

  let activeTile = null;

  tiles.addEventListener("pointermove", (event) => {
    const tile = event.target instanceof Element ? event.target.closest(".tile") : null;
    if (activeTile && activeTile !== tile) {
      activeTile.style.setProperty("--spot-o", "0");
    }
    activeTile = tile;
    if (!tile) return;
    const rect = tile.getBoundingClientRect();
    tile.style.setProperty("--mx", `${event.clientX - rect.left}px`);
    tile.style.setProperty("--my", `${event.clientY - rect.top}px`);
    tile.style.setProperty("--spot-o", "1");
  });

  tiles.addEventListener("pointerleave", () => {
    if (activeTile) {
      activeTile.style.setProperty("--spot-o", "0");
      activeTile = null;
    }
  });
}

function observeTiles() {
  const tiles = document.getElementById("tiles");
  if (!tiles) return;

  const observer = new MutationObserver((mutations) => {
    let tileBatchIndex = 0;

    for (const mutation of mutations) {
      if (mutation.type === "childList") {
        for (const node of mutation.addedNodes) {
          if (!(node instanceof HTMLElement)) continue;

          if (node.classList.contains("tile")) {
            const targetOpacity = Number(window.getComputedStyle(node).opacity) || 1;
            const delay = Math.min(tileBatchIndex * 0.035, 0.28);
            tileBatchIndex += 1;
            gsap.fromTo(
              node,
              { opacity: 0, y: 12 },
              {
                opacity: targetOpacity,
                y: 0,
                duration: 0.36,
                delay,
                ease: "power2.out",
                clearProps: "transform,opacity",
              },
            );
          } else if (node.classList.contains("proof")) {
            revealProof(node);
          } else if (node.classList.contains("cap")) {
            const fromX = node.classList.contains("agent") ? 10 : -10;
            gsap.fromTo(
              node,
              { opacity: 0, x: fromX, y: 5 },
              {
                opacity: 1,
                x: 0,
                y: 0,
                duration: 0.26,
                ease: "power2.out",
                clearProps: "transform,opacity",
              },
            );
          }
        }
      } else if (
        mutation.type === "attributes" &&
        mutation.attributeName === "data-status" &&
        mutation.target instanceof HTMLElement &&
        mutation.target.classList.contains("tile")
      ) {
        const tile = mutation.target;
        if (RESULT_STATUSES.has(tile.dataset.status) && mutation.oldValue !== tile.dataset.status) {
          pulseResult(tile);
        }
      }
    }
  });

  observer.observe(tiles, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeOldValue: true,
    attributeFilter: ["data-status"],
  });
}

function observeReadback() {
  const readback = document.getElementById("readback");
  if (!readback) return;

  let wasHidden = readback.hidden;
  const observer = new MutationObserver(() => {
    const isHidden = readback.hidden;
    if (wasHidden && !isHidden) {
      gsap.fromTo(
        readback,
        { opacity: 0, y: 14 },
        {
          opacity: 1,
          y: 0,
          duration: 0.4,
          ease: "power2.out",
          clearProps: "transform,opacity",
        },
      );
    }
    wasHidden = isHidden;
  });

  observer.observe(readback, { attributes: true, attributeFilter: ["hidden"] });
}

function observeResult() {
  const result = document.getElementById("result");
  if (!result) return;

  let wasHidden = result.hidden;
  const observer = new MutationObserver(() => {
    const isHidden = result.hidden;
    if (wasHidden && !isHidden) {
      gsap.fromTo(
        result,
        { opacity: 0, y: 14 },
        {
          opacity: 1,
          y: 0,
          duration: 0.44,
          ease: "power2.out",
          clearProps: "transform,opacity",
        },
      );

      if (
        !result.classList.contains("not-found") &&
        !result.classList.contains("cancelled") &&
        !result.classList.contains("available")
      ) {
        const ring = result.querySelector(".check-ring");
        const tick = result.querySelector(".check-tick");
        if (ring && tick) {
          gsap.fromTo(
            ring,
            { strokeDashoffset: 100 },
            { strokeDashoffset: 0, duration: 0.55, ease: "power2.out" },
          );
          gsap.fromTo(
            tick,
            { strokeDashoffset: 100 },
            { strokeDashoffset: 0, duration: 0.36, delay: 0.26, ease: "power2.out" },
          );
        }
      }
    }
    wasHidden = isHidden;
  });

  observer.observe(result, { attributes: true, attributeFilter: ["hidden"] });
}

initMotion();
