const app = new OpenMarketsMcpSdk.App({name:"OpenMarkets Dashboard",version:"0.1.0"});
const el = id => document.getElementById(id);

function payload(r) {
  if (r.structuredContent) return r.structuredContent;
  const t = r.content?.find(x => x.type === "text")?.text || "{}";
  try { return JSON.parse(t); } catch { return {message:t}; }
}
function unwrap(x) { return x?.result ?? x?.data ?? x; }
function cell(row, value) {
  const td = document.createElement("td");
  td.textContent = value ?? "—";
  row.appendChild(td);
}
function table(headers, rows) {
  const t = document.createElement("table");
  const head = document.createElement("tr");
  headers.forEach(x => cell(head, x));
  t.appendChild(head);
  rows.forEach(values => {
    const tr = document.createElement("tr");
    values.forEach(x => cell(tr, x));
    t.appendChild(tr);
  });
  return t;
}
function showEmpty(id, message) {
  el(id).textContent = message;
  el(id).classList.add("empty");
}
function showTable(id, headers, rows, emptyMessage) {
  if (!rows.length) return showEmpty(id, emptyMessage);
  el(id).classList.remove("empty");
  el(id).replaceChildren(table(headers, rows));
}
function formatNumber(value) {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  return Number.isFinite(number)
    ? number.toLocaleString("fa-IR", {maximumFractionDigits:4})
    : "—";
}

