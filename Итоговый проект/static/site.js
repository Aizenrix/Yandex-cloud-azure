"use strict";

const $ = id => document.getElementById(id);
const roleNames = { manager: "Менеджер", warehouse: "Кладовщик", buyer: "Закупщик",
  accountant: "Бухгалтер", director: "Руководитель", admin: "Администратор", assistant: "Помощник" };
const sections = { manager: ["products", "customers", "orders"], warehouse: ["products", "orders", "supplies"],
  buyer: ["products", "suppliers", "supplies", "imports"], accountant: ["orders", "payments", "documents"],
  director: ["reports", "orders", "payments", "products"], admin: ["system", "audit"], assistant: ["products"] };
const titles = { products: "Товары", customers: "Клиенты", orders: "Заказы", suppliers: "Поставщики",
  supplies: "Поставки", payments: "Платежи", reports: "Отчёты", documents: "Документы",
  imports: "Импорт", audit: "Журнал", system: "Состояние системы" };
const statuses = { reserved: "В резерве", paid: "Оплачен", issued: "Выдан", cancelled: "Отменён",
  expected: "Ожидается", received: "Принята", confirmed: "Подтверждён" };
const money = amount => new Intl.NumberFormat("ru-RU", { style: "currency", currency: "RUB" }).format(amount / 100);
const date = value => new Date(value).toLocaleString("ru-RU");
const text = (tag, value) => Object.assign(document.createElement(tag), { textContent: value ?? "" });
let user;
let selected;
let generation = 0;

async function api(path, body) {
  const request = body === undefined ? {} : { method: "POST",
    headers: { "Content-Type": "application/json", "X-TechnoDom-Request": "1" }, body: JSON.stringify(body) };
  const response = await fetch("/api/" + path, request);
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Проверь данные формы");
  return data;
}

function notice(message = "", error = false) {
  const output = $("message");
  output.textContent = message;
  output.hidden = !message;
  output.classList.toggle("error", error);
}

function button(label, handle) {
  const element = text("button", label);
  element.type = "button";
  element.onclick = handle;
  return element;
}

function table(headers, rows) {
  if (!rows.length) return text("p", "Записей пока нет.");
  const wrap = document.createElement("div");
  wrap.className = "table-wrap";
  const table = document.createElement("table");
  const heading = table.createTHead().insertRow();
  headers.forEach(label => heading.append(text("th", label)));
  const body = table.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    for (const value of row) {
      const cell = tr.insertCell();
      if (value instanceof Node) cell.append(value);
      else cell.textContent = value ?? "—";
    }
  }
  wrap.append(table);
  return wrap;
}

function field(name, label, options = {}) {
  const element = text("label", label);
  const input = document.createElement(options.choices ? "select" : options.type === "textarea" ? "textarea" : "input");
  input.name = name;
  input.required = options.required !== false;
  if (options.choices) {
    if (!options.choices.length) input.setCustomValidity("Сначала добавь запись в справочник");
    for (const [value, caption] of options.choices) {
      const option = text("option", caption);
      option.value = value;
      input.append(option);
    }
  } else {
    if (input.tagName === "INPUT") input.type = options.type || "text";
    for (const key of ["min", "step", "value", "accept", "placeholder"]) {
      if (key in options) input[key] = options[key];
    }
  }
  element.append(input);
  return element;
}

function withForm(view, title, submitLabel, fields, onSubmit) {
  const panel = document.createElement("section");
  panel.className = "panel";
  const form = document.createElement("form");
  const submit = text("button", submitLabel);
  form.append(...fields, submit);
  form.onsubmit = async event => {
    event.preventDefault();
    submit.disabled = true;
    try {
      await onSubmit(new FormData(form));
      notice("Сохранено.");
      await render(selected, { keepNotice: true });
    } catch (error) {
      notice(error.message, true);
    } finally {
      submit.disabled = false;
    }
  };
  panel.append(text("h2", title), form);
  view.append(panel);
  return form;
}

const choices = (records, label = "name") => records.map(item => [item.id, item[label]]);
const productChoices = records => records.map(p => [p.id, p.name + " · доступно " + (p.stock - p.reserved)]);

function search(view, label, update) {
  const box = document.createElement("input");
  box.type = "search";
  box.setAttribute("aria-label", label);
  box.placeholder = label;
  let call = 0;
  box.oninput = async () => {
    const index = ++call;
    try {
      const result = await update(box.value);
      if (index === call && box.isConnected) view.replaceChildren(box, result);
    } catch (error) {
      if (index === call) notice(error.message, true);
    }
  };
  view.append(box);
}

async function action(path, source) {
  source.disabled = true;
  try {
    await api(path, {});
    notice("Сохранено.");
    await render(selected, { keepNotice: true });
  } catch (error) {
    notice(error.message, true);
  } finally {
    source.disabled = false;
  }
}

