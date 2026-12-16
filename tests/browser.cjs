// Optional end-to-end check using a temporary database and a synthetic audit.
const {chromium} = require("playwright");
const {spawn} = require("node:child_process");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const root = path.resolve(__dirname, "..");
const output = path.join(root, "tmp", "browser");
fs.mkdirSync(output, {recursive:true});
const scratch = fs.mkdtempSync(path.join(output, "case-"));
const py = path.resolve(root, process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python");
const port = String(23000 + crypto.randomInt(3000));
const url = "http://127.0.0.1:" + port;
const stub = String.raw`
import app, api, json, integrations
from monitor import Monitor
api.Monitor=lambda db:Monitor(db,scan=lambda *a:json.loads(app.ROOT.joinpath('example.json').read_text(encoding='utf-8')))
def offline(*args, **kwargs):
    response = dict(answer="Title: Справочник\nDescription: Обзор & примеры\nH1: <Тест>", summary="Подготовить руководство",
                    tasks=[dict(title="Подготовить инструкцию", detail="Написать текст", check="Проверить публикацию", priority=2)])
    if json.loads(kwargs["payload"]["messages"][1]["content"]).get("command") == "plan":
        response["answer"] = ("Сначала проверьте страницу /guide. Она открывается, но на ней стоит noindex. "
                              "Эта директива просит поисковики не включать страницу в поиск.\n\n"
                              "Уточните у владельца, публичная ли это инструкция. Если да, согласуйте снятие запрета и повторите проверку.")
    return {"choices":[{"message":{"content":json.dumps(response)}}]}
integrations._call = offline
app.main()
`;
const app = spawn(py, ["-c", stub, "--no-browser"], {cwd:root, windowsHide:true,
  env:{...process.env,INDEX_DATA:scratch,INDEX_KEYS:scratch,INDEX_MODE:"local",INDEX_PORT:port,PYTHONIOENCODING:"utf-8"}});
let code;
app.stdout.on("data",buf => {code ||= buf.toString().match(/владельца\)\s+([A-Za-z0-9]{12})/)?.[1];});
app.stderr.on("data",buf => process.stderr.write(buf));
let browser;
async function run(){
  browser = await chromium.launch({channel:process.env.INDEX_BROWSER || "msedge",headless:true});
  const page = await browser.newPage({viewport:{width:1360,height:940}});
  const errors = [];
  page.on("pageerror", error => errors.push(String(error)));
  page.on("dialog", d=>d.accept());
  page.setDefaultTimeout(8000);
  const name = s=>page.locator('[name="' + s + '"]');
  const button = s=>page.getByRole("button",{name:s,exact:true});
  const press = s=>button(s).click();
  const checkSecret = async key => {
    const input = name(key);
    const reveal = input.locator("..").locator("button.reveal");
    assert.equal(await input.getAttribute("type"), "password");
    await reveal.click();
    assert.equal(await input.getAttribute("type"), "text");
    assert.equal(await reveal.innerText(),"Скрыть");
    await reveal.click();
    assert.equal(await input.getAttribute("type"),"password");
  };
  const shot = s=>page.screenshot({path:path.join(output,s + ".png")});
  for (let i=0;i<60;i++) {
    if (code && await fetch(url+"/api/me").then(r=>r.ok).catch(()=>false)) break;
    await new Promise(r=>setTimeout(r,200));
  }
  await page.goto(url);
  await name("setup_code").waitFor();
  await page.getByText(/первый кабинет создаёт владелец/).waitFor();
  await checkSecret("setup_code");
  await shot("setup");
  await page.setViewportSize({width:375,height:890});
  await shot("setup-mobile");
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.setViewportSize({width:1360,height:940});
  const password = crypto.randomBytes(16).toString("hex");
  const login = async (who,repeat=true) => {
    await name("login").fill(who); await name("password").fill(password);
    if (repeat) await name("repeat").fill(password);
  };
  await login("director");
  await checkSecret("password");
  await checkSecret("repeat");
  assert.equal(await name("password").inputValue(),password);
  await name("setup_code").fill(code);
  await press("Создать кабинет");
  await button("Новый проект").waitFor();
  await shot("projects");
  const reading = page.waitForEvent("popup");
  await page.getByRole("link",{name:/SEO с нуля/}).click();
  const guide = await reading;
  await guide.getByRole("heading",{name:"Первая проверка сайта"}).waitFor();
  await guide.screenshot({path:path.join(output,"guide.png")});
  await guide.setViewportSize({width:375,height:840});
  await guide.getByRole("link",{name:"Словарь"}).click();
  assert.ok(guide.url().endsWith("#terms"));
  assert.ok(await guide.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await guide.close();
  await press("Мой профиль");
  await checkSecret("current_password");
  await checkSecret("password");
  await press("Пример отчёта");
  await page.getByText("Что означают цифры").click();
  await page.getByText(/URL в карте — сколько адресов/).waitFor();
  await press("Показать страницу в отчёте");
  await page.getByText("robots: noindex",{exact:true}).waitFor();
  await press("Заказчики");
  await login("client01");
  await checkSecret("password");
  await press("Создать кабинет");
  await page.getByText("client01",{exact:false}).first().waitFor();
  await press("Проекты");
  await press("Новый проект");
  await name("name").fill("Пример проекта");
  await name("site").fill("example.org");
  await name("region").fill("Без привязки к региону");
  await name("client_id").selectOption({label:"client01"});
  await page.getByRole("checkbox").check();
  await name("hour").fill(String((new Date().getUTCHours()+5)%24));
  await press("Создать проект");
  await button("Подключить ИИ").waitFor();
  assert.ok((await page.request.get(url+"/assistant-guide")).ok());
  await shot("empty-ai");
  await press("Память");
  await page.getByRole("dialog").locator("textarea").fill("Закрытый контекст редактора");
  await press("Сохранить память");
  await page.getByRole("dialog").waitFor({state:"hidden"});
  await press("Новая задача");
  await name("title").fill("Проверить обращения");
  await press("Создать задачу");
  await page.getByText("Проверить обращения",{exact:true}).waitFor();
  await press("Взять в работу");
  await button("На проверку").waitFor();
  await press("Бриф для ИИ");
  await press("Вставить шаблон");
  assert.ok((await name("text").inputValue()).includes("аудитория"));
  await name("text").fill("Тест брифа для справочного портала");
  await press("Сохранить бриф");
  await page.getByText(/Бриф сохранён/).waitFor();
  await shot("brief");
  await press("Интеграции");
  await name("key").waitFor();
  await checkSecret("key");
  await shot("integrations");
  await name("folder").fill("demo_folder");
  await name("key").fill("test-offline-key");
  await name("key").locator("xpath=ancestor::form").getByRole("button",{name:"Сохранить",exact:true}).click();
  await button("Удалить ключ").waitFor();
  const link = page.locator('a[href="/guide"]');
  assert.ok((await page.request.get(await link.getAttribute("href").then(s=>url+s))).ok());
  await press("ИИ-помощник");
  await press("Запустить проверку");
  await button("Открыть отчёт").waitFor();
  await press("Составить план");
  await press("Что получит ИИ");
  await page.getByRole("dialog").getByText(/Закрытый контекст редактора/).waitFor();
  assert.ok(!(await page.getByRole("dialog").innerText()).includes("test-offline-key"));
  await press("Закрыть");
  await press("Отправить");
  await page.getByText("Подготовить инструкцию",{exact:true}).waitFor();
  await button("1. Подготовить инструкцию").waitFor();
  await page.evaluate(()=>window.scrollTo(0,0));
  await page.locator("#toast").waitFor({state:"hidden"});
  await shot("assistant");
  await page.setViewportSize({width:375,height:890});
  await shot("assistant-mobile");
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.setViewportSize({width:1360,height:940});
  await press("Настроить");
  await name("auto").check();
  await press("Сохранить");
  await page.getByRole("dialog").waitFor({state:"hidden"});
  await press("Запустить проверку");
  await page.getByText("Автоплан после проверки №2",{exact:true}).waitFor();
  assert.equal(await page.locator(".ai-card").getByText("Подготовить инструкцию",{exact:true}).count(),1);
  await name("mode").selectOption("fix");
  await press("Отправить");
  await page.locator(".ai-entry").getByRole("button",{name:"Правка HTML"}).click();
  await page.locator('input[type=file]').setInputFiles({name:"index.html",mimeType:"text/html",
    buffer:Buffer.from('<!doctype html><html><head><title>Old</title><meta name="description" content="X"></head><body><h1 class="name">Test</h1><script>let x = "<h1>Keep</h1>";</script></body></html>')});
  await press("Показать изменения");
  const updated = page.waitForEvent("download");
  await press("Подтвердить и скачать копию");
  const html = fs.readFileSync(await (await updated).path(),"utf8");
  assert.ok(html.includes("<title>Справочник</title>") && html.includes('content="Обзор &amp; примеры"') &&
    html.includes('<h1 class="name">&lt;Тест&gt;</h1>') && html.includes('let x = "<h1>Keep</h1>"'));
  await press("Обзор");
  await button("Скачать HTML").waitFor({timeout:150000});
  await press("Что увидит ИИ");
  await page.getByRole("dialog").getByText(/Тест брифа для справочного портала/).waitFor();
  await shot("preview");
  await press("Закрыть");
  await shot("report");
  const downloaded = page.waitForEvent("download");
  await press("Скачать HTML");
  const report = fs.readFileSync(await (await downloaded).path(),"utf8");
  assert.ok(!report.includes("Спросить ИИ") && !report.includes("Закрытый контекст редактора"));
  assert.ok(!report.includes("Показать страницу в отчёте"));
  assert.ok(report.includes("example.org") && report.includes("План работ") && !report.includes(password) && !report.includes("Тест брифа"));
  await press("История");
  await page.getByText("Готово",{exact:true}).first().waitFor();
  await press("Выйти");
  await login("client01",false);
  await checkSecret("password");
  assert.equal(await name("setup_code").count(),0);
  await name("password").fill("temporary-wrong-password");
  await press("Показать · Пароль");
  await press("Войти");
  await page.getByText("Неверный логин или пароль.").waitFor();
  assert.equal(await name("password").getAttribute("type"),"password");
  await name("password").fill(password);
  await press("Войти");
  await page.locator("button.site").waitFor();
  assert.ok((await page.request.get(url+"/seo")).ok());
  await page.locator("button.site").click();
  await button("Скачать HTML").waitFor();
  assert.equal(await button("Интеграции").count(),0);
  assert.equal(await button("ИИ-помощник").count(),0);
  assert.equal(await button("Правка HTML").count(),0);
  assert.equal(await button("Спросить ИИ").count(),0);
  assert.equal(await button("Бриф для ИИ").count(),0);
  assert.equal(await button("Что увидит ИИ").count(),0);
  assert.equal(await button("Запустить проверку").count(),0);
  await page.setViewportSize({width:390,height:860});
  await shot("mobile");
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert.deepEqual(errors,[]);
  console.log("Passed setup, admin/client views, memory, tasks, preview, mock AI planning, HTML copy, audit, guide, export, history and mobile.");
}
run().catch(e=>{ console.error(e); process.exitCode=1; })
.finally(async()=>{app.kill(); if(browser) await browser.close();});
