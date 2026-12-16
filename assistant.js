"use strict";

// Keep data, dialogs and unsent text inside this project view. All remote text
// (including answers and page content) goes through the app's text-node helpers.
async function assistantView(site, poll, seed = "") {
  const base = urlFor(site.id) + "/assistant";
  const modes = {
    chat:"Задать вопрос", plan:"Составить план", explain:"Объяснить простыми словами",
    fix:"Подготовить исправление", developer:"Составить ТЗ разработчику",
    keywords:"Подобрать запросы", clusters:"Сгруппировать запросы",
    content:"Подготовить контент", competitors:"Сравнить конкурентов",
    review:"Проверить результат", monthly:"Отчёт за месяц"
  };
  const hints = {
    chat:"Что сейчас мешает сайту попасть в поиск?",
    plan:"Например, учесть, что у меня есть всего два часа в неделю",
    explain:"Как понять, какие ошибки важнее всего?",
    fix:"Например, предложить заголовок и описание для главной",
    developer:"Например, добавить критерии приёмки и пример кода",
    keywords:"Уточните товары, услуги или аудиторию",
    clusters:"Вставьте запросы, которые нужно разбить на группы",
    content:"Укажите тему, страницу и желаемую длину",
    competitors:"Какие отличия важны для моего проекта?",
    review:"Что удалось исправить и что ещё предстоит проверить?",
    monthly:"Какие изменения за месяц стоит показать заказчику?"
  };
  const statuses = {
    todo:"К выполнению", doing:"В работе", review:"На проверке",
    done:"Готово", dismissed:"Отклонено"
  };
  const sources = {ai:"ИИ", audit:"Аудит", manual:"Вручную"};
  const priorities = {1:"Высокий", 2:"Средний", 3:"Низкий"};
  const taskModes = ["explain","fix","developer","review"];
  const open = task => !["done","dismissed"].includes(task.status);
  const select = (label,name,options,value) => {
    const input = el("select");
    input.name = name;
    input.setAttribute("aria-label", label);
    for (const [key,caption] of Object.entries(options)) {
      const option = el("option","",caption);
      option.value = key;
      input.append(option);
    }
    input.value = value;
    return input;
  };
  const textarea = (name,value,maxLength,rows) => {
    const input = el("textarea","ai-text");
    Object.assign(input,{name,value,maxLength,rows,autocomplete:"off"});
    return input;
  };

  let state = await api(base);
  let saving = false, revision = 0, selectedTask = null, filter = "open";
  const shell = div("ai-shell stack");
  const modal = el("dialog","preview ai-modal");
  modal.onclose = () => { if (!modal.open) modal.replaceChildren(); };
  const chat = panel(), rail = div("stack ai-rail"), board = panel();
  const feed = div("ai-feed");
  const tool = select("Команда для ИИ","mode",modes,"chat");
  const message = textarea("text",typeof seed === "string" ? seed : seed.text,3000,2);
  const target = div("ai-target"), advice = div("ai-advice"), modeHint = small("");
  const send = button("Отправить",null,"primary","go");
  const preview = button("Что получит ИИ",showPreview,"subtle","eye");
  const feedback = div("formError"), pending = small(""), charge = small("");
  const compose = el("form","ai-compose",target,tool,modeHint,message,
    row(preview,send),charge,pending,feedback);
  const chatTitle = div("row");
  chat.classList.add("ai-chat");
  board.classList.add("ai-board");
  shell.append(div("ai-layout",chat,rail),board,modal);
  chat.append(chatTitle,advice,feed,
    div("actions ai-quick",...["plan","explain","monthly"].map(key =>
      button(modes[key],() => choose(key),"ai-small"))),compose);
  message.setAttribute("aria-label","Сообщение для ИИ");
  feed.setAttribute("role","log");
  feed.setAttribute("aria-label","Переписка проекта");
  feed.tabIndex = 0;
  feedback.setAttribute("role","alert");
  pending.setAttribute("role","status");
  tool.onchange = () => choose(tool.value,selectedTask);
  message.onkeydown = event => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.isComposing) {
      event.preventDefault();
      if (!send.disabled) compose.requestSubmit();
    }
  };
  compose.onsubmit = async event => {
    event.preventDefault();
    if (send.disabled) return;
    feedback.textContent = "";
    message.readOnly = tool.disabled = true;
    pending.textContent = "ИИ готовит ответ…";
    try {
      await save("/chat",requestBody());
      message.value = "";
      message.readOnly = false;
      if (tool.value === "plan") {
        filter = "open";
        drawBoard();
      }
      choose("chat",null,false);
      latest();
    } catch (err) {
      feedback.textContent = err.message;
      // An upstream error can still consume the day's allowance.
      await refresh();
    } finally {
      pending.textContent = "";
      message.readOnly = tool.disabled = false;
      composeState();
    }
  };

  function dialog(title,...body) {
    const caption = h2(title);
    caption.id = "ai-dialog-title";
    modal.setAttribute("aria-labelledby",caption.id);
    modal.replaceChildren(row(caption,button("Закрыть",() => modal.close(),"subtle","x")),...body.filter(Boolean));
    if (!modal.open) modal.showModal();
    modal.scrollTop = 0;
  }

  // Keep API errors inside the top-layer dialog, above its backdrop.
  function dialogAction(label,action,cls,glyph) {
    const error = div("formError");
    error.setAttribute("role","alert");
    return button(label,async () => {
      const title = modal.firstElementChild;
      error.textContent = "";
      try { await action(); }
      catch (err) {
        if (!modal.open || modal.firstElementChild !== title) return;
        error.textContent = err.message;
        modal.append(error);
        error.scrollIntoView({block:"nearest"});
      }
    },cls,glyph);
  }

  function choose(mode,task = null,focus = true) {
    if (message.readOnly) return;
    tool.value = mode;
    selectedTask = taskModes.includes(mode) ? task : null;
    target.replaceChildren();
    if (selectedTask) target.append(row(el("strong","",selectedTask.title),
      button("Отвязать задачу",() => choose(mode),"subtle","x")));
    target.hidden = !selectedTask;
    message.placeholder = hints[mode];
    message.required = mode === "chat";
    modeHint.textContent = ({
      chat:"",
      plan:"После отправки ИИ добавит новые задачи в план. Можете уточнить цель и сроки.",
      monthly:"ИИ подготовит черновик отчёта за последние 30 дней.",
      competitors:state.competitors.length ? "ИИ сравнит загруженные главные страницы. Можно уточнить, что сравнить." :
        "Сначала загрузите главные страницы в разделе «Конкуренты»."
    })[mode] ?? "Можно добавить уточнение или сразу отправить команду.";
    feedback.textContent = "";
    composeState();
    if (focus) {
      compose.scrollIntoView({block:"center"});
      message.focus({preventScroll:true});
    }
  }

  function requestBody() {
    const data = {mode:tool.value,text:message.value.trim()};
    if (data.text.length > 3000) throw new Error("Сократите сообщение до 3000 символов.");
    if (data.mode === "competitors" && !state.competitors.length) throw new Error("Сначала добавьте сайт в раздел «Конкуренты».");
    if (data.mode === "chat" && !data.text) throw new Error("Напишите вопрос для ИИ.");
    if (selectedTask) data.task_id = selectedTask.id;
    return data;
  }

  function composeState() {
    const limit = state.usage.today >= state.settings.daily_limit;
    charge.textContent = "Одна отправка — один платный запрос. Сегодня использовано " +
      state.usage.today + " из " + state.settings.daily_limit + ". Не вводите пароли и ключи.";
    send.disabled = !state.ready || saving || state.usage.busy || limit || message.readOnly;
    advice.replaceChildren();
    if (!state.ready) {
      advice.append(p("Подключите Яндекс AI Studio, чтобы общаться с ИИ. Проверка сайта и задачи аудита уже доступны."),
        button("Подключить ИИ",() => project(site.id,"config"),"subtle","key"));
    } else if (state.usage.busy) {
      advice.append(p("ИИ работает над ответом. Он появится здесь автоматически."));
    } else if (limit) {
      advice.append(p("Лимит исчерпан до полуночи по Москве. Можно изменить его в настройках автоплана."));
    }
    advice.hidden = !advice.childElementCount;
  }

  async function showPreview() {
    const prompt = await api(base + "/preview",requestBody());
    if (!shell.isConnected) return;
    const display = text => {
      try { return JSON.stringify(JSON.parse(text),null,2); }
      catch { return text; }
    };
    dialog("Что получит ИИ",
      p("Предпросмотр бесплатный. Проверьте данные до отправки в Яндекс AI Studio."),
      ...prompt.map(item => div("",h3(item.role === "system" ? "Инструкции" : item.role === "user" ? "Запрос" : "Ответ"),
        el("pre","",display(item.content)))));
  }

  function downloadAnswer(answer) {
    const href = URL.createObjectURL(new Blob([answer.text],{type:"text/plain;charset=utf-8"}));
    const link = el("a");
    link.href = href;
    link.download = "index-" + site.id + "-" + answer.id + ".txt";
    link.click();
    setTimeout(() => URL.revokeObjectURL(href),1000);
  }

  function entry(item) {
    const own = item.role === "user";
    const auto = item.mode === "plan" && item.text === "Автоплан после проверки №" + item.run_id;
    const caption = own ? (auto ? "Автоплан" : "Вы") : item.mode === "chat" ? "ИИ" : modes[item.mode] || "ИИ";
    return el("article",own ? "ai-entry ai-own" : "ai-entry",
      row(el("strong","",caption),small(fmt(item.created_at) + (item.run_id ? " · Аудит №" + item.run_id : ""))),
      div("ai-copy",item.text),
      !own && div("actions ai-links",
        button("В задачу",() => editTask(null,item.text),"subtle","plus"),
        button("В память",() => memoryDialog(item.text),"subtle","book"),
        button("Скачать .txt",() => downloadAnswer(item),"subtle","download"),
        ["fix","content"].includes(item.mode) && button("Правка HTML",() => project(site.id,"apply",null,false,item.text),"subtle","report")));
  }

  function latest() {
    requestAnimationFrame(() => {
      const reply = feed.lastElementChild;
      if (reply) feed.scrollTop += reply.getBoundingClientRect().top - feed.getBoundingClientRect().top;
    });
  }

  function drawChat(previous) {
    chatTitle.replaceChildren(actions(el("span","mark",icon("spark")),h2("Диалог с ИИ")),
      state.messages.length ? button("Очистить чат",clearDialog,"subtle") : pill("Только для администратора"));
    if (previous && previous.run_id === state.run_id && previous.ready === state.ready &&
        JSON.stringify(state.messages) === JSON.stringify(previous.messages)) return;
    const follow = !previous || feed.scrollHeight - feed.clientHeight - feed.scrollTop < 50;
    if (state.messages.length) feed.replaceChildren(...state.messages.map(entry));
    else {
      let help = "Проверка найдёт технические проблемы и добавит задачи. Спросите ИИ, как их исправить и проверить результат.";
      if (state.run_id) help = state.ready
        ? "Выберите «Составить план» и нажмите «Отправить». ИИ изучит последний аудит и добавит задачи в план работ."
        : "Откройте отчёт и посмотрите задачи ниже. После подключения ИИ вы сможете запросить план и обсудить любую задачу.";
      feed.replaceChildren(div("ai-empty",h2(state.run_id ? "С чего начать?" : "Начните с проверки сайта"),p(help)));
    }
    if (follow) latest();
  }

  function clearDialog() {
    dialog("Очистить чат?",
      p("Переписка и автоматическая сводка этого проекта будут удалены. Закреплённая память и задачи сохранятся."),
      dialogAction("Удалить переписку",async () => {
        await save("/clear",{});
        modal.close();
      },"danger"));
  }

  function drawRail() {
    const {usage,settings,run_id,active_run,tasks} = state;
    const finished = tasks.filter(t => t.status === "done").length;
    const total = tasks.filter(t => t.status !== "dismissed").length;
    const progress = el("progress");
    progress.setAttribute("aria-label","Выполнено задач");
    progress.max = total || 1;
    progress.value = finished;
    const run = button("Запустить проверку",startAudit,run_id ? "" : "primary","pulse");
    const focus = (state.focus || []).map(id=>tasks.find(t=>t.id===id && open(t))).filter(Boolean);
    const plan = panel(row(h3("План работ"),pill(finished + " из " + total)),
      progress,
      focus.length > 0 && div("ai-focus",small("С чего начать по плану ИИ"),
        ...focus.map((task,i) => button((i+1) + ". " + task.title,()=>editTask(task),"subtle"))),
      row(button("Задачи",() => {
        filter = "open";
        drawBoard();
        board.scrollIntoView({block:"start"});
        board.focus({preventScroll:true});
      },"subtle","plan"),button("Журнал задач",() => historyDialog(),"subtle","clock")),
      active_run ? pill("Идёт проверка №" + active_run,"blue") : run,
      settings.auto && !active_run && small("После проверки автоплан может потратить 1 запрос."),
      !active_run && state.last_error_run && div("formError","Последняя проверка не удалась. ",state.last_error_run),
      !active_run && state.last_error_run && button("История проверок",() => project(site.id,"history"),"subtle","clock"),
      run_id && button("Открыть отчёт",() => project(site.id,"overview",run_id),"subtle","report"));
    const ai = panel(row(h3("Автоплан"),pill(settings.auto ? "Включён" : "Выключен",settings.auto ? "green" : "")),
      small("Запросы сегодня по Москве"),row(
        el("strong","ai-counter",usage.today + " из " + settings.daily_limit),
        button("Настроить",setupDialog,"subtle","settings")),
      usage.last_error && div("formError",usage.last_error));
    const info = panel(h3("Контекст проекта"),
      button("Память",() => memoryDialog(),"","book"),
      button("Конкуренты",competitorsDialog,"","globe"));
    rail.replaceChildren(plan,ai,info);
  }

  async function startAudit() {
    const {id} = await api(urlFor(site.id) + "/runs",{});
    revision++;
    if (!shell.isConnected) return;
    state.active_run = id;
    drawRail();
    await refresh();
  }

  function setupDialog() {
    const auto = el("input");
    Object.assign(auto,{type:"checkbox",name:"auto",checked:state.settings.auto});
    auto.disabled = !state.ready && !state.settings.auto;
    dialog("Автоплан и лимит",
      p("Когда автоплан включён, после каждого успешного аудита ИИ составляет план и создаёт задачи. Это касается и ручных проверок."),
      small("В Яндекс AI Studio будут автоматически передаваться бриф, память, недавние сообщения, задачи и данные аудита с фрагментами страниц. Пример запроса доступен через «Составить план → Что получит ИИ»."),
      !state.ready && small("Для автоплана сначала подключите Яндекс AI Studio на вкладке «Интеграции»."),
      form("Сохранить",async data => {
        await save("/settings",{auto:auto.checked,daily_limit:Number(data.daily_limit)});
        modal.close();
      },el("label","check",auto,"Составлять план автоматически"),
      field("Запросов в сутки","daily_limit",{type:"number",min:1,max:20,value:state.settings.daily_limit},
        "От 1 до 20 на проект. В лимит входят чат, автоплан и «План от ИИ» на вкладке «Обзор». Ошибочные попытки тоже учитываются. Лимит обновляется в полночь по Москве."),
      small("Одна отправка или один автоматический план расходует один платный запрос. Цена зависит от модели и объёма текста."),
      small("ИИ не публикует изменения на сайте. После исправлений запустите новую проверку.")),
      button("Расписание проверок",() => project(site.id,"settings"),"subtle","clock"));
  }

  function memoryDialog(add = "") {
    const initial = state.memory;
    const combined = [initial,add].filter(Boolean).join("\n\n");
    const text = textarea("text",combined,3000,7);
    const count = small("");
    const update = () => {
      count.textContent = text.value.length + " из 3000" + (text.value.length > 3000 ? " · Сократите запись" : "");
      count.classList.toggle("formError",text.value.length > 3000);
    };
    text.oninput = update;
    update();
    dialog("Память проекта",
      p("Закрепите важные факты, договорённости и ограничения. ИИ будет учитывать их в следующих ответах. Не добавляйте секреты."),
      form("Сохранить память",async data => {
        if (text.value.length > 3000) throw new Error("В памяти может быть не более 3000 символов.");
        if (state.memory !== initial) throw new Error("Память изменилась. Скопируйте правки и откройте память заново.");
        await save("/memory",{text:data.text.trim()});
        modal.close();
      },el("label","field","Закреплённые факты",text,count)),
      h3("Автоматическая сводка ИИ"),div("ai-copy",state.summary || "Пока нет сводки."));
  }

  function competitorsDialog() {
    const list = state.competitors.map(item => div("ai-competitor",
      row(h3(item.site),dialogAction("Убрать",async () => {
        await save("/competitors/remove",{site:item.site});
        if (modal.open) competitorsDialog();
      },"subtle","x")),
      small(item.date),div("ai-copy",item.summary)));
    dialog("Конкуренты",
      p("Добавьте до трёх публичных сайтов. Сначала загрузим краткие сведения с главной страницы каждого из них без обращения к ИИ."),
      ...list,
      list.length < 3 && form("Загрузить сведения",async data => {
        await save("/competitors",{site:data.site.trim()});
        if (modal.open) competitorsDialog();
      },field("Адрес сайта","site",{placeholder:"example.org",maxLength:255})),
      list.length > 0 && button("Перейти к сравнению",() => {
        modal.close();
        choose("competitors");
      },"primary","spark"));
  }

  function historyDialog(task = null) {
    const events = state.events.filter(event => !task || event.task_id === task.id);
    dialog("История задач",task && h3(task.title),
      !events.length && p("Изменений пока нет."),
      ...events.map(event => div("ai-event",
        row(pill(statuses[event.status] || event.status),small(fmt(event.created_at))),
        !task && h3(event.title),event.proof && div("ai-copy",event.proof))));
  }

  function editTask(task,answer = "") {
    const fromAudit = task?.source === "audit";
    const details = textarea("detail",task?.detail || answer,3000,4);
    const criterion = textarea("check",task?.check || "",500,2);
    const priority = select("Приоритет","priority",priorities,String(task?.priority || 2));
    const status = select("Статус","status",statuses,task?.status || "todo");
    const editor = form(task ? "Сохранить задачу" : "Создать задачу",async data => {
      if (!data.title.trim()) throw new Error("Укажите название задачи.");
      if (details.value.length > 3000) throw new Error("Сократите описание до 3000 символов.");
      data.title = data.title.trim();
      data.priority = Number(data.priority);
      // Send only the edited fields. A check may have closed the task while
      // the editor was open, in which case its new status must be preserved.
      if (task) for (const key of Object.keys(data)) {
        if (data[key] === task[key]) delete data[key];
      }
      if (Object.keys(data).length) await save(task ? "/tasks/" + task.id : "/tasks",data);
      if (!task) {
        filter = "open";
        drawBoard();
      }
      modal.close();
      if (shell.isConnected) notify(task ? "Задача сохранена" : "Задача добавлена в план работ");
    },
    field("Название","title",{maxLength:160,value:task?.title || "",placeholder:"Например, уточнить заголовок главной"}),
    el("label","field","Описание",details,answer.length > 3000 && small("Ответ длиннее 3000 символов. Сократите его перед сохранением.")),
    el("label","field","Как проверить результат",criterion),
    div("ai-pair",el("label","field","Приоритет",priority),task && el("label","field","Статус",status)),
    div("ai-pair",field("Ответственный","owner",{required:false,maxLength:80,value:task?.owner || ""}),
      field("Срок","due",{required:false,type:"date",value:task?.due || ""})));
    dialog(task ? "Карточка задачи" : "Новая задача",
      task?.url && div("ai-copy",task.url),
      fromAudit && small("Повторный аудит проверяет исходное правило и адрес, даже если вы измените текст задачи. Отклонённые задачи не проверяются."),
      task?.proof && div("ai-proof",task.proof),editor);
  }

  function taskCard(task) {
    const next = {todo:["Взять в работу","doing"],doing:["На проверку","review"],
      review:["Готово","done"],done:["Открыть снова","todo"],dismissed:["Вернуть","todo"]}[task.status];
    const stateColor = {doing:"blue",review:"orange",done:"green"};
    const due = task.due && new Date(task.due + "T00:00:00");
    const expired = open(task) && due && due < new Date().setHours(0,0,0,0);
    const ask = mode => button({explain:"Объяснить",fix:"Исправление",developer:"ТЗ",review:"Оценить"}[mode],
      () => choose(mode,task),"subtle");
    return el("article","ai-card",
      row(actions(pill(statuses[task.status],stateColor[task.status]),
        pill(priorities[task.priority],task.priority === 1 ? "red" : "")),
        small(sources[task.source] || "Задача")),
      h3(task.title),
      task.url && small(task.url),
      (task.owner || due) && actions(task.owner && small(task.owner),due && pill(
        (expired ? "Просрочено · " : "До ") + due.toLocaleDateString("ru-RU"),expired ? "red" : "")),
      task.proof && div("ai-proof",task.proof),
      (task.detail || task.check) && el("details","ai-details",
        el("summary","","Как выполнить"),task.detail && div("ai-copy",task.detail),
        task.check && div("ai-copy",el("strong","","Как проверить\n"),task.check)),
      div("actions ai-change",
        next && button(next[0],() => save("/tasks/" + task.id,{status:next[1]}),"ai-small"),
        button("Изменить",() => editTask(task),"subtle"),
        button("Изменения",() => historyDialog(task),"subtle")),
      div("actions ai-links",actions(icon("spark"),small("Спросить ИИ")), ...taskModes.map(ask)));
  }

  function drawBoard() {
    const options = {open:"Активные",...statuses,all:"Все задачи"};
    const all = state.tasks;
    const subset = key => all.filter(task => key === "all" || (key === "open" ? open(task) : task.status === key));
    const tabs = div("actions ai-filters");
    for (const [key,name] of Object.entries(options)) {
      const option = button(name + " · " + subset(key).length,() => {
        filter = key;
        drawBoard();
        board.querySelector('[aria-pressed="true"]').focus({preventScroll:true});
      },"ai-small");
      option.setAttribute("aria-pressed",String(key === filter));
      tabs.append(option);
    }
    const tasks = subset(filter).sort((a,b) => a.priority - b.priority ||
      (a.due || "9999").localeCompare(b.due || "9999"));
    board.tabIndex = -1;
    board.replaceChildren(row(h2("Задачи проекта"),button("Новая задача",() => editTask(null),"","plus")),
      small("Сначала идут самые важные задачи. После исправлений запустите проверку сайта. Аудит может подтвердить результат своей задачи, а задачи ИИ и ручные задачи закрывайте сами."),
      tabs,tasks.length ? div("ai-grid",...tasks.map(taskCard)) :
        p(all.length ? "Здесь пока нет задач. Выберите другой фильтр." :
          "Запустите проверку сайта, составьте план с ИИ или добавьте первую задачу вручную."));
  }

  function render(next,previous) {
    state = next;
    composeState();
    drawChat(previous);
    drawRail();
    if (!previous || JSON.stringify(previous.tasks) !== JSON.stringify(next.tasks) ||
        JSON.stringify(previous.focus) !== JSON.stringify(next.focus)) drawBoard();
    if (previous?.active_run && !next.active_run && previous.run_id === next.run_id) {
      notify(next.last_error_run || "Нет нового отчёта. Проверьте историю проверок.",true);
    }
  }

  async function save(path,body) {
    if (saving) throw new Error("Дождитесь завершения предыдущего действия.");
    saving = true;
    revision++;
    composeState();
    try {
      const next = await api(base + path,body);
      if (shell.isConnected) render(next,state);
    } finally {
      saving = false;
      composeState();
    }
  }

  async function refresh() {
    if (saving || !shell.isConnected) return;
    const started = revision;
    try {
      const next = await api(base);
      if (shell.isConnected && revision === started && JSON.stringify(state) !== JSON.stringify(next)) render(next,state);
    } catch (err) {
      if (shell.isConnected && revision === started) notify(err.message,true);
    }
  }

  // Use the parent view's cancellable timer. Refresh frequently during
  // audits and auto-planning, and occasionally for scheduled runs.
  let nextCheck = Date.now() + 60000;
  async function watch() {
    if (!shell.isConnected) return;
    if (state.active_run || state.usage.busy || Date.now() >= nextCheck) {
      const running = state.active_run;
      await refresh();
      // An audit can finish just before its paid follow-up starts.
      nextCheck = Date.now() + (running && !state.active_run && state.settings.auto ? 3000 : 60000);
    }
    poll(watch);
  }
  choose(seed.mode || "chat",null,false);
  render(state);
  poll(watch);
  return shell;
}