const screens = {
  async products(view) {
    const listing = document.createElement("div");
    const result = async q => table(["Товар", "Цена", "На складе", "В резерве", "Доступно"],
      (await api("products?q=" + encodeURIComponent(q))).map(p => [p.name, money(p.price), p.stock, p.reserved, p.stock - p.reserved]));
    search(listing, "Поиск по названию товара", result);
    listing.append(await result(""));
    view.append(listing);
    if (user.role === "buyer") {
      const suppliers = await api("suppliers");
      withForm(view, "Добавить товар", "Добавить", [
        field("name", "Название"), field("supplier_id", "Поставщик", { choices: choices(suppliers) }),
        field("price", "Цена, ₽", { type: "number", min: ".01", step: ".01" }),
      ], data => api("products", { ...Object.fromEntries(data), price: Math.round(Number(data.get("price")) * 100) }));
    }
  },
  async customers(view) {
    const listing = document.createElement("div");
    const result = async q => table(["Клиент", "Телефон", "Email"],
      (await api("customers?q=" + encodeURIComponent(q))).map(c => [c.name, c.phone, c.email]));
    search(listing, "Поиск по имени, телефону или email", result);
    listing.append(await result(""));
    view.append(listing);
    withForm(view, "Добавить клиента", "Добавить", [field("name", "Имя"), field("phone", "Телефон", { required: false }),
      field("email", "Email", { type: "email", required: false })], data => api("customers", Object.fromEntries(data)));
  },
  async orders(view) {
    const orders = await api("orders");
    const mayAct = { manager: ["reserved", "cancel", "Снять резерв"], accountant: ["reserved", "pay", "Подтвердить оплату"],
      warehouse: ["paid", "issue", "Выдать"] }[user.role];
    if (!orders.length) view.append(text("p", "Заказов пока нет."));
    for (const order of orders) {
      const card = document.createElement("article");
      card.append(text("h2", order.customer + " · " + statuses[order.status]));
      card.append(text("small", date(order.at) + " · " + order.id.slice(0, 8)));
      card.append(text("p", order.items.map(item => item.name + " × " + item.quantity).join(", ")));
      if (order.total !== undefined) card.append(text("p", money(order.total)));
      if (mayAct && mayAct[0] === order.status) card.append(button(mayAct[2],
        event => action("orders/" + order.id + "/" + mayAct[1], event.currentTarget)));
      view.append(card);
    }
    if (user.role !== "manager") return;
    const [customers, products] = await Promise.all([api("customers"), api("products")]);
    const lines = document.createElement("div");
    const appendLine = () => {
      const row = document.createElement("div");
      row.className = "row";
      row.append(field("product_id", "Товар", { choices: productChoices(products) }),
        field("quantity", "Штук", { type: "number", min: "1", value: "1" }),
        button("Убрать", () => { if (lines.childElementCount > 1) row.remove(); }));
      lines.append(row);
    };
    appendLine();
    withForm(view, "Создать заказ", "Зарезервировать", [
      field("customer_id", "Клиент", { choices: choices(customers) }), lines, button("Добавить позицию", appendLine),
    ], data => api("orders", { customer_id: data.get("customer_id"),
      items: data.getAll("product_id").map((product_id, i) => ({ product_id, quantity: Number(data.getAll("quantity")[i]) })) }));
  },
  async suppliers(view) {
    view.append(table(["Поставщик", "Контакты"], (await api("suppliers")).map(s => [s.name, s.contact])));
    withForm(view, "Добавить поставщика", "Добавить", [field("name", "Название"), field("contact", "Контакты", { required: false })],
      data => api("suppliers", Object.fromEntries(data)));
  },
  async supplies(view) {
    const [suppliers, products, supplies] = await Promise.all([api("suppliers"), api("products"), api("supplies")]);
    const name = (items, key) => items.find(i => i.id === key)?.name;
    view.append(table(["Поставщик", "Товар", "Штук", "Статус", "Действие"],
      supplies.map(s => [name(suppliers, s.supplier_id), name(products, s.product_id), s.quantity, statuses[s.status],
        user.role === "warehouse" && s.status === "expected" ? button("Принять", event => action("supplies/" + s.id + "/receive", event.currentTarget)) : "—"])));
    if (user.role === "buyer") {
      withForm(view, "Оформить поставку", "Оформить", [
        field("product_id", "Товар", { choices: products.map(p => [p.id, p.name + " · " + name(suppliers, p.supplier_id)]) }),
        field("quantity", "Штук", { type: "number", min: "1", value: "1" }),
      ], data => api("supplies", { product_id: data.get("product_id"), quantity: Number(data.get("quantity")),
        supplier_id: products.find(p => p.id === data.get("product_id")).supplier_id }));
    }
  },
  async payments(view) {
    view.append(table(["Заказ", "Сумма", "Время", "Статус"], (await api("payments")).map(p =>
      [p.order_id.slice(0, 8), money(p.amount), date(p.at), statuses[p.status]])));
  },
  async reports(view) {
    const report = await api("reports");
    view.append(table(["Подтверждено платежами", "Заказов", "Выдано"],
      [[money(report.revenue), report.orders, report.issued]]), text("h2", "Низкий доступный остаток"));
    view.append(table(["Товар", "Доступно"], report.low_stock.map(p => [p.name, p.stock - p.reserved])));
  },
  async documents(view) {
    const [docs, orders] = await Promise.all([api("documents"), api("orders")]);
    view.append(table(["Файл", "Версия", "Заказ", "Автор"], docs.map(d => {
      const link = text("a", d.name);
      link.href = "/api/documents/" + d.id;
      return [link, d.version, d.order_id.slice(0, 8), d.author];
    })));
    withForm(view, "Загрузить документ", "Загрузить", [
      field("order_id", "Заказ", { choices: orders.map(o => [o.id, o.customer + " · " + o.id.slice(0, 8)]) }),
      field("file", "Файл, до 1 МБ", { type: "file" }),
    ], async data => {
      const file = data.get("file");
      if (!file.size || file.size > 1048576) throw new Error("Выберите непустой файл до 1 МБ");
      const content = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(",")[1]);
        reader.onerror = () => reject(new Error("Файл не удалось прочитать"));
        reader.readAsDataURL(file);
      });
      return api("documents", { order_id: data.get("order_id"), name: file.name, content });
    });
  },
  async imports(view) {
    const suppliers = await api("suppliers");
    withForm(view, "Импорт каталога из JSON", "Импортировать", [
      field("key", "Ключ операции"),
      field("supplier", "Поставщик по умолчанию", { choices: choices(suppliers) }),
      field("file", "JSON-массив товаров с полями name и price (цена в копейках)", { type: "file", accept: ".json,application/json" }),
    ], async data => {
      const file = data.get("file");
      if (file.size > 128000) throw new Error("Файл каталога должен быть не больше 128 КБ");
      let products;
      try { products = JSON.parse(await file.text()); } catch { throw new Error("Ожидался JSON-файл"); }
      if (!Array.isArray(products)) throw new Error("Ожидался массив товаров");
      return api("imports", { key: data.get("key"), products: products.map(product =>
        ({ ...product, supplier_id: product.supplier_id || data.get("supplier") })) });
    });
  },
  async audit(view) {
    view.append(table(["Время", "Пользователь", "Действие", "Объект"],
      (await api("audit")).map(a => [date(a.at), a.user, a.action, a.object])));
  },
  async system(view) {
    const state = await api("system");
    view.append(table(["Хранилище", "Доступность", "Заполнение диска", "Проверено"],
      [[state.storage, state.health === "ok" ? "Доступно" : state.health, state.disk_percent + "%", date(state.at)]]));
    if (state.disk_percent > 85) view.append(text("p", "Диск заполнен более чем на 85%."));
  },
};

