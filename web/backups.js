// Backups of the site (lambda/site_backup.py), the section of the settings
// that administrators see. The same file is in every *-serverless module:
// the page calls
//
//   SiteBackups.render(element, { apiBase, token, lang, demo })
//
// with token an async function that gives the ID token of the user. The
// texts are here, in the languages of the modules; the look comes from
// backups.css and the classes the modules share (primary, ghost, muted…).
(function () {
  "use strict";

  const TEXT = {
    en: {
      title: "Backups",
      intro: "The whole site is copied to its own S3 bucket: the database, the users and their groups, the users' files and the secret parameters. Each backup is full: one archive, <name>-<version>-<date>.tar.gz, that holds everything and can be downloaded.",
      demoReadonly: "Not available in the demo.",
      demo: "Backups are off in the demo: the site_backup variable of the module turns them on in production. This is how the settings look there.",
      bucket: "Bucket",
      contents: "What is saved",
      table: "database",
      users: "users",
      files: "files: {names}",
      ssm: "SSM parameters under {path}",
      enabled: "Make backups on schedule",
      frequency: "How often",
      hourly: "Every few hours",
      daily: "Every day",
      weekly: "Every week",
      monthly: "Every month",
      hours: "Every",
      hoursValue: "{n} h",
      weekday: "Day of the week",
      day: "Day of the month",
      time: "Time",
      timezone: "Time zone",
      keepHourly: "Keep, hours",
      keepDaily: "Keep, days",
      keepWeekly: "Keep, weeks",
      keepMonthly: "Keep, months",
      keepHint: "After each backup the newest of each of the last periods stays, the rest is deleted; one backup can count as a day, a week and a month at once, and a period without a backup does not count. Only periods no shorter than the backups are offered.",
      keptAs: "Kept as",
      kept_hourly: "hour",
      kept_daily: "day",
      kept_weekly: "week",
      kept_monthly: "month",
      save: "Save",
      saved: "Saved",
      now: "Back up now",
      started: "The backup has started",
      running: "A backup is under way",
      list: "Backups",
      none: "No backups yet",
      when: "Started",
      trigger: "How",
      manual: "by hand",
      scheduled: "on schedule",
      status: "State",
      done: "done",
      failed: "failed",
      runningState: "under way",
      broken: "broken",
      size: "Size",
      version: "Version",
      siteVersion: "Site version",
      items: "Records",
      people: "Users",
      fileCount: "Files",
      download: "Download",
      remove: "Delete",
      confirmRemove: "Delete the backup of {when}?",
      removed: "Deleted",
      restore: "A backup is put back by hand with scripts/restore_backup.py of the module (README, Backups), into the version it was made by or a newer one.",
      failedLoad: "The backups did not load",
      invalid: "Check the field: {field}",
      error: "Something went wrong",
      weekdays: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    },
    ru: {
      title: "Бекапы",
      intro: "Весь сайт копируется в его собственный бакет S3: база данных, пользователи и их группы, файлы пользователей и секретные параметры. Каждый бекап полный: один архив <имя>-<версия>-<дата>.tar.gz со всем содержимым, его можно скачать.",
      demoReadonly: "В демо это недоступно.",
      demo: "В демо бекапы выключены: на проде их включает переменная site_backup модуля. Так там выглядят настройки.",
      bucket: "Бакет",
      contents: "Что сохраняется",
      table: "база данных",
      users: "пользователи",
      files: "файлы: {names}",
      ssm: "параметры SSM под {path}",
      enabled: "Делать бекапы по расписанию",
      frequency: "Как часто",
      hourly: "Каждые несколько часов",
      daily: "Каждый день",
      weekly: "Каждую неделю",
      monthly: "Каждый месяц",
      hours: "Каждые",
      hoursValue: "{n} ч",
      weekday: "День недели",
      day: "День месяца",
      time: "Время",
      timezone: "Часовой пояс",
      keepHourly: "Хранить, часов",
      keepDaily: "Хранить, дней",
      keepWeekly: "Хранить, недель",
      keepMonthly: "Хранить, месяцев",
      keepHint: "После каждого бекапа остаётся самый свежий бекап каждого из последних периодов, остальные удаляются; один бекап может считаться сразу днём, неделей и месяцем, а период без бекапа не считается. Доступны только периоды не короче частоты бекапов.",
      keptAs: "Хранится как",
      kept_hourly: "час",
      kept_daily: "день",
      kept_weekly: "неделя",
      kept_monthly: "месяц",
      save: "Сохранить",
      saved: "Сохранено",
      now: "Сделать бекап сейчас",
      started: "Бекап запущен",
      running: "Бекап уже идёт",
      list: "Бекапы",
      none: "Бекапов пока нет",
      when: "Начат",
      trigger: "Как",
      manual: "вручную",
      scheduled: "по расписанию",
      status: "Состояние",
      done: "готов",
      failed: "ошибка",
      runningState: "идёт",
      broken: "повреждён",
      size: "Размер",
      version: "Версия",
      siteVersion: "Версия сайта",
      items: "Записей",
      people: "Пользователей",
      fileCount: "Файлов",
      download: "Скачать",
      remove: "Удалить",
      confirmRemove: "Удалить бекап от {when}?",
      removed: "Удалено",
      restore: "Восстанавливают бекап вручную скриптом scripts/restore_backup.py модуля (README, раздел Backups) — в ту версию, которой он сделан, или новее.",
      failedLoad: "Бекапы не загрузились",
      invalid: "Проверьте поле: {field}",
      error: "Что-то пошло не так",
      weekdays: ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"],
    },
    fr: {
      title: "Sauvegardes",
      intro: "Tout le site est copié dans son propre bucket S3 : la base de données, les utilisateurs et leurs groupes, les fichiers des utilisateurs et les paramètres secrets. Chaque sauvegarde est complète : une seule archive, <nom>-<version>-<date>.tar.gz, qui contient tout et peut être téléchargée.",
      demoReadonly: "Indisponible dans la démo.",
      demo: "Les sauvegardes sont désactivées dans la démo : la variable site_backup du module les active en production. Voici à quoi y ressemblent les réglages.",
      bucket: "Bucket",
      contents: "Ce qui est sauvegardé",
      table: "base de données",
      users: "utilisateurs",
      files: "fichiers : {names}",
      ssm: "paramètres SSM sous {path}",
      enabled: "Sauvegarder selon le calendrier",
      frequency: "Fréquence",
      hourly: "Toutes les quelques heures",
      daily: "Chaque jour",
      weekly: "Chaque semaine",
      monthly: "Chaque mois",
      hours: "Toutes les",
      hoursValue: "{n} h",
      weekday: "Jour de la semaine",
      day: "Jour du mois",
      time: "Heure",
      timezone: "Fuseau horaire",
      keepHourly: "Garder, heures",
      keepDaily: "Garder, jours",
      keepWeekly: "Garder, semaines",
      keepMonthly: "Garder, mois",
      keepHint: "Après chaque sauvegarde, la plus récente de chacune des dernières périodes reste, le reste est supprimé ; une sauvegarde peut compter à la fois pour un jour, une semaine et un mois, et une période sans sauvegarde ne compte pas. Seules les périodes au moins aussi longues que la fréquence sont proposées.",
      keptAs: "Gardée comme",
      kept_hourly: "heure",
      kept_daily: "jour",
      kept_weekly: "semaine",
      kept_monthly: "mois",
      save: "Enregistrer",
      saved: "Enregistré",
      now: "Sauvegarder maintenant",
      started: "La sauvegarde a commencé",
      running: "Une sauvegarde est en cours",
      list: "Sauvegardes",
      none: "Pas encore de sauvegarde",
      when: "Commencée",
      trigger: "Comment",
      manual: "à la main",
      scheduled: "planifiée",
      status: "État",
      done: "terminée",
      failed: "échec",
      runningState: "en cours",
      broken: "endommagée",
      size: "Taille",
      version: "Version",
      siteVersion: "Version du site",
      items: "Enregistrements",
      people: "Utilisateurs",
      fileCount: "Fichiers",
      download: "Télécharger",
      remove: "Supprimer",
      confirmRemove: "Supprimer la sauvegarde du {when} ?",
      removed: "Supprimée",
      restore: "Une sauvegarde se restaure à la main avec scripts/restore_backup.py du module (README, Backups), dans la version qui l'a faite ou une plus récente.",
      failedLoad: "Les sauvegardes ne se sont pas chargées",
      invalid: "Vérifiez le champ : {field}",
      error: "Une erreur s'est produite",
      weekdays: ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"],
    },
    it: {
      title: "Backup",
      intro: "L'intero sito viene copiato nel suo bucket S3: il database, gli utenti e i loro gruppi, i file degli utenti e i parametri segreti. Ogni backup è completo: un solo archivio, <nome>-<versione>-<data>.tar.gz, che contiene tutto e si può scaricare.",
      demoReadonly: "Non disponibile nella demo.",
      demo: "Nella demo i backup sono disattivati: in produzione li attiva la variabile site_backup del modulo. Ecco come appaiono lì le impostazioni.",
      bucket: "Bucket",
      contents: "Cosa viene salvato",
      table: "database",
      users: "utenti",
      files: "file: {names}",
      ssm: "parametri SSM sotto {path}",
      enabled: "Esegui i backup secondo la pianificazione",
      frequency: "Frequenza",
      hourly: "Ogni poche ore",
      daily: "Ogni giorno",
      weekly: "Ogni settimana",
      monthly: "Ogni mese",
      hours: "Ogni",
      hoursValue: "{n} h",
      weekday: "Giorno della settimana",
      day: "Giorno del mese",
      time: "Ora",
      timezone: "Fuso orario",
      keepHourly: "Tieni, ore",
      keepDaily: "Tieni, giorni",
      keepWeekly: "Tieni, settimane",
      keepMonthly: "Tieni, mesi",
      keepHint: "Dopo ogni backup resta il più recente di ciascuno degli ultimi periodi, il resto viene eliminato; un backup può contare insieme come giorno, settimana e mese, e un periodo senza backup non conta. Sono offerti solo i periodi non più brevi della frequenza.",
      keptAs: "Tenuto come",
      kept_hourly: "ora",
      kept_daily: "giorno",
      kept_weekly: "settimana",
      kept_monthly: "mese",
      save: "Salva",
      saved: "Salvato",
      now: "Esegui il backup ora",
      started: "Il backup è iniziato",
      running: "Un backup è in corso",
      list: "Backup",
      none: "Ancora nessun backup",
      when: "Iniziato",
      trigger: "Come",
      manual: "a mano",
      scheduled: "pianificato",
      status: "Stato",
      done: "completato",
      failed: "errore",
      runningState: "in corso",
      broken: "danneggiato",
      size: "Dimensione",
      version: "Versione",
      siteVersion: "Versione del sito",
      items: "Record",
      people: "Utenti",
      fileCount: "File",
      download: "Scarica",
      remove: "Elimina",
      confirmRemove: "Eliminare il backup del {when}?",
      removed: "Eliminato",
      restore: "Un backup si ripristina a mano con scripts/restore_backup.py del modulo (README, Backups), nella versione che lo ha creato o in una più recente.",
      failedLoad: "I backup non sono stati caricati",
      invalid: "Controlla il campo: {field}",
      error: "Qualcosa è andato storto",
      weekdays: ["Lunedì", "Martedì", "Mercoledì", "Giovedì", "Venerdì", "Sabato", "Domenica"],
    },
  };
  const WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"];
  const HOURS = [1, 2, 3, 4, 6, 8, 12];
  const DEFAULTS = { enabled: true, frequency: "daily", hours: 6, time: "03:00", weekday: "SUN", day: 1, timezone: "UTC", keep_hourly: 3, keep_daily: 3, keep_weekly: 3, keep_monthly: 3 };

  function node(tag, attrs, children) {
    const item = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === undefined || value === null || value === false) continue;
      if (key.startsWith("on")) item.addEventListener(key.slice(2), value);
      else if (key === "value") item.value = value;
      else if (key === "checked") item.checked = Boolean(value);
      else item.setAttribute(key, value === true ? "" : value);
    }
    for (const child of [].concat(children ?? [])) {
      if (child === null || child === undefined || child === false) continue;
      item.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return item;
  }

  function render(part, options) {
    const lang = TEXT[options.lang] ? options.lang : "en";
    const text = TEXT[lang];
    const t = (key, params) => String(text[key] ?? TEXT.en[key]).replace(/\{(\w+)\}/g, (_, name) => (params && name in params ? params[name] : ""));
    const locale = { ru: "ru-RU", en: "en-GB", fr: "fr-FR", it: "it-IT" }[lang];
    const root = node("div", { class: "site-backups" });
    const notice = node("p", { class: "site-backups-notice", role: "status" });
    part.replaceChildren(root);
    let timer = null;

    function say(message, bad) {
      notice.textContent = message || "";
      notice.className = "site-backups-notice " + (bad ? "error" : "muted small");
    }

    async function call(method, path, body) {
      const token = await options.token();
      const response = await fetch((options.apiBase || "/api") + "/backups" + (path || ""), {
        method,
        headers: { Authorization: "Bearer " + token, ...(body ? { "Content-Type": "application/json" } : {}) },
        body: body ? JSON.stringify(body) : undefined,
      });
      let data = {};
      try {
        data = await response.json();
      } catch (error) {
        data = {};
      }
      if (!response.ok) {
        const failure = new Error(data.error === "invalid" ? t("invalid", { field: data.field }) : data.error === "running" ? t("running") : data.error === "demo" ? t("demoReadonly") : t("error"));
        failure.status = response.status;
        throw failure;
      }
      return data;
    }

    const when = (value) => {
      if (!value) return "";
      const date = new Date(value);
      return Number.isNaN(date.getTime()) ? value : date.toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" });
    };
    const size = (bytes) => {
      let value = bytes || 0;
      const units = ["B", "KB", "MB", "GB", "TB"];
      let unit = 0;
      while (value >= 1024 && unit < units.length - 1) {
        value /= 1024;
        unit += 1;
      }
      return value.toLocaleString(locale, { maximumFractionDigits: unit ? 1 : 0 }) + " " + units[unit];
    };
    const count = (value) => (value === undefined || value === null ? "—" : Number(value).toLocaleString(locale));

    function form(settings, disabled) {
      const field = (label, input, hidden) => node("label", { class: "site-backups-field", hidden }, [node("span", {}, label), input]);
      const enabled = node("input", { type: "checkbox", checked: settings.enabled, disabled });
      const frequency = node("select", { disabled }, ["hourly", "daily", "weekly", "monthly"].map((key) => node("option", { value: key }, t(key))));
      frequency.value = settings.frequency;
      const hours = node("select", { disabled }, HOURS.map((n) => node("option", { value: String(n) }, t("hoursValue", { n }))));
      hours.value = String(settings.hours);
      const weekday = node("select", { disabled }, WEEKDAYS.map((key, index) => node("option", { value: key }, text.weekdays[index])));
      weekday.value = settings.weekday;
      const day = node("input", { type: "number", min: "1", max: "28", value: String(settings.day), disabled });
      const time = node("input", { type: "time", value: settings.time, required: true, disabled });
      const zones = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
      const listId = "site-backups-zones";
      const timezone = node("input", { type: "text", list: listId, value: settings.timezone, required: true, disabled, autocomplete: "off", spellcheck: "false" });
      const datalist = node("datalist", { id: listId }, ["UTC", ...zones].map((zone) => node("option", { value: zone })));
      // How many of the newest of each hour, day, week and month to keep.
      const keepInput = (key) => node("input", { type: "number", min: "0", max: "100", value: String(settings[key] ?? DEFAULTS[key]), required: true, disabled });
      const keepHourly = keepInput("keep_hourly");
      const keepDaily = keepInput("keep_daily");
      const keepWeekly = keepInput("keep_weekly");
      const keepMonthly = keepInput("keep_monthly");
      const keepFields = {
        hourly: field(t("keepHourly"), keepHourly),
        daily: field(t("keepDaily"), keepDaily),
        weekly: field(t("keepWeekly"), keepWeekly),
        monthly: field(t("keepMonthly"), keepMonthly),
      };
      const hoursField = field(t("hours"), hours);
      const weekdayField = field(t("weekday"), weekday);
      const dayField = field(t("day"), day);
      const shown = () => {
        hoursField.hidden = frequency.value !== "hourly";
        // Only the periods no shorter than the backups: every month keeps
        // months, every week weeks and months, and so on.
        const order = ["hourly", "daily", "weekly", "monthly"];
        for (const kind of order) keepFields[kind].hidden = order.indexOf(kind) < order.indexOf(frequency.value);
        weekdayField.hidden = frequency.value !== "weekly";
        dayField.hidden = frequency.value !== "monthly";
      };
      frequency.addEventListener("change", shown);
      shown();
      const save = node("button", { type: "submit", class: "primary", disabled }, t("save"));
      return node("form", {
        class: "site-backups-form",
        onsubmit: async (event) => {
          event.preventDefault();
          save.disabled = true;
          say("");
          try {
            await call("PUT", "/settings", {
              enabled: enabled.checked,
              frequency: frequency.value,
              hours: Number(hours.value),
              weekday: weekday.value,
              day: Number(day.value),
              time: time.value,
              timezone: timezone.value.trim(),
              keep_hourly: Number(keepHourly.value),
              keep_daily: Number(keepDaily.value),
              keep_weekly: Number(keepWeekly.value),
              keep_monthly: Number(keepMonthly.value),
            });
            say(t("saved"));
          } catch (error) {
            say(error.message, true);
          }
          save.disabled = false;
        },
      }, [
        node("label", { class: "site-backups-check" }, [enabled, node("span", {}, t("enabled"))]),
        node("div", { class: "site-backups-grid" }, [
          field(t("frequency"), frequency),
          hoursField,
          weekdayField,
          dayField,
          field(t("time"), time),
          field(t("timezone"), timezone),
        ]),
        // The retention on a row of its own.
        node("div", { class: "site-backups-grid" }, [
          keepFields.hourly,
          keepFields.daily,
          keepFields.weekly,
          keepFields.monthly,
        ]),
        datalist,
        node("p", { class: "muted small" }, t("keepHint")),
        node("div", { class: "site-backups-actions" }, [save]),
      ]);
    }

    function table(items, running) {
      if (!items.length) return node("p", { class: "muted" }, t("none"));
      const badge = (status) => {
        const kind = { done: "ok", failed: "bad", running: "warn" }[status] || "bad";
        const label = { done: t("done"), failed: t("failed"), running: t("runningState") }[status] || t("broken");
        return node("span", { class: "badge " + kind }, label);
      };
      // One card a backup, in two lines: when and how, then what it holds;
      // the buttons on the right, under the card on a narrow screen.
      const fact = (label, value) => node("span", {}, [label + ": ", node("strong", {}, value)]);
      return node("ul", { class: "site-backups-list" }, items.map((item) => node("li", { class: "site-backups-item" }, [
        node("div", { class: "site-backups-head" }, [
          node("strong", { title: item.archive || "" }, when(item.started) || item.id),
          badge(item.status),
          node("span", { class: "muted small" }, [item.version || "", item.trigger === "manual" ? t("manual") : item.trigger === "scheduled" ? t("scheduled") : ""].filter(Boolean).join(" · ")),
        ]),
        item.status === "done" ? node("div", { class: "site-backups-facts muted small" }, [
          fact(t("items"), count(item.counts && item.counts.table)),
          fact(t("people"), count(item.counts && item.counts.users)),
          item.counts && item.counts.files !== undefined ? fact(t("fileCount"), count(item.counts.files)) : null,
          fact(t("size"), size(item.bytes)),
          item.keep && item.keep.length ? fact(t("keptAs"), item.keep.map((kind) => t("kept_" + kind)).join(", ")) : null,
        ]) : item.error ? node("div", { class: "site-backups-facts muted small" }, item.error) : null,
        node("div", { class: "site-backups-buttons" }, [
          item.status !== "done" ? null : node("button", {
            type: "button",
            class: "ghost",
            title: item.archive || "",
            onclick: async (event) => {
              const button = event.currentTarget;
              button.disabled = true;
              try {
                // A link to S3 for an hour: the browser downloads the archive itself.
                const link = await call("GET", "/" + item.id + "/download");
                const anchor = node("a", { href: link.url, download: link.name });
                document.body.append(anchor);
                anchor.click();
                anchor.remove();
              } catch (error) {
                say(error.message, true);
              } finally {
                button.disabled = false;
              }
            },
          }, t("download")),
          item.id === running ? null : node("button", {
            type: "button",
            class: "ghost",
            onclick: async (event) => {
              if (!window.confirm(t("confirmRemove", { when: when(item.started) }))) return;
              event.currentTarget.disabled = true;
              try {
                await call("DELETE", "/" + item.id);
                say(t("removed"));
                load();
              } catch (error) {
                say(error.message, true);
              }
            },
          }, t("remove")),
        ]),
      ])));
    }

    function draw(data, disabled) {
      const contents = data.contents || {};
      const what = [
        contents.table ? t("table") : null,
        contents.users ? t("users") : null,
        contents.files && contents.files.length ? t("files", { names: contents.files.join(", ") }) : null,
        contents.ssm ? t("ssm", { path: contents.ssm }) : null,
      ].filter(Boolean).join(", ");
      const now = node("button", {
        type: "button",
        class: "ghost",
        disabled: disabled || Boolean(data.running),
        onclick: async (event) => {
          event.currentTarget.disabled = true;
          say("");
          try {
            await call("POST", "");
            say(t("started"));
          } catch (error) {
            say(error.message, true);
          }
          load();
        },
      }, data.running ? t("running") : t("now"));
      // replaceChildren would write a null out as the text "null".
      root.replaceChildren(...[
        node("p", { class: "muted small" }, t("intro")),
        disabled ? node("p", { class: "site-backups-demo" }, t("demo")) : null,
        data.bucket ? node("p", { class: "small" }, [node("strong", {}, t("bucket") + ": "), node("code", {}, data.bucket)]) : null,
        what ? node("p", { class: "small" }, [node("strong", {}, t("contents") + ": "), what]) : null,
        data.version ? node("p", { class: "small" }, [node("strong", {}, t("siteVersion") + ": "), data.version]) : null,
        form(data.settings || DEFAULTS, disabled),
        node("div", { class: "site-backups-actions" }, [now]),
        notice,
        node("h4", {}, t("list")),
        table(data.backups || [], data.running),
        node("p", { class: "muted small" }, t("restore")),
      ].filter(Boolean));
      clearTimeout(timer);
      // While a backup runs the list is read again, until it is over.
      if (data.running && root.isConnected) timer = setTimeout(load, 5000);
    }

    async function load() {
      if (!root.isConnected) return;
      try {
        draw(await call("GET", ""), false);
      } catch (error) {
        root.replaceChildren(node("p", { class: "error" }, t("failedLoad") + ": " + error.message));
      }
    }

    if (options.demo) {
      draw({ settings: DEFAULTS, backups: [], contents: options.contents || {}, version: options.version }, true);
      return;
    }
    root.append(node("p", { class: "muted" }, "…"));
    load();
  }

  window.SiteBackups = { render, title: (lang) => (TEXT[lang] || TEXT.en).title };
})();
