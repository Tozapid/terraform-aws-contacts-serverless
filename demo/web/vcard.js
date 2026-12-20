// vCard to contact and back for the static demo: lambda/vcard.py in the
// browser. Reads vCard 2.1, 3.0 and 4.0 as Apple and Google write them and
// writes 3.0.
(function () {
  "use strict";

  const APPLE_LABELS = {
    home: "home", work: "work", other: "other", mobile: "mobile",
    main: "main", homefax: "home_fax", workfax: "work_fax", otherfax: "other_fax",
    pager: "pager", iphone: "iphone", homepage: "homepage", school: "school",
    anniversary: "anniversary", mother: "mother", father: "father", parent: "parent",
    brother: "brother", sister: "sister", child: "child", friend: "friend",
    spouse: "spouse", partner: "partner", assistant: "assistant", manager: "manager",
    applewatch: "apple_watch", icloud: "icloud", blog: "blog", profile: "profile",
    son: "son", daughter: "daughter", husband: "husband", wife: "wife",
  };
  const LABEL_TO_APPLE = { home_fax: "HomeFAX", work_fax: "WorkFAX", other_fax: "OtherFAX", homepage: "HomePage", apple_watch: "AppleWatch" };
  const TEL_TYPES = { home: "HOME", work: "WORK", mobile: "CELL", main: "MAIN", pager: "PAGER", iphone: "IPHONE", other: "OTHER" };
  const FAX_TYPES = { home_fax: "HOME", work_fax: "WORK", other_fax: "OTHER" };
  const PLAIN_TYPES = { home: "HOME", work: "WORK", other: "OTHER" };
  const IGNORED_TYPES = ["pref", "voice", "internet", "x400", "msg", "bbs", "modem", "video", "dom", "intl", "postal", "parcel", "text"];
  const IM_PROPERTIES = {
    "X-AIM": "AIM", "X-ICQ": "ICQ", "X-JABBER": "Jabber", "X-MSN": "MSN", "X-YAHOO": "Yahoo",
    "X-SKYPE": "Skype", "X-SKYPE-USERNAME": "Skype", "X-GOOGLE-TALK": "Google Talk", "X-GTALK": "Google Talk",
    "X-QQ": "QQ", "X-GADUGADU": "Gadu-Gadu", "X-SIP": "SIP", "X-GOOGLE-SIP": "SIP",
  };
  const IM_SCHEMES = {
    aim: "AIM", icq: "ICQ", xmpp: "Jabber", msnim: "MSN", ymsgr: "Yahoo", skype: "Skype",
    gtalk: "Google Talk", "x-apple": "", qq: "QQ", facebook: "Facebook", tg: "Telegram",
    telegram: "Telegram", whatsapp: "WhatsApp", sip: "SIP", signal: "Signal",
  };
  const SCHEME_OF = { aim: "aim", icq: "icq", jabber: "xmpp", msn: "msnim", yahoo: "ymsgr", skype: "skype", "google talk": "xmpp", facebook: "xmpp" };
  const SERVICES = {
    twitter: "Twitter", x: "X", facebook: "Facebook", linkedin: "LinkedIn", flickr: "Flickr",
    myspace: "Myspace", sinaweibo: "Sina Weibo", tencentweibo: "Tencent Weibo", yelp: "Yelp",
    instagram: "Instagram", telegram: "Telegram", whatsapp: "WhatsApp", github: "GitHub",
    skype: "Skype", aim: "AIM", icq: "ICQ", jabber: "Jabber", msn: "MSN", yahoo: "Yahoo",
    gtalk: "Google Talk", googletalk: "Google Talk", qq: "QQ", gadugadu: "Gadu-Gadu",
    vk: "VK", vkontakte: "VK", signal: "Signal", threads: "Threads", mastodon: "Mastodon",
  };
  const SOCIAL_URLS = {
    twitter: "https://twitter.com/", x: "https://x.com/", facebook: "https://www.facebook.com/",
    linkedin: "https://www.linkedin.com/in/", instagram: "https://www.instagram.com/",
    telegram: "https://t.me/", github: "https://github.com/", flickr: "https://www.flickr.com/photos/", vk: "https://vk.com/",
  };
  const PHONETIC = {
    "X-PHONETIC-FIRST-NAME": "phonetic_first", "X-PHONETIC-MIDDLE-NAME": "phonetic_middle", "X-PHONETIC-LAST-NAME": "phonetic_last",
    "X-PHONETIC-ORG": "phonetic_company", "X-MAIDENNAME": "maiden", "X-FILE-AS": "file_as", "SORT-STRING": "file_as", "X-PRONOUNS": "pronouns", TITLE: "title",
  };
  // Apple writes a birthday without a year with this one.
  const NO_YEAR = "1604";
  // Dates kept out of the calendars go out with a label of their own.
  const HIDDEN_BIRTHDAY = "Birthday (not in calendar)";
  const HIDDEN_DATE = /^([\s\S]+?) \(not in calendar\)(?: - managed by [\s\S]*)?$/i;
  const DATE_TITLES = { anniversary: "Anniversary", other: "Other" };

  // Reading ----------------------------------------------------------------------

  function unfold(text) {
    const lines = [];
    text.replace(/\r\n?/g, "\n").split("\n").forEach((line) => {
      const last = lines.length - 1;
      if (/^[ \t]/.test(line) && lines.length) lines[last] += line.slice(1);
      // A soft line break of quoted-printable (vCard 2.1).
      else if (lines.length && lines[last].endsWith("=") && lines[last].split(":")[0].toUpperCase().includes("QUOTED-PRINTABLE")) lines[last] = lines[last].slice(0, -1) + line;
      else lines.push(line);
    });
    return lines;
  }

  // Parts of a text between separators that are not in quotes.
  function splitQuoted(text, separator, limit = Infinity) {
    const parts = [""];
    let quoted = false;
    [...text].forEach((char) => {
      if (char === '"') quoted = !quoted;
      if (char === separator && !quoted && parts.length < limit) parts.push("");
      else parts[parts.length - 1] += char;
    });
    return parts;
  }

  function quotedPrintable(value, charset) {
    const bytes = [];
    for (let index = 0; index < value.length; index += 1) {
      const code = value[index] === "=" && /^[0-9a-f]{2}$/i.test(value.slice(index + 1, index + 3)) ? value.slice(index + 1, index + 3) : "";
      if (code) {
        bytes.push(parseInt(code, 16));
        index += 2;
      } else {
        bytes.push(...new TextEncoder().encode(value[index]));
      }
    }
    try {
      return new TextDecoder(charset).decode(new Uint8Array(bytes));
    } catch (error) {
      return new TextDecoder().decode(new Uint8Array(bytes));
    }
  }

  function parseLine(line) {
    const [head, ...rest] = splitQuoted(line, ":", 2);
    if (!rest.length) return null;
    let [value] = rest;
    const [first, ...parameters] = splitQuoted(head, ";");
    const dot = first.lastIndexOf(".");
    const params = {};
    parameters.forEach((part) => {
      const at = part.indexOf("=");
      // vCard 2.1: TEL;HOME;VOICE:...
      const key = at < 0 ? "TYPE" : part.slice(0, at).trim().toUpperCase();
      const values = (at < 0 ? part : part.slice(at + 1)).split(",").map((one) => one.trim().replace(/^"+|"+$/g, "")).filter(Boolean);
      params[key] = [...(params[key] || []), ...values];
    });
    if ((params.ENCODING || []).some((one) => one.toUpperCase() === "QUOTED-PRINTABLE")) value = quotedPrintable(value, (params.CHARSET || ["utf-8"])[0]);
    return { group: dot < 0 ? "" : first.slice(0, dot).toLowerCase(), name: first.slice(dot + 1).trim().toUpperCase(), params, value };
  }

  function splitCards(text) {
    const cards = [];
    let current = null;
    unfold(text).forEach((line) => {
      const property = line.trim() ? parseLine(line) : null;
      if (!property) return;
      const card = property.value.trim().toUpperCase() === "VCARD";
      if (property.name === "BEGIN" && card) {
        current = [];
      } else if (property.name === "END" && card) {
        if (current) cards.push(current);
        current = null;
      } else if (current) {
        current.push(property);
      }
    });
    return cards;
  }

  const unescape = (value) => value.replace(/\\([\s\S])/g, (match, char) => (char === "n" || char === "N" ? "\n" : char));
  const clean = (value) => unescape(value).trim();
  // A structured (";") or a list (",") value, split where the sign is not escaped.
  const split = (value, sign) => (value.match(new RegExp(`(?:\\\\[\\s\\S]|[^${sign}\\\\])*(?:${sign}|$)`, "g")) || [""])
    .slice(0, -1).concat(value.endsWith(sign) || !value ? [""] : [])
    .map((part) => clean(part.endsWith(sign) && !part.endsWith(`\\${sign}`) ? part.slice(0, -1) : part));
  const components = (value) => split(value, ";");
  const listValues = (value) => split(value, ",").filter(Boolean);

  function labelText(value) {
    const label = clean(value);
    const match = label.match(/^_\$!<(.+?)>!\$_$/);
    return match ? APPLE_LABELS[match[1].replace(/ /g, "").toLowerCase()] || match[1].toLowerCase() : label;
  }

  function typeLabel(given, kind) {
    const types = (given || []).map((type) => type.toLowerCase()).filter((type) => !IGNORED_TYPES.includes(type));
    if (kind === "tel") {
      if (types.includes("fax")) return types.includes("home") ? "home_fax" : types.includes("work") ? "work_fax" : "other_fax";
      const known = { iphone: "iphone", cell: "mobile", mobile: "mobile", main: "main", pager: "pager", work: "work", home: "home", other: "other" };
      return known[Object.keys(known).find((name) => types.includes(name))] || (types.length ? "other" : "mobile");
    }
    return ["home", "work", "school", "other", "icloud", "homepage", "blog", "profile"].find((name) => types.includes(name)) || types[0] || "other";
  }

  function parseDate(value) {
    const match = value.trim().match(/^(\d{4}|--)-?(\d{2})-?(\d{2})/);
    if (!match || Number(match[2]) < 1 || Number(match[2]) > 12 || Number(match[3]) < 1 || Number(match[3]) > 31) return "";
    return match[1] === "--" || match[1] === NO_YEAR ? `--${match[2]}-${match[3]}` : `${match[1]}-${match[2]}-${match[3]}`;
  }

  const serviceName = (value) => SERVICES[value.trim().replace(/[ -]/g, "").toLowerCase()] || value.trim();

  function hiddenDateOf(label) {
    const match = label.trim().match(HIDDEN_DATE);
    if (!match) return null;
    const title = match[1].trim();
    return Object.keys(DATE_TITLES).find((key) => DATE_TITLES[key].toLowerCase() === title.toLowerCase()) || title;
  }

  function photoType(bytes) {
    const starts = (...codes) => codes.every((code, index) => bytes[index] === code);
    if (starts(0xff, 0xd8, 0xff)) return "image/jpeg";
    if (starts(0x89, 0x50, 0x4e, 0x47)) return "image/png";
    if (starts(0x47, 0x49, 0x46, 0x38)) return "image/gif";
    if (starts(0x52, 0x49, 0x46, 0x46) && String.fromCharCode(...bytes.slice(8, 12)) === "WEBP") return "image/webp";
    return "";
  }

  function readPhoto(value) {
    if (/^https?:\/\//i.test(value.trim())) return null;
    try {
      const data = value.trim().replace(/^data:[^,]*,/, "").replace(/\s+/g, "");
      const bytes = Uint8Array.from(atob(data), (char) => char.charCodeAt(0));
      const type = photoType(bytes);
      return type ? new Blob([bytes], { type }) : null;
    } catch (error) {
      return null;
    }
  }

  // A contact and the photo of the card, a Blob or null.
  function cardToContact(properties) {
    const contact = { phones: [], emails: [], urls: [], addresses: [], dates: [], related: [], social: [], im: [], custom: [], categories: [] };
    const labels = {};
    const countries = {};
    let photo = null;
    let fullName = "";
    properties.forEach(({ group, name, value }) => {
      if (group && name === "X-ABLABEL") labels[group] = labelText(value);
      if (group && name === "X-ABADR") countries[group] = clean(value).toLowerCase();
    });
    properties.forEach(({ group, name, params, value }) => {
      const label = (kind) => labels[group] || typeLabel(params.TYPE, kind);
      const text = clean(value);
      const add = (list, entry) => { if (entry.value) contact[list].push(entry); };
      if (PHONETIC[name]) {
        contact[PHONETIC[name]] = text;
        return;
      }
      if (IM_PROPERTIES[name]) {
        add("im", { service: IM_PROPERTIES[name], label: label("im"), value: text });
        return;
      }
      switch (name) {
        case "N": {
          const [last = "", first = "", middle = "", prefix = "", suffix = ""] = components(value);
          Object.assign(contact, { last, first, middle, prefix, suffix });
          break;
        }
        case "FN": fullName = text; break;
        case "NICKNAME": contact.nickname = listValues(value).join(", "); break;
        case "ORG": {
          const [company = "", ...departments] = components(value);
          Object.assign(contact, { company, department: departments.filter(Boolean).join("; ") });
          break;
        }
        case "ROLE": contact.title = contact.title || text; break;
        case "TEL": add("phones", { label: label("tel"), value: text.replace(/^tel:/i, "") }); break;
        case "EMAIL": add("emails", { label: label("email"), value: text.replace(/^mailto:/i, "") }); break;
        case "URL": add("urls", { label: label("url"), value: text }); break;
        case "ADR": {
          const [po_box = "", extended = "", street = "", city = "", region = "", postal_code = "", country = ""] = components(value);
          const address = { po_box, extended, street, city, region, postal_code, country };
          if (Object.values(address).some(Boolean)) contact.addresses.push({ label: label("adr"), ...address, country_code: countries[group] || "" });
          break;
        }
        case "BDAY": contact.birthday = parseDate(value); break;
        case "ANNIVERSARY":
        case "X-ANNIVERSARY": add("dates", { label: "anniversary", value: parseDate(value) }); break;
        case "X-ABDATE": {
          const date = parseDate(value);
          const title = labels[group] || "other";
          const hidden = hiddenDateOf(title);
          if (date && title.toLowerCase().startsWith(HIDDEN_BIRTHDAY.toLowerCase()) && !contact.hidden_birthday) contact.hidden_birthday = date;
          else if (hidden !== null) add("dates", { label: hidden, value: date, hidden: true });
          else add("dates", { label: title, value: date });
          break;
        }
        case "X-ABRELATEDNAMES":
        case "RELATED": add("related", { label: label("related"), value: text }); break;
        case "X-SPOUSE":
        case "X-ASSISTANT":
        case "X-MANAGER": add("related", { label: name.slice(2).toLowerCase(), value: text }); break;
        case "X-SOCIALPROFILE": {
          const service = serviceName(((params.TYPE || params["X-SERVICE-TYPE"] || [""])[0]).replace(/^x-/i, ""));
          const user = (params["X-USER"] || [""])[0];
          if (text || user) contact.social.push({ service, user, url: text });
          break;
        }
        case "IMPP": {
          const colon = text.indexOf(":");
          const scheme = text.slice(0, Math.max(colon, 0));
          const service = (params["X-SERVICE-TYPE"] || [""])[0] || (IM_SCHEMES[scheme.toLowerCase()] ?? scheme);
          add("im", { service: serviceName(service), label: label("im"), value: text.slice(colon + 1) });
          break;
        }
        case "NOTE": contact.notes = [contact.notes, text].filter(Boolean).join("\n\n"); break;
        case "CATEGORIES":
          listValues(value).forEach((item) => {
            if (item === "starred") contact.starred = true;
            else if (item.toLowerCase() !== "mycontacts" && !contact.categories.includes(item)) contact.categories.push(item);
          });
          break;
        case "UID": contact.uid = text.slice(0, 200); break;
        case "X-ABUID": contact.uid = contact.uid || text.slice(0, 200); break;
        case "PHOTO": photo = photo || readPhoto(value); break;
        case "X-CUSTOM": add("custom", { label: labels[group] || "other", value: text }); break;
        default:
      }
    });
    if (!["first", "last", "middle", "company", "nickname"].some((key) => contact[key]) && fullName) {
      const space = fullName.indexOf(" ");
      contact.first = space < 0 ? fullName : fullName.slice(0, space);
      if (space > 0) contact.last = fullName.slice(space + 1);
    }
    return { contact, photo };
  }

  const isGroup = (properties) => properties.some(({ name, value }) => ["X-ADDRESSBOOKSERVER-KIND", "KIND"].includes(name) && value.trim().toLowerCase() === "group");

  function cardToGroup(properties) {
    const group = { name: "", uid: "", members: [] };
    properties.forEach(({ name, value }) => {
      if (name === "FN") group.name = clean(value);
      else if (name === "N" && !group.name) [group.name] = components(value);
      else if (name === "UID") group.uid = clean(value).slice(0, 200);
      else if (name === "X-ADDRESSBOOKSERVER-MEMBER" || name === "MEMBER") group.members.push(clean(value).replace(/^urn:(uuid|uid):/i, "").slice(0, 200));
    });
    group.members = [...new Set(group.members.filter(Boolean))];
    return group;
  }

  // Writing ------------------------------------------------------------------------

  const escapeText = (value) => String(value || "").replace(/\\/g, "\\\\").replace(/\n/g, "\\n");
  const escape = (value) => String(value || "").replace(/[\\;,]/g, "\\$&").replace(/\n/g, "\\n");
  // A parameter has no escapes, the backslash is plain text: only quotes are swapped.
  const escapeParam = (value) => {
    const text = value.split('"').join("'");
    return /[;:,]/.test(text) ? `"${text}"` : text;
  };

  // Lines of at most 75 octets, not splitting a character.
  function fold(line) {
    const encoder = new TextEncoder();
    const pieces = [""];
    let size = 0;
    for (const char of line) {
      const width = encoder.encode(char).length;
      if (size + width > (pieces.length > 1 ? 74 : 75)) {
        pieces.push("");
        size = 0;
      }
      pieces[pieces.length - 1] += char;
      size += width;
    }
    return pieces.join("\r\n ");
  }

  const appleLabel = (label) => (Object.values(APPLE_LABELS).includes(label)
    ? `_$!<${LABEL_TO_APPLE[label] || label[0].toUpperCase() + label.slice(1)}>!$_` : escapeText(label));

  const displayName = (contact) => ["prefix", "first", "middle", "last", "suffix"].map((key) => contact[key]).filter(Boolean).join(" ")
    || contact.company || contact.nickname || "";

  async function contactToCard(contact, photo, categories, domain) {
    const lines = ["BEGIN:VCARD", "VERSION:3.0", `PRODID:-//${domain}//EN`];
    const managed = `managed by ${domain}, do not edit`;
    const omitYear = (date) => (date.startsWith("--") ? NO_YEAR + date.slice(1) : date);
    let item = 0;
    const grouped = (property, value, label) => {
      item += 1;
      lines.push(`item${item}.${property}:${value}`, `item${item}.X-ABLabel:${appleLabel(label || "other")}`);
    };
    // A label that a TYPE carries, or one of Apple's X-ABLabel.
    const typed = (property, types, value, label, more = "") => {
      if (types[label]) lines.push(`${property};type=${types[label]}${more}:${value}`);
      else grouped(property, value, label);
    };
    const each = (key, write) => (contact[key] || []).forEach(write);

    lines.push(`N:${["last", "first", "middle", "prefix", "suffix"].map((key) => escape(contact[key])).join(";")}`, `FN:${escapeText(displayName(contact))}`);
    [["nickname", "NICKNAME"], ["phonetic_first", "X-PHONETIC-FIRST-NAME"], ["phonetic_middle", "X-PHONETIC-MIDDLE-NAME"],
      ["phonetic_last", "X-PHONETIC-LAST-NAME"], ["maiden", "X-MAIDENNAME"], ["phonetic_company", "X-PHONETIC-ORG"],
      ["file_as", "X-FILE-AS"], ["pronouns", "X-PRONOUNS"], ["title", "TITLE"],
    ].forEach(([key, property]) => { if (contact[key]) lines.push(`${property}:${escapeText(contact[key])}`); });
    if (contact.company || contact.department) lines.push(`ORG:${escape(contact.company)};${escape(contact.department)}`);
    if (contact.company && !contact.first && !contact.last && !contact.middle) lines.push("X-ABShowAs:COMPANY");
    each("phones", ({ label, value }) => {
      if (FAX_TYPES[label]) lines.push(`TEL;type=${FAX_TYPES[label]};type=FAX:${escapeText(value)}`);
      else typed("TEL", TEL_TYPES, escapeText(value), label, ";type=VOICE");
    });
    each("emails", ({ label, value }) => typed("EMAIL;type=INTERNET", PLAIN_TYPES, escapeText(value), label));
    each("addresses", (entry) => {
      const value = ["po_box", "extended", "street", "city", "region", "postal_code", "country"].map((key) => escape(entry[key])).join(";");
      if (PLAIN_TYPES[entry.label]) {
        item += 1;
        lines.push(`item${item}.ADR;type=${PLAIN_TYPES[entry.label]}:${value}`);
      } else {
        grouped("ADR", value, entry.label);
      }
      if (entry.country_code) lines.push(`item${item}.X-ABADR:${escapeText(entry.country_code)}`);
    });
    each("urls", ({ label, value }) => typed("URL", PLAIN_TYPES, escapeText(value), label));
    if (contact.birthday) lines.push(contact.birthday.startsWith("--") ? `BDAY;X-APPLE-OMIT-YEAR=${NO_YEAR}:${omitYear(contact.birthday)}` : `BDAY;VALUE=date:${contact.birthday}`);
    if (contact.hidden_birthday) grouped("X-ABDATE", omitYear(contact.hidden_birthday), `${HIDDEN_BIRTHDAY} - ${managed}`);
    each("dates", ({ label, value, hidden }) => grouped("X-ABDATE", omitYear(value), hidden ? `${DATE_TITLES[label] || label} (not in calendar) - ${managed}` : label));
    each("related", ({ label, value }) => grouped("X-ABRELATEDNAMES", escapeText(value), label));
    each("social", ({ service = "other", user = "", url = "" }) => {
      const kind = serviceName(service.toLowerCase()) === service ? service.replace(/ /g, "").toLowerCase() : service;
      const base = SOCIAL_URLS[service.toLowerCase()];
      lines.push(`X-SOCIALPROFILE;type=${escapeParam(kind)}${user ? `;x-user=${escapeParam(user)}` : ""}:${escapeText(url || (base && user ? base + user : user))}`);
    });
    each("im", ({ service = "", label, value }) => typed(service ? `IMPP;X-SERVICE-TYPE=${escapeParam(service)}` : "IMPP", PLAIN_TYPES, `${SCHEME_OF[service.toLowerCase()] || "x-apple"}:${escapeText(value)}`, label));
    each("custom", ({ label, value }) => grouped("X-CUSTOM", escapeText(value), label));
    if (contact.notes) lines.push(`NOTE:${escapeText(contact.notes)}`);
    const names = [...categories, ...(contact.starred ? ["starred"] : [])];
    if (names.length) lines.push(`CATEGORIES:${names.map(escape).join(",")}`);
    if (contact.uid) lines.push(`UID:${escapeText(contact.uid)}`);
    if (photo) {
      const bytes = new Uint8Array(await photo.arrayBuffer());
      let binary = "";
      for (let start = 0; start < bytes.length; start += 32768) binary += String.fromCharCode(...bytes.subarray(start, start + 32768));
      lines.push(`PHOTO;ENCODING=b;TYPE=${(photo.type.split("/")[1] || "jpeg").toUpperCase()}:${btoa(binary)}`);
    }
    lines.push("END:VCARD");
    return `${lines.map(fold).join("\r\n")}\r\n`;
  }

  window.VCard = { splitCards, cardToContact, isGroup, cardToGroup, contactToCard, displayName };
})();
