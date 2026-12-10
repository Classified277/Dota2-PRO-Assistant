/* Dota 2 PRO Assistant — Overwolf GEP prototype.
 * Uses only documented Overwolf game-event APIs.
 * No memory reading, injection, hidden-pick inference or gameplay automation.
 */
(function () {
  "use strict";

  const DOTA_GAME_CLASS_ID = 7314;
  const requestedFeatures = [
    "game_state_changed",
    "match_state_changed",
    "match_detected",
    "match_ended",
    "match_info",
    "roster",
    "party",
    "hero_pool",
    "me",
    "kill",
    "assist",
    "death",
    "cs",
    "xpm",
    "gpm",
    "gold",
    "hero_leveled_up",
    "hero_respawned",
    "hero_health_mana_info",
    "hero_ability_skilled",
    "hero_ability_used",
    "hero_ability_changed",
    "hero_item_changed",
    "hero_item_used",
    "hero_item_consumed",
    "damage",
    "counters"
  ];

  let eventCount = 0;
  let listenersRegistered = false;
  let featuresRequested = false;

  const byId = (id) => document.getElementById(id);
  const safeJson = (value) => {
    try { return JSON.stringify(value); } catch (_) { return String(value); }
  };

  function setStatus(id, value, detailId, detail) {
    const valueNode = byId(id);
    const detailNode = byId(detailId);
    if (valueNode) valueNode.textContent = value;
    if (detailNode) detailNode.textContent = detail;
  }

  function logEvent(name, data) {
    eventCount += 1;
    setStatus("event-status", "Подключено", "event-count", eventCount + " событий получено");
    const log = byId("event-log");
    if (!log) return;
    const empty = log.querySelector(".empty-state");
    if (empty) empty.remove();

    const row = document.createElement("div");
    row.className = "log-entry";
    const time = document.createElement("span");
    time.className = "log-time";
    time.textContent = new Date().toLocaleTimeString();
    const event = document.createElement("span");
    event.className = "log-name";
    event.textContent = name;
    const payload = document.createElement("span");
    payload.textContent = safeJson(data);
    row.append(time, event, payload);
    log.prepend(row);
    while (log.children.length > 150) log.removeChild(log.lastChild);
  }

  function isDotaGame(gameInfo) {
    return !!gameInfo && !!gameInfo.isRunning &&
      Math.floor(Number(gameInfo.id) / 10) === DOTA_GAME_CLASS_ID;
  }

  function checkGsiLaunchOption() {
    if (!window.overwolf || !overwolf.games ||
        typeof overwolf.games.getGameInfo !== "function") {
      setStatus("gsi-status", "API недоступен", "gsi-detail", "Нельзя проверить параметры запуска");
      return;
    }

    overwolf.games.getGameInfo((result) => {
      const commandLine = result && result.gameInfo && result.gameInfo.GameInfo
        ? result.gameInfo.GameInfo.ProcessCommandLine || ""
        : "";
      const enabled = String(commandLine).toLowerCase().includes("-gamestateintegration");
      setStatus(
        "gsi-status",
        enabled ? "Параметр найден" : "Нужна настройка",
        "gsi-detail",
        enabled
          ? "Dota 2 запущена с -gamestateintegration"
          : "Добавь -gamestateintegration в Steam → Dota 2 → Свойства → Параметры запуска"
      );
    });
  }

  function registerListeners() {
    if (listenersRegistered) return;
    if (!window.overwolf || !overwolf.games || !overwolf.games.events) return;

    overwolf.games.events.onError.addListener((info) => {
      logEvent("GEP_ERROR", info);
      setStatus("event-status", "Ошибка GEP", "event-count", safeJson(info));
    });
    overwolf.games.events.onInfoUpdates2.addListener((info) => {
      logEvent("INFO_UPDATE", info);
    });
    overwolf.games.events.onNewEvents.addListener((info) => {
      if (!info || !Array.isArray(info.events)) {
        logEvent("GEP_MESSAGE", info);
        return;
      }
      info.events.forEach((event) => logEvent(event.name || "UNKNOWN_EVENT", event.data));
    });
    listenersRegistered = true;
  }

  function requestFeatures() {
    if (featuresRequested || !window.overwolf || !overwolf.games ||
        !overwolf.games.events) return;
    registerListeners();
    overwolf.games.events.setRequiredFeatures(requestedFeatures, (result) => {
      if (result && result.status === "success") {
        featuresRequested = true;
        setStatus("event-status", "Ожидание данных", "event-count", "Подписка на GEP активирована; событий: " + eventCount);
        logEvent("GEP_FEATURES_READY", result);
      } else {
        const reason = result && (result.reason || result.error) ? (result.reason || result.error) : "неизвестная ошибка";
        setStatus("event-status", "Не подключено", "event-count", String(reason));
        logEvent("GEP_FEATURES_ERROR", result || reason);
      }
    });
  }

  function onGameInfoUpdated(result) {
    const info = result && result.gameInfo;
    if (!info || !result.runningChanged && !result.gameChanged) return;

    if (isDotaGame(info)) {
      setStatus("game-status", "Запущена", "game-detail", "Dota 2 обнаружена через Overwolf");
      checkGsiLaunchOption();
      requestFeatures();
    } else if (!info.isRunning) {
      setStatus("game-status", "Не обнаружена", "game-detail", "Dota 2 сейчас не запущена");
      setStatus("event-status", "Ожидание", "event-count", eventCount + " событий получено");
      featuresRequested = false;
    }
  }

  function init() {
    const clearButton = byId("clear-log");
    if (clearButton) clearButton.addEventListener("click", () => {
      const log = byId("event-log");
      if (log) log.innerHTML = '<div class="empty-state">Журнал очищен. Ожидаем новые события.</div>';
    });

    if (!window.overwolf || !overwolf.games) {
      setStatus("api-status", "Не найден", "api-detail", "Открой приложение внутри Overwolf Developer Environment");
      setStatus("connection-label", "Overwolf runtime отсутствует", null, "");
      return;
    }

    setStatus("api-status", "Доступен", "api-detail", "Overwolf Games API найден");
    setStatus("connection-label", "Overwolf API подключён", null, "");

    overwolf.games.onGameInfoUpdated.addListener(onGameInfoUpdated);
    overwolf.games.getRunningGameInfo((info) => {
      if (isDotaGame(info)) {
        setStatus("game-status", "Запущена", "game-detail", "Dota 2 уже работает");
        checkGsiLaunchOption();
        requestFeatures();
      } else {
        setStatus("game-status", "Не обнаружена", "game-detail", "Запусти Dota 2 для проверки GEP");
      }
    });
  }

  window.addEventListener("DOMContentLoaded", init);
})();
