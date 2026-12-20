// The API of the static demo: lambda/contacts.py as the page sees it, over
// the examples of seed/seed.json. Photos a visitor adds stay in their
// browser; vcard.js reads and writes the vCard files.
(function () {
  "use strict";

  const { site, serve, ApiError, refuse, hex, sha256, files } = window.StaticDemo;
  const { displayName } = window.VCard;

  const MINUTE = 60 * 1000;
  const DOMAIN = "contacts.example.com";
  const TEXT_FIELDS = {
    prefix: 100, first: 200, phonetic_first: 200, middle: 200, phonetic_middle: 200, last: 200, phonetic_last: 200,
    maiden: 200, suffix: 100, nickname: 200, file_as: 200, pronouns: 100, company: 200, phonetic_company: 200,
    department: 200, title: 200, birthday: 10, notes: 20000, photo: 200, uid: 200, hidden_birthday: 10,
  };
  const LIST_FIELDS = {
    phones: { label: 100, value: 100 },
    emails: { label: 100, value: 254 },
    urls: { label: 100, value: 2000 },
    addresses: { label: 100, street: 500, po_box: 100, extended: 200, city: 200, region: 200, postal_code: 50, country: 200, country_code: 10 },
    dates: { label: 100, value: 10 },
    related: { label: 100, value: 200, contact: 16 },
    social: { service: 100, user: 200, url: 2000 },
    im: { service: 100, label: 100, value: 200 },
    custom: { label: 100, value: 2000 },
  };
  const FLAGS = ["starred", "hidden"];
  const ENTRY_FLAGS = { dates: ["hidden"] };
  const FIELDS = [...Object.keys(TEXT_FIELDS), ...Object.keys(LIST_FIELDS), ...FLAGS];
  const LIST_MAX = 50;
  const GROUPS_MAX = 200;
  const CONTACTS_MAX = 10000;
  const REVISIONS_MAX = 200;
  const SEARCH_MAX = 200;
  const MERGE_MAX = 10;
  const DRAFTS_MAX = 30;
  const DRAFT_MAX_BYTES = 100000;
  const APP_PASSWORDS_MAX = 20;
  const RULES_MAX = 30;
  const IMPORT_CARDS_MAX = 200;
  const PHOTO_MAX_BYTES = 2097152;
  const PHOTO_TYPES = { "image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp" };
  const DATE = /^(\d{4}|-)-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/;
  const ID = /^[0-9a-f]{16}$/;
  const PHOTO = /^\/photos\/[0-9a-f]{20}\/[0-9a-f]{32}\.(jpg|png|gif|webp)$/;
  const ACCOUNTS = { google: { email: "demo.contacts@gmail.com" }, icloud: { apple_id: "demo.contacts@icloud.com" } };

  // The page has a text of its own for every code.
  const fail = (status, code, detail) => { throw new ApiError(status, code, "", detail); };
  const now = () => new Date().toISOString();
  const compare = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  const bytes = (text) => new TextEncoder().encode(text).length;
  const fold = (text) => String(text || "").toLowerCase().replace(/ё/g, "е");
  const digits = (text) => String(text || "").replace(/\D/g, "");
  const copy = (value) => JSON.parse(JSON.stringify(value));
  const filled = (value) => !(value === undefined || value === null || value === "" || value === false || (Array.isArray(value) && !value.length));
  const isObject = (value) => Boolean(value) && typeof value === "object" && !Array.isArray(value);
  const object = (value) => (isObject(value) ? value : fail(400, "bad_json_object"));
  const pick = (item, keys) => Object.fromEntries(keys.filter((key) => filled(item[key])).map((key) => [key, item[key]]));
  // The folder of the visitor's photos, as on the server.
  const folder = sha256(site.email).then((hash) => Array.from(hash.slice(0, 10), (byte) => byte.toString(16).padStart(2, "0")).join(""));

  // Cards ------------------------------------------------------------------------

  function cleanContact(payload, blank) {
    object(payload);
    const contact = {};
    Object.entries(TEXT_FIELDS).forEach(([key, limit]) => {
      let value = payload[key];
      if (value === undefined || value === null || value === "") return;
      if (typeof value !== "string") fail(400, "bad_field", key);
      value = value.replace(/\r\n/g, "\n").trim();
      if (key !== "notes") value = value.replace(/\s+/g, " ");
      // eslint-disable-next-line no-control-regex
      value = value.replace(/[\x00-\x08\x0b-\x1f\x7f]/g, "");
      if (value.length > limit) fail(400, "bad_field", key);
      if (value) contact[key] = value;
    });
    ["birthday", "hidden_birthday"].forEach((key) => {
      if (contact[key] && !DATE.test(contact[key])) fail(400, "bad_date", key);
    });
    if (contact.birthday) delete contact.hidden_birthday;
    if (contact.photo && !PHOTO.test(contact.photo)) fail(400, "bad_photo", "photo");
    Object.entries(LIST_FIELDS).forEach(([key, parts]) => {
      const entries = payload[key] || [];
      const flags = ENTRY_FLAGS[key] || [];
      if (!Array.isArray(entries) || entries.length > LIST_MAX) fail(400, "bad_field", key);
      const clean = [];
      entries.forEach((entry) => {
        if (!isObject(entry)) fail(400, "bad_field", key);
        const row = {};
        Object.entries(parts).forEach(([part, limit]) => {
          let value = entry[part];
          if (value === undefined || value === null || value === "") return;
          if (typeof value !== "string") fail(400, "bad_field", key);
          value = part === "street" ? value.trim() : value.replace(/\s+/g, " ").trim();
          if (value.length > limit) fail(400, "bad_field", key);
          if (value) row[part] = value;
        });
        flags.forEach((flag) => { if (entry[flag] === true) row[flag] = true; });
        if (!Object.keys(row).some((part) => !["label", "service", "country_code", ...flags].includes(part))) return;
        if (row.contact && !ID.test(row.contact)) fail(400, "bad_field", key);
        if (key === "dates" && !DATE.test(row.value || "")) fail(400, "bad_date", key);
        if (parts.label && !row.label) row.label = "other";
        clean.push(row);
      });
      if (clean.length) contact[key] = clean;
    });
    FLAGS.forEach((flag) => {
      if (![undefined, null, true, false].includes(payload[flag])) fail(400, "bad_flag", flag);
      if (payload[flag]) contact[flag] = true;
    });
    if (!blank && !["first", "last", "middle", "nickname", "company", "phones", "emails"].some((key) => contact[key])) fail(400, "empty_contact");
    return contact;
  }

  // Equal values whatever the order of the parts of an entry.
  const same = (a, b) => JSON.stringify(sorted(a)) === JSON.stringify(sorted(b));
  const sorted = (value) => {
    if (Array.isArray(value)) return value.map(sorted);
    if (isObject(value)) return Object.keys(value).sort().map((key) => [key, sorted(value[key])]);
    return value;
  };
  const changedFields = (before, after) => FIELDS.filter((key) => (filled(before[key]) || filled(after[key]))
    && !same(filled(before[key]) ? before[key] : null, filled(after[key]) ? after[key] : null));

  const firstValue = (item) => [...(item.emails || []), ...(item.phones || [])].map((entry) => entry.value).find(Boolean) || "";
  const nameOf = (item) => displayName(item) || firstValue(item);
  const uidOf = (item) => item.uid || `${item.id}@${DOMAIN}`;

  function publicContact(item) {
    const contact = {};
    FIELDS.forEach((key) => { if (key in item) contact[key] = item[key]; });
    Object.keys(LIST_FIELDS).forEach((key) => { contact[key] = contact[key] || []; });
    FLAGS.forEach((flag) => { contact[flag] = Boolean(item[flag]); });
    return { ...contact, id: item.id, etag: item.etag || "", created: item.created, modified: item.modified };
  }

  function publicRevision(item) {
    const { etag, ...contact } = publicContact(item);
    return { ...contact, ...pick(item, ["revision", "action", "at", "by", "from"]), changes: item.changes };
  }

  const makeItem = (id, fields, created, modified) => ({ ...fields, id, created, modified, etag: hex(16) });

  function addRevision(data, item, action, at, changes, extra = {}) {
    const revision = {
      ...pick(item, FIELDS), id: item.id, created: item.created, modified: item.modified,
      revision: `REV#${item.id}#${at.replace("Z", "000Z")}#${hex(4)}`, action, at, by: site.email, changes, ...extra,
    };
    (data.revisions[item.id] = data.revisions[item.id] || []).push(revision);
    return revision.revision;
  }

  // The card as the page read it: there, and not changed since.
  function current(data, id, etag, missing = [409, "deleted"]) {
    const item = data.cards[id] || fail(...missing);
    if (item.etag !== etag) fail(409, "changed");
    return item;
  }

  function createContact(data, payload, action = "create", at = now()) {
    const fields = cleanContact(payload);
    if (Object.keys(data.cards).length >= CONTACTS_MAX) fail(409, "too_many_contacts");
    const item = makeItem(hex(8), fields, at, at);
    const groups = checkGroups(data, payload.group_ids);
    data.cards[item.id] = item;
    addRevision(data, item, action, at, changedFields({}, fields));
    setGroups(data, uidOf(item), groups, at);
    if (action === "create") delete data.drafts.new;
    return item;
  }

  function saveContact(data, id, payload, action = "save", at = now()) {
    const fields = cleanContact(payload);
    const old = current(data, id, payload.etag);
    const changes = changedFields(old, fields);
    setGroups(data, uidOf(old), checkGroups(data, payload.group_ids), at);
    if (action === "save") delete data.drafts[id];
    if (!changes.length) return old;
    data.cards[id] = makeItem(id, fields, old.created, at);
    addRevision(data, data.cards[id], action, at, changes);
    return data.cards[id];
  }

  function trash(data, item, at, revision, extra = {}) {
    delete data.cards[item.id];
    delete data.drafts[item.id];
    data.trash[item.id] = { id: item.id, name: nameOf(item), photo: item.photo || "", at, card: pick(item, FIELDS), revision, ...extra };
  }

  function deleteContact(data, id, etag, at = now()) {
    const item = current(data, id, etag, [404, "contact_not_found"]);
    trash(data, item, at, addRevision(data, item, "delete", at, []));
    return { deleted: id };
  }

  function restoreContact(data, id, { revision, etag }) {
    const version = (data.revisions[id] || []).find((item) => item.revision === revision) || fail(404, "revision_not_found");
    const fields = cleanContact(pick(version, FIELDS), true);
    const at = now();
    const old = data.cards[id];
    if (old && old.etag !== etag) fail(409, "changed");
    const changes = changedFields(old || {}, fields);
    if (old && !changes.length) return publicContact(old);
    data.cards[id] = makeItem(id, fields, data.revisions[id][0].created, at);
    addRevision(data, data.cards[id], "restore", at, changes, { from: version.at });
    delete data.trash[id];
    return publicContact(data.cards[id]);
  }

  async function purgeContact(data, id) {
    if (!data.trash[id]) fail(409, "exists");
    const gone = data.revisions[id] || [];
    delete data.trash[id];
    delete data.revisions[id];
    delete data.drafts[id];
    const used = new Set(Object.values(data.cards).map((item) => item.photo));
    for (const photo of new Set(gone.map((item) => item.photo).filter(Boolean))) {
      if (!used.has(photo)) await files.drop(photo.slice(1));
    }
    return { purged: id, versions: gone.length };
  }

  function mergeContacts(data, { target, sources, card }) {
    if (!isObject(target) || !Array.isArray(sources) || !sources.length || sources.length > MERGE_MAX || !sources.every(isObject)) fail(400, "bad_merge");
    const ids = sources.map((source) => source.id);
    if (new Set([...ids, target.id]).size !== ids.length + 1) fail(400, "bad_merge");
    const fields = cleanContact(card);
    const old = current(data, target.id, target.etag);
    const merged = sources.map((source) => current(data, source.id, source.etag));
    const at = now();
    const item = makeItem(old.id, fields, old.created, at);
    data.cards[old.id] = item;
    delete data.drafts[old.id];
    addRevision(data, item, "merge", at, changedFields(old, fields));
    merged.forEach((source) => trash(data, source, at, addRevision(data, source, "merged", at, []), { into: old.id }));
    // The groups of the merged cards get the card kept in their place.
    const gone = merged.map(uidOf);
    data.groups.filter((group) => group.members.some((uid) => gone.includes(uid))).forEach((group) => {
      changeGroup(group, { members: [...new Set([...group.members.filter((uid) => !gone.includes(uid)), uidOf(item)])] }, at);
    });
    return { contact: publicContact(item), merged: ids };
  }

  function ignoreDuplicates(data, { ids }) {
    const unique = Array.isArray(ids) ? [...new Set(ids)].sort() : [];
    if (unique.length < 2 || unique.length > MERGE_MAX + 1 || !unique.every((id) => ID.test(id))) fail(400, "bad_merge");
    if (!data.ignored.some((known) => same(known, unique))) data.ignored.push(unique);
    return { ids: unique };
  }

  // Groups -------------------------------------------------------------------------

  const changeGroup = (group, changes, at) => Object.assign(group, changes, { modified: at, etag: hex(16) });

  function publicGroup(data, group) {
    const ids = Object.fromEntries(Object.values(data.cards).map((item) => [uidOf(item), item.id]));
    return {
      id: group.id, name: group.name, members: group.members.map((uid) => ids[uid]).filter(Boolean),
      hidden: Boolean(group.hidden), etag: group.etag, modified: group.modified,
    };
  }

  function groupName(value) {
    const name = typeof value === "string" ? value.replace(/\s+/g, " ").trim() : "";
    return name && name.length <= 100 ? name : fail(400, "bad_group", "name");
  }

  function memberUids(data, ids) {
    if (!Array.isArray(ids) || !ids.every((id) => data.cards[id])) fail(400, "bad_group", "members");
    return [...new Set(ids.map((id) => uidOf(data.cards[id])))];
  }

  function storeGroup(data, name, members, uid, at = now()) {
    if (data.groups.length >= GROUPS_MAX) fail(409, "too_many_groups");
    const id = hex(8);
    const group = { id, name, members, uid: uid || `${id}@${DOMAIN}`, created: at, modified: at, etag: hex(16) };
    data.groups.push(group);
    return group;
  }

  const findGroup = (data, id) => data.groups.find((group) => group.id === id) || fail(404, "group_not_found");

  function updateGroup(data, id, body) {
    const group = findGroup(data, id);
    if (group.etag !== body.etag) fail(409, "changed");
    const changes = {};
    if ("name" in body) changes.name = groupName(body.name);
    if ("members" in body) {
      // Members that are deleted cards stay, so that a restore brings them back.
      const there = new Set(Object.values(data.cards).map(uidOf));
      changes.members = [...group.members.filter((uid) => !there.has(uid)), ...memberUids(data, body.members)];
    }
    if ("hidden" in body) changes.hidden = typeof body.hidden === "boolean" ? body.hidden : fail(400, "bad_flag", "hidden");
    return publicGroup(data, changeGroup(group, changes, now()));
  }

  function deleteGroup(data, id, etag) {
    const group = findGroup(data, id);
    if (etag && group.etag !== etag) fail(409, "changed");
    data.groups = data.groups.filter((one) => one !== group);
    return { deleted: id };
  }

  function checkGroups(data, ids) {
    if (ids === undefined || ids === null) return null;
    if (!Array.isArray(ids) || !ids.every((id) => data.groups.some((group) => group.id === id))) fail(400, "bad_group", "groups");
    return ids;
  }

  // A card in exactly these groups; null leaves them as they are.
  function setGroups(data, uid, ids, at) {
    if (!ids) return;
    data.groups.forEach((group) => {
      const inside = group.members.includes(uid);
      if (ids.includes(group.id) === inside) return;
      changeGroup(group, { members: inside ? group.members.filter((member) => member !== uid) : [...group.members, uid] }, at);
    });
  }

  // Drafts, devices, settings --------------------------------------------------------

  function putDraft(data, key, { draft, etag }) {
    if ((key !== "new" && !ID.test(key)) || !isObject(draft)) fail(400, "bad_draft");
    if (bytes(JSON.stringify(draft)) > DRAFT_MAX_BYTES) fail(413, "too_large");
    if (!data.drafts[key] && Object.keys(data.drafts).length >= DRAFTS_MAX) fail(409, "too_many_drafts");
    data.drafts[key] = { key, draft, etag: etag || "", modified: now() };
    return { key, modified: data.drafts[key].modified };
  }

  function createAppPassword(data, value, at = now()) {
    const name = typeof value === "string" ? value.replace(/\s+/g, " ").trim() : "";
    if (!name || name.length > 100) fail(400, "bad_app_password");
    if (data.devices.length >= APP_PASSWORDS_MAX) fail(409, "too_many_app_passwords");
    const alphabet = "abcdefghjkmnpqrstuvwxyz23456789";
    const raw = Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => alphabet[byte % alphabet.length]).join("");
    const device = { id: hex(6), name, created: at, used: "" };
    data.devices.push(device);
    return { device, password: raw.match(/.{4}/g).join("-") };
  }

  function revokeAppPassword(data, id) {
    if (!data.devices.some((device) => device.id === id)) fail(404, "app_password_not_found");
    data.devices = data.devices.filter((device) => device.id !== id);
    return { revoked: id };
  }

  function saveSettings(data, body) {
    object(body);
    if ("timezone_auto" in body && typeof body.timezone_auto !== "boolean") fail(400, "bad_settings", "timezone_auto");
    if ("timezone" in body) {
      try {
        Intl.DateTimeFormat("en", { timeZone: String(body.timezone || "-") });
      } catch (error) {
        fail(400, "bad_settings", "timezone");
      }
    }
    Object.assign(data.settings, ...["timezone_auto", "timezone"].filter((key) => key in body).map((key) => ({ [key]: body[key] })));
    return data.settings;
  }

  function cleanRules(data, rules) {
    const bad = (detail) => fail(400, "bad_notifications", detail);
    if (!Array.isArray(rules) || rules.length > RULES_MAX) bad("rules");
    const before = data.notify.rules;
    const groups = [...data.groups.map((group) => group.id), ...before.flatMap((rule) => rule.groups)];
    const seen = [];
    return rules.map((entry) => {
      const { scope, kind, days, enabled = true, include_hidden = false, hidden_dates = false, groups_mode = "any", groups: chosen = [] } = object(entry);
      if (!["active", "starred"].includes(scope) || !["any", "birthdays", "anniversaries", "dates"].includes(kind) || !["any", "only", "except"].includes(groups_mode)) bad("rules");
      if (!Number.isInteger(days) || days < 0 || days > 365) bad("days");
      if (!Array.isArray(chosen) || chosen.length > 20 || !chosen.every((id) => groups.includes(id)) || (groups_mode === "any") !== !chosen.length) bad("groups");
      const rule = { scope, include_hidden, groups_mode, groups: [...new Set(chosen)].sort(), kind, hidden_dates, days };
      const key = JSON.stringify(rule);
      if (seen.includes(key)) fail(409, "notification_exists");
      seen.push(key);
      return { id: before.some((one) => one.id === entry.id) ? entry.id : hex(4), ...rule, enabled };
    });
  }

  function saveNotifications(data, body) {
    object(body);
    if ("rules" in body) data.notify.rules = cleanRules(data, body.rules);
    if ("sync_errors" in body) data.notify.sync_errors = typeof body.sync_errors === "boolean" ? body.sync_errors : fail(400, "bad_notifications", "sync_errors");
    return { ...data.notify, mail: false };
  }

  // Search in the history --------------------------------------------------------------

  // A query typed in the other keyboard layout, as in lambda/contacts.py.
  const LATIN = "`qwertyuiop[]asdfghjkl;'zxcvbnm,./~{}:\"<>";
  const CYRILLIC = "ёйцукенгшщзхъфывапролджэячсмитьбю.ёхъжэбю";
  const convert = (text, from, to) => Array.from(text, (char) => (from.includes(char) ? to[from.indexOf(char)] : char)).join("");

  const phoneDigits = (text) => digits(text).replace(/^8(?=\d{10}$)/, "7");

  function phoneMatch(query, numbers) {
    const number = digits(query);
    if (!/^[\d\s()+.-]+$/.test(query) || number.length < 3) return false;
    return numbers.includes(number) || (number.startsWith("8") && numbers.includes(`7${number.slice(1)}`));
  }

  function search(data, text) {
    const query = String(text || "").toLowerCase().trim();
    const variants = [...new Set([query, convert(query, LATIN, CYRILLIC), convert(query, CYRILLIC.slice(0, 34), LATIN.slice(0, 34))].map(fold))].filter(Boolean);
    const walk = (value) => (isObject(value) ? Object.entries(value).filter(([key]) => key !== "contact").flatMap(([, part]) => walk(part))
      : Array.isArray(value) ? value.flatMap(walk) : typeof value === "string" ? [value] : []);
    const matches = (item) => {
      const words = fold(FIELDS.filter((key) => !["photo", "uid", ...FLAGS].includes(key)).flatMap((key) => walk(item[key])).join(" "));
      const numbers = (item.phones || []).map((entry) => phoneDigits(entry.value)).join(" ");
      return variants.some((variant) => phoneMatch(variant, numbers)
        || variant.split(/\s+/).slice(0, 8).every((word) => words.includes(word) || phoneMatch(word, numbers)));
    };
    // A card is found once, by its newest matching version.
    return Object.values(data.revisions).map((versions) => {
      const found = versions.filter(matches);
      const newest = found[found.length - 1];
      return newest && {
        ...pick(newest, ["id", "revision", "action", "at"]), name: nameOf(newest), photo: newest.photo || "",
        versions: found.length, deleted: Boolean(data.trash[newest.id]),
      };
    }).filter(Boolean).sort((a, b) => compare(b.at, a.at)).slice(0, SEARCH_MAX);
  }

  // Photos, import, export ---------------------------------------------------------------

  const photoKey = async (type) => `photos/${await folder}/${hex(16)}.${PHOTO_TYPES[type]}`;

  async function presignPhoto({ content_type, size }) {
    if (!PHOTO_TYPES[content_type] || !(size >= 1 && size <= PHOTO_MAX_BYTES)) fail(400, "bad_photo");
    const key = await photoKey(content_type);
    return { post: { url: "/api/upload", fields: { key } }, path: `/${key}` };
  }

  async function putPhoto(blob) {
    const key = await photoKey(blob.type);
    await files.put(key, blob);
    return `/${key}`;
  }

  const nameKey = (contact) => fold([contact.first, contact.middle, contact.last].filter(Boolean).join(" ")).split(/\s+/).filter(Boolean).join(" ") || fold(contact.company).trim();

  function findMatch(data, contact) {
    const cards = Object.values(data.cards);
    const byUid = contact.uid && cards.find((item) => uidOf(item) === contact.uid);
    if (byUid) return byUid;
    const reach = (item) => [...(item.phones || []).map((entry) => digits(entry.value).slice(-9)), ...(item.emails || []).map((entry) => entry.value.trim().toLowerCase())].filter(Boolean);
    const key = nameKey(contact);
    const mine = reach(contact);
    return cards.find((item) => {
      const theirs = reach(item);
      const shared = mine.some((value) => theirs.includes(value));
      if (!key || !nameKey(item)) return shared;
      return nameKey(item) === key && (shared || (!mine.length && !theirs.length));
    });
  }

  function mergeImport(data, old, contact) {
    const merged = pick(contact, FIELDS);
    ["photo", "starred", "hidden", "custom", "uid"].forEach((key) => { if (!merged[key] && old[key]) merged[key] = old[key]; });
    // The UID that an export gave a card without one.
    if (!old.uid && merged.uid === uidOf(old)) delete merged.uid;
    // A vCard knows a related person by name only; the link of the entry stays.
    const links = {};
    (old.related || []).filter((entry) => entry.contact).forEach((entry) => {
      links[fold(entry.value)] = entry.contact;
      if (data.cards[entry.contact]) links[fold(displayName(data.cards[entry.contact]))] = entry.contact;
    });
    merged.related = (merged.related || []).map((entry) => (links[fold(entry.value)] ? { ...entry, contact: links[fold(entry.value)] } : entry));
    return merged;
  }

  async function importCards(data, { vcf }) {
    const cards = typeof vcf === "string" ? window.VCard.splitCards(vcf) : [];
    if (!cards.length) fail(400, "bad_vcard");
    if (cards.length > IMPORT_CARDS_MAX) fail(413, "too_large");
    const result = { created: 0, updated: 0, unchanged: 0, skipped: 0, photos_skipped: 0, groups: 0, errors: [] };
    const attempt = async (index, name, work) => {
      try {
        await work();
      } catch (error) {
        if (!(error instanceof ApiError)) throw error;
        if (index >= 0) result.skipped += 1;
        result.errors.push({ index, name, code: error.code, detail: error.detail });
      }
    };
    const groups = [];
    for (const [index, properties] of cards.entries()) {
      if (window.VCard.isGroup(properties)) {
        const { name, uid, members } = window.VCard.cardToGroup(properties);
        if (name) groups.push({ name, uid, members, card: true });
        continue;
      }
      const { contact, photo } = window.VCard.cardToContact(properties);
      await attempt(index, nameOf(contact), async () => {
        const old = findMatch(data, contact);
        const fields = old ? mergeImport(data, old, contact) : contact;
        cleanContact(fields);
        if (photo && photo.size > PHOTO_MAX_BYTES) result.photos_skipped += 1;
        // The photo an export took from here is the one the card has.
        else if (photo && !(old && old.photo && files.has(old.photo.slice(1)) && files.blob(old.photo.slice(1)).size === photo.size)) fields.photo = await putPhoto(photo);
        const saved = old ? saveContact(data, old.id, { ...fields, etag: old.etag }, "import") : createContact(data, fields, "import");
        result[!old ? "created" : saved === old ? "unchanged" : "updated"] += 1;
        contact.categories.forEach((name) => groups.push({ name, members: [uidOf(saved)] }));
      });
    }
    // A group with the same UID, else the same name, gets the members added.
    for (const { name, uid, members, card } of groups) {
      await attempt(-1, name, () => {
        const group = data.groups.find((item) => uid && item.uid === uid) || data.groups.find((item) => fold(item.name) === fold(name));
        if (!group) storeGroup(data, groupName(name), members, uid);
        else if (members.some((member) => !group.members.includes(member))) changeGroup(group, { members: [...new Set([...group.members, ...members])] }, now());
        if (!group || card) result.groups += 1;
      });
    }
    return result;
  }

  const byName = (items) => [...items].sort((a, b) => compare(fold(displayName(a)), fold(displayName(b))));

  async function vcardFile(data, items) {
    const parts = [];
    for (const item of byName(items)) {
      const related = (item.related || []).map((entry) => ({ ...entry, value: (data.cards[entry.contact] && displayName(data.cards[entry.contact])) || entry.value }));
      const groups = data.groups.filter((group) => group.members.includes(uidOf(item))).map((group) => group.name);
      parts.push(await window.VCard.contactToCard({ ...item, related, uid: uidOf(item) }, item.photo ? files.blob(item.photo.slice(1)) : null, groups, DOMAIN));
    }
    return parts.join("");
  }

  async function exportCards(data, { ids }) {
    const items = Object.values(data.cards).filter((item) => !ids || ids.includes(item.id));
    const url = URL.createObjectURL(new Blob([await vcardFile(data, items)], { type: "text/vcard" }));
    setTimeout(() => URL.revokeObjectURL(url), 5 * MINUTE);
    const name = items.length === 1 ? `${(displayName(items[0]) || "contact").replace(/\//g, "-").slice(0, 80)}.vcf` : "contacts.vcf";
    return { url, count: items.length, name };
  }

  // A ZIP archive with its files stored, not compressed.
  function zip(entries) {
    const table = Array.from({ length: 256 }, (empty, index) => {
      let value = index;
      for (let bit = 0; bit < 8; bit += 1) value = value & 1 ? (value >>> 1) ^ 0xedb88320 : value >>> 1;
      return value;
    });
    const crc = (content) => (content.reduce((sum, byte) => (sum >>> 8) ^ table[(sum ^ byte) & 255], 0xffffffff) ^ 0xffffffff) >>> 0;
    const numbers = (...fields) => new Uint8Array(fields.flatMap(([size, value]) => Array.from({ length: size }, (empty, index) => Math.floor(value / 256 ** index) % 256)));
    const at = new Date();
    const time = at.getHours() * 2048 + at.getMinutes() * 32 + Math.floor(at.getSeconds() / 2);
    const date = (at.getFullYear() - 1980) * 512 + (at.getMonth() + 1) * 32 + at.getDate();
    const local = [];
    const central = [];
    let offset = 0;
    let directory = 0;
    entries.forEach(([path, content]) => {
      const name = new TextEncoder().encode(path);
      // 0x0800: the name is in UTF-8.
      const common = [[2, 20], [2, 0x0800], [2, 0], [2, time], [2, date], [4, crc(content)], [4, content.length], [4, content.length], [2, name.length], [2, 0]];
      local.push(numbers([4, 0x04034b50], ...common), name, content);
      central.push(numbers([4, 0x02014b50], [2, 20], ...common, [2, 0], [2, 0], [2, 0], [4, 0], [4, offset]), name);
      offset += 30 + name.length + content.length;
      directory += 46 + name.length;
    });
    const end = numbers([4, 0x06054b50], [2, 0], [2, 0], [2, entries.length], [2, entries.length], [4, directory], [4, offset], [2, 0]);
    return new Blob([...local, ...central, end], { type: "application/zip" });
  }

  // The full export, with the files that lambda/export.py puts into it.
  async function startBackup(data) {
    const started = now();
    const cards = byName(Object.values(data.cards));
    const history = Object.fromEntries(Object.entries(data.revisions).map(([id, versions]) => [id, versions.map(publicRevision)]));
    const deleted = Object.values(data.trash);
    const photos = [...new Set([...Object.values(data.revisions).flat()].map((item) => item.photo).filter((photo) => photo && files.has(photo.slice(1))))];
    const counts = { contacts: cards.length, versions: Object.values(data.revisions).flat().length, deleted: deleted.length, groups: data.groups.length, photos: photos.length, log: data.log.length };
    const text = (value) => new TextEncoder().encode(value);
    const json = (value) => text(JSON.stringify(value, null, 1));
    const entries = [
      ["contacts.vcf", text(await vcardFile(data, cards))],
      ["contacts.json", json(cards.map(publicContact))],
      ["history.json", json(history)],
      ["trash.json", json(deleted)],
      ["groups.json", json(data.groups.map((group) => ({ ...publicGroup(data, group), uid: group.uid })))],
      ["drafts.json", json(Object.values(data.drafts))],
      ["sync-log.json", json(data.log)],
      ["devices.json", json(data.devices.map(({ name, created, used }) => ({ name, created, used })))],
    ];
    for (const photo of photos) entries.push([`photos/${photo.split("/").pop()}`, new Uint8Array(await files.blob(photo.slice(1)).arrayBuffer())]);
    entries.push(["README.txt", text(`Address book of ${site.email}, exported ${started} from the static demo

contacts.vcf    ${counts.contacts} cards as vCard 3.0, with photos and groups
contacts.json   the same cards with every field
history.json    ${counts.versions} versions of the cards, by card id, oldest first
trash.json      ${counts.deleted} deleted cards
groups.json     ${counts.groups} groups; members are card ids
drafts.json     edits not saved yet
sync-log.json   ${counts.log} lines of the sync log
devices.json    the devices with an app password (names only)
photos/         ${counts.photos} photos
`)]);
    const archive = zip(entries);
    await files.put("exports/backup.zip", archive);
    data.backup = { id: hex(8), status: "done", started, finished: now(), size: archive.size, counts, name: `contacts-export-${started.slice(0, 10)}.zip` };
    return backup(data);
  }

  function backup(data) {
    if (!data.backup) return { status: "none" };
    const url = files.url("exports/backup.zip");
    return url ? { ...data.backup, url } : { ...data.backup, status: "expired" };
  }

  // Examples -------------------------------------------------------------------------------

  // Written as the API writes them, with the times of the past.
  function seed(moment) {
    const ago = (minutes = 0) => new Date(moment.getTime() - minutes * MINUTE).toISOString();
    const data = {
      cards: {}, revisions: {}, trash: {}, groups: [], drafts: {}, ignored: [], devices: [], log: [],
      settings: { timezone_auto: true, timezone: "" }, notify: { rules: [], sync_errors: true }, backup: null,
    };
    const ids = {};
    // A related person given "to" another example is linked to its card.
    const resolve = (fields) => {
      const result = copy(fields || {});
      if (result.related) {
        result.related = result.related.map(({ to, ...entry }) => (to ? { ...entry, value: displayName(data.cards[ids[to]]), contact: ids[to] } : entry));
      }
      return result;
    };
    const examples = copy(site.seed);
    examples.contacts.forEach((entry) => {
      const card = resolve(entry.card);
      let state = { ...card, ...resolve(entry.first_version) };
      const { id } = createContact(data, state, "create", ago(entry.created_minutes_ago));
      ids[entry.key] = id;
      const save = (fields, at) => saveContact(data, id, { ...fields, etag: data.cards[id].etag }, "save", at);
      (entry.versions || []).forEach((version) => {
        state = { ...state, ...resolve(version.set) };
        save(state, ago(version.minutes_ago));
      });
      save(card, ago());
      if ("deleted_minutes_ago" in entry) deleteContact(data, id, data.cards[id].etag, ago(entry.deleted_minutes_ago));
    });
    examples.groups.forEach(({ name, members }) => storeGroup(data, name, memberUids(data, members.map((key) => ids[key]).filter((id) => data.cards[id])), "", ago()));
    examples.app_passwords.forEach((entry) => {
      const { device } = createAppPassword(data, entry.name, ago(entry.created_minutes_ago));
      if ("used_minutes_ago" in entry) device.used = ago(entry.used_minutes_ago);
    });
    const nameBy = (id) => (data.cards[id] ? nameOf(data.cards[id]) : data.trash[id] ? data.trash[id].name : "");
    data.log = examples.sync_log.sort((a, b) => a.minutes_ago - b.minutes_ago).map((line) => ({
      at: ago(line.minutes_ago), source: line.source, action: line.action, target: line.target || "book",
      ...pick({ name: line.name || nameBy(ids[line.contact]), detail: line.detail, contact: ids[line.contact], fields: line.fields }, ["name", "detail", "contact", "fields"]),
    }));
    data.notify.rules = cleanRules(data, (examples.reminders || []).map(({ groups = [], ...rule }) => ({
      ...rule, groups: groups.map((name) => data.groups.find((group) => group.name === name).id),
    })));
    return data;
  }

  // Requests ---------------------------------------------------------------------------------

  function users(data) {
    const ago = (days) => new Date(Date.now() - days * 24 * 60 * MINUTE).toISOString();
    const user = { status: "CONFIRMED", enabled: true, admin: false, mfa: false, self: false };
    return [
      { ...user, email: "alex@example.com", created: ago(240), mfa: true, contacts: 212 },
      { ...user, email: site.email, created: ago(400), admin: true, contacts: Object.keys(data.cards).length, self: true },
      { ...user, email: "sam@example.com", status: "FORCE_CHANGE_PASSWORD", created: ago(3), contacts: 0 },
    ];
  }

  function syncState(data, kind) {
    const last = new Date();
    last.setUTCMinutes(last.getUTCMinutes() - (last.getUTCMinutes() % 5), 0, 0);
    return { enabled: true, connected: true, ...ACCOUNTS[kind], status: "ok", last_error: "", demo: true, last_sync: last.toISOString(), linked: Object.keys(data.cards).length };
  }

  async function contactRoute(method, [id, action], data, query, body) {
    if (!ID.test(id)) fail(404, "contact_not_found");
    switch (`${method} ${action || ""}`) {
      case "GET ": return publicContact(data.cards[id] || fail(404, "contact_not_found"));
      case "PUT ": return publicContact(saveContact(data, id, body));
      case "DELETE ": return deleteContact(data, id, query.get("etag"));
      case "GET revisions": return { items: [...(data.revisions[id] || [])].reverse().slice(0, REVISIONS_MAX).map(publicRevision) };
      case "POST restore": return restoreContact(data, id, body);
      default: return fail(404, "not_found");
    }
  }

  async function handle({ method, path, parts, query, body }, data) {
    const [section, id] = parts;
    switch (`${method} ${path}`) {
      case "GET /me":
        return {
          email: site.email, admin: true, photo_max_bytes: PHOTO_MAX_BYTES, dav_url: "https://dav.example.com",
          demo: true, contacts_max: CONTACTS_MAX, mail: false, settings: data.settings,
        };
      case "GET /settings": return data.settings;
      case "PUT /settings": return saveSettings(data, body);
      case "GET /version":
        return {
          version: site.version, repository: site.repository, url: `https://github.com/${site.repository}/releases`,
          latest: site.version, newer: [], checked_at: now(), error: null,
        };
      case "GET /admin/users": return { items: users(data) };
      case "GET /contacts": return { items: Object.values(data.cards).map(publicContact), next_cursor: null };
      case "POST /contacts": return [201, publicContact(createContact(data, body))];
      case "POST /merge": return mergeContacts(data, body);
      case "GET /duplicates/ignored": return { items: data.ignored };
      case "PUT /duplicates/ignored": return ignoreDuplicates(data, body);
      case "GET /groups": return { items: data.groups.map((group) => publicGroup(data, group)).sort((a, b) => compare(fold(a.name), fold(b.name))) };
      case "POST /groups": return [201, publicGroup(data, storeGroup(data, groupName(body.name), memberUids(data, body.members || [])))];
      case "GET /google":
      case "GET /icloud": return syncState(data, section);
      case "POST /google/sync":
      case "POST /icloud/sync": return [202, { started: true, demo: true }];
      case "GET /notifications": return { ...data.notify, mail: false };
      case "PUT /notifications": return saveNotifications(data, body);
      case "GET /sync-log": return { items: data.log, next_cursor: null };
      case "GET /app-passwords": return { items: [...data.devices].sort((a, b) => compare(a.created, b.created)) };
      case "POST /app-passwords": {
        const { device, password } = createAppPassword(data, body.name);
        return [201, { ...device, password }];
      }
      case "GET /drafts": return { items: Object.values(data.drafts).sort((a, b) => compare(a.modified, b.modified)) };
      case "GET /deleted": return { items: Object.values(data.trash).sort((a, b) => compare(b.at, a.at)) };
      case "GET /search": return { items: search(data, query.get("q")) };
      case "POST /photos": return presignPhoto(body);
      case "POST /upload":
        await files.put(body.get("key"), body.get("file"));
        return {};
      case "POST /import": return importCards(data, body);
      case "POST /export": return exportCards(data, body);
      case "GET /backup": return backup(data);
      case "POST /backup": return startBackup(data);
      default:
    }
    if (["admin", "google", "icloud", "notifications"].includes(section)) return refuse();
    if (section === "contacts") return contactRoute(method, parts.slice(1), data, query, body);
    if (parts.length === 2) {
      switch (`${method} ${section}`) {
        case "PUT groups": return updateGroup(data, id, body);
        case "DELETE groups": return deleteGroup(data, id, query.get("etag"));
        case "DELETE app-passwords": return revokeAppPassword(data, id);
        case "PUT drafts": return putDraft(data, id, body);
        case "DELETE drafts":
          delete data.drafts[id];
          return { deleted: id };
        case "DELETE deleted": return purgeContact(data, id);
        default:
      }
    }
    return fail(404, "not_found");
  }

  files.showUnder("photos/");
  serve({ seed, handle });
})();
