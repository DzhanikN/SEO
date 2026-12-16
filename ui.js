"use strict";

// All API and user strings enter the document as text nodes.
const root = document.getElementById("root");
const toast = document.getElementById("toast");
const icons = {
  eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  eyeOff: "M3 3l18 18M9 5.5Q10.5 5 12 5c6 0 10 7 10 7a18 18 0 0 1-3 4M6 7.5A21 21 0 0 0 2 12s4 7 10 7q2.3 0 4-1M9 10a3 3 0 0 0 4 4",
  book: "M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
  logo: "M4 19v-5m6 5V9m6 10V4m-9 5 3-3 3 2 7-7",
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  pulse: "M2 12h5l3-9 4 18 3-9h5",
  user: "M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21v-2a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v2",
  users: "M13 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M2 20v-1a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v1m0-16a4 4 0 0 1 0 8m2 2a5 5 0 0 1 4 5v1",
  report: "M5 2h9l5 5v15H5zM14 2v6h5M9 12h6m-6 4h5",
  link: "M9 15l6-6M7 10l-3 3a5 5 0 0 0 7 7l3-3M10 7l3-3a5 5 0 0 1 7 7l-3 3",
  go: "M4 12h16m-6-6 6 6-6 6",
  plus: "M12 4v16M4 12h16",
  x: "M5 5l14 14M19 5 5 19",
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M12 6v6l4 2",
  key: "M19 12a5 5 0 1 0-7-7 5 5 0 0 0 0 7 5 5 0 0 0 7 0ZM12 12 3 21m1-1 2 2m1-5 2 2",
  out: "M10 4H3v16h7m-1-8h12m-5-5 5 5-5 5",
  swap: "M3 12a9 9 0 0 1 15-7l3 3m0-5v5h-5m5 4a9 9 0 0 1-15 7l-3-3m0 5v-5h5",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5",
  globe: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M2 12h20M12 2q-9 10 0 20 9-10 0-20",
  plan: "M3 7l2 2 4-5m3 3h9M3 17l2 2 4-5m3 3h9",
  spark: "M10 5q0 9-8 9 8 0 8 8 0-8 8-8-8 0-8-9ZM18 2q0 4-4 4 4 0 4 4 0-4 4-4-4 0-4-4Z",
  settings:"M3 7h4m6 0h8M7 7a3 3 0 1 0 6 0 3 3 0 1 0-6 0M3 17h9m6 0h3m-9 0a3 3 0 1 0 6 0 3 3 0 1 0-6 0",
  menu:"M3 6h18M3 12h18M3 18h18"
};
function svg(tag, props) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, val] of Object.entries(props)) el.setAttribute(key, String(val));
  return el;
}
function icon(key) {
  const obj = svg("svg", {viewBox:"0 0 24 24", class:"icon", "aria-hidden":"true"});
  obj.append(svg("path", {d: icons[key]}));
  return obj;
}
function el(tag, cls, ...items) {
  const obj = document.createElement(tag);
  if (cls) obj.className = cls;
  for (const item of items) if (item !== undefined && item !== null && item !== false) obj.append(item);
  return obj;
}
const div = (cls, ...items) => el("div", cls, ...items);
const p = text => el("p", "", text);
const h2 = text => el("h2", "", text);
const h3 = text => el("h3", "", text);
const small = text => el("small", "", text);
const pill = (text, cls = "") => el("span", "pill " + cls, text);
const brand = () => div("brand", el("span","mark",icon("logo")), "Индекс");
const row = (...items) => div("row", ...items);
const actions = (...items) => div("actions", ...items);
const panel = (...items) => el("section", "panel", ...items);
const heading = (title, sub) => div("heading", el("h1","",title), sub && p(sub));
const fmt = dt => dt ? new Date(dt).toLocaleString("ru-RU", {dateStyle:"medium", timeStyle:"short"}) : "—";

let noticeTimer;
function notify(text, error = false) {
  clearTimeout(noticeTimer);
  toast.textContent = text;
  toast.hidden = !text;
  toast.className = error ? "error" : "";
  noticeTimer = setTimeout(() => toast.hidden = true, error ? 8500 : 4000);
}
function button(text, action, cls = "", glyph = "") {
  const node = el("button", cls, glyph && icon(glyph), text);
  node.type = action ? "button" : "submit";
  if (action) node.onclick = async () => {
    node.disabled = true;
    try { await action(); }
    catch (err) { notify(err.message, true); }
    finally { node.disabled = false; }
  };
  return node;
}
let fieldId = 0;
function field(label, name, opts = {}, hint = "") {
  const node = el("input");
  Object.assign(node, {name, required:true, maxLength:120, autocomplete:"off"}, opts);
  if (node.type === "password") {
    node.id = "secret-" + (++fieldId);
    node.spellcheck = false;
    node.autocapitalize = "none";
    node.setAttribute("autocorrect","off");
    const caption = el("label","",label);
    caption.htmlFor = node.id;
    const toggle = el("button","reveal");
    toggle.type = "button";
    toggle.setAttribute("aria-controls",node.id);
    const change = visible => {
      node.type = visible ? "text" : "password";
      const title = visible ? "Скрыть" : "Показать";
      toggle.replaceChildren(icon(visible ? "eyeOff" : "eye"),title);
      toggle.setAttribute("aria-label",title + " · " + label);
    };
    toggle.onclick = () => change(node.type === "password");
    change(false);
    const help = hint && small(hint);
    if (help) {
      help.id = node.id + "-hint";
      node.setAttribute("aria-describedby", help.id);
    }
    return div("field",caption,div("secret",node,toggle),help);
  }
  return el("label", "field", label, node, hint && small(hint));
}
function conceal(scope) {
  scope.querySelectorAll('.secret input[type="text"] + .reveal').forEach(b => b.click());
}
document.addEventListener("visibilitychange",() => { if (document.hidden) conceal(document); });
window.addEventListener("pagehide",() => conceal(document));
function form(submitText, onSubmit, ...items) {
  const submit = button(submitText, null, "primary");
  const error = div("formError");
  error.setAttribute("role", "alert");
  const f = el("form", "stack", ...items, error, submit);
  f.onsubmit = async ev => {
    ev.preventDefault();
    if (submit.disabled) return;
    conceal(f);
    const data = Object.fromEntries(new FormData(f));
    error.textContent = "";
    submit.disabled = true;
    submit.textContent = "Подождите…";
    try { await onSubmit(data, f); }
    catch (err) { error.textContent = err.message; }
    finally { submit.disabled = false; submit.textContent = submitText; }
  };
  return f;
}