async function render(section, { keepNotice = false } = {}) {
  selected = section;
  const index = ++generation;
  if (!keepNotice) notice();
  const view = $("view");
  view.replaceChildren(text("h1", titles[section]), text("p", "Загрузка…"));
  for (const item of $("navigation").children) item.setAttribute("aria-current", item.dataset.section === section ? "page" : "false");
  const draft = document.createElement("div");
  try {
    await screens[section](draft);
    if (index === generation) view.replaceChildren(text("h1", titles[section]), draft);
  } catch (error) {
    if (index === generation) {
      view.replaceChildren(text("h1", titles[section]));
      notice(error.message, true);
    }
  }
}

function show(account) {
  user = account;
  $("workspace").hidden = !user;
  $("login-view").hidden = !!user;
  $("logout").hidden = !user;
  $("identity").textContent = user ? roleNames[user.role] : "";
  if (!user) {
    generation++;
    $("view").replaceChildren();
    return;
  }
  const available = sections[user.role];
  $("navigation").replaceChildren(...available.map(section => {
    const tab = button(titles[section], () => render(section));
    tab.dataset.section = section;
    return tab;
  }));
  void render(available[0]);
}

$("login-form").onsubmit = async event => {
  event.preventDefault();
  try {
    const form = event.currentTarget;
    const account = await api("login", Object.fromEntries(new FormData(form)));
    form.reset();
    show(account);
  } catch (error) { notice(error.message, true); }
};

$("logout").onclick = async () => {
  try {
    await api("logout", {});
    show(null);
    notice();
  } catch (error) { notice(error.message, true); }
};

api("me").then(show, () => show(null));
