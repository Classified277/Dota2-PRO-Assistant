/* Dota 2 PRO Assistant — Overwolf Native GEP diagnostic prototype.
 * Uses documented Overwolf APIs only.
 * No memory reading, injection, hidden-pick inference or gameplay automation.
 */
(function () {
  "use strict";

  const DOTA_GAME_CLASS_ID = 7314;
  const requestedFeatures = [
    "game_state_changed", "match_state_changed", "match_detected", "match_ended",
    "match_info", "roster", "party", "hero_pool", "me",
    "kill", "assist", "death", "cs", "xpm", "gpm", "gold",
    "hero_leveled_up", "hero_respawned", "hero_health_mana_info",
    "hero_ability_skilled", "hero_ability_used", "hero_ability_changed",
    "hero_item_changed", "hero_item_used", "hero_item_consumed",
    "damage", "counters"
  ];

  let eventCount = 0;
  let listenersRegistered = false;
  let featuresRequested = false;
  let gsiCheckInProgress = false;

  const byId = (id) => document.getElementById(id);
  const safeJson = (value) => {
    try { return JSON.stringify(value); } catch (_) { return String(value); }
  };

  function setStatus(id, value, detailId, detail) {
    const valueNode = byId(id);
    const detailNode = detailId ? byId(detailId) : null;
    if (valueNode) valueNode.textContent = value;
    if (detailNode) detailNode.textContent = detail;
  }

  function logEvent(name, data) {
    eventCount += 1;
    setStatus("event-status", "Получение событий", "event-count", eventCount + " сообщений получено");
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

  // Overwolf RunningGameInfo exposes classId and an instance-specific id.
  // The documented fallback is floor(id / 10) === game class ID.
  function isDotaGame(gameInfo) {
    if (!gameInfo || gameInfo.isRunning !== true) return false;
    const classId = Number(gameInfo.classId);
    const instanceGameId = Math.floor(Number(gameInfo.id) / 10);
    return classId === DOTA_GAME_CLASS_ID || instanceGameId === DOTA_GAME_CLASS_ID;
  }

  function checkGsiLaunchOption() {
    if (gsiCheckInProgress) return;
    if (!window.overwolf || !overwolf.games ||
        typeof overwolf.games.getGameInfo !== "function") {
      setStatus("gsi-status", "API недоступен", "gsi-detail", "Нельзя проверить параметры запуска");
      return;
    }

    gsiCheckInProgress = true;
    // getGameInfo requires the game's class ID before the callback.
    overwolf.games.getGameInfo(DOTA_GAME_CLASS_ID, (result) => {
      gsiCheckInProgress = false;
      const installed = result && result.gameInfo;
      const commandLine = installed && installed.GameInfo
        ? installed.GameInfo.ProcessCommandLine || ""
        : "";
      const enabled = String(commandLine).toLowerCase().includes("-gamestateintegration");
      setStatus(
        "gsi-status",
        enabled ? "Параметр найден" : "Нужна настройка",
        "gsi-detail",
        enabled
          ? "Dota 2 запущена с -gamestateintegration"
          : "Добавь -gamestateintegration в Steam → Dota 2 → Свойства → Параметры запуска, затем перезапусти игру"
      );
      logEvent("GSI_LAUNCH_OPTION_CHECK", {
        installedGameFound: !!installed,
        parameterPresent: enabled
      });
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
    setStatus("event-status", "Регистрация…", "event-count", "Запрашиваем поддерживаемые Dota 2 features");
    overwolf.games.events.setRequiredFeatures(requestedFeatures, (result) => {
      // Native SDK returns { success, error, supportedFeatures }.
      if (result && result.success === true) {
        featuresRequested = true;
        const supported = Array.isArray(result.supportedFeatures) ? result.supportedFeatures : [];
        const missing = requestedFeatures.filter((feature) => !supported.includes(feature));
        setStatus(
          "event-status",
          supported.length ? "Подписка активна" : "Нет доступных features",
          "event-count",
          supported.length + " из " + requestedFeatures.length + " запрошенных features поддерживаются"
        );
        logEvent("GEP_FEATURES_READY", {
          supportedFeatures: supported,
          missingFeatures: missing
        });
        if (missing.length) {
          logEvent("GEP_FEATURES_UNAVAILABLE", missing);
        }
      } else {
        featuresRequested = false;
        const reason = result && (result.error || result.reason)
          ? (result.error || result.reason)
          : "Overwolf не вернул success=true";
        setStatus("event-status", "Не подключено", "event-count", String(reason));
        logEvent("GEP_FEATURES_ERROR", result || reason);
      }
    });
  }

  function handleGameInfo(gameInfo) {
    if (isDotaGame(gameInfo)) {
      setStatus("game-status", "Запущена", "game-detail", "Dota 2 обнаружена · classId " + DOTA_GAME_CLASS_ID);
      checkGsiLaunchOption();
      requestFeatures();
      return;
    }

    if (!gameInfo || gameInfo.isRunning !== true) {
      setStatus("game-status", "Не обнаружена", "game-detail", "Запусти Dota 2 для проверки подключения");
      setStatus("gsi-status", "Ожидание игры", "gsi-detail", "Проверка появится после обнаружения Dota 2");
      setStatus("event-status", "Ожидание", "event-count", eventCount + " сообщений получено");
      featuresRequested = false;
    } else {
      setStatus("game-status", "Другая игра", "game-detail", "Текущая игра не Dota 2 (classId " + String(gameInfo.classId || "неизвестен") + ")");
    }
  }

  function onGameInfoUpdated(result) {
    if (!result || !result.gameInfo) return;
    // This event can also report focus changes. Re-evaluate the current game
    // state on every update instead of relying on undocumented flag names.
    handleGameInfo(result.gameInfo);
  }

  function getCurrentGameInfo(callback) {
    if (typeof overwolf.games.getRunningGameInfo2 === "function") {
      overwolf.games.getRunningGameInfo2((result) => {
        callback(result && result.success ? result.gameInfo : null);
      });
    } else if (typeof overwolf.games.getRunningGameInfo === "function") {
      overwolf.games.getRunningGameInfo((result) => callback(result || null));
    } else {
      callback(null);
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
      setStatus("game-status", "Недоступно", "game-detail", "Нет Overwolf Games API");
      return;
    }

    setStatus("api-status", "Доступен", "api-detail", "Overwolf Games API найден");
    setStatus("connection-label", "Overwolf API подключён", null, "");

    overwolf.games.onGameInfoUpdated.addListener(onGameInfoUpdated);
    getCurrentGameInfo(handleGameInfo);
  }

  window.addEventListener("DOMContentLoaded", init);
})();