let me, mode, main, nav, screenId = 0, timer;
const admin = () => me?.role === "admin";
const urlFor = id => "/api/projects/" + id;
const isActive = r => ["queued","running"].includes(r?.status);
const status = r => ({
  done:pill("Готово","green"), queued:pill("В очереди","blue"),
  running:pill("Идёт проверка","blue"), failed:pill("Ошибка","red")
})[r?.status] || pill("Проверок нет");

async function api(path, body) {
  let res;
  try {
    res = await fetch(path, {cache:"no-store", credentials:"same-origin",
      ...(body !== undefined ? {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)} : {})});
  } catch { throw new Error("Нет связи с сервером. Проверьте подключение и повторите попытку."); }
  const data = await res.json().catch(() => null);
  if (res.status === 401 && me) {
    signIn(false);
    notify("Войдите снова, чтобы открыть кабинет.", true);
  }
  if (!res.ok || !data) throw new Error(data?.error || "Ошибка сервера. Код " + res.status);
  return data;
}

function loginField() {
  return field("Логин", "login", {minLength:3, maxLength:80, pattern:"[A-Za-z0-9._@\\-]{3,80}", autocomplete:"username", spellcheck:false},
    "От 3 до 80 символов. Латиница, цифры, точка, дефис, @ и _.");
}
function passwordField(label = "Пароль", name = "password", create = true) {
  return field(label, name, {type:"password", autocomplete:create ? "new-password" : "current-password", minLength:create ? 12 : 1, maxLength:128}, create ? "От 12 до 128 символов." : "");
}
function confirmPassword(data) {
  if (data.password !== data.repeat) throw new Error("Пароли не совпадают.");
  delete data.repeat;
}
function contour() {
  const art = svg("svg",{viewBox:"0 0 540 260",class:"contour", "aria-hidden":"true",preserveAspectRatio:"none"});
  for (let i=0; i<23; ++i) {
    art.append(svg("path", {d:"M-10 "+(158+6*i)+" C130 "+(176-7*i)+" 144 "+(48+13*i)+" 254 "+(105+6*i)+" S433 "+(11+8*i)+" 562 "+(19+10*i), opacity:0.83-i*0.03}));
  }
  return art;
}
function signIn(setup) {
  clearTimeout(timer);
  screenId++;
  me = main = nav = null;
  notify("");
  const auth = form(setup ? "Создать кабинет" : "Войти", async data => {
    if (setup) confirmPassword(data);
    const result = await api(setup ? "/api/setup" : "/api/login", data);
    if (result.user) enter(result.user);
    else boot();
  }, setup ? loginField() : field("Логин","login",{autocomplete:"username",spellcheck:false}),
    passwordField("Пароль","password",setup),
    setup && passwordField("Повторите пароль","repeat"),
    setup && field("Код первой настройки","setup_code",{type:"password",autocomplete:"one-time-code"},
      (mode === "server" ? "Скопируйте 12 символов из журнала сервера." : "Скопируйте 12 символов из окна, открытого файлом Start.cmd.") +
      " Код подтверждает, что первый кабинет создаёт владелец приложения. Дальше понадобятся только логин и пароль."));
  const intro = div("intro",brand(), div("",el("div","eyebrow","SEO-мониторинг"),
    el("h2","","Все сайты в одном кабинете"), p("Проверяйте страницы, следите за изменениями и делитесь отчётами с заказчиками.")),contour());
  const right = div("loginBox", div("stack",heading(setup ? "Первый запуск" : "Вход в кабинет",
    setup ? "Придумайте логин и пароль администратора." : "Используйте логин и пароль от «Индекса»."),auth,
    small(mode === "server" ? "Серверная версия" : "Локальная версия")));
  root.replaceChildren(div("loginScreen", div("loginCard",intro,right)));
  document.title = (setup ? "Первый запуск" : "Вход") + " · Индекс";
}
async function boot() {
  try {
    const state = await api("/api/me");
    mode = state.mode;
    if (state.user) enter(state.user);
    else signIn(state.setup);
  } catch (err) {
    root.replaceChildren(div("loading stack",p(err.message),button("Повторить",boot,"primary","swap")));
  }
}
function seoLink(text, cls="guide") {
  const link = el("a",cls,text + " ↗");
  link.href = "/seo";
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}
function enter(user) {
  me = user;
  main = el("main","workspace");
  nav = el("nav","stack");
  const links = [["projects","Проекты","grid",projects], ["profile","Мой профиль","user",profile]];
  if (admin()) links.splice(1,0,["clients","Заказчики","users",clients],["example","Пример отчёта","report",example]);
  for (const [id,text,key,fn] of links) {
    const b = button(text,fn,"navBtn",key);
    b.dataset.key = id;
    nav.append(b);
  }
  const learn = seoLink("SEO с нуля","navBtn helpLink");
  learn.prepend(icon("book"));
  nav.append(learn);
  const logout = button("Выйти",async () => { await api("/api/logout",{}); signIn(false); },"navBtn","out");
  const userBox = div("userBox",div("avatar",user.login.slice(0,1).toUpperCase()),
    div("",el("strong","",user.login),small(admin() ? "Администратор" : "Заказчик")));
  const toggle = button("Меню", () => {
    const open = side.classList.toggle("show");
    toggle.setAttribute("aria-expanded", String(open));
  }, "navBtn menu", "menu");
  toggle.setAttribute("aria-expanded","false");
  const side = el("aside","side",row(brand(),toggle),nav,
    div("sideFoot",small(mode === "server" ? "Серверная версия" : "Локальная версия"),userBox,logout));
  root.replaceChildren(div("shell",side,main));
  projects();
}
// Only the active view may update the document after asynchronous navigation.
async function view(key, title, render, silent = false) {
  const id = ++screenId;
  clearTimeout(timer);
  if (!me) return;
  document.title = title + " · Индекс";
  const side = nav.parentElement;
  if (!silent) {
    side.classList.remove("show");
    side.querySelector(".menu").setAttribute("aria-expanded","false");
  }
  nav.querySelectorAll("button").forEach(b => b.classList.toggle("active",b.dataset.key === key));
  if (!silent) {
    main.replaceChildren(p("Загрузка…"));
    window.scrollTo(0,0);
  }
  try {
    const elements = await render( (callback,delay=3000) => {
      if (id === screenId) timer = setTimeout(callback, delay);
    });
    if (id === screenId) main.replaceChildren(...elements.filter(Boolean));
  } catch (err) {
    if (id === screenId) main.replaceChildren(panel(heading("Не удалось загрузить данные",err.message),
      button("Повторить",() => view(key,title,render),"","swap")));
  }
}
function profile() {
  return view("profile","Мой профиль", async () => [
    heading("Мой профиль", me.login + " · " + (admin() ? "Администратор" : "Заказчик")),
    panel(h2("Сменить пароль"), p("После смены пароля войдите заново."),
      form("Сохранить пароль",async data => {
        confirmPassword(data);
        await api("/api/users/" + me.id + "/password",data);
        signIn(false); notify("Пароль изменён. Войдите заново.");
      },passwordField("Текущий пароль","current_password",false),passwordField("Новый пароль"),passwordField("Повторите пароль","repeat"))),
    panel(h2("Как работают проверки"),p("Время в отчётах отображается в часовом поясе браузера. Ежедневная проверка запускается по московскому времени."),
      p(mode === "local" ? "На компьютере оставляйте открытым окно запуска, чтобы мониторинг продолжался. Вкладку браузера можно закрыть."
                         : "Пока сервер запущен, мониторинг работает и при закрытом браузере."))]);
}