async function load() {
  const status = el("connection");
  try {
    await app.connect();
    status.textContent = "متصل به MCP";

    const extraNames = ["get_energy_prices", "get_metals_prices", "get_major_currencies", "get_top_cryptocurrencies", "get_iran_option_market"];
    const extraArgs = [{}, {}, {}, {count:10}, {}];
    const extraResults = await Promise.allSettled(extraNames.map((name,i) => app.callServerTool({name, arguments:extraArgs[i]})));
    const extra = extraResults.map(r => r.status === "fulfilled" ? unwrap(payload(r.value)) : null);
    const rows = (x, fields) => Array.isArray(x) ? x.map(v => fields.map(k => v?.[k])) : [];
    const renderExtra = (id, headers, values, empty) => showTable(id, headers, values, empty);
    const commodityRows = [...rows(extra[0], ["name","symbol","price","unit"]), ...rows(extra[1], ["name","symbol","price","unit"])];
    renderExtra("commodities", ["کالا","نماد","قیمت","واحد"], commodityRows, "دادهٔ کالا در دسترس نیست.");
    renderExtra("forex", ["جفت‌ارز","نام","نرخ","تاریخ"], rows(extra[2], ["pair","name","rate","date"]), "دادهٔ ارز در دسترس نیست.");
    renderExtra("crypto", ["نماد","آخرین قیمت","ارز","تغییر روزانه"], rows(extra[3], ["symbol","last_price","currency","regular_market_change_percent"]), "دادهٔ رمزارز در دسترس نیست.");
    const iranOptions = extra[4] || {};
    const contracts = iranOptions.contracts || [];
    const underlyingFilter = el("option-underlying");
    const expirationFilter = el("option-expiration");
    const sideFilter = el("option-side");

    const fillFilter = (select, values, placeholder) => {
      select.replaceChildren(new Option(placeholder, ""));
      values.forEach(value => select.add(new Option(value, value)));
    };
    fillFilter(underlyingFilter,
      [...new Set(contracts.map(x => x.underlying_symbol).filter(Boolean))].sort(),
      "همه نمادها");
    fillFilter(expirationFilter,
      [...new Set(contracts.map(x => x.expiration).filter(Boolean))].sort(),
      "همه سررسیدها");

    const renderIranOptions = () => {
      const filtered = contracts.filter(x =>
        (!underlyingFilter.value || x.underlying_symbol === underlyingFilter.value) &&
        (!expirationFilter.value || x.expiration === expirationFilter.value) &&
        (!sideFilter.value || x.side === sideFilter.value)
      );
      const optionRows = filtered.map(x => [
        x.side === "CALL" ? "خرید (Call)" : "فروش (Put)",
        x.underlying_symbol, x.symbol, formatNumber(x.strike),
        x.expiration, formatNumber(x.last_price), formatNumber(x.bid),
        formatNumber(x.ask), formatNumber(x.volume),
        formatNumber(x.open_interest_reported)
      ]);
      renderExtra("options",
        ["نوع","دارایی پایه","نماد قرارداد","قیمت اعمال","سررسید","آخرین","خرید","فروش","حجم","موقعیت باز گزارش‌شده"],
        optionRows, "قراردادی با این فیلترها پیدا نشد.");
      if (filtered.length) {
        const summary = document.createElement("p");
        summary.className = "sub";
        summary.textContent =
          `نمایش ${formatNumber(filtered.length)} از ${formatNumber(contracts.length)} قرارداد | خرید: ${formatNumber(filtered.filter(x => x.side === "CALL").length)} | فروش: ${formatNumber(filtered.filter(x => x.side === "PUT").length)}`;
        el("options").prepend(summary);
      }
    };

    [underlyingFilter, expirationFilter, sideFilter].forEach(select =>
      select.addEventListener("change", renderIranOptions)
    );
    renderIranOptions();

    const names = [
      "get_global_indices",
      "get_market_status",
      "get_iran_market_snapshot",
      "get_signal_journal",
      "get_signal_performance"
    ];
    const args = [{}, {market:"US"}, {}, {limit:100}, {}];
    const results = await Promise.allSettled(
      names.map((name, i) => app.callServerTool({name, arguments:args[i]}))
    );
    const data = results.map(r =>
      r.status === "fulfilled" ? unwrap(payload(r.value)) : null
    );

    if (data[0]) {
      const items = data[0].indices ?? [];
      el("indices-count").textContent = formatNumber(items.length);
      showTable("indices", ["شاخص","نماد","مقدار","منطقه"],
        items.map(x => [x.name,x.symbol,formatNumber(x.value),x.region]),
        "داده‌ای برای شاخص‌ها موجود نیست.");
    } else showEmpty("indices", "دریافت شاخص‌ها ناموفق بود.");

    if (data[1]) {
      const market = data[1];
      el("market-status").textContent =
        market.status ?? market.yfit_market_status ?? market.message ?? "نامشخص";
    } else el("market-status").textContent = "نامشخص";

    if (data[2]) {
      const iran = data[2];
      showTable("iran-market", ["شاخص کل", "مقدار", "تغییر", "تاریخ", "ساعت"], [[
        iran.index_name, formatNumber(iran.value),
        `${formatNumber(iran.change_percent)}٪`, iran.date, iran.time
      ]], "اطلاعات بورس تهران موجود نیست.");
    } else showEmpty("iran-market", "دریافت اطلاعات بورس تهران ناموفق بود.");

    if (data[3]) {
      const signals = data[3].signals ?? [];
      el("signals-count").textContent = formatNumber(data[3].count ?? signals.length);
      showTable("journal",
        ["نماد","جهت","تحلیلگر","ارائه‌دهنده","تصمیم","رویدادها"],
        signals.map(s => {
          const events = s.events ?? [];
          const decisions = events.filter(e => e.event_type === "decision");
          const decision = decisions.length ? decisions[decisions.length-1].decision : "ثبت‌نشده";
          return [s.symbol,s.direction,s.analyst,s.provider,decision,formatNumber(events.length)];
        }),
        "هنوز سیگنالی در دفتر ثبت نشده است.");
    } else showEmpty("journal", "دریافت دفتر سیگنال‌ها ناموفق بود.");

    if (data[4]) {
      const cards = data[4].scorecards ?? [];
      const executedPnl = cards.reduce((sum, x) => sum + Number(x.realized_pnl || 0), 0);
      el("pnl").textContent = formatNumber(executedPnl);
      showTable("performance",
        ["نام","نوع","سیگنال‌ها","اجراشده","عدم اجرا","نمونه نتیجه","نرخ TP1","سود تحقق‌یافته"],
        cards.map(x => [
          x.name,
          x.type === "analyst" ? "تحلیلگر" : "ارائه‌دهنده",
          formatNumber(x.issued_count),
          formatNumber(x.executed_count),
          formatNumber(x.not_executed_count),
          formatNumber(x.outcome_sample_count),
          x.tp1_hit_rate == null ? "—" : `${formatNumber(x.tp1_hit_rate * 100)}٪`,
          formatNumber(x.realized_pnl)
        ]),
        "هنوز داده‌ای برای ارزیابی عملکرد وجود ندارد.");
    } else {
      el("pnl").textContent = "—";
      showEmpty("performance", "دریافت گزارش عملکرد ناموفق بود.");
    }
  } catch (error) {
    status.textContent = "خطا در اتصال MCP";
    showEmpty("indices", String(error));
  }
}
load();
