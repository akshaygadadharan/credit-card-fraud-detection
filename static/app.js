/* ==========================================================================
   AegisCard // Application Logic, Scanner, Duplicate Resolver & ML Orchestration
   Pure Vanilla JS (ES6+), Zero Frameworks
   ========================================================================== */

(function (global) {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const FALLBACK_CURRENCY_SYMBOLS = {
    USD: "$",
    INR: "₹",
    EUR: "€",
    GBP: "£",
  };

  const FALLBACK_DEMO_CARD = {
    card_number: "4532015112830366",
    card_holder: "AARAV MEHTA",
    expiry: "08/29",
    cvv: "412",
    network: "Visa",
  };

  const FALLBACK_DUPLICATE_PAIR = {
    original: {
      card_number: "4532015112830366",
      card_holder: "AARAV MEHTA",
      expiry: "08/29",
      cvv: "412",
      network: "Visa",
      tx_city: "mumbai",
      home_city: "mumbai",
      amount: 48.5,
      currency: "USD",
      merchant_category: "grocery",
      tx_time: "14:20",
      is_online: false,
      hours_since_last: 24.0,
      velocity_10m: 1,
      velocity_1h: 1,
      device_label: "Primary POS Terminal (Mumbai)",
    },
    clone: {
      card_number: "4532015112830366",
      card_holder: "MARCUS VANCE",
      expiry: "11/30",
      cvv: "412",
      network: "Visa",
      tx_city: "london",
      home_city: "london",
      amount: 1850.0,
      currency: "USD",
      merchant_category: "electronics",
      tx_time: "02:30",
      is_online: true,
      hours_since_last: 0.15,
      velocity_10m: 4,
      velocity_1h: 6,
      device_label: "Unrecognized Remote Browser (London)",
    },
  };

  const state = {
    meta: {
      cities: {},
      categories: {},
      scenarios: {},
      currencies: {},
      test_cards: {},
      demo_card: null,
      duplicate_demo_pair: null,
      model_info: null,
    },
    historyItems: [],
    selectedHistoryId: null,
    activeFilter: "ALL",
    activeScenario: null,
    scenarioVelocity1h: null,
    lastKnownCardDigits: "",
    statusRequestSeq: 0,
    isEvaluating: false,
    gaugeAnimFrame: null,
    currentGaugeScore: 0,
    // Duplicate resolver state
    duplicateCardDigits: "",
    selectedPrimaryInstanceId: null,
    // Optical scanner state
    pendingScan: null,
    mediaStream: null,
    canvasAnimFrame: null,
    lastFocusedBeforeModal: null,
    // API connectivity & fallback state
    resolvedApiBase: null,
    offlineMode: false,
  };

  function getEls() {
    return {
      // KPIs
      kpiTotal: document.getElementById("kpiTotal"),
      kpiFlagged: document.getElementById("kpiFlagged"),
      kpiFrozen: document.getElementById("kpiFrozen"),
      kpiAvgRisk: document.getElementById("kpiAvgRisk"),
      // Card & toolbar
      cardNumber: document.getElementById("cardNumber"),
      cardHolder: document.getElementById("cardHolder"),
      cardExpiry: document.getElementById("cardExpiry"),
      cardCvv: document.getElementById("cardCvv"),
      freezeCardBtn: document.getElementById("freezeCardBtn"),
      loadDemoCardBtn: document.getElementById("loadDemoCardBtn"),
      openScannerBtn: document.getElementById("openScannerBtn"),
      testDuplicateBtn: document.getElementById("testDuplicateBtn"),
      quickTestCards: document.getElementById("quickTestCards"),
      scenarioButtons: document.getElementById("scenarioButtons"),
      // Form
      txForm: document.getElementById("txForm"),
      txAmount: document.getElementById("txAmount"),
      txCurrency: document.getElementById("txCurrency"),
      amountCurrencySymbol: document.getElementById("amountCurrencySymbol"),
      txTime: document.getElementById("txTime"),
      merchantCategory: document.getElementById("merchantCategory"),
      txCity: document.getElementById("txCity"),
      homeCity: document.getElementById("homeCity"),
      hoursSinceLast: document.getElementById("hoursSinceLast"),
      velocity10m: document.getElementById("velocity10m"),
      isOnline: document.getElementById("isOnline"),
      useLastTxCity: document.getElementById("useLastTxCity"),
      analyzeBtn: document.getElementById("analyzeBtn"),
      // Alert Banner
      alertBanner: document.getElementById("alertBanner"),
      alertBannerTitle: document.getElementById("alertBannerTitle"),
      alertBannerDetail: document.getElementById("alertBannerDetail"),
      alertFreezeBtn: document.getElementById("alertFreezeBtn"),
      alertClearBtn: document.getElementById("alertClearBtn"),
      // Duplicate Resolver Panel
      duplicatePanel: document.getElementById("duplicatePanel"),
      duplicateBadge: document.getElementById("duplicateBadge"),
      duplicateSummary: document.getElementById("duplicateSummary"),
      duplicateInstancesList: document.getElementById("duplicateInstancesList"),
      dupRevokeClonesBtn: document.getElementById("dupRevokeClonesBtn"),
      dupAuthorizeJointBtn: document.getElementById("dupAuthorizeJointBtn"),
      dupFreezeAllBtn: document.getElementById("dupFreezeAllBtn"),
      // Risk Gauge, Model Info & Explainability
      modelMetricsPill: document.getElementById("modelMetricsPill"),
      riskLevelBadge: document.getElementById("riskLevelBadge"),
      decisionBadge: document.getElementById("decisionBadge"),
      riskGaugeArc: document.getElementById("riskGaugeArc"),
      riskScoreValue: document.getElementById("riskScoreValue"),
      reasonTags: document.getElementById("reasonTags"),
      featureBreakdown: document.getElementById("featureBreakdown"),
      // Geo Map
      geoMapSvg: document.getElementById("geoMapSvg"),
      geoArcLayer: document.getElementById("geoArcLayer"),
      geoMapCaption: document.getElementById("geoMapCaption"),
      // Telemetry
      geoDistanceVal: document.getElementById("geoDistanceVal"),
      impliedSpeedVal: document.getElementById("impliedSpeedVal"),
      velocitySummaryVal: document.getElementById("velocitySummaryVal"),
      crossBorderVal: document.getElementById("crossBorderVal"),
      // History
      exportCsvBtn: document.getElementById("exportCsvBtn"),
      clearHistoryBtn: document.getElementById("clearHistoryBtn"),
      historyFilters: document.getElementById("historyFilters"),
      historyList: document.getElementById("historyList"),
      // Optical Scanner Modal
      scannerModal: document.getElementById("scannerModal"),
      closeScannerBtn: document.getElementById("closeScannerBtn"),
      scanPresetButtons: document.getElementById("scanPresetButtons"),
      scanDropZone: document.getElementById("scanDropZone"),
      scanFileInput: document.getElementById("scanFileInput"),
      scanPreviewCanvas: document.getElementById("scanPreviewCanvas"),
      scannerVideo: document.getElementById("scannerVideo"),
      startCameraBtn: document.getElementById("startCameraBtn"),
      captureCameraBtn: document.getElementById("captureCameraBtn"),
      scannerCameraStatus: document.getElementById("scannerCameraStatus"),
      scanRawText: document.getElementById("scanRawText"),
      parseScanBtn: document.getElementById("parseScanBtn"),
      scannerResultBox: document.getElementById("scannerResultBox"),
      applyScannedCardBtn: document.getElementById("applyScannedCardBtn"),
    };
  }

  const LOCAL_CITIES = {
    mumbai: { lat: 19.076, lon: 72.8777, country: "IN", label: "Mumbai, India" },
    delhi: { lat: 28.6139, lon: 77.209, country: "IN", label: "New Delhi, India" },
    bengaluru: { lat: 12.9716, lon: 77.5946, country: "IN", label: "Bengaluru, India" },
    hyderabad: { lat: 17.385, lon: 78.4867, country: "IN", label: "Hyderabad, India" },
    chennai: { lat: 13.0827, lon: 80.2707, country: "IN", label: "Chennai, India" },
    new_york: { lat: 40.7128, lon: -74.006, country: "US", label: "New York, USA" },
    san_francisco: { lat: 37.7749, lon: -122.4194, country: "US", label: "San Francisco, USA" },
    london: { lat: 51.5074, lon: -0.1278, country: "GB", label: "London, UK" },
    paris: { lat: 48.8566, lon: 2.3522, country: "FR", label: "Paris, France" },
    singapore: { lat: 1.3521, lon: 103.8198, country: "SG", label: "Singapore" },
    tokyo: { lat: 35.6762, lon: 139.6503, country: "JP", label: "Tokyo, Japan" },
    dubai: { lat: 25.2048, lon: 55.2708, country: "AE", label: "Dubai, UAE" },
    sydney: { lat: -33.8688, lon: 151.2093, country: "AU", label: "Sydney, Australia" },
    toronto: { lat: 43.6532, lon: -79.3832, country: "CA", label: "Toronto, Canada" },
  };

  const LOCAL_CATEGORIES = {
    grocery: { label: "Grocery & Supermarket", prior_risk: 0.08, typical_amount: 55.0 },
    fuel: { label: "Fuel & EV Charging", prior_risk: 0.15, typical_amount: 65.0 },
    dining: { label: "Dining & Cafes", prior_risk: 0.12, typical_amount: 75.0 },
    online_retail: { label: "Online Retail", prior_risk: 0.28, typical_amount: 140.0 },
    travel: { label: "Airlines & Travel", prior_risk: 0.32, typical_amount: 420.0 },
    electronics: { label: "Consumer Electronics", prior_risk: 0.44, typical_amount: 380.0 },
    luxury_jewelry: { label: "Luxury & Jewelry", prior_risk: 0.64, typical_amount: 950.0 },
    crypto_digital: { label: "Crypto & Digital Goods", prior_risk: 0.74, typical_amount: 500.0 },
    atm_cash: { label: "ATM Cash Advance", prior_risk: 0.52, typical_amount: 220.0 },
  };

  const LOCAL_CURRENCIES = {
    USD: { symbol: "$", label: "USD ($)", rate_to_usd: 1.0 },
    INR: { symbol: "₹", label: "INR (₹)", rate_to_usd: 0.0119 },
    EUR: { symbol: "€", label: "EUR (€)", rate_to_usd: 1.08 },
    GBP: { symbol: "£", label: "GBP (£)", rate_to_usd: 1.27 },
  };

  const LOCAL_STORE_KEY = "aegiscard_standalone_store_v1";

  function loadLocalStore() {
    try {
      const raw = global.localStorage && global.localStorage.getItem(LOCAL_STORE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object") {
          return {
            nextId: Number(parsed.nextId || 1),
            transactions: Array.isArray(parsed.transactions) ? parsed.transactions : [],
            freezes: parsed.freezes && typeof parsed.freezes === "object" ? parsed.freezes : {},
            instances: Array.isArray(parsed.instances) ? parsed.instances : [],
          };
        }
      }
    } catch (_err) {
      // Ignore storage read error
    }
    return { nextId: 1, transactions: [], freezes: {}, instances: [] };
  }

  function saveLocalStore(store) {
    try {
      if (global.localStorage) {
        global.localStorage.setItem(LOCAL_STORE_KEY, JSON.stringify(store));
      }
    } catch (_err) {
      // Ignore storage write error
    }
  }

  function localHash(text) {
    let h1 = 0x811c9dc5;
    let h2 = 0x9e3779b9;
    const str = String(text || "");
    for (let i = 0; i < str.length; i += 1) {
      const ch = str.charCodeAt(i);
      h1 = Math.imul(h1 ^ ch, 0x01000193) >>> 0;
      h2 = Math.imul(h2 ^ (ch + i), 0x85ebca6b) >>> 0;
    }
    return (
      h1.toString(16).padStart(8, "0") +
      h2.toString(16).padStart(8, "0") +
      ((h1 ^ h2) >>> 0).toString(16).padStart(8, "0")
    ).padEnd(64, "0");
  }

  function localMaskPan(digits) {
    const clean = String(digits || "").replace(/\D/g, "");
    const last4 = clean.slice(-4) || "0000";
    return clean.length === 15
      ? `•••• •••••• •${last4}`
      : `•••• •••• •••• ${last4}`;
  }

  function localMaskHolder(holder) {
    const parts = String(holder || "CARDHOLDER").trim().toUpperCase().split(/\s+/).filter(Boolean);
    return parts.map((p) => (p.length <= 1 ? p : p[0] + "***")).join(" ") || "C***";
  }

  function localHaversineKm(c1, c2) {
    const a = LOCAL_CITIES[c1];
    const b = LOCAL_CITIES[c2];
    if (!a || !b || c1 === c2) return 0;
    const rad = Math.PI / 180;
    const dLat = (b.lat - a.lat) * rad;
    const dLon = (b.lon - a.lon) * rad;
    const h =
      Math.sin(dLat / 2) ** 2 +
      Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLon / 2) ** 2;
    return Math.round(6371 * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(Math.max(0, 1 - h))) * 10) / 10;
  }

  function localSummarizeInstances(instances) {
    const total = instances.length;
    const dup = total > 1;
    const authJoint = dup && instances.every((i) => i.trust_state === "AUTHORIZED_JOINT");
    const revokedBlocked = instances.some((i) => i.trust_state === "REVOKED_CLONE");
    const hasPrimary = instances.some((i) => i.trust_state === "TRUSTED_PRIMARY");
    const mismatch = !dup || authJoint ? false : hasPrimary ? instances.some((i) => i.trust_state === "ACTIVE") : true;
    return {
      total_instances: total,
      all_instances: instances,
      duplicate_detected: dup,
      identity_mismatch: mismatch,
      authorized_joint: authJoint,
      revoked_clone_blocked: revokedBlocked,
    };
  }

  function localStats(store) {
    const txs = store.transactions;
    const total = txs.length;
    const flagged = txs.filter(
      (t) => (t.risk_level === "HIGH" || t.risk_level === "MEDIUM" || t.status === "CONFIRMED_FRAUD") && t.status !== "CLEARED"
    ).length;
    const frozen = Object.values(store.freezes).filter((f) => f && f.is_frozen).length;
    const avg = total ? Math.round((txs.reduce((s, t) => s + Number(t.risk_score || 0), 0) / total) * 10) / 10 : 0;
    return { total_transactions: total, flagged_count: flagged, frozen_cards: frozen, avg_risk_score: avg };
  }

  function localError(message, status) {
    const err = new Error(message);
    err.status = status || 400;
    return err;
  }

  function localEngineRequest(url, options) {
    const parsedUrl = new URL(url, "http://127.0.0.1:8000");
    const path = parsedUrl.pathname;
    const method = String((options && options.method) || "GET").toUpperCase();
    const body = options && options.body ? JSON.parse(options.body) : {};
    const store = loadLocalStore();

    if (path === "/api/meta" && method === "GET") {
      return {
        cities: LOCAL_CITIES,
        categories: LOCAL_CATEGORIES,
        currencies: LOCAL_CURRENCIES,
        demo_card: FALLBACK_DEMO_CARD,
        duplicate_demo_pair: FALLBACK_DUPLICATE_PAIR,
        test_cards: {
          Visa: FALLBACK_DEMO_CARD,
          Mastercard: { card_number: "5425233430109903", card_holder: "ELENA ROSTOVA", expiry: "09/29", cvv: "518", network: "Mastercard" },
          RuPay: { card_number: "6521501234567893", card_holder: "PRIYA SHARMA", expiry: "11/28", cvv: "739", network: "RuPay" },
          Amex: { card_number: "378282246310005", card_holder: "ALEXANDER VANCE", expiry: "04/30", cvv: "8421", network: "Amex" },
        },
        scenarios: {
          safe: { ...FALLBACK_DUPLICATE_PAIR.original, id: "safe", label: "Safe · Domestic Grocery" },
          borderline: { card_number: "6521501234567893", card_holder: "PRIYA SHARMA", expiry: "11/28", cvv: "739", network: "RuPay", amount: 47000, currency: "INR", tx_time: "23:15", merchant_category: "electronics", tx_city: "bengaluru", home_city: "mumbai", hours_since_last: 3.5, velocity_10m: 2, velocity_1h: 3, is_online: true },
          mastercard_travel: { card_number: "5425233430109903", card_holder: "ELENA ROSTOVA", expiry: "09/29", cvv: "518", network: "Mastercard", amount: 620, currency: "EUR", tx_time: "18:45", merchant_category: "travel", tx_city: "paris", home_city: "london", hours_since_last: 5.5, velocity_10m: 1, velocity_1h: 2, is_online: true },
          suspicious: { card_number: "378282246310005", card_holder: "ALEXANDER VANCE", expiry: "04/30", cvv: "8421", network: "Amex", amount: 3400, currency: "USD", tx_time: "02:15", merchant_category: "crypto_digital", tx_city: "london", home_city: "mumbai", hours_since_last: 0.2, velocity_10m: 5, velocity_1h: 7, is_online: true },
        },
        model_info: { validation_roc_auc: 0.9004, validation_accuracy: 0.875, standalone_fallback: true },
      };
    }

    if (path === "/api/history" && method === "GET") {
      const level = (parsedUrl.searchParams.get("level") || "ALL").toUpperCase();
      const items = store.transactions.filter((t) => {
        const isFrozen = Boolean(store.freezes[t.card_token] && store.freezes[t.card_token].is_frozen);
        t.is_frozen = isFrozen;
        if (level === "ALL") return true;
        if (level === "FROZEN") return t.status === "FROZEN" || isFrozen;
        return t.risk_level === level;
      });
      return { items, stats: localStats(store) };
    }

    if (path === "/api/history" && method === "DELETE") {
      store.transactions = [];
      if (parsedUrl.searchParams.get("reset_freezes") === "true") {
        store.freezes = {};
        store.instances = [];
      }
      saveLocalStore(store);
      return { ok: true, stats: localStats(store) };
    }

    if (path === "/api/history/resolve" && method === "POST") {
      const item = store.transactions.find((t) => Number(t.id) === Number(body.id));
      if (!item) throw localError("Transaction not found.", 404);
      item.status = String(body.status || "CLEARED").toUpperCase();
      saveLocalStore(store);
      return { ok: true, stats: localStats(store) };
    }

    if (path === "/api/card-status" && method === "POST") {
      const digits = String(body.card_number || "").replace(/\D/g, "");
      const token = localHash(digits);
      const freezeState = store.freezes[token] || { is_frozen: false, reason: "" };
      const cardInstances = store.instances.filter((i) => i.card_token === token);
      return {
        masked_pan: localMaskPan(digits),
        network: global.CardWorkbench ? global.CardWorkbench.detectNetwork(digits) : "Card",
        card_token_short: token.slice(0, 12),
        freeze_state: freezeState,
        duplicate_info: localSummarizeInstances(cardInstances),
      };
    }

    if (path === "/api/freeze" && method === "POST") {
      const digits = String(body.card_number || "").replace(/\D/g, "");
      const token = localHash(digits);
      const masked = localMaskPan(digits);
      const net = global.CardWorkbench ? global.CardWorkbench.detectNetwork(digits) : "Card";
      const freezeState = { is_frozen: Boolean(body.frozen), reason: String(body.reason || "") };
      store.freezes[token] = freezeState;
      saveLocalStore(store);
      return { freeze_state: freezeState, masked_pan: masked, network: net, stats: localStats(store) };
    }

    if (path === "/api/scan" && method === "POST") {
      const rawText = String(body.raw_scan_text || "");
      const parsedLocal = global.CardWorkbench ? global.CardWorkbench.parseCardText(rawText) : {};
      const digits = String(body.card_number || parsedLocal.digits || "").replace(/\D/g, "");
      const expiry = String(body.expiry || parsedLocal.expiry || "");
      const holder = String(body.card_holder || parsedLocal.holder || "CARDHOLDER").toUpperCase();
      const cvv = String(body.cvv || parsedLocal.cvv || "");
      if (!global.CardWorkbench || !global.CardWorkbench.luhnCheck(digits)) {
        throw localError("Card number failed Luhn mod-10 checksum.", 400);
      }
      if (!global.CardWorkbench.validateExpiry(expiry)) {
        throw localError("Card expiry date is invalid or expired.", 400);
      }
      const token = localHash(digits);
      const fp = localHash(`${token}|${holder}|${expiry}`);
      const masked = localMaskPan(digits);
      const net = global.CardWorkbench.detectNetwork(digits);
      let existing = store.instances.find((i) => i.card_token === token && i.identity_fingerprint === fp);
      if (existing) {
        existing.scan_count += 1;
        existing.last_city = body.tx_city || existing.last_city;
      } else {
        existing = {
          id: store.nextId++,
          card_token: token,
          identity_fingerprint: fp,
          identity_short: fp.slice(0, 10),
          masked_pan: masked,
          network: net,
          card_holder_masked: localMaskHolder(holder),
          expiry_masked: `••/${expiry.slice(-2)}`,
          last_city: body.tx_city || "mumbai",
          device_label: body.device_label || "Optical Scanner (Local)",
          scan_count: 1,
          trust_state: "ACTIVE",
        };
        store.instances.push(existing);
      }
      saveLocalStore(store);
      const allInst = store.instances.filter((i) => i.card_token === token).map((i) => ({ ...i, is_current: i.id === existing.id }));
      return {
        masked_pan: masked,
        network: net,
        card_token_short: token.slice(0, 12),
        parsed: { card_number: digits, card_holder: holder, expiry, cvv, network: net },
        freeze_state: store.freezes[token] || { is_frozen: false, reason: "" },
        duplicate_info: localSummarizeInstances(allInst),
      };
    }

    if (path === "/api/duplicates/resolve" && method === "POST") {
      const digits = String(body.card_number || "").replace(/\D/g, "");
      const token = localHash(digits);
      const action = String(body.action || "").toUpperCase();
      const cardInstances = store.instances.filter((i) => i.card_token === token);
      if (!cardInstances.length) throw localError("No registered card instances found.", 404);
      const primaryId = Number(body.primary_instance_id || cardInstances[0].id);
      if (action === "AUTHORIZE_JOINT") {
        cardInstances.forEach((i) => { i.trust_state = "AUTHORIZED_JOINT"; });
      } else if (action === "FREEZE_ALL") {
        store.freezes[token] = { is_frozen: true, reason: "Duplicate / cloned PAN detected" };
        cardInstances.forEach((i) => { i.trust_state = i.id === primaryId ? "TRUSTED_PRIMARY" : "REVOKED_CLONE"; });
      } else {
        cardInstances.forEach((i) => { i.trust_state = i.id === primaryId ? "TRUSTED_PRIMARY" : "REVOKED_CLONE"; });
      }
      saveLocalStore(store);
      return {
        ok: true,
        duplicate_info: localSummarizeInstances(cardInstances),
        freeze_state: store.freezes[token] || { is_frozen: false, reason: "" },
        stats: localStats(store),
      };
    }

    if (path === "/api/evaluate" && method === "POST") {
      const digits = String(body.card_number || "").replace(/\D/g, "");
      const expiry = String(body.expiry || "");
      const holder = String(body.card_holder || "CARDHOLDER").toUpperCase();
      const token = localHash(digits);
      const masked = localMaskPan(digits);
      const net = global.CardWorkbench ? global.CardWorkbench.detectNetwork(digits) : "Card";
      const freezeState = store.freezes[token] || { is_frozen: false, reason: "" };
      if (freezeState.is_frozen) {
        return { blocked_frozen: true, blocked_clone: false, freeze_state: freezeState, masked_pan: masked, network: net, stats: localStats(store) };
      }
      const fp = localHash(`${token}|${holder}|${expiry}`);
      let inst = store.instances.find((i) => i.card_token === token && i.identity_fingerprint === fp);
      if (!inst) {
        inst = {
          id: store.nextId++,
          card_token: token,
          identity_fingerprint: fp,
          identity_short: fp.slice(0, 10),
          masked_pan: masked,
          network: net,
          card_holder_masked: localMaskHolder(holder),
          expiry_masked: `••/${expiry.slice(-2)}`,
          last_city: body.tx_city || "mumbai",
          device_label: body.device_label || "Web Workbench (Local)",
          scan_count: 1,
          trust_state: "ACTIVE",
        };
        store.instances.push(inst);
      } else {
        inst.scan_count += 1;
        inst.last_city = body.tx_city || inst.last_city;
      }
      const allInst = store.instances.filter((i) => i.card_token === token).map((i) => ({ ...i, is_current: i.id === inst.id }));
      const dupInfo = localSummarizeInstances(allInst);
      if (inst.trust_state === "REVOKED_CLONE" || dupInfo.revoked_clone_blocked) {
        saveLocalStore(store);
        return { blocked_clone: true, blocked_frozen: false, duplicate_info: dupInfo, freeze_state: freezeState, masked_pan: masked, network: net, stats: localStats(store) };
      }

      const txCity = body.tx_city || "mumbai";
      const homeCity = body.home_city || txCity;
      const lastTx = store.transactions.find((t) => t.card_token === token);
      const prevCity = body.previous_city || (body.geo_chain_mode === "auto" && lastTx ? lastTx.tx_city : homeCity);
      const prevSource = body.previous_city ? "manual" : (body.geo_chain_mode === "auto" && lastTx ? "sqlite_last_tx" : "home_city");
      const dist = localHaversineKm(prevCity, txCity);
      const hours = Math.max(0.05, Number(body.hours_since_last || 24));
      const speed = dist > 0 ? Math.round((dist / hours) * 10) / 10 : 0;
      const currency = String(body.currency || "USD").toUpperCase();
      const rate = (LOCAL_CURRENCIES[currency] || LOCAL_CURRENCIES.USD).rate_to_usd;
      const amount = Number(body.amount || 50);
      const amountUsd = Math.round(amount * rate * 100) / 100;
      const catMeta = LOCAL_CATEGORIES[body.merchant_category] || LOCAL_CATEGORIES.online_retail;
      const hour = parseInt(String(body.tx_time || "12:00").split(":")[0], 10) || 12;
      const lateNight = hour >= 23 || hour < 5;
      const v10 = Math.max(1, Number(body.velocity_10m || 1));
      const v1h = Math.max(v10, Number(body.velocity_1h || v10));
      const isCross = LOCAL_CITIES[txCity] && LOCAL_CITIES[homeCity] && LOCAL_CITIES[txCity].country !== LOCAL_CITIES[homeCity].country;

      let prob = 0.03 + 0.16 * catMeta.prior_risk;
      if (amountUsd > catMeta.typical_amount * 2) prob += 0.18;
      if (lateNight) prob += 0.14;
      if (body.is_online) prob += 0.10;
      if (isCross) prob += 0.16;
      if (speed > 900 && dist > 80) prob += 0.34;
      if (v10 >= 3) prob += 0.25;
      if (dupInfo.identity_mismatch) prob += 0.38;
      const score = Math.round(Math.max(1.5, Math.min(99.9, prob * 100)) * 10) / 10;
      const level = score >= 70 ? "HIGH" : score >= 35 ? "MEDIUM" : "LOW";
      const decision = score >= 70 ? "BLOCK_AND_FREEZE" : score >= 35 ? "CHALLENGE" : "APPROVE";
      const tags = [];
      if (dupInfo.identity_mismatch) tags.push({ code: "DUPLICATE_PAN_CLONE", label: "Duplicate / Cloned PAN Detected", polarity: "risk", detail: `${dupInfo.total_instances} distinct identities share this PAN.` });
      if (dupInfo.authorized_joint) tags.push({ code: "AUTHORIZED_JOINT_CARD", label: "Authorized Joint Cardholders", polarity: "trust", detail: "Verified joint holders on shared PAN." });
      if (speed > 900 && dist > 80) tags.push({ code: "IMPOSSIBLE_TRAVEL", label: "Impossible Travel Velocity", polarity: "risk", detail: `${dist} km in ${hours}h (${speed} km/h).` });
      if (v10 >= 3) tags.push({ code: "HIGH_VELOCITY", label: "Burst Swipe Velocity", polarity: "risk", detail: `${v10} swipes in 10m.` });
      if (lateNight) tags.push({ code: "LATE_NIGHT_WINDOW", label: "Late-Night Window", polarity: "risk", detail: `Transaction at ${body.tx_time}.` });
      if (!tags.length) tags.push({ code: "TYPICAL_SPEND", label: "Normal Spend & Location", polarity: "trust", detail: "Matches expected cardholder activity." });

      const entry = {
        id: store.nextId++,
        card_token: token,
        card_token_short: token.slice(0, 12),
        masked_pan: masked,
        card_holder_masked: localMaskHolder(holder),
        network: net,
        amount,
        currency,
        amount_usd: amountUsd,
        merchant_category: body.merchant_category || "online_retail",
        merchant_label: catMeta.label,
        tx_city: txCity,
        home_city: homeCity,
        previous_city: prevCity,
        tx_time: body.tx_time || "12:00",
        is_online: Boolean(body.is_online),
        geo_distance_km: dist,
        implied_speed_kmh: speed,
        velocity_10m: v10,
        velocity_1h: v1h,
        is_cross_border: Boolean(isCross),
        risk_score: score,
        risk_level: level,
        decision,
        status: decision === "BLOCK_AND_FREEZE" ? "FROZEN" : decision === "CHALLENGE" ? "CHALLENGED" : "APPROVED",
        reason_tags: tags,
        feature_contributions: [
          { feature: "duplicate_pan", label: "PAN Identity Uniqueness", contribution: dupInfo.identity_mismatch ? 1.85 : -0.35 },
          { feature: "travel_speed_risk", label: "Implied Travel Speed", contribution: speed > 900 ? 1.4 : -0.25 },
          { feature: "velocity_10m", label: "10-Min Swipe Velocity", contribution: v10 >= 3 ? 1.15 : -0.2 },
          { feature: "amount_ratio", label: "Spend vs Category Typical", contribution: amountUsd > catMeta.typical_amount * 2 ? 0.9 : -0.3 },
        ],
      };
      store.transactions.unshift(entry);
      saveLocalStore(store);

      return {
        blocked_frozen: false,
        blocked_clone: false,
        transaction_id: entry.id,
        masked_pan: masked,
        card_token_short: token.slice(0, 12),
        network: net,
        freeze_state: freezeState,
        duplicate_info: dupInfo,
        prediction: { risk_score: score, risk_level: level, decision, reason_tags: tags, feature_contributions: entry.feature_contributions, currency, amount_usd: amountUsd },
        telemetry: { geo_distance_km: dist, implied_speed_kmh: speed, is_cross_border: Boolean(isCross), velocity_10m: v10, velocity_1h: v1h, previous_city: prevCity, previous_city_source: prevSource, tx_city: txCity, home_city: homeCity },
        stats: localStats(store),
        history_entry: entry,
      };
    }

    throw localError(`Unsupported local endpoint: ${path}`, 404);
  }

  function getApiBaseCandidates() {
    if (state.resolvedApiBase !== null) {
      return [state.resolvedApiBase];
    }
    if (global.location && global.location.protocol === "file:") {
      return ["http://127.0.0.1:8000", "http://localhost:8000"];
    }
    const origin = (global.location && global.location.origin) || "";
    const candidates = [""];
    if (origin !== "http://127.0.0.1:8000") candidates.push("http://127.0.0.1:8000");
    if (origin !== "http://localhost:8000") candidates.push("http://localhost:8000");
    return candidates;
  }

  function isStaticHosting() {
    return Boolean(
      global.location &&
        (/\.github\.io$/i.test(global.location.hostname || "") ||
          global.location.protocol === "file:")
    );
  }

  function setOfflineBadge() {
    const { modelMetricsPill } = getEls();
    if (!modelMetricsPill) return;
    const isGitHubPages = Boolean(
      global.location && /\.github\.io$/i.test(global.location.hostname || "")
    );
    modelMetricsPill.textContent = isGitHubPages
      ? "GITHUB PAGES • IN-BROWSER ENGINE"
      : "STANDALONE MODE • RUN python server.py";
    modelMetricsPill.title = isGitHubPages
      ? "Running zero-backend in-browser ML & localStorage mode on GitHub Pages."
      : "Backend HTTP server unreachable; running local browser simulation.";
  }

  function runLocalFallback(url, options, fallbackError) {
    state.offlineMode = true;
    setOfflineBadge();
    try {
      return localEngineRequest(url, options);
    } catch (localErr) {
      if (localErr && typeof localErr.status === "number") {
        throw localErr;
      }
      throw fallbackError || localErr;
    }
  }

  async function apiRequest(url, options) {
    if (
      state.offlineMode ||
      (global.location && /\.github\.io$/i.test(global.location.hostname || ""))
    ) {
      return runLocalFallback(url, options, null);
    }

    const candidates = getApiBaseCandidates();
    let lastNetworkError = null;

    for (let i = 0; i < candidates.length; i += 1) {
      const base = candidates[i];
      const fullUrl = `${base}${url}`;
      try {
        const response = await fetch(fullUrl, {
          headers: {
            Accept: "application/json",
            ...(options && options.body ? { "Content-Type": "application/json" } : {}),
            ...(options && options.headers ? options.headers : {}),
          },
          ...options,
        });

        let payload = null;
        try {
          payload = await response.json();
        } catch (_err) {
          payload = null;
        }

        // If static file server returns non-JSON 404/405 for /api/*, treat as static hosting
        if (
          !response.ok &&
          payload === null &&
          (response.status === 404 || response.status === 405)
        ) {
          lastNetworkError = new Error(`Static host (${response.status})`);
          continue;
        }

        state.resolvedApiBase = base;
        if (state.offlineMode) {
          state.offlineMode = false;
          if (state.meta.model_info) {
            renderModelMetrics(state.meta.model_info);
          }
        }

        if (!response.ok) {
          const msg =
            (payload && (payload.error || payload.message)) ||
            `Request failed (${response.status})`;
          const error = new Error(msg);
          error.status = response.status;
          error.payload = payload;
          throw error;
        }
        return payload;
      } catch (err) {
        if (err && typeof err.status === "number") {
          throw err;
        }
        lastNetworkError = err;
      }
    }

    return runLocalFallback(url, options, lastNetworkError);
  }

  function getCurrencySymbol(code) {
    const upper = String(code || "USD").toUpperCase();
    const meta = state.meta.currencies && state.meta.currencies[upper];
    if (meta && meta.symbol) {
      return meta.symbol;
    }
    return FALLBACK_CURRENCY_SYMBOLS[upper] || "$";
  }

  function formatCurrencyAmount(amount, currencyCode) {
    const sym = getCurrencySymbol(currencyCode);
    const num = Number(amount || 0);
    return `${sym}${num.toLocaleString(undefined, {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}`;
  }

  function formatCityLabel(cityKey) {
    const cityMeta = state.meta.cities && state.meta.cities[cityKey];
    if (cityMeta && cityMeta.label) {
      return cityMeta.label;
    }
    return String(cityKey || "Unknown")
      .replace(/_/g, " ")
      .replace(/\b\w/g, (ch) => ch.toUpperCase());
  }

  function shortCityName(cityKey) {
    return formatCityLabel(cityKey).split(",")[0].trim();
  }

  function populateSelectOptions(selectEl, itemsMap, preferredValue) {
    if (!selectEl || !itemsMap || typeof itemsMap !== "object") return;
    const previousValue = selectEl.value;
    selectEl.textContent = "";

    Object.entries(itemsMap).forEach(([key, item]) => {
      const option = document.createElement("option");
      option.value = key;
      option.textContent = (item && item.label) || key;
      selectEl.appendChild(option);
    });

    if (previousValue && itemsMap[previousValue]) {
      selectEl.value = previousValue;
    } else if (preferredValue && itemsMap[preferredValue]) {
      selectEl.value = preferredValue;
    }
  }

  function renderModelMetrics(modelInfo) {
    const { modelMetricsPill } = getEls();
    if (!modelMetricsPill || !modelInfo || typeof modelInfo !== "object") return;

    const rocAuc = Number(modelInfo.validation_roc_auc);
    const valAcc = Number(modelInfo.validation_accuracy);
    const rocText = Number.isFinite(rocAuc) ? rocAuc.toFixed(3) : "--";
    const accText = Number.isFinite(valAcc) ? `${(valAcc * 100).toFixed(1)}%` : "--";
    modelMetricsPill.textContent = `ROC-AUC ${rocText} • ACC ${accText}`;

    const f1 = Number.isFinite(Number(modelInfo.validation_f1))
      ? Number(modelInfo.validation_f1).toFixed(3)
      : "--";
    const prec = Number.isFinite(Number(modelInfo.validation_precision))
      ? `${(Number(modelInfo.validation_precision) * 100).toFixed(1)}%`
      : "--";
    const rec = Number.isFinite(Number(modelInfo.validation_recall))
      ? `${(Number(modelInfo.validation_recall) * 100).toFixed(1)}%`
      : "--";
    modelMetricsPill.title = `Model ${modelInfo.version || ""} | Holdout (${modelInfo.validation_size || 1000} tx): ROC-AUC ${rocText}, Acc ${accText}, F1 ${f1}, Prec ${prec}, Rec ${rec}`;
  }

  function renderStats(stats) {
    if (!stats || typeof stats !== "object") return;
    const els = getEls();
    if (els.kpiTotal) {
      els.kpiTotal.textContent = String(Number(stats.total_transactions || 0));
    }
    if (els.kpiFlagged) {
      els.kpiFlagged.textContent = String(Number(stats.flagged_count || 0));
    }
    if (els.kpiFrozen) {
      els.kpiFrozen.textContent = String(Number(stats.frozen_cards || 0));
    }
    if (els.kpiAvgRisk) {
      const avg = Number(stats.avg_risk_score || 0);
      els.kpiAvgRisk.textContent = `${avg.toFixed(1)}%`;
    }
  }

  function getLevelColor(levelOrMode) {
    switch (String(levelOrMode || "").toUpperCase()) {
      case "HIGH":
      case "CLONE_BLOCKED":
        return "#ef4444";
      case "MEDIUM":
        return "#f59e0b";
      case "LOW":
        return "#22c55e";
      case "FROZEN":
        return "#38bdf8";
      default:
        return "#94a3b8";
    }
  }

  function animateGauge(targetScore, levelOrMode) {
    const { riskGaugeArc, riskScoreValue } = getEls();
    if (!riskGaugeArc || !riskScoreValue) return;

    const clamped = Math.max(0, Math.min(100, Number(targetScore) || 0));
    const circumference =
      parseFloat(riskGaugeArc.getAttribute("data-circumference")) || 502.65;
    const targetOffset = circumference * (1 - clamped / 100);

    riskGaugeArc.style.stroke = getLevelColor(levelOrMode);
    riskGaugeArc.style.strokeDasharray = String(circumference);
    riskGaugeArc.style.strokeDashoffset = targetOffset.toFixed(2);

    if (state.gaugeAnimFrame) {
      cancelAnimationFrame(state.gaugeAnimFrame);
      state.gaugeAnimFrame = null;
    }

    const startScore = state.currentGaugeScore;
    const durationMs = 480;
    const startTime = performance.now();

    function tick(now) {
      const elapsed = now - startTime;
      const t = Math.min(1, elapsed / durationMs);
      const eased = 1 - Math.pow(1 - t, 3);
      const current = startScore + (clamped - startScore) * eased;
      riskScoreValue.textContent = `${current.toFixed(1)}%`;

      if (t < 1) {
        state.gaugeAnimFrame = requestAnimationFrame(tick);
      } else {
        state.currentGaugeScore = clamped;
        riskScoreValue.textContent = `${clamped.toFixed(1)}%`;
        state.gaugeAnimFrame = null;
      }
    }

    state.gaugeAnimFrame = requestAnimationFrame(tick);
  }

  function updateRiskBadges(riskLevel, decision) {
    const { riskLevelBadge, decisionBadge } = getEls();
    const levelUpper = String(riskLevel || "IDLE").toUpperCase();
    const decisionUpper = String(decision || "AWAITING SCAN").toUpperCase();

    if (riskLevelBadge) {
      let levelClass = "level-idle";
      let levelText = "STANDBY";
      if (levelUpper === "LOW") {
        levelClass = "level-low";
        levelText = "LOW RISK";
      } else if (levelUpper === "MEDIUM") {
        levelClass = "level-medium";
        levelText = "MEDIUM RISK";
      } else if (levelUpper === "HIGH") {
        levelClass = "level-high";
        levelText = "HIGH RISK";
      } else if (levelUpper === "FROZEN") {
        levelClass = "level-frozen";
        levelText = "FROZEN";
      } else if (levelUpper === "CLONE_BLOCKED") {
        levelClass = "level-high";
        levelText = "CLONE BLOCKED";
      }
      riskLevelBadge.className = `risk-level-badge ${levelClass}`;
      riskLevelBadge.textContent = levelText;
    }

    if (decisionBadge) {
      let decClass = "decision-idle";
      if (decisionUpper === "APPROVE") {
        decClass = "decision-approve";
      } else if (decisionUpper === "CHALLENGE") {
        decClass = "decision-challenge";
      } else if (
        decisionUpper === "BLOCK_AND_FREEZE" ||
        decisionUpper === "BLOCKED"
      ) {
        decClass = "decision-block";
      }
      decisionBadge.className = `decision-badge ${decClass}`;
      decisionBadge.textContent = decisionUpper.replace(/_/g, " ");
    }
  }

  function renderReasonTags(tags) {
    const { reasonTags } = getEls();
    if (!reasonTags) return;
    reasonTags.textContent = "";

    if (!Array.isArray(tags) || tags.length === 0) {
      const empty = document.createElement("span");
      empty.className = "reason-tag is-neutral";
      empty.textContent = "No risk or trust signals available.";
      reasonTags.appendChild(empty);
      return;
    }

    tags.forEach((tag) => {
      const chip = document.createElement("span");
      const polarity =
        tag && tag.polarity === "risk"
          ? "is-risk"
          : tag && tag.polarity === "trust"
          ? "is-trust"
          : "is-neutral";
      chip.className = `reason-tag ${polarity}`;
      const prefix = polarity === "is-risk" ? "▲" : polarity === "is-trust" ? "✓" : "•";
      chip.textContent = `${prefix} ${tag.label || tag.code || "Signal"}`;
      if (tag && tag.detail) {
        chip.title = tag.detail;
      }
      reasonTags.appendChild(chip);
    });
  }

  function renderFeatureContributions(contributions, emptyMessage) {
    const { featureBreakdown } = getEls();
    if (!featureBreakdown) return;
    featureBreakdown.textContent = "";

    if (!Array.isArray(contributions) || contributions.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-muted";
      p.textContent =
        emptyMessage || "Feature log-odds & interaction weights will appear after scoring.";
      featureBreakdown.appendChild(p);
      return;
    }

    const topItems = contributions.slice(0, 7);
    const maxAbs = Math.max(
      1.0,
      ...topItems.map((item) => Math.abs(Number(item.contribution) || 0))
    );

    topItems.forEach((item) => {
      const contrib = Number(item.contribution) || 0;
      const widthPct = Math.max(6, Math.min(100, (Math.abs(contrib) / maxAbs) * 100));
      const isRisk = contrib >= 0;

      const row = document.createElement("div");
      row.className = "feature-row";

      const nameEl = document.createElement("span");
      nameEl.className = "feature-name";
      nameEl.textContent = item.label || item.feature || "Feature";
      nameEl.title = item.label || item.feature || "";

      const track = document.createElement("div");
      track.className = "feature-bar-track";

      const fill = document.createElement("div");
      fill.className = `feature-bar-fill ${isRisk ? "is-risk" : "is-trust"}`;
      fill.style.width = `${widthPct.toFixed(1)}%`;
      track.appendChild(fill);

      const valEl = document.createElement("span");
      valEl.className = "feature-val";
      valEl.textContent = `${contrib >= 0 ? "+" : ""}${contrib.toFixed(2)}`;

      row.appendChild(nameEl);
      row.appendChild(track);
      row.appendChild(valEl);
      featureBreakdown.appendChild(row);
    });
  }

  function projectLatLon(cityKey) {
    const meta = state.meta.cities && state.meta.cities[cityKey];
    if (!meta) return null;
    const x = Math.max(6, Math.min(354, Number(meta.lon) + 180));
    const y = Math.max(6, Math.min(144, ((90 - Number(meta.lat)) * 150) / 180));
    return { x, y, label: shortCityName(cityKey) };
  }

  function createSvgEl(tagName, attrs) {
    const el = document.createElementNS(SVG_NS, tagName);
    if (attrs) {
      Object.entries(attrs).forEach(([k, v]) => {
        el.setAttribute(k, String(v));
      });
    }
    return el;
  }

  function renderGeoLabel(layer, x, y, text, color, alignRightEdge) {
    const nearRight = x > 265 || alignRightEdge;
    const textX = nearRight ? x - 7 : x + 7;
    const textY = y < 18 ? y + 10 : y - 5;
    const label = createSvgEl("text", {
      x: textX.toFixed(1),
      y: textY.toFixed(1),
      fill: color,
      "font-size": "8.5",
      "font-weight": "700",
      "font-family": "ui-monospace, monospace",
      "text-anchor": nearRight ? "end" : "start",
      "paint-order": "stroke",
      stroke: "#07090d",
      "stroke-width": "2.4",
    });
    label.textContent = text;
    layer.appendChild(label);
  }

  function formatOriginSourceLabel(source) {
    switch (source) {
      case "sqlite_last_tx":
        return "Chained from last swipe";
      case "manual":
        return "Manual origin";
      case "home_city":
        return "Home city baseline";
      case "audit_record":
        return "Audit snapshot";
      default:
        return "Origin";
    }
  }

  function renderGeoMap({
    originCity,
    destCity,
    distanceKm,
    speedKmh,
    source,
    riskLevel,
  }) {
    const { geoArcLayer, geoMapCaption } = getEls();
    if (!geoArcLayer) return;
    geoArcLayer.textContent = "";

    const originPt = projectLatLon(originCity || destCity);
    const destPt = projectLatLon(destCity || originCity);
    const strokeColor = getLevelColor(riskLevel || "LOW");

    if (!destPt) {
      if (geoMapCaption) {
        geoMapCaption.textContent = "Origin → Destination geo-trajectory unavailable.";
      }
      return;
    }

    const dist = Number(distanceKm || 0);
    const speed = Number(speedKmh || 0);
    const sameSpot =
      !originPt ||
      (Math.abs(originPt.x - destPt.x) < 1.2 && Math.abs(originPt.y - destPt.y) < 1.2);

    if (sameSpot) {
      geoArcLayer.appendChild(
        createSvgEl("circle", {
          cx: destPt.x.toFixed(1),
          cy: destPt.y.toFixed(1),
          r: "9",
          fill: "none",
          stroke: strokeColor,
          "stroke-width": "1.2",
          "stroke-opacity": "0.55",
        })
      );
      geoArcLayer.appendChild(
        createSvgEl("circle", {
          cx: destPt.x.toFixed(1),
          cy: destPt.y.toFixed(1),
          r: "4",
          fill: strokeColor,
          stroke: "#f8fafc",
          "stroke-width": "1.1",
        })
      );
      renderGeoLabel(geoArcLayer, destPt.x, destPt.y, destPt.label, "#f8fafc", false);
      if (geoMapCaption) {
        geoMapCaption.textContent = `${destPt.label} (Local • 0 km • ${formatOriginSourceLabel(source)})`;
      }
      return;
    }

    const midX = (originPt.x + destPt.x) / 2;
    const midY = (originPt.y + destPt.y) / 2;
    const segLen = Math.hypot(destPt.x - originPt.x, destPt.y - originPt.y);
    const lift = Math.min(46, Math.max(14, segLen * 0.34));
    const ctrlX = midX;
    const ctrlY = Math.max(8, midY - lift);
    const dPath = `M ${originPt.x.toFixed(1)} ${originPt.y.toFixed(1)} Q ${ctrlX.toFixed(1)} ${ctrlY.toFixed(1)} ${destPt.x.toFixed(1)} ${destPt.y.toFixed(1)}`;

    geoArcLayer.appendChild(
      createSvgEl("path", {
        d: dPath,
        fill: "none",
        stroke: strokeColor,
        "stroke-width": "3.6",
        "stroke-opacity": "0.22",
        "stroke-linecap": "round",
      })
    );
    geoArcLayer.appendChild(
      createSvgEl("path", {
        d: dPath,
        fill: "none",
        stroke: strokeColor,
        "stroke-width": "1.8",
        "stroke-dasharray": "4 3",
        "stroke-linecap": "round",
      })
    );

    geoArcLayer.appendChild(
      createSvgEl("circle", {
        cx: originPt.x.toFixed(1),
        cy: originPt.y.toFixed(1),
        r: "3.6",
        fill: "#0f172a",
        stroke: "#cbd5e1",
        "stroke-width": "1.6",
      })
    );

    geoArcLayer.appendChild(
      createSvgEl("circle", {
        cx: destPt.x.toFixed(1),
        cy: destPt.y.toFixed(1),
        r: "8",
        fill: strokeColor,
        "fill-opacity": "0.2",
        stroke: strokeColor,
        "stroke-width": "1",
      })
    );
    geoArcLayer.appendChild(
      createSvgEl("circle", {
        cx: destPt.x.toFixed(1),
        cy: destPt.y.toFixed(1),
        r: "3.8",
        fill: strokeColor,
        stroke: "#f8fafc",
        "stroke-width": "1.1",
      })
    );

    renderGeoLabel(
      geoArcLayer,
      originPt.x,
      originPt.y,
      originPt.label,
      "#cbd5e1",
      originPt.x > destPt.x
    );
    renderGeoLabel(
      geoArcLayer,
      destPt.x,
      destPt.y,
      destPt.label,
      "#f8fafc",
      destPt.x < originPt.x && destPt.x > 65
    );

    if (geoMapCaption) {
      geoMapCaption.textContent = `${originPt.label} → ${destPt.label} • ${dist.toLocaleString(undefined, {
        maximumFractionDigits: 1,
      })} km (${speed.toLocaleString(undefined, { maximumFractionDigits: 0 })} km/h) • ${formatOriginSourceLabel(source)}`;
    }
  }

  function renderTelemetry(telemetry) {
    const {
      geoDistanceVal,
      impliedSpeedVal,
      velocitySummaryVal,
      crossBorderVal,
    } = getEls();
    const t = telemetry || {};

    if (geoDistanceVal) {
      const dist = Number(t.geo_distance_km || 0);
      geoDistanceVal.textContent = `${dist.toLocaleString(undefined, {
        maximumFractionDigits: 1,
      })} km`;
    }
    if (impliedSpeedVal) {
      const speed = Number(t.implied_speed_kmh || 0);
      impliedSpeedVal.textContent = `${speed.toLocaleString(undefined, {
        maximumFractionDigits: 1,
      })} km/h`;
    }
    if (velocitySummaryVal) {
      const v10 = Number(t.velocity_10m ?? 1);
      const v1h = Number(t.velocity_1h ?? v10);
      velocitySummaryVal.textContent = `${v10} / ${v1h} tx`;
    }
    if (crossBorderVal) {
      crossBorderVal.textContent = t.is_cross_border ? "Cross-Border" : "Domestic";
    }
  }

  function showAlertBanner({ isFrozen, title, detail }) {
    const {
      alertBanner,
      alertBannerTitle,
      alertBannerDetail,
      alertFreezeBtn,
    } = getEls();
    if (!alertBanner) return;

    alertBanner.classList.toggle("is-frozen-alert", Boolean(isFrozen));
    if (alertBannerTitle) {
      alertBannerTitle.textContent = title || "Security Alert";
    }
    if (alertBannerDetail) {
      alertBannerDetail.textContent = detail || "";
    }
    if (alertFreezeBtn) {
      alertFreezeBtn.textContent = isFrozen ? "Unfreeze Card" : "Freeze Card";
    }
    alertBanner.hidden = false;
  }

  function hideAlertBanner() {
    const { alertBanner } = getEls();
    if (alertBanner) {
      alertBanner.hidden = true;
      alertBanner.classList.remove("is-frozen-alert");
    }
  }

  // ========================================================================
  // Duplicate / Cloned PAN Detection & Resolution Panel
  // ========================================================================

  function hideDuplicatePanel() {
    const { duplicatePanel, duplicateInstancesList } = getEls();
    state.duplicateCardDigits = "";
    state.selectedPrimaryInstanceId = null;
    if (duplicateInstancesList) {
      duplicateInstancesList.textContent = "";
    }
    if (duplicatePanel) {
      duplicatePanel.hidden = true;
      duplicatePanel.classList.remove("is-authorized-joint");
    }
  }

  function renderDuplicatePanel(dupInfo, cardDigits) {
    const {
      duplicatePanel,
      duplicateBadge,
      duplicateSummary,
      duplicateInstancesList,
      dupRevokeClonesBtn,
      dupAuthorizeJointBtn,
    } = getEls();
    if (!duplicatePanel) return;

    const allInstances =
      dupInfo && Array.isArray(dupInfo.all_instances) ? dupInfo.all_instances : [];
    const shouldShow =
      dupInfo &&
      (dupInfo.total_instances > 1 ||
        dupInfo.duplicate_detected ||
        dupInfo.revoked_clone_blocked ||
        allInstances.length > 1);

    if (!shouldShow) {
      hideDuplicatePanel();
      return;
    }

    if (cardDigits) {
      state.duplicateCardDigits = String(cardDigits).replace(/\D/g, "");
    } else if (global.CardWorkbench) {
      state.duplicateCardDigits = global.CardWorkbench.getCardValues().digits;
    }

    const existingSelectionStillValid = allInstances.some(
      (inst) => Number(inst.id) === Number(state.selectedPrimaryInstanceId)
    );
    if (!existingSelectionStillValid) {
      const preferred =
        allInstances.find((inst) => inst.trust_state === "TRUSTED_PRIMARY") ||
        allInstances.find((inst) => inst.trust_state === "ACTIVE") ||
        allInstances[0];
      state.selectedPrimaryInstanceId = preferred ? Number(preferred.id) : null;
    }

    const isJoint = Boolean(dupInfo.authorized_joint);
    const isRevokedBlocked = Boolean(dupInfo.revoked_clone_blocked);
    const hasMismatch = Boolean(dupInfo.identity_mismatch);

    duplicatePanel.classList.toggle("is-authorized-joint", isJoint);

    if (duplicateBadge) {
      duplicateBadge.classList.toggle("is-joint", isJoint || (!hasMismatch && !isRevokedBlocked));
      if (isRevokedBlocked) {
        duplicateBadge.textContent = "CLONE BLOCKED";
      } else if (isJoint) {
        duplicateBadge.textContent = "JOINT CARD AUTHORIZED";
      } else if (hasMismatch) {
        duplicateBadge.textContent = `CLONE DETECTED (${allInstances.length} IDs)`;
      } else {
        duplicateBadge.textContent = "CLONES REVOKED";
      }
    }

    if (duplicateSummary) {
      const panSample = (allInstances[0] && allInstances[0].masked_pan) || "this PAN";
      if (isJoint) {
        duplicateSummary.textContent = `${allInstances.length} identities sharing ${panSample} are authorized as joint cardholders.`;
      } else if (isRevokedBlocked) {
        duplicateSummary.textContent = `Active presentation was blocked because its identity fingerprint is marked REVOKED_CLONE on ${panSample}.`;
      } else if (hasMismatch) {
        duplicateSummary.textContent = `${allInstances.length} distinct cardholder/expiry identities share ${panSample}. Select the primary cardholder and resolve below.`;
      } else {
        duplicateSummary.textContent = `Primary identity confirmed for ${panSample}; conflicting fingerprints have been revoked.`;
      }
    }

    if (duplicateInstancesList) {
      duplicateInstancesList.textContent = "";
      allInstances.forEach((inst) => {
        const isSelected = Number(inst.id) === Number(state.selectedPrimaryInstanceId);
        const isRevoked = inst.trust_state === "REVOKED_CLONE";

        const row = document.createElement("label");
        row.className = "duplicate-instance-row";
        if (isSelected || inst.trust_state === "TRUSTED_PRIMARY") {
          row.classList.add("is-primary");
        }
        if (isRevoked) {
          row.classList.add("is-revoked");
        }

        const leftWrap = document.createElement("div");
        leftWrap.style.display = "flex";
        leftWrap.style.alignItems = "center";
        leftWrap.style.gap = "10px";

        const radio = document.createElement("input");
        radio.type = "radio";
        radio.name = "primaryInstanceSelect";
        radio.value = String(inst.id);
        radio.checked = isSelected;
        radio.addEventListener("change", () => {
          state.selectedPrimaryInstanceId = Number(inst.id);
          duplicateInstancesList.querySelectorAll(".duplicate-instance-row").forEach((r) => {
            r.classList.remove("is-primary");
          });
          row.classList.add("is-primary");
        });

        const meta = document.createElement("div");
        meta.className = "duplicate-instance-meta";
        const title = document.createElement("strong");
        const currentTag = inst.is_current ? " [ACTIVE SCAN]" : "";
        title.textContent = `${inst.card_holder_masked || "CARDHOLDER"} · Exp ${inst.expiry_masked || "••/••"}${currentTag}`;
        const sub = document.createElement("span");
        sub.textContent = `${formatCityLabel(inst.last_city)} · ${inst.device_label || "Workbench"} · Scans: ${inst.scan_count || 1} · FP #${inst.identity_short || ""}`;
        meta.appendChild(title);
        meta.appendChild(sub);

        leftWrap.appendChild(radio);
        leftWrap.appendChild(meta);

        const statePill = document.createElement("span");
        statePill.className = `status-pill ${
          inst.trust_state === "REVOKED_CLONE"
            ? "is-fraud"
            : inst.trust_state === "AUTHORIZED_JOINT" || inst.trust_state === "TRUSTED_PRIMARY"
            ? "is-cleared"
            : "is-review"
        }`;
        statePill.textContent = String(inst.trust_state || "ACTIVE").replace(/_/g, " ");

        row.appendChild(leftWrap);
        row.appendChild(statePill);
        duplicateInstancesList.appendChild(row);
      });
    }

    if (dupRevokeClonesBtn) {
      dupRevokeClonesBtn.disabled = allInstances.length < 2;
    }
    if (dupAuthorizeJointBtn) {
      dupAuthorizeJointBtn.disabled = allInstances.length < 2;
    }

    duplicatePanel.hidden = false;
  }

  async function resolveDuplicates(action) {
    if (!global.CardWorkbench) return;
    const digits =
      state.duplicateCardDigits || global.CardWorkbench.getCardValues().digits || "";
    if (digits.length !== 15 && digits.length !== 16) {
      global.CardWorkbench.showInlineError(
        "A valid 15 or 16-digit card number is required to resolve duplicates."
      );
      return;
    }

    try {
      const data = await apiRequest("/api/duplicates/resolve", {
        method: "POST",
        body: JSON.stringify({
          card_number: digits,
          primary_instance_id: state.selectedPrimaryInstanceId,
          action,
        }),
      });

      const freezeState = data.freeze_state || {};
      const isFrozenNow = Boolean(freezeState.is_frozen);
      global.CardWorkbench.setFrozenUI(isFrozenNow);
      renderStats(data.stats);
      renderDuplicatePanel(data.duplicate_info, digits);

      if (action === "FREEZE_ALL" || isFrozenNow) {
        showAlertBanner({
          isFrozen: true,
          title: "All Card Instances Frozen",
          detail: `Card locked across all identities (${freezeState.reason || "Duplicate PAN containment"}).`,
        });
      } else if (action === "AUTHORIZE_JOINT") {
        hideAlertBanner();
        renderReasonTags([
          {
            code: "AUTHORIZED_JOINT_CARD",
            label: "Authorized Joint Cardholder",
            polarity: "trust",
            detail: "Multiple cardholder identities on this PAN are verified as joint holders.",
          },
        ]);
      } else if (action === "REVOKE_CLONES") {
        hideAlertBanner();
        renderReasonTags([
          {
            code: "CLONES_REVOKED",
            label: "Primary Trusted • Clones Revoked",
            polarity: "trust",
            detail: "Non-primary card identities marked REVOKED_CLONE and will be blocked on evaluation.",
          },
        ]);
      }

      await fetchHistory(state.activeFilter);
    } catch (err) {
      global.CardWorkbench.showInlineError(
        `Duplicate resolution failed: ${err.message}`
      );
    }
  }

  // ========================================================================
  // Audit History Table & KPIs
  // ========================================================================

  function getStatusPillClass(status) {
    switch (String(status || "").toUpperCase()) {
      case "CLEARED":
      case "APPROVED":
        return "is-cleared";
      case "CONFIRMED_FRAUD":
      case "BLOCKED":
        return "is-fraud";
      case "FROZEN":
        return "is-frozen";
      case "CHALLENGED":
        return "is-review";
      default:
        return "is-review";
    }
  }

  function hydrateFromHistoryItem(item) {
    if (!item) return;
    state.selectedHistoryId = item.id;

    const { historyList } = getEls();
    if (historyList) {
      historyList.querySelectorAll("tr[data-tx-id]").forEach((row) => {
        row.classList.toggle("is-selected", Number(row.dataset.txId) === Number(item.id));
      });
    }

    const riskLevel = String(item.risk_level || "LOW").toUpperCase();
    updateRiskBadges(riskLevel, item.decision || "APPROVE");
    animateGauge(item.risk_score || 0, riskLevel);
    renderReasonTags(item.reason_tags || []);
    renderFeatureContributions(item.feature_contributions || []);
    renderTelemetry({
      geo_distance_km: item.geo_distance_km,
      implied_speed_kmh: item.implied_speed_kmh,
      velocity_10m: item.velocity_10m,
      velocity_1h: item.velocity_1h,
      is_cross_border: item.is_cross_border,
    });
    renderGeoMap({
      originCity: item.previous_city || item.home_city,
      destCity: item.tx_city,
      distanceKm: item.geo_distance_km,
      speedKmh: item.implied_speed_kmh,
      source: "audit_record",
      riskLevel,
    });
  }

  function renderHistoryTable(items) {
    const { historyList } = getEls();
    if (!historyList) return;
    state.historyItems = Array.isArray(items) ? items : [];
    historyList.textContent = "";

    if (state.historyItems.length === 0) {
      const row = document.createElement("tr");
      row.className = "history-empty-row";
      const cell = document.createElement("td");
      cell.colSpan = 5;
      cell.textContent =
        state.activeFilter === "ALL"
          ? "No transactions evaluated yet."
          : `No ${state.activeFilter.toLowerCase()} transactions recorded.`;
      row.appendChild(cell);
      historyList.appendChild(row);
      return;
    }

    state.historyItems.forEach((item) => {
      const tr = document.createElement("tr");
      tr.className = "history-row-clickable";
      if (state.selectedHistoryId && Number(state.selectedHistoryId) === Number(item.id)) {
        tr.classList.add("is-selected");
      }
      tr.dataset.txId = String(item.id);
      tr.tabIndex = 0;

      // 1. Card / Network
      const tdCard = document.createElement("td");
      const panSpan = document.createElement("span");
      panSpan.className = "history-pan";
      panSpan.textContent = item.masked_pan || "••••";
      const cardSub = document.createElement("span");
      cardSub.className = "history-sub";
      const frozenTag = item.is_frozen ? " · FROZEN" : "";
      const holderTag = item.card_holder_masked ? ` · ${item.card_holder_masked}` : "";
      cardSub.textContent = `${item.network || "Card"} · #${item.card_token_short || ""}${holderTag}${frozenTag}`;
      tdCard.appendChild(panSpan);
      tdCard.appendChild(cardSub);

      // 2. Amount & Context
      const tdCtx = document.createElement("td");
      const amtStrong = document.createElement("strong");
      const txCurrency = String(item.currency || "USD").toUpperCase();
      const formattedAmt = formatCurrencyAmount(item.amount, txCurrency);
      const usdSuffix =
        txCurrency !== "USD" && Number(item.amount_usd) > 0
          ? ` (≈ $${Number(item.amount_usd).toFixed(2)})`
          : "";
      amtStrong.textContent = `${formattedAmt}${usdSuffix}`;

      const ctxSub = document.createElement("span");
      ctxSub.className = "history-sub";
      const channel = item.is_online ? "Online" : "EMV";
      ctxSub.textContent = `${item.merchant_label || item.merchant_category || ""} · ${formatCityLabel(item.tx_city)} (${channel}, ${item.tx_time || ""})`;
      tdCtx.appendChild(amtStrong);
      tdCtx.appendChild(ctxSub);

      // 3. Risk
      const tdRisk = document.createElement("td");
      const riskLevel = String(item.risk_level || "LOW").toUpperCase();
      const riskPill = document.createElement("span");
      riskPill.className = `risk-level-badge level-${riskLevel.toLowerCase()}`;
      riskPill.textContent = `${Number(item.risk_score || 0).toFixed(1)}% ${riskLevel}`;
      tdRisk.appendChild(riskPill);

      // 4. Status
      const tdStatus = document.createElement("td");
      const statusText = String(item.status || "APPROVED").toUpperCase();
      const statusPill = document.createElement("span");
      statusPill.className = `status-pill ${getStatusPillClass(statusText)}`;
      statusPill.textContent = statusText.replace(/_/g, " ");
      tdStatus.appendChild(statusPill);

      // 5. Actions
      const tdActions = document.createElement("td");
      const actionsWrap = document.createElement("div");
      actionsWrap.className = "history-actions";

      const clearBtn = document.createElement("button");
      clearBtn.type = "button";
      clearBtn.className = "btn-resolve is-clear";
      clearBtn.textContent = "Clear Legitimate";
      clearBtn.dataset.action = "resolve";
      clearBtn.dataset.id = String(item.id);
      clearBtn.dataset.status = "CLEARED";
      if (statusText === "CLEARED") {
        clearBtn.disabled = true;
      }

      const fraudBtn = document.createElement("button");
      fraudBtn.type = "button";
      fraudBtn.className = "btn-resolve is-fraud";
      fraudBtn.textContent = "Confirm Fraud";
      fraudBtn.dataset.action = "resolve";
      fraudBtn.dataset.id = String(item.id);
      fraudBtn.dataset.status = "CONFIRMED_FRAUD";
      if (statusText === "CONFIRMED_FRAUD") {
        fraudBtn.disabled = true;
      }

      actionsWrap.appendChild(clearBtn);
      actionsWrap.appendChild(fraudBtn);
      tdActions.appendChild(actionsWrap);

      tr.appendChild(tdCard);
      tr.appendChild(tdCtx);
      tr.appendChild(tdRisk);
      tr.appendChild(tdStatus);
      tr.appendChild(tdActions);
      historyList.appendChild(tr);
    });
  }

  async function fetchHistory(level) {
    const targetLevel = (level || state.activeFilter || "ALL").toUpperCase();
    state.activeFilter = targetLevel;
    try {
      const data = await apiRequest(
        `/api/history?level=${encodeURIComponent(targetLevel)}&limit=50`
      );
      renderHistoryTable(data.items || []);
      renderStats(data.stats);
    } catch (err) {
      if (global.CardWorkbench) {
        global.CardWorkbench.showInlineError(`Unable to load audit history: ${err.message}`);
      }
    }
  }

  async function syncCardStatus(digits) {
    if (!global.CardWorkbench) return null;
    const clean = String(digits || "").replace(/\D/g, "");
    if (clean.length !== 15 && clean.length !== 16) return null;

    const seq = ++state.statusRequestSeq;
    const network = global.CardWorkbench.detectNetwork(clean);

    try {
      const data = await apiRequest("/api/card-status", {
        method: "POST",
        body: JSON.stringify({ card_number: clean, network }),
      });

      if (seq !== state.statusRequestSeq) return data;
      const liveDigits = global.CardWorkbench.getCardValues().digits;
      if (liveDigits !== clean) return data;

      state.lastKnownCardDigits = clean;
      const freezeState = data.freeze_state || {};
      const isFrozen = Boolean(freezeState.is_frozen);
      global.CardWorkbench.setFrozenUI(isFrozen);

      if (data.duplicate_info) {
        renderDuplicatePanel(data.duplicate_info, clean);
      } else {
        hideDuplicatePanel();
      }

      if (isFrozen) {
        showAlertBanner({
          isFrozen: true,
          title: "Card Frozen — Issuer Lock Active",
          detail: `${data.masked_pan || "Card"} (${data.network || network}) is frozen (${freezeState.reason || "Issuer security lock active"}).`,
        });
      } else {
        const { alertBanner } = getEls();
        if (alertBanner && alertBanner.classList.contains("is-frozen-alert")) {
          hideAlertBanner();
        }
      }
      return data;
    } catch (_err) {
      return null;
    }
  }

  // ========================================================================
  // Evaluation & Freeze Flows
  // ========================================================================

  function validateTransactionInputs() {
    const els = getEls();
    const amount = parseFloat(els.txAmount ? els.txAmount.value : "0");
    if (!Number.isFinite(amount) || amount <= 0) {
      return "Transaction amount must be greater than 0.";
    }

    const txTime = els.txTime ? els.txTime.value.trim() : "";
    const timeMatch = txTime.match(/^(\d{1,2}):(\d{2})$/);
    if (!timeMatch) {
      return "Transaction time must be in 24-hour HH:MM format.";
    }
    const hh = parseInt(timeMatch[1], 10);
    const mm = parseInt(timeMatch[2], 10);
    if (hh > 23 || mm > 59) {
      return "Transaction time must be between 00:00 and 23:59.";
    }

    const hours = parseFloat(els.hoursSinceLast ? els.hoursSinceLast.value : "0");
    if (!Number.isFinite(hours) || hours < 0) {
      return "Hours since last transaction must be 0 or greater.";
    }

    const vel = parseInt(els.velocity10m ? els.velocity10m.value : "1", 10);
    if (!Number.isFinite(vel) || vel < 0) {
      return "Swipes in last 10 minutes must be 0 or greater.";
    }

    return "";
  }

  function handleFrozenEvaluationResponse(data, digits) {
    const freezeState = data.freeze_state || {};
    const reason = freezeState.reason || "Issuer security lock active";
    if (global.CardWorkbench) {
      global.CardWorkbench.setFrozenUI(true);
    }
    renderStats(data.stats);
    updateRiskBadges("FROZEN", "BLOCKED");
    animateGauge(100, "FROZEN");
    renderReasonTags([
      {
        code: "CARD_FROZEN",
        label: "Card Frozen — Transaction Blocked",
        polarity: "risk",
        detail: `${data.masked_pan || "Card"} (${data.network || "Card"}) blocked: ${reason}`,
      },
    ]);
    renderFeatureContributions(
      [],
      "ML risk scoring bypassed because this card is currently frozen."
    );
    if (data.duplicate_info) {
      renderDuplicatePanel(data.duplicate_info, digits);
    }
    showAlertBanner({
      isFrozen: true,
      title: "Card Frozen — Transaction Blocked",
      detail: `${data.masked_pan || "Card"} (${data.network || "Card"}) is locked (${reason}). Unfreeze to resume evaluations.`,
    });
  }

  function handleRevokedCloneResponse(data, digits) {
    renderStats(data.stats);
    updateRiskBadges("CLONE_BLOCKED", "BLOCKED");
    animateGauge(100, "CLONE_BLOCKED");
    renderReasonTags([
      {
        code: "REVOKED_CLONE_BLOCKED",
        label: "Revoked Clone Card Blocked",
        polarity: "risk",
        detail: `${data.masked_pan || "Card"} (${data.network || "Card"}) matches a revoked clone identity fingerprint.`,
      },
    ]);
    renderFeatureContributions(
      [],
      "Transaction blocked pre-scoring because this card identity was revoked as a clone."
    );
    if (data.duplicate_info) {
      renderDuplicatePanel(data.duplicate_info, digits);
    }
    showAlertBanner({
      isFrozen: false,
      title: "Revoked Clone Blocked — Identity Rejected",
      detail: `${data.masked_pan || "Card"} (${data.network || "Card"}) uses a revoked clone fingerprint. Resolve or unfreeze in Duplicate PAN Resolver.`,
    });
  }

  function handleScoredEvaluationResponse(data, digits) {
    const pred = data.prediction || {};
    const telemetry = data.telemetry || {};
    const freezeState = data.freeze_state || {};

    if (global.CardWorkbench) {
      global.CardWorkbench.setFrozenUI(Boolean(freezeState.is_frozen));
    }

    const score = Number(pred.risk_score || 0);
    const riskLevel = String(pred.risk_level || "LOW").toUpperCase();
    const decision = String(pred.decision || "APPROVE").toUpperCase();

    if (data.history_entry && data.history_entry.id) {
      state.selectedHistoryId = data.history_entry.id;
    }

    updateRiskBadges(riskLevel, decision);
    animateGauge(score, riskLevel);
    renderReasonTags(pred.reason_tags || []);
    renderFeatureContributions(pred.feature_contributions || []);
    renderTelemetry(telemetry);
    renderGeoMap({
      originCity: telemetry.previous_city || telemetry.home_city,
      destCity: telemetry.tx_city,
      distanceKm: telemetry.geo_distance_km,
      speedKmh: telemetry.implied_speed_kmh,
      source: telemetry.previous_city_source,
      riskLevel,
    });
    renderStats(data.stats);

    if (data.duplicate_info) {
      renderDuplicatePanel(data.duplicate_info, digits);
    } else {
      hideDuplicatePanel();
    }

    if (score >= 70.0 || freezeState.is_frozen) {
      const topRiskTag = (pred.reason_tags || []).find((t) => t.polarity === "risk");
      showAlertBanner({
        isFrozen: Boolean(freezeState.is_frozen),
        title: `High Fraud Risk Detected (${score.toFixed(1)}%)`,
        detail:
          (topRiskTag && topRiskTag.detail) ||
          `Decision: ${decision.replace(/_/g, " ")} for ${data.masked_pan || "card"}.`,
      });
    } else {
      hideAlertBanner();
    }
  }

  async function evaluateTransaction(extraOverrides) {
    if (state.isEvaluating || !global.CardWorkbench) return;
    const els = getEls();

    const cardState = global.CardWorkbench.validateCardState();
    if (!cardState.valid) {
      const msg = cardState.errors.join(" ");
      global.CardWorkbench.showInlineError(msg);
      if (
        cardState.fieldErrors.number ||
        cardState.fieldErrors.expiry ||
        cardState.fieldErrors.holder
      ) {
        global.CardWorkbench.flipTo("front");
      } else if (cardState.fieldErrors.cvv) {
        global.CardWorkbench.flipTo("back");
      }
      return;
    }

    const txError = validateTransactionInputs();
    if (txError) {
      global.CardWorkbench.showInlineError(txError);
      return;
    }

    global.CardWorkbench.clearInlineError();
    state.lastKnownCardDigits = cardState.digits;

    const rawVelocity10m = parseInt(els.velocity10m ? els.velocity10m.value : "1", 10);
    const velocity10m = Math.max(1, Number.isFinite(rawVelocity10m) ? rawVelocity10m : 1);
    const velocity1h = Math.max(
      velocity10m,
      Number.isFinite(state.scenarioVelocity1h) ? state.scenarioVelocity1h : velocity10m
    );
    const autoChain = els.useLastTxCity ? Boolean(els.useLastTxCity.checked) : true;

    const payload = {
      card_number: cardState.digits,
      card_holder: cardState.holder,
      network: cardState.network,
      expiry: cardState.expiry,
      amount: parseFloat(els.txAmount.value),
      currency: els.txCurrency ? els.txCurrency.value : "USD",
      tx_time: els.txTime.value.trim(),
      merchant_category: els.merchantCategory.value,
      tx_city: els.txCity.value,
      home_city: els.homeCity.value,
      geo_chain_mode: autoChain ? "auto" : "manual",
      hours_since_last: parseFloat(els.hoursSinceLast.value),
      velocity_10m: velocity10m,
      velocity_1h: velocity1h,
      is_online: Boolean(els.isOnline && els.isOnline.checked),
      device_label: (extraOverrides && extraOverrides.device_label) || "Web Workbench",
    };

    if (!autoChain) {
      payload.previous_city = els.homeCity.value;
    }

    state.isEvaluating = true;
    if (els.analyzeBtn) {
      els.analyzeBtn.disabled = true;
    }

    try {
      const data = await apiRequest("/api/evaluate", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      if (data.blocked_frozen) {
        handleFrozenEvaluationResponse(data, cardState.digits);
      } else if (data.blocked_clone) {
        handleRevokedCloneResponse(data, cardState.digits);
      } else {
        handleScoredEvaluationResponse(data, cardState.digits);
      }

      await fetchHistory(state.activeFilter);
    } catch (err) {
      global.CardWorkbench.showInlineError(err.message || "Evaluation failed.");
    } finally {
      state.isEvaluating = false;
      if (els.analyzeBtn) {
        els.analyzeBtn.disabled = false;
      }
    }
  }

  async function toggleCardFreeze() {
    if (!global.CardWorkbench) return;
    const values = global.CardWorkbench.getCardValues();
    const digits = values.digits || "";

    if (digits.length !== 15 && digits.length !== 16) {
      global.CardWorkbench.showInlineError(
        "Enter a valid 15 or 16-digit card number before freezing or unfreezing."
      );
      global.CardWorkbench.flipTo("front");
      return;
    }

    global.CardWorkbench.clearInlineError();
    state.lastKnownCardDigits = digits;
    const nextFrozen = !global.CardWorkbench.isFrozen();

    try {
      const data = await apiRequest("/api/freeze", {
        method: "POST",
        body: JSON.stringify({
          card_number: digits,
          network: values.network,
          frozen: nextFrozen,
          reason: nextFrozen
            ? "Manual security freeze from AegisCard workbench"
            : "Unfrozen by analyst",
        }),
      });

      const isFrozenNow = Boolean(data.freeze_state && data.freeze_state.is_frozen);
      global.CardWorkbench.setFrozenUI(isFrozenNow);
      renderStats(data.stats);

      if (isFrozenNow) {
        showAlertBanner({
          isFrozen: true,
          title: "Card Frozen — Issuer Lock Active",
          detail: `${data.masked_pan || "Card"} (${data.network || "Card"}) is frozen. Future transactions will be blocked.`,
        });
      } else {
        hideAlertBanner();
      }

      await fetchHistory(state.activeFilter);
    } catch (err) {
      global.CardWorkbench.showInlineError(err.message || "Unable to update freeze state.");
    }
  }

  // ========================================================================
  // Scenarios, Quick Test BINs, Demo Card & Duplicate PAN Demo
  // ========================================================================

  function setActiveScenarioButton(scenarioKey) {
    const { scenarioButtons } = getEls();
    if (!scenarioButtons) return;
    scenarioButtons.querySelectorAll(".scenario-btn").forEach((btn) => {
      const isMatch = btn.getAttribute("data-scenario") === scenarioKey;
      btn.classList.toggle("is-active", isMatch);
    });
  }

  function applyTransactionFields(fields) {
    const els = getEls();
    if (!fields || !global.CardWorkbench) return;
    if (els.txCurrency && fields.currency) {
      els.txCurrency.value = String(fields.currency).toUpperCase();
      global.CardWorkbench.updateCurrencySymbol(els.txCurrency.value);
    }
    if (els.txAmount && fields.amount !== undefined) {
      els.txAmount.value = String(fields.amount);
    }
    if (els.txTime && fields.tx_time) {
      els.txTime.value = String(fields.tx_time);
      els.txTime.dispatchEvent(new Event("input", { bubbles: true }));
    }
    if (els.merchantCategory && fields.merchant_category) {
      els.merchantCategory.value = fields.merchant_category;
    }
    if (els.txCity && fields.tx_city) {
      els.txCity.value = fields.tx_city;
    }
    if (els.homeCity && fields.home_city) {
      els.homeCity.value = fields.home_city;
    }
    if (els.hoursSinceLast && fields.hours_since_last !== undefined) {
      els.hoursSinceLast.value = String(fields.hours_since_last);
    }
    if (els.velocity10m && fields.velocity_10m !== undefined) {
      els.velocity10m.value = String(fields.velocity_10m);
    }
    if (els.isOnline && fields.is_online !== undefined) {
      els.isOnline.checked = Boolean(fields.is_online);
    }
  }

  async function applyQuickTestCard(network) {
    const testCard = state.meta.test_cards && state.meta.test_cards[network];
    if (!testCard || !global.CardWorkbench) return;

    const current = global.CardWorkbench.getCardValues();
    const expectedCvvLen = network === "Amex" ? 4 : 3;
    const nextValues = {
      cardNumber: testCard.card_number,
    };

    if (!current.cardHolder) {
      nextValues.cardHolder = testCard.card_holder;
    }
    if (!current.cardExpiry || !global.CardWorkbench.validateExpiry(current.cardExpiry)) {
      nextValues.cardExpiry = testCard.expiry;
    }
    if (!current.cardCvv || current.cardCvv.length !== expectedCvvLen) {
      nextValues.cardCvv = testCard.cvv;
    }

    global.CardWorkbench.flipTo("front");
    const cardState = global.CardWorkbench.setCardValues(nextValues);
    state.lastKnownCardDigits = cardState.digits;
    await syncCardStatus(cardState.digits);
  }

  async function loadDemoCard() {
    if (!global.CardWorkbench) return;
    const demo = state.meta.demo_card || FALLBACK_DEMO_CARD;
    state.activeScenario = "safe";
    state.scenarioVelocity1h = 1;
    setActiveScenarioButton(null);

    global.CardWorkbench.flipTo("front");
    const cardState = global.CardWorkbench.setCardValues({
      cardNumber: demo.card_number,
      cardHolder: demo.card_holder,
      cardExpiry: demo.expiry,
      cardCvv: demo.cvv,
    });
    state.lastKnownCardDigits = cardState.digits;

    applyTransactionFields({
      currency: "USD",
      amount: "48.50",
      tx_time: "14:20",
      merchant_category: "grocery",
      tx_city: "mumbai",
      home_city: "mumbai",
      hours_since_last: "36.0",
      velocity_10m: "1",
      is_online: false,
    });

    global.CardWorkbench.triggerScanAnimation();
    await syncCardStatus(cardState.digits);
  }

  async function runDuplicateDemo() {
    if (!global.CardWorkbench || state.isEvaluating) return;
    const pair = state.meta.duplicate_demo_pair || FALLBACK_DUPLICATE_PAIR;
    const original = pair.original || FALLBACK_DUPLICATE_PAIR.original;
    const clone = pair.clone || FALLBACK_DUPLICATE_PAIR.clone;

    state.activeScenario = null;
    state.scenarioVelocity1h = Number(clone.velocity_1h || clone.velocity_10m || 4);
    setActiveScenarioButton(null);

    try {
      // Step 1: Ensure original cardholder identity is registered in Mumbai
      await apiRequest("/api/scan", {
        method: "POST",
        body: JSON.stringify({
          card_number: original.card_number,
          card_holder: original.card_holder,
          expiry: original.expiry,
          cvv: original.cvv,
          tx_city: original.tx_city || "mumbai",
          device_label: original.device_label || "Primary POS Terminal (Mumbai)",
        }),
      });

      // Step 2: Populate clone identity sharing the exact same PAN & evaluate in London
      global.CardWorkbench.flipTo("front");
      const cardState = global.CardWorkbench.setCardValues({
        cardNumber: clone.card_number,
        cardHolder: clone.card_holder,
        cardExpiry: clone.expiry,
        cardCvv: clone.cvv,
      });
      state.lastKnownCardDigits = cardState.digits;

      applyTransactionFields(clone);
      global.CardWorkbench.triggerScanAnimation();

      await evaluateTransaction({
        device_label: clone.device_label || "Unrecognized Remote Browser (London)",
      });
    } catch (err) {
      global.CardWorkbench.showInlineError(
        `Duplicate PAN demo failed: ${err.message}`
      );
    }
  }

  async function applyScenario(scenarioKey) {
    const scenario = state.meta.scenarios && state.meta.scenarios[scenarioKey];
    if (!scenario || !global.CardWorkbench) return;

    state.activeScenario = scenarioKey;
    state.scenarioVelocity1h = Number(scenario.velocity_1h || scenario.velocity_10m || 1);
    setActiveScenarioButton(scenarioKey);

    global.CardWorkbench.flipTo("front");
    const cardState = global.CardWorkbench.setCardValues({
      cardNumber: scenario.card_number,
      cardHolder: scenario.card_holder,
      cardExpiry: scenario.expiry,
      cardCvv: scenario.cvv,
    });
    state.lastKnownCardDigits = cardState.digits;

    applyTransactionFields(scenario);
    await syncCardStatus(cardState.digits);
    await evaluateTransaction();
  }

  // ========================================================================
  // Optical Card Scanner Modal, Canvas Preview, OCR & Webcam
  // ========================================================================

  function setScannerResult(message, variant) {
    const { scannerResultBox } = getEls();
    if (!scannerResultBox) return;
    scannerResultBox.className = "scanner-result-box";
    if (variant === "success") {
      scannerResultBox.classList.add("is-success");
    } else if (variant === "error") {
      scannerResultBox.classList.add("is-error");
    }
    scannerResultBox.textContent = message;
  }

  function stopScannerCamera() {
    const { scannerVideo, captureCameraBtn, scannerCameraStatus } = getEls();
    if (state.mediaStream) {
      state.mediaStream.getTracks().forEach((track) => {
        try {
          track.stop();
        } catch (_e) {
          // Ignore track stop errors
        }
      });
      state.mediaStream = null;
    }
    if (scannerVideo) {
      scannerVideo.srcObject = null;
      scannerVideo.hidden = true;
    }
    if (captureCameraBtn) {
      captureCameraBtn.disabled = true;
    }
    if (scannerCameraStatus) {
      scannerCameraStatus.textContent = "Camera idle";
    }
  }

  function drawIdleCanvasPreview() {
    const { scanPreviewCanvas } = getEls();
    if (!scanPreviewCanvas) return;
    const ctx = scanPreviewCanvas.getContext("2d");
    if (!ctx) return;
    const w = scanPreviewCanvas.width;
    const h = scanPreviewCanvas.height;

    ctx.clearRect(0, 0, w, h);
    const bg = ctx.createLinearGradient(0, 0, w, h);
    bg.addColorStop(0, "#151a24");
    bg.addColorStop(1, "#090c12");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    ctx.strokeStyle = "rgba(148, 163, 184, 0.14)";
    ctx.lineWidth = 1;
    for (let x = 24; x < w; x += 28) {
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, h);
      ctx.stroke();
    }
    for (let y = 24; y < h; y += 28) {
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
    }

    ctx.fillStyle = "rgba(203, 213, 225, 0.7)";
    ctx.font = "600 12px ui-monospace, monospace";
    ctx.textAlign = "center";
    ctx.fillText("AEGIS OPTICAL SCANNER READY", w / 2, h / 2 - 4);
    ctx.fillStyle = "rgba(132, 146, 166, 0.8)";
    ctx.font = "11px sans-serif";
    ctx.fillText("Select a preset, drop card image, or capture frame", w / 2, h / 2 + 16);
  }

  function drawPresetCardOnCanvas(presetCard, withLaserSweep) {
    const { scanPreviewCanvas, scannerVideo } = getEls();
    if (scannerVideo && !scannerVideo.hidden) {
      stopScannerCamera();
    }
    if (!scanPreviewCanvas) return;
    const ctx = scanPreviewCanvas.getContext("2d");
    if (!ctx) return;

    if (state.canvasAnimFrame) {
      cancelAnimationFrame(state.canvasAnimFrame);
      state.canvasAnimFrame = null;
    }

    const w = scanPreviewCanvas.width;
    const h = scanPreviewCanvas.height;
    const formattedPan = global.CardWorkbench
      ? global.CardWorkbench.formatCardNumber(presetCard.card_number, presetCard.network)
      : presetCard.card_number;

    function renderFrame(laserProgress) {
      ctx.clearRect(0, 0, w, h);

      // Matte black & brushed titanium base
      const grad = ctx.createLinearGradient(0, 0, w, h);
      grad.addColorStop(0, "#1c222d");
      grad.addColorStop(0.5, "#0c0f15");
      grad.addColorStop(1, "#181e28");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, w, h);

      // Metallic border
      ctx.strokeStyle = "rgba(226, 232, 240, 0.28)";
      ctx.lineWidth = 2;
      ctx.strokeRect(8, 8, w - 16, h - 16);

      // EMV chip
      const chipGrad = ctx.createLinearGradient(28, 36, 72, 66);
      chipGrad.addColorStop(0, "#e2e8f0");
      chipGrad.addColorStop(1, "#94a3b8");
      ctx.fillStyle = chipGrad;
      ctx.fillRect(28, 36, 44, 30);

      // Network label
      ctx.fillStyle = "#e2e8f0";
      ctx.font = "bold 14px sans-serif";
      ctx.textAlign = "right";
      ctx.fillText(String(presetCard.network || "CARD").toUpperCase(), w - 26, 52);

      // PAN
      ctx.fillStyle = "#f8fafc";
      ctx.font = "bold 18px ui-monospace, monospace";
      ctx.textAlign = "left";
      ctx.fillText(formattedPan, 28, 122);

      // Holder & Expiry
      ctx.fillStyle = "#cbd5e1";
      ctx.font = "600 12px sans-serif";
      ctx.fillText(String(presetCard.card_holder || "").toUpperCase(), 28, 174);
      ctx.textAlign = "right";
      ctx.font = "600 12px ui-monospace, monospace";
      ctx.fillText(`THRU ${presetCard.expiry || ""}`, w - 28, 174);

      if (laserProgress !== null) {
        const y = laserProgress * h;
        const beamGrad = ctx.createLinearGradient(0, y - 14, 0, y + 14);
        beamGrad.addColorStop(0, "rgba(56, 189, 248, 0)");
        beamGrad.addColorStop(0.5, "rgba(125, 211, 252, 0.85)");
        beamGrad.addColorStop(1, "rgba(56, 189, 248, 0)");
        ctx.fillStyle = beamGrad;
        ctx.fillRect(8, y - 14, w - 16, 28);
      }
    }

    if (!withLaserSweep) {
      renderFrame(null);
      return;
    }

    const start = performance.now();
    const duration = 680;
    function step(now) {
      const p = Math.min(1, (now - start) / duration);
      renderFrame(p < 1 ? p : null);
      if (p < 1) {
        state.canvasAnimFrame = requestAnimationFrame(step);
      } else {
        state.canvasAnimFrame = null;
      }
    }
    state.canvasAnimFrame = requestAnimationFrame(step);
  }

  function getScanPresets() {
    const pair = state.meta.duplicate_demo_pair || FALLBACK_DUPLICATE_PAIR;
    const rupay =
      (state.meta.test_cards && state.meta.test_cards.RuPay) || {
        card_number: "6521501234567893",
        card_holder: "PRIYA SHARMA",
        expiry: "11/28",
        cvv: "739",
        network: "RuPay",
      };

    return {
      original_visa: pair.original || FALLBACK_DUPLICATE_PAIR.original,
      cloned_visa: pair.clone || FALLBACK_DUPLICATE_PAIR.clone,
      rupay_sample: {
        ...rupay,
        tx_city: "bengaluru",
      },
    };
  }

  async function runOpticalScan(requestPayload) {
    const { applyScannedCardBtn } = getEls();
    setScannerResult("Scanning card & checking HMAC duplicate registry...", "");
    try {
      const data = await apiRequest("/api/scan", {
        method: "POST",
        body: JSON.stringify(requestPayload),
      });

      state.pendingScan = data;
      if (applyScannedCardBtn) {
        applyScannedCardBtn.disabled = false;
      }

      const parsed = data.parsed || {};
      const dup = data.duplicate_info || {};
      const formattedPan = global.CardWorkbench
        ? global.CardWorkbench.formatCardNumber(parsed.card_number, parsed.network)
        : data.masked_pan;

      const lines = [
        `EXTRACTED: ${formattedPan} (${data.network})`,
        `HOLDER: ${parsed.card_holder || "CARDHOLDER"} | EXP: ${parsed.expiry} | CVV: ${parsed.cvv || "—"}`,
      ];

      if (data.freeze_state && data.freeze_state.is_frozen) {
        lines.push(`WARNING: Card is currently FROZEN (${data.freeze_state.reason || "Locked"}).`);
      }
      if (dup.revoked_clone_blocked) {
        lines.push("ALERT: Fingerprint is marked REVOKED_CLONE and will be blocked.");
      } else if (dup.identity_mismatch) {
        lines.push(
          `DUPLICATE PAN ALERT: ${dup.total_instances} identities share this PAN token!`
        );
      } else if (dup.authorized_joint) {
        lines.push(`JOINT CARD: ${dup.total_instances} authorized identities on this PAN.`);
      } else {
        lines.push("STATUS: Valid Luhn & expiry; instance registered.");
      }

      setScannerResult(
        lines.join("\n"),
        dup.identity_mismatch || dup.revoked_clone_blocked ? "error" : "success"
      );
      return data;
    } catch (err) {
      state.pendingScan = null;
      if (applyScannedCardBtn) {
        applyScannedCardBtn.disabled = true;
      }
      setScannerResult(`Scan failed: ${err.message}`, "error");
      return null;
    }
  }

  async function handlePresetScan(presetKey) {
    const presets = getScanPresets();
    const card = presets[presetKey];
    if (!card) return;

    const { scanRawText, txCity } = getEls();
    const formatted = global.CardWorkbench
      ? global.CardWorkbench.formatCardNumber(card.card_number, card.network)
      : card.card_number;
    const rawBuffer = `${formatted}\n${card.card_holder}\nVALID THRU ${card.expiry}  CVV ${card.cvv}`;
    if (scanRawText) {
      scanRawText.value = rawBuffer;
    }

    drawPresetCardOnCanvas(card, true);
    await runOpticalScan({
      raw_scan_text: rawBuffer,
      card_number: card.card_number,
      card_holder: card.card_holder,
      expiry: card.expiry,
      cvv: card.cvv,
      tx_city: card.tx_city || (txCity ? txCity.value : "mumbai"),
      device_label: `Optical Preset (${presetKey})`,
    });
  }

  async function handleImageUpload(file) {
    if (!file) return;
    const { scanPreviewCanvas, scanRawText, txCity } = getEls();
    stopScannerCamera();

    const objectUrl = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      if (scanPreviewCanvas) {
        const ctx = scanPreviewCanvas.getContext("2d");
        if (ctx) {
          ctx.clearRect(0, 0, scanPreviewCanvas.width, scanPreviewCanvas.height);
          ctx.drawImage(img, 0, 0, scanPreviewCanvas.width, scanPreviewCanvas.height);
        }
      }
      URL.revokeObjectURL(objectUrl);
    };
    img.onerror = () => {
      URL.revokeObjectURL(objectUrl);
      setScannerResult("Could not decode image file.", "error");
    };
    img.src = objectUrl;

    const candidateText = [
      file.name ? file.name.replace(/\.[^.]+$/, "").replace(/[_]+/g, " ") : "",
      scanRawText ? scanRawText.value : "",
    ]
      .filter(Boolean)
      .join("\n");

    const parsed = global.CardWorkbench
      ? global.CardWorkbench.parseCardText(candidateText)
      : null;

    if (parsed && parsed.digits && parsed.luhnValid && parsed.expiry) {
      if (scanRawText && !scanRawText.value.trim()) {
        scanRawText.value = `${parsed.formattedNumber}\n${parsed.holder || "CARDHOLDER"}\nVALID THRU ${parsed.expiry}${parsed.cvv ? `  CVV ${parsed.cvv}` : ""}`;
      }
      await runOpticalScan({
        raw_scan_text: scanRawText ? scanRawText.value : candidateText,
        tx_city: txCity ? txCity.value : "mumbai",
        device_label: `Image Upload (${file.name})`,
      });
    } else {
      state.pendingScan = null;
      setScannerResult(
        `Rendered "${file.name}" on preview canvas. Paste or edit card digits, holder, and MM/YY in the OCR Buffer and click "Parse & Extract".`,
        ""
      );
      if (scanRawText) scanRawText.focus();
    }
  }

  async function handleParseBuffer() {
    const { scanRawText, txCity } = getEls();
    const rawText = scanRawText ? scanRawText.value.trim() : "";
    if (!rawText) {
      setScannerResult("Enter or paste card text in the OCR Buffer first.", "error");
      return;
    }

    if (global.CardWorkbench) {
      const localParsed = global.CardWorkbench.parseCardText(rawText);
      if (!localParsed.digits) {
        setScannerResult("No 15 or 16-digit card number detected in text buffer.", "error");
        return;
      }
      if (!localParsed.luhnValid) {
        setScannerResult(
          `Detected ${localParsed.formattedNumber} (${localParsed.network}), but Luhn checksum failed.`,
          "error"
        );
        return;
      }
      if (!localParsed.expiry) {
        setScannerResult(
          `Detected ${localParsed.formattedNumber} (${localParsed.network}), but MM/YY expiry is missing.`,
          "error"
        );
        return;
      }
      drawPresetCardOnCanvas(
        {
          card_number: localParsed.digits,
          card_holder: localParsed.holder || "CARDHOLDER",
          expiry: localParsed.expiry,
          network: localParsed.network,
        },
        true
      );
    }

    await runOpticalScan({
      raw_scan_text: rawText,
      tx_city: txCity ? txCity.value : "mumbai",
      device_label: "Optical OCR Buffer",
    });
  }

  async function startScannerCamera() {
    const { scannerVideo, captureCameraBtn, scannerCameraStatus } = getEls();
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      if (scannerCameraStatus) {
        scannerCameraStatus.textContent =
          "Webcam unavailable in this browser — use presets, image drop, or OCR buffer.";
      }
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
        audio: false,
      });
      state.mediaStream = stream;
      if (scannerVideo) {
        scannerVideo.srcObject = stream;
        scannerVideo.hidden = false;
      }
      if (captureCameraBtn) {
        captureCameraBtn.disabled = false;
      }
      if (scannerCameraStatus) {
        scannerCameraStatus.textContent = "Camera live — align card and capture frame";
      }
    } catch (err) {
      if (scannerCameraStatus) {
        scannerCameraStatus.textContent = `Camera unavailable (${err.message || "permission denied"})`;
      }
    }
  }

  async function captureCameraFrame() {
    const { scannerVideo, scanPreviewCanvas, scanRawText } = getEls();
    if (!scannerVideo || !scanPreviewCanvas || !state.mediaStream) return;
    const ctx = scanPreviewCanvas.getContext("2d");
    if (ctx) {
      ctx.drawImage(scannerVideo, 0, 0, scanPreviewCanvas.width, scanPreviewCanvas.height);
    }
    stopScannerCamera();
    if (scanRawText && scanRawText.value.trim()) {
      await handleParseBuffer();
    } else {
      setScannerResult(
        "Camera frame captured onto preview canvas. Enter or paste card text in the OCR Buffer and click Parse & Extract.",
        ""
      );
      if (scanRawText) scanRawText.focus();
    }
  }

  function openScannerModal() {
    const els = getEls();
    if (!els.scannerModal) return;
    state.lastFocusedBeforeModal = document.activeElement;
    state.pendingScan = null;
    if (els.applyScannedCardBtn) {
      els.applyScannedCardBtn.disabled = true;
    }
    drawIdleCanvasPreview();
    setScannerResult(
      "Ready to scan. Select a preset, drop an image, or paste OCR text.",
      ""
    );
    els.scannerModal.hidden = false;
    if (els.closeScannerBtn) {
      els.closeScannerBtn.focus();
    }
  }

  function closeScannerModal() {
    const { scannerModal } = getEls();
    stopScannerCamera();
    if (scannerModal) {
      scannerModal.hidden = true;
    }
    if (state.lastFocusedBeforeModal && typeof state.lastFocusedBeforeModal.focus === "function") {
      state.lastFocusedBeforeModal.focus();
      state.lastFocusedBeforeModal = null;
    }
  }

  async function applyScannedCardToWorkbench() {
    if (!global.CardWorkbench) return;
    const { scanRawText, applyScannedCardBtn } = getEls();

    if (!state.pendingScan && scanRawText && scanRawText.value.trim()) {
      await handleParseBuffer();
    }
    if (!state.pendingScan || !state.pendingScan.parsed) {
      setScannerResult("Scan or parse a valid card before applying.", "error");
      return;
    }

    const data = state.pendingScan;
    const parsed = data.parsed;

    closeScannerModal();

    global.CardWorkbench.flipTo("front");
    const cardState = global.CardWorkbench.setCardValues({
      cardNumber: parsed.card_number,
      cardHolder: parsed.card_holder || "CARDHOLDER",
      cardExpiry: parsed.expiry,
      cardCvv: parsed.cvv || (parsed.network === "Amex" ? "8421" : "412"),
    });
    state.lastKnownCardDigits = cardState.digits;
    global.CardWorkbench.triggerScanAnimation();

    const freezeState = data.freeze_state || {};
    const isFrozen = Boolean(freezeState.is_frozen);
    global.CardWorkbench.setFrozenUI(isFrozen);

    if (data.duplicate_info) {
      renderDuplicatePanel(data.duplicate_info, cardState.digits);
    } else {
      hideDuplicatePanel();
    }

    if (isFrozen) {
      showAlertBanner({
        isFrozen: true,
        title: "Card Frozen — Issuer Lock Active",
        detail: `${data.masked_pan || "Card"} (${data.network || "Card"}) is frozen (${freezeState.reason || "Locked"}).`,
      });
    } else if (data.duplicate_info && data.duplicate_info.revoked_clone_blocked) {
      showAlertBanner({
        isFrozen: false,
        title: "Revoked Clone Detected on Scan",
        detail: `${data.masked_pan || "Card"} uses a revoked clone identity fingerprint. Resolve in Duplicate PAN panel.`,
      });
    } else if (data.duplicate_info && data.duplicate_info.identity_mismatch) {
      showAlertBanner({
        isFrozen: false,
        title: "Duplicate / Cloned PAN Detected on Scan",
        detail: `${data.duplicate_info.total_instances} conflicting identities share ${data.masked_pan || "this PAN"}. Review Duplicate PAN Resolver.`,
      });
    } else {
      hideAlertBanner();
    }

    if (applyScannedCardBtn) {
      applyScannedCardBtn.disabled = false;
    }
  }

  // ========================================================================
  // History Actions & Event Wiring
  // ========================================================================

  async function resolveHistoryRow(txId, status) {
    try {
      const data = await apiRequest("/api/history/resolve", {
        method: "POST",
        body: JSON.stringify({ id: Number(txId), status }),
      });
      renderStats(data.stats);
      await fetchHistory(state.activeFilter);
    } catch (err) {
      if (global.CardWorkbench) {
        global.CardWorkbench.showInlineError(`Unable to update transaction: ${err.message}`);
      }
    }
  }

  async function clearAuditHistory() {
    try {
      const data = await apiRequest("/api/history?reset_freezes=false", {
        method: "DELETE",
      });
      state.selectedHistoryId = null;
      renderStats(data.stats);
      await fetchHistory(state.activeFilter);
    } catch (err) {
      if (global.CardWorkbench) {
        global.CardWorkbench.showInlineError(`Unable to clear history: ${err.message}`);
      }
    }
  }

  function exportAuditCsv() {
    if (state.offlineMode) {
      const store = loadLocalStore();
      const headers = ["id", "masked_pan", "network", "amount", "currency", "merchant_category", "tx_city", "risk_score", "risk_level", "decision", "status"];
      const lines = [headers.join(",")];
      store.transactions.forEach((row) => {
        lines.push(headers.map((h) => JSON.stringify(row[h] ?? "")).join(","));
      });
      const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
      const blobUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = blobUrl;
      link.download = "aegiscard_audit_log.csv";
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(blobUrl);
      return;
    }
    const base = state.resolvedApiBase !== null ? state.resolvedApiBase : (global.location && global.location.protocol === "file:" ? "http://127.0.0.1:8000" : "");
    const url = `${base}/api/history/export?format=csv&level=${encodeURIComponent(
      state.activeFilter || "ALL"
    )}&limit=500`;
    const link = document.createElement("a");
    link.href = url;
    link.download = "aegiscard_audit_log.csv";
    document.body.appendChild(link);
    link.click();
    link.remove();
  }

  function bindEventListeners() {
    const els = getEls();

    if (els.txForm) {
      els.txForm.addEventListener("submit", (event) => {
        event.preventDefault();
        evaluateTransaction();
      });
    }

    if (els.txCurrency && global.CardWorkbench) {
      els.txCurrency.addEventListener("change", () => {
        global.CardWorkbench.updateCurrencySymbol(els.txCurrency.value);
      });
    }

    if (els.freezeCardBtn) {
      els.freezeCardBtn.addEventListener("click", () => {
        toggleCardFreeze();
      });
    }

    if (els.alertFreezeBtn) {
      els.alertFreezeBtn.addEventListener("click", () => {
        toggleCardFreeze();
      });
    }

    if (els.alertClearBtn) {
      els.alertClearBtn.addEventListener("click", () => {
        hideAlertBanner();
      });
    }

    if (els.loadDemoCardBtn) {
      els.loadDemoCardBtn.addEventListener("click", () => {
        loadDemoCard();
      });
    }

    if (els.openScannerBtn) {
      els.openScannerBtn.addEventListener("click", () => {
        openScannerModal();
      });
    }

    if (els.testDuplicateBtn) {
      els.testDuplicateBtn.addEventListener("click", () => {
        runDuplicateDemo();
      });
    }

    if (els.quickTestCards) {
      els.quickTestCards.addEventListener("click", (event) => {
        const pill = event.target.closest("[data-network]");
        if (!pill) return;
        const net = pill.getAttribute("data-network");
        if (net) {
          applyQuickTestCard(net);
        }
      });
    }

    if (els.scenarioButtons) {
      els.scenarioButtons.addEventListener("click", (event) => {
        const btn = event.target.closest("[data-scenario]");
        if (!btn) return;
        const key = btn.getAttribute("data-scenario");
        applyScenario(key);
      });
    }

    if (els.velocity10m) {
      els.velocity10m.addEventListener("input", () => {
        state.scenarioVelocity1h = null;
      });
    }

    if (els.cardNumber) {
      els.cardNumber.addEventListener("input", () => {
        if (!global.CardWorkbench) return;
        const currentDigits = global.CardWorkbench.getCardValues().digits;
        const detected = global.CardWorkbench.detectNetwork(currentDigits);
        const expectedLen = detected === "Amex" ? 15 : 16;

        if (currentDigits.length === expectedLen) {
          if (currentDigits !== state.lastKnownCardDigits) {
            syncCardStatus(currentDigits);
          }
        } else if (
          state.lastKnownCardDigits &&
          currentDigits !== state.lastKnownCardDigits
        ) {
          if (global.CardWorkbench.isFrozen()) {
            global.CardWorkbench.setFrozenUI(false);
            const { alertBanner } = getEls();
            if (alertBanner && alertBanner.classList.contains("is-frozen-alert")) {
              hideAlertBanner();
            }
          }
          hideDuplicatePanel();
        }
      });
    }

    // Duplicate Resolver Buttons
    if (els.dupRevokeClonesBtn) {
      els.dupRevokeClonesBtn.addEventListener("click", () => {
        resolveDuplicates("REVOKE_CLONES");
      });
    }
    if (els.dupAuthorizeJointBtn) {
      els.dupAuthorizeJointBtn.addEventListener("click", () => {
        resolveDuplicates("AUTHORIZE_JOINT");
      });
    }
    if (els.dupFreezeAllBtn) {
      els.dupFreezeAllBtn.addEventListener("click", () => {
        resolveDuplicates("FREEZE_ALL");
      });
    }

    // Optical Scanner Modal Events
    if (els.closeScannerBtn) {
      els.closeScannerBtn.addEventListener("click", closeScannerModal);
    }
    if (els.scannerModal) {
      els.scannerModal.addEventListener("click", (event) => {
        if (event.target === els.scannerModal) {
          closeScannerModal();
        }
      });
    }
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && els.scannerModal && !els.scannerModal.hidden) {
        closeScannerModal();
      }
    });

    if (els.scanPresetButtons) {
      els.scanPresetButtons.addEventListener("click", (event) => {
        const btn = event.target.closest("[data-scan-preset]");
        if (!btn) return;
        const presetKey = btn.getAttribute("data-scan-preset");
        if (presetKey) {
          handlePresetScan(presetKey);
        }
      });
    }

    if (els.scanFileInput) {
      els.scanFileInput.addEventListener("change", (event) => {
        const file = event.target.files && event.target.files[0];
        if (file) {
          handleImageUpload(file);
        }
        event.target.value = "";
      });
    }

    if (els.scanDropZone) {
      els.scanDropZone.addEventListener("dragover", (event) => {
        event.preventDefault();
        els.scanDropZone.classList.add("is-dragover");
      });
      els.scanDropZone.addEventListener("dragleave", () => {
        els.scanDropZone.classList.remove("is-dragover");
      });
      els.scanDropZone.addEventListener("drop", (event) => {
        event.preventDefault();
        els.scanDropZone.classList.remove("is-dragover");
        const file = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0];
        if (file) {
          handleImageUpload(file);
        }
      });
      els.scanDropZone.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          if (els.scanFileInput) els.scanFileInput.click();
        }
      });
    }

    if (els.parseScanBtn) {
      els.parseScanBtn.addEventListener("click", handleParseBuffer);
    }
    if (els.startCameraBtn) {
      els.startCameraBtn.addEventListener("click", startScannerCamera);
    }
    if (els.captureCameraBtn) {
      els.captureCameraBtn.addEventListener("click", captureCameraFrame);
    }
    if (els.applyScannedCardBtn) {
      els.applyScannedCardBtn.addEventListener("click", applyScannedCardToWorkbench);
    }

    // History Filters & Rows
    if (els.historyFilters) {
      els.historyFilters.addEventListener("click", (event) => {
        const tab = event.target.closest("[data-level]");
        if (!tab) return;
        const level = tab.getAttribute("data-level") || "ALL";
        els.historyFilters.querySelectorAll("[data-level]").forEach((btn) => {
          const isActive = btn === tab;
          btn.classList.toggle("is-active", isActive);
          btn.setAttribute("aria-selected", String(isActive));
        });
        fetchHistory(level);
      });
    }

    if (els.historyList) {
      els.historyList.addEventListener("click", (event) => {
        const btn = event.target.closest("[data-action='resolve']");
        if (btn) {
          event.stopPropagation();
          const txId = btn.getAttribute("data-id");
          const status = btn.getAttribute("data-status");
          if (txId && status) {
            resolveHistoryRow(txId, status);
          }
          return;
        }

        const row = event.target.closest("tr[data-tx-id]");
        if (!row) return;
        const id = Number(row.dataset.txId);
        const found = state.historyItems.find((item) => Number(item.id) === id);
        if (found) {
          hydrateFromHistoryItem(found);
        }
      });

      els.historyList.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        if (event.target.closest("button")) return;
        const row = event.target.closest("tr[data-tx-id]");
        if (!row) return;
        event.preventDefault();
        const id = Number(row.dataset.txId);
        const found = state.historyItems.find((item) => Number(item.id) === id);
        if (found) {
          hydrateFromHistoryItem(found);
        }
      });
    }

    if (els.exportCsvBtn) {
      els.exportCsvBtn.addEventListener("click", exportAuditCsv);
    }

    if (els.clearHistoryBtn) {
      els.clearHistoryBtn.addEventListener("click", clearAuditHistory);
    }
  }

  async function initWorkbench() {
    bindEventListeners();
    const els = getEls();

    try {
      const [metaData, historyData] = await Promise.all([
        apiRequest("/api/meta"),
        apiRequest("/api/history?level=ALL&limit=50"),
      ]);

      state.meta.cities = metaData.cities || {};
      state.meta.categories = metaData.categories || {};
      state.meta.scenarios = metaData.scenarios || {};
      state.meta.currencies = metaData.currencies || {};
      state.meta.test_cards = metaData.test_cards || {};
      state.meta.demo_card = metaData.demo_card || null;
      state.meta.duplicate_demo_pair = metaData.duplicate_demo_pair || null;
      state.meta.model_info = metaData.model_info || null;

      populateSelectOptions(els.merchantCategory, state.meta.categories, "grocery");
      populateSelectOptions(els.txCity, state.meta.cities, "mumbai");
      populateSelectOptions(els.homeCity, state.meta.cities, "mumbai");
      if (Object.keys(state.meta.currencies).length > 0) {
        populateSelectOptions(els.txCurrency, state.meta.currencies, "USD");
      }
      if (els.txCurrency && global.CardWorkbench) {
        global.CardWorkbench.updateCurrencySymbol(els.txCurrency.value);
      }
      renderModelMetrics(state.meta.model_info);

      renderHistoryTable((historyData && historyData.items) || []);
      renderStats(historyData && historyData.stats);

      if (global.CardWorkbench) {
        const initialDigits = global.CardWorkbench.getCardValues().digits;
        if (initialDigits.length === 15 || initialDigits.length === 16) {
          await syncCardStatus(initialDigits);
        }
      }
    } catch (err) {
      if (global.CardWorkbench) {
        global.CardWorkbench.showInlineError(
          `Failed to initialize workbench: ${err.message}`
        );
      }
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initWorkbench);
  } else {
    initWorkbench();
  }
})(window);