function clients() {
  return view("clients","Заказчики", async () => {
    const [users, list] = await Promise.all([api("/api/users"),api("/api/projects")]);
    const add = panel(h2("Новый заказчик"),
      p("Создайте учётную запись и назначьте ей проекты в настройках сайтов. Передайте доступ по защищённому каналу."),
      form("Создать кабинет",async data => {
        confirmPassword(data);
        await api("/api/users",data);
        notify("Кабинет создан. Назначьте проект в его настройках.");
        clients();
      },loginField(),passwordField(),passwordField("Повторите пароль","repeat")));
    const rows = users.filter(u => u.role === "client").map(user => {
      const names = list.filter(p => p.client_id === user.id).map(p => p.name);
      const item = el("details","line",el("summary","",user.login,
        user.disabled ? pill("Отключён","red") : pill("Активен","green")),
        p("Проекты • " + (names.join(", ") || "не назначены")),
        form(user.disabled ? "Восстановить доступ" : "Сменить пароль", async data => {
          confirmPassword(data);
          await api("/api/users/" + user.id + "/password",data);
          notify("Пароль обновлён. Заказчик может войти с новым паролем."); clients();
        },passwordField("Новый пароль"),passwordField("Повторите пароль","repeat")));
      if (!user.disabled) item.append(button("Отключить доступ", async () => {
        if (!confirm("Отключить " + user.login + " и завершить все сеансы заказчика? Восстановить доступ можно сменой пароля.")) return;
        await api("/api/users/" + user.id + "/revoke",{});
        clients();
      },"danger"));
      return item;
    });
    return [heading("Заказчики","Заказчик видит только свои проекты, историю и отчёты."),
      div("split",panel(row(h2("Кабинеты"),pill(rows.length)),...(rows.length ? rows : [p("Кабинетов заказчиков пока нет.")])),add)];
  });
}

