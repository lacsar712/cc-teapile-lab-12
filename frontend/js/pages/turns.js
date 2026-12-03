/* 渥堆发酵仓 · 翻堆记录 */
(function () {
  const api = "/api/turns";
  const title = "翻堆记录";
  let minGapHours = 48.0;

  function el(id) { return document.getElementById(id); }

  // 间隔详情条：把间隔结论停在这里，并对出最近间隔小时与下限。
  function renderGapBar(state, detail, hours, limit) {
    const bar = el("gap-detail-bar");
    const pill = el("gap-state-pill");
    const hoursText = el("gap-hours-text");
    const limitText = el("gap-limit-text");
    const fullText = el("gap-full-text");
    if (!bar) return;
    bar.classList.remove("blocked", "ok");
    bar.classList.add("show");
    if (state === "blocked") {
      bar.classList.add("blocked");
      pill.className = "chip warn";
      pill.textContent = "间隔未满 · 阻断";
    } else if (state === "ok") {
      bar.classList.add("ok");
      pill.className = "chip ok";
      pill.textContent = "间隔达标 · 可再翻";
    } else {
      pill.className = "chip";
      pill.textContent = "间隔未核对";
    }
    hoursText.textContent = (hours === null || hours === undefined || hours === "")
      ? "—" : ("最近间隔 " + hours + "h");
    limitText.textContent = (limit === null || limit === undefined) ? "" : ("下限 " + limit + "h");
    fullText.textContent = detail || "";
  }

  // 从后端拒因里解析实际间隔与下限（拒因形如：…最近间隔 12.0h，下限 48.0h…）
  function parseGapText(msg) {
    const nums = String(msg || "").match(/\d+(?:\.\d+)?/g) || [];
    return { actual: nums.length ? Number(nums[0]) : null, limit: nums.length > 1 ? Number(nums[1]) : minGapHours };
  }

  function renderGapFromCheck(check) {
    if (!check) { renderGapBar("idle", "", null, minGapHours); return; }
    const nums = String(check.detail || "").match(/\d+(?:\.\d+)?/g) || [];
    const actual = nums.length ? Number(nums[0]) : null;
    renderGapBar(check.ok ? "ok" : "blocked", check.detail, actual, minGapHours);
  }

  async function refresh() {
    const rows = await TP.get(api);
    TP.renderTable(el("data-table"), rows.items || [], ["id", "status", "note"]);
    const sum = await TP.get(api + "/summary");
    el("summary-box").textContent = JSON.stringify(sum, null, 2);
  }
  function bind() {
    TP.wireChrome();
    el("btn-refresh").onclick = () => refresh().catch((e) => TP.flash(e, true));
    el("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await TP.post(api, body);
        TP.flash(title + "已写入", false);
        // 写入成功：用本次提交间隔对一次详情条
        const hours = body.gap_hours === "" || body.gap_hours == null ? null : Number(body.gap_hours);
        renderGapBar(
          "ok",
          "翻堆已写入：最近间隔 " + hours + "h 已达标，下限 " + minGapHours + "h",
          hours, minGapHours
        );
        e.target.reset();
        await refresh();
      } catch (ex) {
        const msg = ex && ex.message ? ex.message : String(ex);
        TP.flash(ex, true);
        // 间隔未满拒因必须停在间隔详情条，并对出间隔小时
        if (msg.indexOf("间隔") !== -1) {
          const g = parseGapText(msg);
          renderGapBar("blocked", msg, g.actual, g.limit);
        }
      }
    };
    el("btn-cross").onclick = async () => {
      try {
        const pile = el("cross-pile").value.trim();
        const out = await TP.get("/api/gate/snapshot?pile_no=" + encodeURIComponent(pile));
        el("cross-out").textContent = JSON.stringify(out, null, 2);
        const readyBox = el("readiness-box");
        if (readyBox) TP.renderReadiness(readyBox, out.readiness);
        const check = (out.readiness && out.readiness.checks || [])
          .find((c) => c.code === "turn_gap");
        renderGapFromCheck(check);
      } catch (ex) {
        TP.flash(ex, true);
      }
    };
  }
  async function start() {
    bind();
    setTimeout(async () => {
      try {
        await TP.boot(title);
        try {
          const policy = await TP.get("/api/policy");
          if (policy && typeof policy.min_turn_gap_hours === "number") {
            minGapHours = policy.min_turn_gap_hours;
          }
        } catch (_) { /* 用默认下限 */ }
        renderGapBar("idle", "提交翻堆或渥堆联读后，在此对出最近间隔小时与下限。", null, minGapHours);
        await refresh();
      } catch (e) {
        TP.flash(e, true);
      }
    }, 50);
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
