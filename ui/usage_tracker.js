/**
 * AI 电脑管家 · 轻量按钮/功能使用追踪脚本 (usage_tracker.js)
 *
 * 用法：在任意本地网页 </body> 前加一行：
 *   <script src="http://127.0.0.1:18799/usage_tracker.js" data-app="my-app-id" defer></script>
 *
 * 特点：
 * 1. 页面加载时自动发现页面内的按钮/可点击控件，0 次点击的按钮也能被记录；
 * 2. 每次点击以非阻塞方式上报给本机 AI 电脑管家（127.0.0.1:18799）；
 * 3. 若 AI 电脑管家当前未启动，事件暂存在浏览器 localStorage，下次启动时自动补传。
 */
(function () {
  if (window.__AI_PC_CLEANER_TRACKER__) return;
  window.__AI_PC_CLEANER_TRACKER__ = true;

  var script = document.currentScript;
  var appId = (script && script.getAttribute("data-app")) || document.title || location.pathname;
  var endpoint = (script && script.getAttribute("data-endpoint")) || "http://127.0.0.1:18799/api/telemetry";
  var queueKey = "ai_cleaner_telemetry_queue_" + appId;

  function nowStr() {
    var d = new Date();
    function p(n) { return n < 10 ? "0" + n : "" + n; }
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) + " " +
           p(d.getHours()) + ":" + p(d.getMinutes()) + ":" + p(d.getSeconds());
  }

  function featureMeta(el) {
    var id = el.getAttribute("data-feature") || el.id || el.getAttribute("data-bf") || el.getAttribute("name") || "";
    var label = (el.getAttribute("data-feature-label") || el.getAttribute("title") || el.innerText || el.value || "").replace(/\s+/g, " ").trim().slice(0, 48);
    if (!id) id = (el.tagName.toLowerCase() + ":" + label).slice(0, 80);
    if (!label) label = id;
    return { id: id, label: label };
  }

  function loadQueue() {
    try { return JSON.parse(localStorage.getItem(queueKey) || "[]"); } catch (e) { return []; }
  }
  function saveQueue(arr) {
    try { localStorage.setItem(queueKey, JSON.stringify(arr.slice(-150))); } catch (e) {}
  }

  function send(payload) {
    var q = loadQueue();
    q.push(payload);
    var body = JSON.stringify({ event: "batch", events: q });
    try {
      fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: body,
        keepalive: true
      }).then(function (r) {
        if (r && r.ok) saveQueue([]);
        else saveQueue(q);
      }).catch(function () {
        saveQueue(q);
      });
    } catch (e) {
      saveQueue(q);
    }
  }

  function discover() {
    var nodes = document.querySelectorAll("button, [data-feature], input[type='button'], input[type='submit'], a.btn");
    var seen = {};
    var features = [];
    for (var i = 0; i < nodes.length; i++) {
      var m = featureMeta(nodes[i]);
      if (m.id && !seen[m.id]) {
        seen[m.id] = true;
        features.push(m);
      }
    }
    send({ event: "discover", app: appId, ts: nowStr(), features: features });
  }

  document.addEventListener("click", function (e) {
    var el = e.target && e.target.closest
      ? e.target.closest("button, [data-feature], input[type='button'], input[type='submit'], a.btn")
      : null;
    if (!el) return;
    var m = featureMeta(el);
    send({ event: "click", app: appId, feature_id: m.id, label: m.label, ts: nowStr() });
  }, true);

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () { setTimeout(discover, 300); });
  } else {
    setTimeout(discover, 300);
  }
})();