const createButton = () => button("Новый проект", createProject, "primary","plus");
const back = () => button("←  Проекты", projects, "back");
function metric(label, value, glyph, cls = "") {
  return div("metric " + cls,row(el("span","",label),icon(glyph)),el("strong","",value ?? "—"));
}
function schedule(site) {
  return site.daily ? "Ежедневно в " + String(site.hour).padStart(2,"0") + ":00 МСК" : "По запросу";
}
function projects(silent=false) {
  return view("projects","Проекты",async poll => {
    const sites = await api("/api/projects");
    const running = sites.filter(s => s.active_run).length;
    const header = row(heading("Проекты",admin() ? "Откройте сайт, чтобы продолжить диалог с ИИ и проверить задачи." : "Проверки сайтов и отчёты."),admin() && createButton());
    if (!sites.length) {
      const empty = div("welcome", div("intro",el("span","mark",icon("pulse")),
        el("h2","",admin() ? "Начните с первого сайта" : "Ожидаем первый проект"),
        p(admin() ? "Укажите домен и географию аудитории. Если сайт работает везде, напишите «Без привязки к региону»." :
          "Администратор откроет доступ к отчётам, когда назначит проект."),contour()),
        admin() && div("stack",h2("Как выглядит отчёт"),p("В учебном примере можно посмотреть приоритеты задач и данные страниц. Для него не нужны сайт и ключи."),
          button("Посмотреть отчёт",example,"","report"),seoLink("Как сделать первую проверку")));
      return [header,empty];
    }
    if (running) poll(() => projects(true));
    const stats = div("stats", metric("Сайтов",sites.length,"globe","accent"),
      metric("На мониторинге",sites.filter(s => s.daily).length,"clock"),
      metric("В работе",running,"pulse"),metric("С ошибкой проверки",sites.filter(s => s.last_run?.status === "failed").length,"report"));
    const rows = sites.map(site => {
      const item = button("",() => project(site.id),"site");
      item.append(div("identity",div("avatar",site.name.slice(0,1).toUpperCase()),
        div("",h3(site.name),small(site.site))),
        div("","",small(site.region),p(schedule(site))),
        div("",status(site.last_run),small(fmt(site.last_run?.created_at))), icon("go"));
      return item;
    });
    return [header,stats,panel(row(h2("Все сайты"),button("Обновить",projects,"subtle","swap")),...rows)];
  },silent);
}
function createProject() {
  return view("projects","Новый проект",async () => [
    back(),heading("Новый проект","Сохраните сайт и запустите первую проверку. У каждого проекта свой чат, память и план работ."),
    await editor({})]);
}
async function editor(site) {
  const users = (await api("/api/users")).filter(u => u.role === "client" && (!u.disabled || u.id === site.client_id));
  const select = el("select");
  select.name = "client_id";
  select.add(new Option("Только администратор", ""));
  for (const user of users) select.add(new Option(user.login + (user.disabled ? " · отключён" : ""), user.id));
  select.value = site.client_id || "";
  select.disabled = !!site.client_id;
  const daily = el("input");
  daily.type = "checkbox";
  daily.checked = !!site.daily;
  const f = form(site.id ? "Сохранить изменения" : "Создать проект", async data => {
    data.client_id = site.client_id || Number(data.client_id) || null;
    if (!site.client_id && data.client_id && !confirm("Открыть все отчёты проекта для " + select.selectedOptions[0].text + "? После привязки изменить заказчика нельзя.")) return;
    data.limit = Number(data.limit); data.hour = Number(data.hour); data.daily = daily.checked;
    const result = await api(site.id ? urlFor(site.id) : "/api/projects",data);
    notify(site.id ? "Настройки обновлены." : "Проект создан.");
    project(result.id);
  },
    field("Название проекта","name",{value:site.name || "",placeholder:"Название компании"}),
    field("Адрес сайта","site",{value:site.site || "",maxLength:255,readOnly:!!site.id,spellcheck:false,placeholder:"example.ru"},
      site.id ? "Чтобы проверить другой домен, создайте новый проект." : "Укажите главный домен без пути и параметров."),
    field("Целевая география","region",{value:site.region || "",placeholder:"Город, страна или без привязки к региону"}),
    el("label","field","Заказчик",select,small(site.client_id ? "Проект уже закреплён за заказчиком." : "Создать кабинет можно в разделе «Заказчики». Привязка даёт доступ ко всей истории и не меняется.")),
    field("Страниц за проверку","limit",{type:"number",min:1,max:20,value:site.limit ?? 8},"От 1 до 20 страниц."),
    el("label","check",daily,"Ежедневный мониторинг"),
    field("Час запуска по Москве","hour",{type:"number",min:0,max:23,value:site.hour ?? 9},"От 0 до 23. Запрос к ИИ после проверки включается отдельно в настройках автоплана."));
  return div("split",panel(h2("Параметры сайта"),f),panel(h2("Как работает проверка"),
    p("Приложение проверяет доступность страниц, карту сайта и метаданные, затем добавляет отчёт в историю проекта."),
    p("Для мониторинга оставьте приложение запущенным. Время следующего старта смотрите в обзоре."),
    p("Статистику поиска можно добавить на вкладке «Интеграции». Не вводите пароль от сайта.")));
}
async function integrations(site) {
  const endpoint = urlFor(site.id) + "/config";
  const config = await api(endpoint);
  function service(title, text, key, label, items = []) {
    const secret = field(label,key,{type:"password",autocomplete:"new-password",maxLength:1024,required:false,
      placeholder:config[key] ? "Оставьте пустым, чтобы не менять" : "Введите ключ или токен"});
    const f = form("Сохранить", async data => {
      const patch = {};
      for (const [k,v] of Object.entries(data)) {
        if (k === key ? v.trim() : config[k] !== v.trim()) patch[k] = v.trim();
      }
      if (!Object.keys(patch).length) throw new Error("Изменений нет.");
      if (!config[key] && !patch[key]) throw new Error("Укажите ключ или токен.");
      await api(endpoint,patch);
      notify(title + (key === "key" ? " · настройки сохранены. Откройте ИИ-помощника." : " · данные сохранены. Запустите проверку."));
      refresh();
    },...items,secret);
    function refresh() {
      if (f.isConnected) project(site.id,"config");
    }
    if (config[key]) f.append(button("Удалить ключ",async () => {
      if (!confirm("Удалить ключ для «" + title + "»? Старые отчёты сохранятся.")) return;
      await api(endpoint,{[key]:""});
      notify(key === "key" ? "Ключ удалён. Автоплан выключен." : "Ключ удалён.");
      refresh();
    },"danger"));
    return panel(row(h2(title),config[key] ? pill("Ключ сохранён","green") : pill("Нет ключа")),p(text),f);
  }
  const guide = el("a","guide","Пошаговая инструкция по ключам ↗");
  guide.href="/guide"; guide.target="_blank"; guide.rel="noopener noreferrer";
  return div("stack",panel(row(h2("Доступ к Яндексу"),guide),
    p("Заполняйте и сохраняйте по одному сервису. После сохранения страница обновится. Сохранённые ключи скрыты. Статус подключения проверьте в новом отчёте.")),
    div("services",
      service("Яндекс Вебмастер","Статистика сайта в поиске Яндекса.","wm_token","OAuth-токен Вебмастера"),
      service("Яндекс Метрика","Переходы из поиска за 28 полных дней.","metrika_token","OAuth-токен Метрики",[
        field("Номер счётчика","counter_id",{value:config.counter_id || "",maxLength:18,pattern:"[1-9][0-9]{0,17}",inputMode:"numeric"})]),
      service("Yandex AI Studio","Чат, планирование и отчёты. Платный автоплан включается отдельно.","key","API-ключ AI Studio",[
        field("Идентификатор каталога (Folder ID)","folder",{value:config.folder || "",maxLength:100,spellcheck:false}),
        field("Модель","model",{value:config.model || "yandexgpt-5.1",maxLength:100,spellcheck:false},"Имя без gpt:// и каталога.")])));
}

