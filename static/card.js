/* ==========================================================================
   AegisCard // Interactive 3D Virtual Card & Client Validation Workbench
   Pure Vanilla JS (ES6+), Zero Frameworks
   ========================================================================== */

(function (global) {
  "use strict";

  const CURRENCY_SYMBOLS = {
    USD: "$",
    INR: "₹",
    EUR: "€",
    GBP: "£",
  };

  const NETWORK_EMBLEMS = {
    Visa: {
      label: "VISA",
      svg: '<svg viewBox="0 0 36 16" width="32" height="14" aria-hidden="true"><path d="M3.5 14L6.1 2h3L6.5 14h-3zm11.2-8.4c-.9-.4-1.8-.6-2.8-.6-2.9 0-4.9 1.5-4.9 3.6 0 1.6 1.5 2.4 2.6 3 1.1.5 1.5.9 1.5 1.4 0 .7-.9 1.1-1.8 1.1-1.2 0-1.9-.2-2.9-.6l-.4 2.4c.7.3 2 .5 3.3.5 3.1 0 5-1.5 5-3.7 0-1.2-.8-2.2-2.4-2.9-1-.5-1.6-.8-1.6-1.3 0-.5.5-.9 1.6-.9.9 0 1.6.2 2.2.4l.6-2.4zM24.8 2h-2.3c-.7 0-1.3.2-1.6.9L16.4 14h3.1l.6-1.7h3.8l.4 1.7H27L24.8 2zm-3.8 7.8l1.6-4.3.9 4.3h-2.5zM33.2 2l-2.4 12h-2.9L30.3 2h2.9z" fill="#e2e8f0"/></svg>',
    },
    Mastercard: {
      label: "MASTERCARD",
      svg: '<svg viewBox="0 0 28 18" width="26" height="16" aria-hidden="true"><circle cx="10" cy="9" r="7" fill="#ef4444" fill-opacity="0.88"/><circle cx="18" cy="9" r="7" fill="#f59e0b" fill-opacity="0.85"/></svg>',
    },
    RuPay: {
      label: "RUPAY",
      svg: '<svg viewBox="0 0 24 18" width="22" height="16" aria-hidden="true"><polygon points="4,2 14,9 4,16" fill="#f97316"/><polygon points="10,2 20,9 10,16" fill="#22c55e" fill-opacity="0.9"/></svg>',
    },
    Amex: {
      label: "AMEX",
      svg: '<svg viewBox="0 0 24 18" width="22" height="16" aria-hidden="true"><rect x="1" y="2" width="22" height="14" rx="2.5" fill="none" stroke="#38bdf8" stroke-width="1.6"/><path d="M5 12l2.2-6h1.6L11 12M6 10.2h4M13 12V6h2.2l1.6 3.5L18.4 6H20v6" stroke="#bae6fd" stroke-width="1.2" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    },
    Unknown: {
      label: "CARD",
      svg: '<svg viewBox="0 0 24 18" width="20" height="15" aria-hidden="true"><rect x="2" y="3" width="20" height="12" rx="2" fill="none" stroke="#94a3b8" stroke-width="1.5"/><line x1="2" y1="7" x2="22" y2="7" stroke="#94a3b8" stroke-width="1.5"/></svg>',
    },
  };

  const state = {
    side: "front",
    isFrozen: false,
    initialized: false,
    scanTimer: null,
  };

  function stripDigits(value) {
    return String(value || "").replace(/\D/g, "");
  }

  function prefersReducedMotion() {
    return Boolean(
      typeof global.matchMedia === "function" &&
        global.matchMedia("(prefers-reduced-motion: reduce)").matches
    );
  }

  /**
   * Detect card network from leading BIN digits.
   * Supports RuPay (60, 6521-6522, 81, 82, 508), Amex (34, 37),
   * Mastercard (51-55, 2221-2720), and Visa (4).
   */
  function detectNetwork(digits) {
    const clean = stripDigits(digits);
    if (!clean) return "Unknown";

    // RuPay prefixes checked before generic ranges
    if (
      clean.startsWith("60") ||
      clean.startsWith("81") ||
      clean.startsWith("82") ||
      clean.startsWith("508") ||
      clean.startsWith("6521") ||
      clean.startsWith("6522")
    ) {
      return "RuPay";
    }

    // American Express
    if (clean.startsWith("34") || clean.startsWith("37")) {
      return "Amex";
    }

    // Mastercard: 51-55 or 2221-2720
    if (clean.length >= 2) {
      const two = parseInt(clean.slice(0, 2), 10);
      if (two >= 51 && two <= 55) {
        return "Mastercard";
      }
    }
    if (clean.length >= 4) {
      const four = parseInt(clean.slice(0, 4), 10);
      if (four >= 2221 && four <= 2720) {
        return "Mastercard";
      }
    }

    // Visa
    if (clean.startsWith("4")) {
      return "Visa";
    }

    return "Unknown";
  }

  /**
   * Standard Luhn mod-10 checksum verification.
   */
  function luhnCheck(digits) {
    const raw = String(digits || "").replace(/[\s-]/g, "");
    if (!/^\d{2,}$/.test(raw)) {
      return false;
    }

    let sum = 0;
    let shouldDouble = false;
    for (let i = raw.length - 1; i >= 0; i -= 1) {
      let digit = parseInt(raw.charAt(i), 10);
      if (shouldDouble) {
        digit *= 2;
        if (digit > 9) {
          digit -= 9;
        }
      }
      sum += digit;
      shouldDouble = !shouldDouble;
    }
    return sum % 10 === 0;
  }

  /**
   * Validate expiry date in MM/YY (or MMYY) format against current month/year.
   */
  function validateExpiry(mmYY) {
    const cleaned = String(mmYY || "").trim();
    const match = cleaned.match(/^(\d{2})\/?(\d{2})$/);
    if (!match) {
      return false;
    }

    const month = parseInt(match[1], 10);
    const yearShort = parseInt(match[2], 10);
    if (month < 1 || month > 12) {
      return false;
    }

    const now = new Date();
    const currentYear = now.getFullYear();
    const currentMonth = now.getMonth() + 1;
    const fullYear = 2000 + yearShort;

    if (fullYear < currentYear) {
      return false;
    }
    if (fullYear === currentYear && month < currentMonth) {
      return false;
    }
    return true;
  }

  /**
   * Format card number as 4-6-5 for Amex (15 digits) or 4-4-4-4 otherwise (16 digits).
   */
  function formatCardNumber(digits, network) {
    const clean = stripDigits(digits);
    const resolvedNetwork = network || detectNetwork(clean);

    if (resolvedNetwork === "Amex") {
      const capped = clean.slice(0, 15);
      const p1 = capped.slice(0, 4);
      const p2 = capped.slice(4, 10);
      const p3 = capped.slice(10, 15);
      return [p1, p2, p3].filter(Boolean).join(" ");
    }

    const capped = clean.slice(0, 16);
    const groups = capped.match(/.{1,4}/g);
    return groups ? groups.join(" ") : "";
  }

  function formatExpiryInput(raw) {
    const clean = stripDigits(raw).slice(0, 4);
    if (clean.length <= 2) {
      return clean;
    }
    return clean.slice(0, 2) + "/" + clean.slice(2);
  }

  function getEls() {
    return {
      cardScene: document.getElementById("cardScene"),
      card3d: document.getElementById("card3d"),
      cardFrozenOverlay: document.getElementById("cardFrozenOverlay"),
      cardNumber: document.getElementById("cardNumber"),
      cardHolder: document.getElementById("cardHolder"),
      cardExpiry: document.getElementById("cardExpiry"),
      cardCvv: document.getElementById("cardCvv"),
      networkBadge: document.getElementById("networkBadge"),
      cardValidityBadge: document.getElementById("cardValidityBadge"),
      cardInlineError: document.getElementById("cardInlineError"),
      flipCardBtn: document.getElementById("flipCardBtn"),
      freezeCardBtn: document.getElementById("freezeCardBtn"),
      freezeCardBtnText: document.getElementById("freezeCardBtnText"),
      txCurrency: document.getElementById("txCurrency"),
      amountCurrencySymbol: document.getElementById("amountCurrencySymbol"),
      txTime: document.getElementById("txTime"),
      chipTimeNow: document.getElementById("chipTimeNow"),
      chipTimeLateNight: document.getElementById("chipTimeLateNight"),
    };
  }

  function updateCurrencySymbol(symbolOrCode) {
    const { amountCurrencySymbol } = getEls();
    if (!amountCurrencySymbol) return "$";
    const key = String(symbolOrCode || "$").trim();
    const resolved = CURRENCY_SYMBOLS[key.toUpperCase()] || key || "$";
    amountCurrencySymbol.textContent = resolved;
    return resolved;
  }

  function updateNetworkBadge(network) {
    const { networkBadge, cardNumber, cardCvv } = getEls();
    const resolved = network || "Unknown";
    const meta = NETWORK_EMBLEMS[resolved] || NETWORK_EMBLEMS.Unknown;

    if (networkBadge) {
      networkBadge.setAttribute("data-network", resolved);
      const emblem = networkBadge.querySelector(".network-emblem");
      const label = networkBadge.querySelector(".network-label");
      if (emblem) emblem.innerHTML = meta.svg;
      if (label) label.textContent = meta.label;
    }

    const isAmex = resolved === "Amex";
    if (cardNumber) {
      cardNumber.maxLength = isAmex ? 17 : 19;
      cardNumber.placeholder = isAmex ? "3782 •••••• •••••" : "4111 •••• •••• 1111";
    }
    if (cardCvv) {
      cardCvv.maxLength = isAmex ? 4 : 3;
      cardCvv.placeholder = isAmex ? "••••" : "•••";
      if (cardCvv.value.length > cardCvv.maxLength) {
        cardCvv.value = cardCvv.value.slice(0, cardCvv.maxLength);
      }
    }
  }

  function setValidityBadge(text, variant) {
    const { cardValidityBadge } = getEls();
    if (!cardValidityBadge) return;
    cardValidityBadge.textContent = text;
    cardValidityBadge.className = "validity-pill " + variant;
  }

  function showInlineError(message) {
    const { cardInlineError } = getEls();
    if (!cardInlineError) return;
    if (!message) {
      cardInlineError.textContent = "";
      cardInlineError.hidden = true;
      return;
    }
    cardInlineError.textContent = message;
    cardInlineError.hidden = false;
  }

  function clearInlineError() {
    showInlineError("");
  }

  /**
   * Flip the 3D virtual card to 'front' or 'back'.
   */
  function flipTo(side) {
    const targetSide = side === "back" ? "back" : "front";
    state.side = targetSide;
    const { card3d, flipCardBtn } = getEls();
    if (card3d) {
      card3d.classList.toggle("is-flipped", targetSide === "back");
    }
    if (flipCardBtn) {
      flipCardBtn.setAttribute("aria-pressed", String(targetSide === "back"));
    }
    return targetSide;
  }

  /**
   * Synchronize the frosted CARD FROZEN overlay and freeze button state.
   */
  function setFrozenUI(isFrozen) {
    state.isFrozen = Boolean(isFrozen);
    const {
      cardScene,
      cardFrozenOverlay,
      freezeCardBtn,
      freezeCardBtnText,
    } = getEls();

    if (cardScene) {
      cardScene.classList.toggle("is-frozen", state.isFrozen);
    }
    if (cardFrozenOverlay) {
      cardFrozenOverlay.classList.toggle("is-active", state.isFrozen);
      cardFrozenOverlay.setAttribute("aria-hidden", String(!state.isFrozen));
    }
    if (freezeCardBtn) {
      freezeCardBtn.classList.toggle("is-frozen", state.isFrozen);
      freezeCardBtn.setAttribute("aria-pressed", String(state.isFrozen));
    }
    if (freezeCardBtnText) {
      freezeCardBtnText.textContent = state.isFrozen ? "Unfreeze Card" : "Freeze Card";
    }

    validateCardState();
    return state.isFrozen;
  }

  /**
   * Validate full virtual card state (network, length, Luhn, expiry, CVV)
   * and update live validity pill + ARIA invalid attributes.
   */
  function validateCardState() {
    const { cardNumber, cardHolder, cardExpiry, cardCvv } = getEls();
    const rawNumber = cardNumber ? cardNumber.value : "";
    const digits = stripDigits(rawNumber);
    const network = detectNetwork(digits);
    const expectedLength = network === "Amex" ? 15 : 16;
    const expectedCvvLength = network === "Amex" ? 4 : 3;
    const holder = cardHolder ? cardHolder.value.trim() : "";
    const expiry = cardExpiry ? cardExpiry.value.trim() : "";
    const cvv = cardCvv ? stripDigits(cardCvv.value) : "";

    updateNetworkBadge(network);

    const fieldErrors = {
      number: "",
      expiry: "",
      cvv: "",
      holder: "",
    };
    const errors = [];

    if (!digits) {
      fieldErrors.number = "Enter a 15 or 16-digit card number.";
    } else if (digits.length !== expectedLength) {
      fieldErrors.number = `${network === "Unknown" ? "Card" : network} requires ${expectedLength} digits (entered ${digits.length}).`;
    } else if (!luhnCheck(digits)) {
      fieldErrors.number = "Card number failed Luhn mod-10 checksum.";
    }

    if (!expiry) {
      fieldErrors.expiry = "Enter card expiry in MM/YY format.";
    } else if (!validateExpiry(expiry)) {
      fieldErrors.expiry = "Card expiry is invalid or expired (use MM/YY).";
    }

    if (!cvv) {
      fieldErrors.cvv = `Enter ${expectedCvvLength}-digit CVV on card back.`;
    } else if (cvv.length !== expectedCvvLength) {
      fieldErrors.cvv = `${network === "Amex" ? "Amex CID" : "CVV"} must be ${expectedCvvLength} digits.`;
    }

    if (!holder) {
      fieldErrors.holder = "Enter cardholder name.";
    }

    if (fieldErrors.number) errors.push(fieldErrors.number);
    if (fieldErrors.expiry) errors.push(fieldErrors.expiry);
    if (fieldErrors.cvv) errors.push(fieldErrors.cvv);
    if (fieldErrors.holder) errors.push(fieldErrors.holder);

    if (cardNumber) cardNumber.setAttribute("aria-invalid", String(Boolean(digits && fieldErrors.number)));
    if (cardExpiry) cardExpiry.setAttribute("aria-invalid", String(Boolean(expiry && fieldErrors.expiry)));
    if (cardCvv) cardCvv.setAttribute("aria-invalid", String(Boolean(cvv && fieldErrors.cvv)));

    // Update validity badge pill
    if (state.isFrozen) {
      setValidityBadge("CARD FROZEN", "is-frozen");
    } else if (!digits && !expiry && !cvv) {
      setValidityBadge("ENTER CARD", "is-neutral");
    } else if (digits && digits.length === expectedLength && !luhnCheck(digits)) {
      setValidityBadge("INVALID LUHN", "is-invalid");
    } else if (digits && digits.length !== expectedLength) {
      setValidityBadge(`${digits.length}/${expectedLength} DIGITS`, "is-neutral");
    } else if (expiry && !validateExpiry(expiry)) {
      setValidityBadge("EXPIRY INVALID", "is-invalid");
    } else if (errors.length === 0) {
      setValidityBadge(`VALID • ${network.toUpperCase()}`, "is-valid");
    } else if (digits.length === expectedLength && luhnCheck(digits)) {
      setValidityBadge("CHECK EXPIRY / CVV", "is-neutral");
    } else {
      setValidityBadge("INCOMPLETE", "is-neutral");
    }

    return {
      valid: errors.length === 0,
      errors,
      fieldErrors,
      network,
      digits,
      formattedNumber: formatCardNumber(digits, network),
      holder,
      expiry,
      cvv,
      expectedLength,
      expectedCvvLength,
      isFrozen: state.isFrozen,
    };
  }

  function getCardValues() {
    const result = validateCardState();
    return {
      cardNumber: result.formattedNumber,
      digits: result.digits,
      network: result.network,
      cardHolder: result.holder,
      cardExpiry: result.expiry,
      cardCvv: result.cvv,
      isFrozen: state.isFrozen,
    };
  }

  function setCardValues(values) {
    if (!values || typeof values !== "object") return validateCardState();
    const { cardNumber, cardHolder, cardExpiry, cardCvv } = getEls();

    if (cardNumber && values.cardNumber !== undefined) {
      const digits = stripDigits(values.cardNumber);
      const net = detectNetwork(digits);
      cardNumber.value = formatCardNumber(digits, net);
    }
    if (cardHolder && values.cardHolder !== undefined) {
      cardHolder.value = String(values.cardHolder).toUpperCase();
    }
    if (cardExpiry && values.cardExpiry !== undefined) {
      cardExpiry.value = formatExpiryInput(values.cardExpiry);
    }
    if (cardCvv && values.cardCvv !== undefined) {
      cardCvv.value = stripDigits(values.cardCvv).slice(0, 4);
    }
    if (typeof values.isFrozen === "boolean") {
      setFrozenUI(values.isFrozen);
    }
    clearInlineError();
    return validateCardState();
  }

  function formatTimeHHMM(raw) {
    const clean = stripDigits(raw).slice(0, 4);
    if (clean.length <= 2) return clean;
    return clean.slice(0, 2) + ":" + clean.slice(2);
  }

  function getCurrentTimeHHMM() {
    const now = new Date();
    const hh = String(now.getHours()).padStart(2, "0");
    const mm = String(now.getMinutes()).padStart(2, "0");
    return `${hh}:${mm}`;
  }

  function bindCardTilt(cardScene, card3d) {
    if (!cardScene || !card3d) return;

    function resetTilt() {
      card3d.classList.remove("is-tilting");
      cardScene.style.setProperty("--tilt-x", "0deg");
      cardScene.style.setProperty("--tilt-y", "0deg");
      cardScene.style.setProperty("--sheen-x", "38%");
      cardScene.style.setProperty("--sheen-y", "25%");
    }

    cardScene.addEventListener("pointermove", (event) => {
      if (prefersReducedMotion()) {
        resetTilt();
        return;
      }
      const rect = cardScene.getBoundingClientRect();
      if (!rect.width || !rect.height) return;

      const relX = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
      const relY = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height));

      const maxTilt = 7;
      const tiltY = (relX - 0.5) * (maxTilt * 2);
      const tiltX = (0.5 - relY) * (maxTilt * 2);

      card3d.classList.add("is-tilting");
      cardScene.style.setProperty("--tilt-x", `${tiltX.toFixed(2)}deg`);
      cardScene.style.setProperty("--tilt-y", `${tiltY.toFixed(2)}deg`);
      cardScene.style.setProperty("--sheen-x", `${(relX * 100).toFixed(1)}%`);
      cardScene.style.setProperty("--sheen-y", `${(relY * 100).toFixed(1)}%`);
    });

    cardScene.addEventListener("pointerleave", resetTilt);
    cardScene.addEventListener("pointercancel", resetTilt);
  }

  function bindEvents() {
    if (state.initialized) return;
    const els = getEls();
    if (!els.cardNumber || !els.card3d) return;
    state.initialized = true;

    bindCardTilt(els.cardScene, els.card3d);

    // Auto-flip behavior: back on CVV focus, front on front-field focus
    [els.cardNumber, els.cardHolder, els.cardExpiry].forEach((input) => {
      if (!input) return;
      input.addEventListener("focus", () => flipTo("front"));
    });

    if (els.cardCvv) {
      els.cardCvv.addEventListener("focus", () => flipTo("back"));
      els.cardCvv.addEventListener("input", () => {
        const net = detectNetwork(els.cardNumber.value);
        const maxCvv = net === "Amex" ? 4 : 3;
        els.cardCvv.value = stripDigits(els.cardCvv.value).slice(0, maxCvv);
        clearInlineError();
        validateCardState();
      });
    }

    // Live PAN formatting + network detection + Luhn pill
    els.cardNumber.addEventListener("input", (event) => {
      const input = event.target;
      const digitsBeforeCursor = stripDigits(input.value.slice(0, input.selectionStart || 0)).length;
      const cleanDigits = stripDigits(input.value);
      const network = detectNetwork(cleanDigits);
      const formatted = formatCardNumber(cleanDigits, network);
      input.value = formatted;

      if (document.activeElement === input && typeof input.setSelectionRange === "function") {
        let seenDigits = 0;
        let nextPos = formatted.length;
        for (let i = 0; i < formatted.length; i += 1) {
          if (/\d/.test(formatted.charAt(i))) {
            seenDigits += 1;
          }
          if (seenDigits >= digitsBeforeCursor) {
            nextPos = digitsBeforeCursor === 0 ? 0 : i + 1;
            break;
          }
        }
        input.setSelectionRange(nextPos, nextPos);
      }

      clearInlineError();
      validateCardState();
    });

    if (els.cardHolder) {
      els.cardHolder.addEventListener("input", () => {
        clearInlineError();
        validateCardState();
      });
    }

    if (els.cardExpiry) {
      els.cardExpiry.addEventListener("input", () => {
        els.cardExpiry.value = formatExpiryInput(els.cardExpiry.value);
        clearInlineError();
        validateCardState();
      });
    }

    if (els.flipCardBtn) {
      els.flipCardBtn.addEventListener("click", () => {
        flipTo(state.side === "front" ? "back" : "front");
      });
    }

    if (els.txCurrency) {
      updateCurrencySymbol(els.txCurrency.value);
      els.txCurrency.addEventListener("change", () => {
        updateCurrencySymbol(els.txCurrency.value);
      });
    }

    // Time field formatting & quick chips
    if (els.txTime) {
      els.txTime.addEventListener("input", () => {
        els.txTime.value = formatTimeHHMM(els.txTime.value);
      });
    }
    if (els.chipTimeNow && els.txTime) {
      els.chipTimeNow.addEventListener("click", () => {
        els.txTime.value = getCurrentTimeHHMM();
        els.txTime.dispatchEvent(new Event("input", { bubbles: true }));
      });
    }
    if (els.chipTimeLateNight && els.txTime) {
      els.chipTimeLateNight.addEventListener("click", () => {
        els.txTime.value = "02:35";
        els.txTime.dispatchEvent(new Event("input", { bubbles: true }));
      });
    }

    validateCardState();
  }

  /**
   * Trigger animated laser scan beam across the virtual card (~1.1s).
   */
  function triggerScanAnimation() {
    const { cardScene } = getEls();
    if (!cardScene) return false;
    if (state.scanTimer) {
      global.clearTimeout(state.scanTimer);
      state.scanTimer = null;
    }
    cardScene.classList.remove("is-scanning");
    // Force reflow so rapid consecutive scans restart the animation cleanly
    void cardScene.offsetWidth;
    cardScene.classList.add("is-scanning");
    state.scanTimer = global.setTimeout(() => {
      cardScene.classList.remove("is-scanning");
      state.scanTimer = null;
    }, 1100);
    return true;
  }

  /**
   * Extract PAN (15/16 digits), MM/YY expiry, CVV (3/4 digits), and holder name
   * from raw OCR or pasted card text.
   */
  function parseCardText(rawText) {
    const text = String(rawText || "");
    const panCandidates = [];
    const panRegex = /(?:\d[ \t-]?){13,18}\d/g;
    let panMatch;
    while ((panMatch = panRegex.exec(text)) !== null) {
      const clean = stripDigits(panMatch[0]);
      if (clean.length >= 13 && clean.length <= 19) {
        panCandidates.push({ raw: panMatch[0], digits: clean });
      }
    }

    let chosenPan =
      panCandidates.find((c) => (c.digits.length === 15 || c.digits.length === 16) && luhnCheck(c.digits)) ||
      panCandidates.find((c) => c.digits.length === 15 || c.digits.length === 16) ||
      panCandidates[0] ||
      null;

    const digits = chosenPan ? chosenPan.digits : "";
    const network = detectNetwork(digits);
    const formattedNumber = digits ? formatCardNumber(digits, network) : "";
    const luhnValid = digits ? luhnCheck(digits) : false;

    const expiryMatch = text.match(/(?:^|[^\d])(0[1-9]|1[0-2])\s*[\/\-]\s*(?:20)?(\d{2})(?:[^\d]|$)/);
    const expiry = expiryMatch ? `${expiryMatch[1]}/${expiryMatch[2]}` : "";

    const expectedCvvLen = network === "Amex" ? 4 : 3;
    let cvv = "";
    const labeledCvvMatch = text.match(/(?:CVV|CVC|CID|SECURITY\s*CODE)\s*[:#=\-]?\s*(\d{3,4})\b/i);
    if (labeledCvvMatch) {
      cvv = labeledCvvMatch[1].slice(0, 4);
    } else {
      let stripped = text;
      if (chosenPan) stripped = stripped.replace(chosenPan.raw, " ");
      if (expiryMatch) stripped = stripped.replace(expiryMatch[0], " ");
      const cvvTokens = stripped.match(/\b\d{3,4}\b/g) || [];
      const exactCvv = cvvTokens.find((tok) => tok.length === expectedCvvLen);
      cvv = exactCvv || cvvTokens[0] || "";
    }

    let holder = "";
    const labeledHolderMatch = text.match(/(?:CARDHOLDER|HOLDER|NAME)\s*[:=\-]?\s*([A-Za-z][A-Za-z\s'.-]{2,31})/i);
    if (labeledHolderMatch) {
      holder = labeledHolderMatch[1]
        .replace(/\b(?:VALID|THRU|EXP|CVV|CVC|CID)\b.*$/i, "")
        .trim()
        .toUpperCase();
    } else {
      const stopWords = /^(?:VISA|MASTERCARD|RUPAY|AMEX|AMERICAN EXPRESS|VALID THRU|EXPIRES|CREDIT|DEBIT|CARDHOLDER|AUTHORIZED|SIGNATURE|AEGIS|BANK|PLATINUM|CARD)$/;
      const lines = text.split(/\r?\n/);
      for (let i = 0; i < lines.length; i += 1) {
        const cleanedLine = lines[i]
          .replace(/(?:\d[\s-]?){13,19}/g, " ")
          .replace(/\b(?:0[1-9]|1[0-2])\s*[\/\-]\s*(?:20)?\d{2}\b/g, " ")
          .replace(/\b(?:CVV|CVC|CID|VALID|THRU|EXP|EXPIRY)\b[:#=\-]?\s*\d*/gi, " ")
          .replace(/[^A-Za-z\s'.-]/g, " ")
          .replace(/\s+/g, " ")
          .trim()
          .toUpperCase();
        if (
          cleanedLine.length >= 4 &&
          cleanedLine.length <= 32 &&
          /[A-Z]{2,}\s+[A-Z]{2,}/.test(cleanedLine) &&
          !stopWords.test(cleanedLine)
        ) {
          holder = cleanedLine;
          break;
        }
      }
    }

    return {
      cardNumber: formattedNumber,
      digits,
      formattedNumber,
      network,
      luhnValid,
      cardExpiry: expiry,
      expiry,
      cardCvv: cvv,
      cvv,
      cardHolder: holder,
      holder,
      found: Boolean(digits || expiry || cvv || holder),
    };
  }

  const CardWorkbench = {
    detectNetwork,
    luhnCheck,
    validateExpiry,
    validateCardState,
    formatCardNumber,
    flipTo,
    setFrozenUI,
    getCardValues,
    setCardValues,
    updateCurrencySymbol,
    triggerScanAnimation,
    parseCardText,
    showInlineError,
    clearInlineError,
    getSide: () => state.side,
    isFrozen: () => state.isFrozen,
  };

  global.CardWorkbench = CardWorkbench;

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bindEvents);
  } else {
    bindEvents();
  }
})(window);
