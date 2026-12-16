"use strict";

// Operate on source ranges. Never attach the user's document to the live page,
// execute scripts or send the HTML to the application server.
function htmlPatches(source) {
  const tag = /<!--[\s\S]*?-->|<\/?([a-z][\w:-]*)(?:[^"'<>]|"[^"]*"|'[^']*')*>/gi;
  const fail = () => {throw new Error("Нужна обычная HTML-страница с одним разделом head. Для сложной вёрстки передайте правки разработчику.");};
  const targets = {title:[],description:[],h1:[]};
  let head = false, body = false, headEnd = -1;
  let token;
  while ((token = tag.exec(source))) {
    if (!token[1]) continue;
    const name = token[1].toLowerCase(), closing = token[0][1] === "/";
    if (name === "head") {
      if (headEnd !== -1 || closing !== head) fail();
      head = !closing;
      if (closing) headEnd = token.index;
    }
    if (name === "body") body = !closing;
    if (closing) continue;
    if (["script","style","textarea","iframe","noscript","template","svg","pre","xmp","title","h1"].includes(name)) {
      const end = new RegExp("</" + name + "\\s*>","ig");
      end.lastIndex = tag.lastIndex;
      const close = end.exec(source);
      if (!close) fail();
      if ((name === "title" && head) || (name === "h1" && body)) {
        const text = source.slice(tag.lastIndex,close.index);
        targets[name].push({start:tag.lastIndex,end:close.index,text,complex:text.includes("<")});
      }
      tag.lastIndex = end.lastIndex;
    }
    if (head && name === "meta") {
      const attrs = {};
      const attr = /([^\s"'=<>/]+)\s*=\s*("[^"]*"|'[^']*'|[^\s"'=<>]+)/g;
      for (const m of token[0].matchAll(attr)) {
        const raw = m[2], start = token.index + m.index + m[0].length - raw.length;
        attrs[m[1].toLowerCase()] = {start,end:start+raw.length,text:/^["']/.test(raw) ? raw.slice(1,-1) : raw};
      }
      if (attrs.charset && !/^utf-?8$/i.test(attrs.charset.text)) throw new Error("Выберите файл в кодировке UTF-8.");
      if (attrs.name?.text.toLowerCase() === "description") {
        targets.description.push(attrs.content || {complex:true});
      }
    }
  }
  if (headEnd < 0) fail();
  return {targets,headEnd};
}

function htmlEditor(site, seed) {
  const captions = {title:"Title",description:"Description",h1:"H1"};
  const file = el("input");
  Object.assign(file,{type:"file",accept:".htm,.html",required:true});
  const preview = panel(h2("Предпросмотр"),p("Здесь появятся исходные и предложенные значения. В копию попадут только заполненные поля."));
  const inputs = Object.entries(captions).map(([key,label]) => {
    const line = seed.split(/\r?\n/).map(s=>s.trim().replaceAll("**",""))
      .find(s=>s.toLowerCase().startsWith(key + ":"));
    return field(label,key,{value:line ? line.slice(line.indexOf(":")+1).trim() : "",required:false,
      maxLength:key==="description" ? 500 : 250,placeholder:"Оставить без изменений"});
  });
  const edit = form("Показать изменения",async data => {
    const original = file.files[0];
    if (!original || !/\.html?$/i.test(original.name) || original.size > 4000000) {
      throw new Error("Выберите файл .html или .htm до 4 МБ.");
    }
    let source;
    const snapshot = revision;
    try { source = new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(await original.arrayBuffer()); }
    catch { throw new Error("Не удалось прочесть файл в формате UTF-8."); }
    if (snapshot !== revision) return;
    const {targets,headEnd} = htmlPatches(source);
    const changes = [], details = [];
    for (const [name,label] of Object.entries(captions)) {
      const next = data[name].trim();
      if (!next) continue;
      const found = targets[name], current = found[0];
      if (found.length > 1 || current?.complex || (name === "h1" && !current)) {
        throw new Error("Для " + label + " нужен один простой текстовый элемент. Оставьте это поле пустым и согласуйте изменение вёрстки с разработчиком.");
      }
      let value = next.replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;");
      if (current?.text === value) continue;
      if (current && name === "description") value = '"' + value + '"';
      if (!current) value = name === "title" ? "<title>" + value + "</title>\n" :
        '<meta name="description" content="' + value + '">\n';
      changes.push({start:current?.start ?? headEnd,end:current?.end ?? headEnd,value});
      details.push(div("heading",h3(label),small("Было"),p(current?.text || "Пусто"),small("Станет"),el("strong","",next)));
    }
    if (!changes.length) throw new Error("Укажите хотя бы одно новое значение.");
    for (const c of changes.sort((a,b)=>b.start-a.start)) {
      source = source.slice(0,c.start) + c.value + source.slice(c.end);
    }
    preview.replaceChildren(h2("Сверьте изменения"),small(original.name),...details,
      button("Подтвердить и скачать копию",() => {
        if (snapshot !== revision) return;
        const link = el("a");
        link.href = URL.createObjectURL(new Blob([source],{type:"text/html;charset=utf-8"}));
        link.download = original.name.replace(/\.html?$/i,"-seo.html");
        link.click();
        setTimeout(()=>URL.revokeObjectURL(link.href),3000);
      },"primary","download"),p("Проверьте копию перед публикацией. После загрузки на сайт вернитесь к помощнику и запустите проверку."));
    preview.scrollIntoView({block:"nearest"});
  },el("label","field","Исходный файл HTML",file),...inputs);
  let revision = 0;
  edit.oninput = () => {
    revision++;
    preview.replaceChildren(h2("Предпросмотр"),p("Нажмите «Показать изменения», чтобы сверить правки."));
  };
  return div("split",panel(h2("Правка копии страницы"),
    p("Работает в браузере с вашим файлом HTML в UTF-8. Исходный файл и сайт останутся без изменений. Для конструктора или CMS перенесите тексты в редактор сайта."),
    seed && disclosure("Ответ помощника",pill("ИИ"),[div("draft",seed)]),
    edit,button("Подготовить тексты с ИИ",()=>project(site.id,"assistant",null,false,
      {mode:"fix",text:"Подготовь новые метаданные для " + site.site + " отдельными строками Title: …, Description: …, H1: …"}),"subtle","spark")),
    preview);
}