async function briefEditor(site) {
  const endpoint = urlFor(site.id) + "/brief";
  const data = await api(endpoint);
  const area = el("textarea","briefText");
  Object.assign(area,{name:"text",value:data.text,maxLength:data.limit,rows:15,
    placeholder:"Например, цель онлайн-сервиса — регистрации на пробный период. Аудитория — небольшие команды. Продвигаем публичные страницы продукта."});
  const counter = small("");
  const count = () => counter.textContent = area.value.length + " / " + data.limit;
  area.oninput = count;
  count();
  const template = button("Вставить шаблон",() => {
    if (area.value.trim() && !confirm("Заменить текст в редакторе шаблоном? Сохранённый бриф останется прежним до нажатия кнопки сохранения.")) return;
    area.value = data.template;
    count();
    area.focus();
  },"","plan");
  const editor = form("Сохранить бриф",async ({text}) => {
    if (data.text && !text.trim() && !confirm("Удалить сохранённый бриф этого проекта?")) return;
    const saved = await api(endpoint,{text});
    data.text = saved.text;
    area.value = saved.text;
    count();
    notify(saved.text ? "Бриф сохранён. Он будет учтён при следующей генерации." : "Бриф очищен.");
  },row(template,counter),el("label","field","Сведения о проекте",area));
  return div("split",panel(h2("Бриф для ИИ"),p("Заполните только известные сведения. Можно использовать обычный текст или Markdown."),editor),
    panel(h2("Что важно для плана"),p("Укажите, кому нужен сайт, какое действие важно и по каким данным вы оцените результат."),
      p("Добавьте приоритетные страницы, ограничения и даты недавних изменений. Отделите подтверждённые факты от предположений."),
      h3("Кто увидит сведения"),p("Текущий бриф поступает в AI Studio вместе с запросами чата и генерацией планов. Заказчик видит план из «Обзора». Личный чат и память доступны только администратору."),
      p("Проверьте данные через «Что получит ИИ» в чате. Не добавляйте пароли, контакты людей или внутренние сведения.")));
}

function project(id, tab=admin() ? "assistant" : "overview", runId=null, silent=false, seed="") {
  return view("projects","Проект",async poll => {
    const site = await api(urlFor(id));
    const tabs = [["overview","Обзор","grid"],["history","История","clock"]];
    if (admin()) {
      tabs.unshift(["assistant","ИИ-помощник","spark"]);
      tabs.push(["brief","Бриф для ИИ","plan"],["apply","Правка HTML","report"],["config","Интеграции","link"],["settings","Настройки","settings"]);
    }
    const tabsBar = div("tabs",...tabs.map(([key, label, glyph]) =>
      button(label,() => project(id,key), key === tab ? "chosen" : "", glyph)));
    const header = row(heading(site.name,site.site + "  ·  " + site.region));
    if (admin() && tab === "assistant") {
      const help = seoLink("Как работать с ИИ");
      help.href = "/assistant-guide";
      header.append(help);
    }
    if (admin() && tab === "overview" && !runId && !site.active_run) header.append(button("Запустить проверку",async () => {
      await api(urlFor(id) + "/runs",{});
      project(id,"overview");
    },"primary","pulse"));
    const content = [back(),header,tabsBar];
    if (tab === "assistant" && admin()) return [...content,await assistantView(site,poll,seed)];
    if (tab === "apply" && admin()) return [...content,htmlEditor(site,seed)];
    if (tab === "brief" && admin()) return [...content,await briefEditor(site)];
    if (tab === "config" && admin()) return [...content,await integrations(site)];
    if (tab === "settings" && admin()) return [...content,await editor(site)];
    const runs = await api(urlFor(id) + "/runs");
    const running = site.active_run || runs.some(isActive);
    if (running || (site.daily && !runId)) {
      const marker = screenId;
      const watch = async () => {
        try {
          const next = await api(urlFor(id));
          if (marker !== screenId) return;
          if (next.last_run?.id !== site.last_run?.id || next.last_run?.status !== site.last_run?.status ||
              next.next_run !== site.next_run || running && !next.active_run) {
            project(id,tab,runId,true);
          } else poll(watch,running ? 3000 : 60000);
        } catch (err) {
          if (marker === screenId) {
            notify(err.message,true);
            poll(watch,15000);
          }
        }
      };
      poll(watch,running ? 3000 : 60000);
    }
    if (tab === "history" && !runId) return [...content,historyList(site,runs)];
    if (runId) content.push(button("←  Все проверки",() => project(id,"history"),"back"));
    else content.push(div("schedule",icon("clock"),el("strong","",schedule(site)),
      site.next_run && small("Следующий запуск по времени браузера • " + fmt(site.next_run))));
    const target = runId ? runs.find(r => r.id === runId) : runs[0];
    if (!target) return [...content, panel(h2("Проверок пока нет"),
      p(admin() ? "Выберите 3–5 важных страниц сайта. Нажмите «Запустить проверку», затем найдите эти адреса в разделе «Страницы». Для первого отчёта ключи не нужны." : "После первой проверки здесь появится отчёт."),
      seoLink("Как читать результаты"))];
    if (isActive(target)) content.push(div("notice",status(target),p("Проверяем сайт. Страница обновится автоматически.")));
    if (target.status === "failed") {
      content.push(div("notice warn",status(target),p(target.error || "Не удалось завершить проверку.")));
      const failed = await api("/api/runs/" + target.id);
      if (Object.keys(failed.sources || {}).length) {
        content.push(h3("Сводки Яндекса на момент ошибки"),sourceCards(failed.sources));
      }
    }
    const selected = runId ? target : runs.find(r => r.status === "done");
    if (selected?.status !== "done") return content;
    const run = await api("/api/runs/" + selected.id);
    if (!run.report) return [...content,p("Для этой проверки отчёт отсутствует.")];
    if (target !== selected) content.push(h2("Последняя успешная проверка"));
    const prev = runs.slice(runs.indexOf(selected)+1).find(r => r.status === "done");
    return [...content,reportView(run,prev)];
  },silent);
}

function historyList(site,runs) {
  const list = panel(h2("История проверок"),p("Время указано в часовом поясе браузера."));
  if (!runs.length) list.append(p("Проверок пока нет."));
  for (const run of runs) {
    const btn = button("",() => project(site.id,"history",run.id),"site history");
    btn.append(div("", h3(fmt(run.created_at)), small("Проверка № " + run.id)),
      div("",small("Страниц • " + (run.pages ?? "—")),small("Срочных задач • " + (run.urgent ?? "—"))),
      status(run),icon("go"));
    list.append(btn);
  }
  return list;
}
function example() {
  return view("example","Пример отчёта",async () => [
    row(heading("Пример отчёта","Учебные данные вымышленного сайта. Реальный запрос не выполнялся."),createButton()),
    reportView({report:await api("/example"),sources:{}})]);
}

function disclosure(name, badge, items, expanded = false) {
  const section = el("details","line",el("summary","",name,badge),...items);
  section.open = expanded;
  return section;
}
function sourceCards(sources) {
  return div("sources",...Object.entries(sources).map(([key,value]) =>
    panel(row(h3(key === "metrika" ? "Яндекс Метрика" : key === "webmaster" ? "Яндекс Вебмастер" : "Интеграции"),
      value.ok ? pill("Получено","green") : pill("Ошибка","red")),p(value.summary))));
}
function firstStep(r, sources, pageRows) {
  // A flagged page can be intentional. Ask the reader to establish its purpose first.
  const broken = r.pages.find(x => x.code >= 400);
  const blocked = r.pages.find(x => /\b(noindex|none)\b/i.test(x.directives || ""));
  const unknown = r.pages.find(x => !x.code || x.error);
  const count = r.variants.filter(v => v.code === 200).length;
  let item = broken || blocked || unknown;
  let title, description;
  if (broken) {
    title = "Откройте страницу с ответом " + broken.code;
    description = "Уточните, должна ли она работать. Если адрес нужен, проверьте его в браузере и Вебмастере. Передайте исполнителю адрес и код ответа. Если материал удалён намеренно, проверьте ссылки на него.";
  } else if (blocked) {
    title = "Проверьте, нужна ли эта страница в поиске";
    description = "Есть запрет индексации. Для кабинета или служебной страницы это может быть правильно. Для публичной страницы уточните, какого робота касается запрет, и согласуйте исправление с владельцем.";
  } else if (unknown) {
    title = "Уточните, почему страница не проверена";
    description = "Раскройте подробности и проверьте этот адрес в браузере. Ошибка загрузки у приложения сама по себе не доказывает, что страница недоступна поисковику.";
  } else if (count > 1) {
    title = "Сравните версии главной страницы";
    description = "В разделе «Версии главной» несколько адресов отвечают кодом 200. Если содержание одинаковое, сверьте основной адрес в поисковиках до настройки перенаправлений.";
  } else if (!r.maps.length) {
    title = "Уточните адрес карты сайта";
    description = "Приложению не удалось прочитать карту. Проверьте ссылку Sitemap в robots.txt и доступность файла. По этому результату нельзя судить о числе страниц в поиске.";
  } else if (r.tasks.some(t => t.priority === 1)) {
    title = "Разберите одну задачу с пометкой «Сначала»";
    description = "Сверьте указанный адрес с важными для вас страницами. Уточните, для чего нужна текущая настройка, согласуйте изменение и повторите проверку.";
  } else {
    title = "Сверьте важные страницы с поиском";
    description = "Выберите 3–5 страниц, через которые должны приходить посетители. Проверьте каждую отдельно в Яндекс Вебмастере и Google Search Console. Затем сравните переходы и целевые действия.";
  }
  const info = div("nextStep screen",small("С чего начать"),h3(title),item && div("exampleUrl",item.url),p(description));
  const links = actions();
  if (item) {
    const target = pageRows[r.pages.indexOf(item)];
    links.append(button("Показать страницу в отчёте",() => {
      target.open = true;
      target.querySelector("summary").focus({preventScroll:true});
      target.scrollIntoView({block:"center"});
    },"subtle","go"));
  }
  links.append(seoLink("Как читать отчёт"));
  info.append(links);
  const tips = [
    "Проверено страниц — объём этой проверки. Если важного адреса нет в списке, проверьте его отдельно в Вебмастере.",
    "URL в карте — сколько адресов перечислено в прочитанных картах. Это не число страниц в поиске.",
    "Версии главной с 200 — сколько вариантов главной открылись напрямую. Обычно для одинаковых страниц выбирают один основной адрес.",
    "Срочные задачи — поводы для проверки. Несколько задач могут относиться к одной причине.",
  ];
  if (sources?.webmaster?.ok) tips.push("Вебмастер показывает сводку по сайту. Для каждого важного адреса откройте «Проверка страницы» в Вебмастере.");
  if (sources?.metrika?.ok) tips.push("Визиты из поиска охватывают все регионы за 28 полных дней. Заявки и покупки проверьте отдельно по целям Метрики.");
  info.append(disclosure("Что означают цифры",null,tips.map(p)));
  return info;
}
function reportView(run,prev) {
  const r = run.report;
  const print = button("Печать / PDF",() => window.print());
  const download = button("Скачать HTML",() => save(report,r),"","download");
  const tools = actions(download,print);
  tools.classList.add("screen");
  const title = div("heading",h2(new URL(r.site).host),small(r.region + "  ·  " + fmt(r.date)));
  const urgent = r.tasks.filter(t => t.priority === 1).length;
  function number(label,count,key,glyph,cls) {
    const box = metric(label,count,glyph,cls);
    if (count != null && prev?.[key] != null) {
      const diff = count - prev[key];
      box.append(small(diff ? (diff>0 ? "+" : "") + diff + " к прошлой проверке" : "Без изменений"));
    }
    return box;
  }
  const stats = div("stats",
    number("Проверено страниц",r.pages.length,"pages","report","accent"),
    number("URL в карте",r.maps.length ? r.listed : null,"listed","link"),
    metric("Версии главной с 200",r.variants.filter(v => v.code === 200).length,"globe"),
    number("Срочные задачи",urgent,"urgent","plan",urgent ? "urgent" : ""));
  const report = div("report stack",row(title,tools),stats);
  if (r.notes.length) report.append(div("notice warn",...r.notes.map(p)));

  if (Object.keys(run.sources || {}).length) report.append(sourceCards(run.sources));
  const tasks = panel(row(h2("План работ"),pill(r.tasks.length)));
  for (const [index,t] of r.tasks.entries()) {
    const tag = pill(["","Сначала","Далее","Позже"][t.priority],["","orange","blue",""][t.priority]);
    const items = [p(t.detail),...t.evidence.map(e => div("evidence",e))];
    if (admin() && run.project_id) items.push(button("Спросить ИИ",() => project(run.project_id,"assistant",null,false,
      ("В отчёте №" + run.id + " от " + fmt(r.date) + " есть задача «" + t.title + "». Объясни, как её решить и проверить результат.\n" + t.evidence.slice(0,2).join("\n")).slice(0,3000)),"screen subtle","spark"));
    tasks.append(disclosure(t.title,tag,items,index === 0));
  }
  const technical = panel(h2("Версии главной"));
  for (const v of r.variants) technical.append(div("technical",row(el("span","",v.url),pill(v.code || "—",v.code === 200 ? "green" : "")),
    v.target !== v.url && small("→ " + v.target + (v.final ? " · " + v.final : ""))));
  technical.append(h3("Карты сайта"));
  if (!r.maps.length) technical.append(p("Карта сайта не прочитана."));
  for (const m of r.maps) technical.append(row(small(m.url),pill(m.count + (m.kind === "urlset" ? " URL" : " карт"))));
  if (r.robots?.length) technical.append(disclosure("robots.txt",pill(r.robots.length),
    r.robots.map(f => div("evidence",f.url + " · " + f.code + (f.maps?.length ? " → " + f.maps.join(", ") : "")))));
  if (r.tilda) technical.append(p("На сайте обнаружены признаки Tilda."));
  report.append(div("split",tasks,technical));

  const ai = panel(h2("План от ИИ"),small("Черновик модели. Проверьте рекомендации перед внедрением."),div("draft",run.advice));
  ai.hidden = !run.advice;
  report.append(ai);
  if (admin() && run.id) {
    const generate = button(run.advice ? "Обновить план ИИ" : "План от ИИ",async () => {
      if (!confirm("Отправить в Yandex AI Studio текущий бриф, адрес, географию, аудит, сводку предыдущей проверки и доступные показатели Метрики и Вебмастера? Запрос может быть платным. План заменит предыдущий и будет виден заказчику.")) return;
      const before = generate.textContent;
      generate.textContent = "Создаём план…";
      try {
        const result = await api("/api/runs/" + run.id + "/advice",{});
        if (!ai.isConnected) return;
        ai.querySelector(".draft").textContent = result.answer;
        ai.hidden = false;
        generate.replaceChildren(icon("spark"),"Обновить план ИИ");
        ai.scrollIntoView({block:"start"});
      } catch (err) {
        generate.replaceChildren(icon("spark"),before);
        throw err;
      }
    },"primary","spark");
    const preview = button("Что увидит ИИ",async () => {
      const [role,facts] = await api("/api/runs/" + run.id + "/preview");
      if (!report.isConnected) return;
      const modal = el("dialog","preview",row(h2("Данные для ИИ"),button("Закрыть",()=>modal.close(),"","x")),
        p("Это локальный просмотр. Запрос в AI Studio не отправлен. Данные пересобираются в момент генерации."),
        disclosure("Роль и правила",pill("system"),[el("pre","",role.content)]),
        disclosure("Бриф и факты проверки",pill("user"),[el("pre","",JSON.stringify(JSON.parse(facts.content),null,2))],true));
      modal.onclose = () => modal.remove();
      tools.append(modal);
      modal.showModal();
    },"","report");
    tools.prepend(generate,preview);
  }

  const pages = panel(row(h2("Страницы"),pill(r.pages.length)),p("Адрес сверяется с картой сайта целиком, включая HTTP или HTTPS."));
  const pageRows = [];
  for (const item of r.pages) {
    const fields = [["В карте", item.mapped ? "Да" : "Совпадений не найдено"], ["Title",item.title],["H1",item.h1.join(" / ")],
      ["Описание",item.description],["Canonical",item.canonical],["Роботы",item.directives]];
    const detail = disclosure(item.url,pill(item.code || "—",item.code === 200 ? "green" : "orange"),
      item.error ? [p(item.error)] : fields.map(([label,text]) => div("data",el("b","",label),el("span","",text || "—"))));
    pageRows.push(detail);
    pages.append(detail);
  }
  stats.after(firstStep(r,run.sources,pageRows));
  report.append(pages,small("Проверка исходного HTML без выполнения JavaScript. Код 200 и присутствие URL в карте не подтверждают индексацию страницы. Статусы по адресам проверьте в Яндекс Вебмастере и Google Search Console."));
  return report;
}
function save(source,r) {
  const clone = source.cloneNode(true);
  clone.querySelectorAll(".screen,[hidden]").forEach(n => n.remove());
  clone.querySelectorAll("details").forEach(n => n.open = true);
  const css = Array.from(document.styleSheets[0].cssRules, rule => rule.cssText).join("\n");
  const html = '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Индекс · Отчёт</title><style>' +
    css + '</style><main class="workspace">' + clone.outerHTML + '</main></html>';
  const file = el("a");
  file.href = URL.createObjectURL(new Blob([html], {type:"text/html;charset=utf-8"}));
  file.download = new URL(r.site).host + "-" + r.date.slice(0,10) + ".html";
  file.click();
  setTimeout(() => URL.revokeObjectURL(file.href), 3000);
}
let expanded = [];
window.addEventListener("beforeprint", () => {
  expanded = Array.from(document.querySelectorAll(".report details:not([open])"));
  expanded.forEach(n => n.open = true);
});
window.addEventListener("afterprint", () => expanded.forEach(n => n.open = false));
boot();
